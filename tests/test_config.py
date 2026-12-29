import socket
import sys

import pytest

from silverlake.config import ConfigError, auto_port_wanted, check_loopback, listen_address, next_free_port, port_free


def test_loopback_accepted():
    assert check_loopback("127.0.0.1") == "127.0.0.1"
    assert check_loopback("::1") == "::1"


@pytest.mark.parametrize("host", ["0.0.0.0", "192.168.1.5", "10.0.0.1", "::"])
def test_non_loopback_refused(host):
    with pytest.raises(ConfigError):
        check_loopback(host)


def test_hostname_refused():
    with pytest.raises(ConfigError):
        check_loopback("localhost")


def test_default_address(monkeypatch):
    monkeypatch.delenv("SILVERLAKE_HOST", raising=False)
    monkeypatch.delenv("SILVERLAKE_PORT", raising=False)
    assert listen_address() == ("127.0.0.1", 5250)


def test_env_cannot_open_the_door(monkeypatch):
    monkeypatch.setenv("SILVERLAKE_HOST", "0.0.0.0")
    with pytest.raises(ConfigError):
        listen_address()


def test_bad_port(monkeypatch):
    monkeypatch.setenv("SILVERLAKE_PORT", "70000")
    with pytest.raises(ConfigError):
        listen_address()


# -- the LAN opt in ---------------------------------------------------------------------------------------------

from silverlake.config import check_bind, lan_allowed

LAN = {"SILVERLAKE_ALLOW_LAN": "1"}


def test_lan_refused_without_the_opt_in():
    with pytest.raises(ConfigError, match="ALLOW_LAN"):
        check_bind("192.168.1.68", {})


@pytest.mark.parametrize("host", ["192.168.68.125", "10.1.2.3", "172.16.0.9", "172.31.255.1", "169.254.1.1"])
def test_private_ipv4_accepted_with_the_opt_in(host):
    assert check_bind(host, LAN) == host


@pytest.mark.parametrize("host", ["0.0.0.0", "::", "8.8.8.8", "172.32.0.1", "224.0.0.1", "fd00::1", "localhost", "192.168.1"])
def test_never_a_wildcard_public_or_name(host):
    with pytest.raises(ConfigError):
        check_bind(host, LAN)


def test_loopback_needs_no_opt_in():
    assert check_bind("127.0.0.1", {}) == "127.0.0.1"


@pytest.mark.parametrize("value,expected", [("1", True), ("yes", True), ("", False), ("0", False), ("off", False)])
def test_lan_flag_values(value, expected):
    assert lan_allowed({"SILVERLAKE_ALLOW_LAN": value}) is expected


def test_env_lan_address_needs_both_variables(monkeypatch):
    monkeypatch.setenv("SILVERLAKE_HOST", "192.168.68.125")
    monkeypatch.delenv("SILVERLAKE_ALLOW_LAN", raising=False)
    with pytest.raises(ConfigError):
        listen_address()
    monkeypatch.setenv("SILVERLAKE_ALLOW_LAN", "1")
    assert listen_address()[0] == "192.168.68.125"


def test_cert_names_include_lan_ips():
    from silverlake.net.certs import san
    assert san({}) == "DNS:localhost,IP:127.0.0.1"
    assert san({"SILVERLAKE_CERT_IPS": "192.168.68.125, 10.0.0.2"}) == "DNS:localhost,IP:127.0.0.1,IP:192.168.68.125,IP:10.0.0.2"


# -- auto-port: move off a taken port instead of failing, read from the environment so it also
# covers a deployment (a systemd unit, say) that runs the module directly and never goes through
# start.sh's own --auto-port ---------------------------------------------------------------------

@pytest.mark.parametrize("value,expected", [("1", True), ("yes", True), ("", False), ("0", False), ("off", False)])
def test_auto_port_flag_values(value, expected):
    assert auto_port_wanted({"SILVERLAKE_AUTO_PORT": value}) is expected


def test_auto_port_defaults_off():
    assert not auto_port_wanted({})


def test_port_free_sees_a_real_listener_as_taken():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        s.listen()
        port = s.getsockname()[1]
        assert not port_free("127.0.0.1", port)
    assert port_free("127.0.0.1", port)          # closed now


@pytest.mark.skipif(sys.platform == "darwin", reason="macOS's SO_REUSEADDR lets a specific-address "
                     "bind coexist with an existing wildcard one; Linux (the lab-server this matters "
                     "for) does not, confirmed live against a real Docker-published port there")
def test_port_free_sees_a_wildcard_listener_as_taken_on_a_specific_address_too():
    """A connect probe can miss this (a Docker container's own published LAN port once looked free
    here, connect refused by hairpin NAT, even though it was genuinely bound): a listener on 0.0.0.0
    claims every local address for that port, 127.0.0.1 included, and a real bind would collide."""
    with socket.socket() as s:
        s.bind(("0.0.0.0", 0))
        s.listen()
        port = s.getsockname()[1]
        assert not port_free("127.0.0.1", port)


def test_next_free_port_walks_past_a_real_listener():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        s.listen()
        taken = s.getsockname()[1]
        free = next_free_port("127.0.0.1", taken)
    assert free != taken
    assert port_free("127.0.0.1", free)


def test_next_free_port_also_skips_reserved_ports_nothing_is_listening_on():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    assert port_free("127.0.0.1", port)          # free on its own
    assert next_free_port("127.0.0.1", port, reserved=frozenset({port})) != port


def test_next_free_port_leaves_an_already_free_port_alone():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    assert next_free_port("127.0.0.1", port) == port


def test_next_free_port_gives_up_past_65535():
    with pytest.raises(ConfigError):
        next_free_port("127.0.0.1", 65535, reserved=frozenset({65535}))
