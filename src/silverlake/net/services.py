"""The services beyond 5250, off unless asked for (`./start.sh --services` or SILVERLAKE_SERVICES=1).

They live in the same process and event loop as the 5250 listener, so they answer from the same profiles
and authority and see a lesson toggle the moment it is saved. Every one binds to the loopback address the
5250 listener was already checked against, and nothing here ever runs a shell.

TLS ports start when `.tls/cert.pem` exists (`./setup.sh` makes it, see certs.py) and are skipped, with a
log line, when it does not. The plain and TLS ports of a service share one state."""

from __future__ import annotations

import asyncio
import logging
import os
from collections.abc import Callable

from ..config import auto_port_wanted, check_bind, next_free_port
from ..system.profiles import ProfileStore
from . import certs, ftpd, hostsvr, httpd, httpadmin, javaapp, sshd
from . import server as telnet

log = logging.getLogger("silverlake.services")

DEFAULT_PORTS = {"httpadmin": 2001, "ftp": 2121, "mapper": 4449, "signon": 8476, "myapp": 9080,
                 "tls5250": 5992, "httpadmin_tls": 2010, "ftp_tls": 2990, "signon_tls": 9476, "ssh": 2222}
ENV_PORTS = {"httpadmin": "SILVERLAKE_HTTPADMIN_PORT", "ftp": "SILVERLAKE_FTP_PORT",
             "mapper": "SILVERLAKE_MAPPER_PORT", "signon": "SILVERLAKE_SIGNON_PORT",
             "myapp": "SILVERLAKE_MYAPP_PORT",
             "tls5250": "SILVERLAKE_TLS_PORT", "httpadmin_tls": "SILVERLAKE_HTTPADMIN_TLS_PORT",
             "ftp_tls": "SILVERLAKE_FTP_TLS_PORT", "signon_tls": "SILVERLAKE_SIGNON_TLS_PORT",
             "ssh": "SILVERLAKE_SSH_PORT"}


def wanted(env: dict[str, str] | None = None) -> bool:
    return (env if env is not None else os.environ).get("SILVERLAKE_SERVICES", "") not in ("", "0", "off", "no")


def ports(env: dict[str, str] | None = None) -> dict[str, int]:
    env = env if env is not None else os.environ
    out = {}
    for name, default in DEFAULT_PORTS.items():
        port = int(env.get(ENV_PORTS[name], default))
        if not 1 <= port <= 65535:
            raise ValueError(f"bad port for {name}: {port}")
        out[name] = port
    if len(set(out.values())) != len(out):
        raise ValueError("two services were given the same port")
    return out


def resolve_ports(host: str, chosen: dict[str, int], auto_port: bool, reserved: frozenset[int] = frozenset()) -> dict[str, int]:
    """Walk each port in `chosen` forward to the next one free on `host`, when `auto_port` is set, so a
    service already taken by something else on this box (another lab's own container, say) moves instead
    of failing to start. `reserved` seeds ports already spoken for outside this dict (the main 5250
    listener's own port), so nothing picked here can land on top of it. Walked in `chosen`'s own order,
    the same order start.sh's own --auto-port does, so two services here never collide with each other
    either. Left alone when `auto_port` is off, so a taken port still fails loudly at the real bind, as
    before."""
    if not auto_port:
        return chosen
    picked = set(reserved)
    out = {}
    for name, port in chosen.items():
        new = next_free_port(host, port, picked)
        if new != port:
            log.warning("port %d (%s) is already in use, using %d instead", port, name, new)
        picked.add(new)
        out[name] = new
    return out


async def start(host: str, store_of: Callable[[], ProfileStore], env: dict[str, str] | None = None,
                make_controller: Callable | None = None, make_printer_session: Callable | None = None,
                reserved: frozenset[int] = frozenset()) -> list[asyncio.Server]:
    """Start every service on `host`, which must be loopback, or a private LAN address with SILVERLAKE_ALLOW_LAN. Returns the servers so the caller can keep them
    open; a service that cannot bind stops the rest and raises, so a half started range is never left up."""
    check_bind(host)
    chosen = resolve_ports(host, ports(env), auto_port_wanted(env), reserved)
    tls = certs.server_context()
    if tls is None:
        log.info("no TLS certificate in %s: the TLS ports are not started (run ./setup.sh)", certs.cert_dir())
    servers: list[asyncio.Server] = []
    web_state = httpadmin.State()
    try:
        servers.append(await httpd.serve(host, chosen["httpadmin"], store_of, state=web_state))
        log.info("HTTP Server Administration listening on %s:%d", host, chosen["httpadmin"])
        servers.append(await ftpd.serve(host, chosen["ftp"], store_of, ssl_context=tls))
        log.info("FTP listening on %s:%d", host, chosen["ftp"])
        servers.append(await httpd.serve(host, chosen["myapp"], store_of, handle=javaapp.handle))
        log.info("MYAPP payroll web app listening on %s:%d", host, chosen["myapp"])
        servers += await hostsvr.serve(host, chosen["mapper"], chosen["signon"], store_of,
                                       tls_port=chosen["signon_tls"], ssl_context=tls)
        log.info("host server mapper on %s:%d, sign-on server on %s:%d", host, chosen["mapper"], host, chosen["signon"])
        if tls is not None:
            servers.append(await httpd.serve(host, chosen["httpadmin_tls"], store_of, state=web_state,
                                             ssl_context=certs.console_context(store_of) or tls))
            servers.append(await ftpd.serve(host, chosen["ftp_tls"], store_of, ssl_context=tls, implicit=True))
            if make_controller is not None:
                servers.append(await telnet.serve(host, chosen["tls5250"], make_controller, ssl_context=tls,
                                                  make_printer_session=make_printer_session))
            log.info("TLS: 5250 on %d, console on %d, FTP on %d, sign-on on %d", chosen["tls5250"],
                     chosen["httpadmin_tls"], chosen["ftp_tls"], chosen["signon_tls"])
        if sshd.available():
            servers.append(await sshd.serve(host, chosen["ssh"], store_of))
            log.info("ssh on %s:%d", host, chosen["ssh"])
        else:
            log.info("asyncssh is not installed: the ssh port is not started (pip install 'silverlake[ssh]')")
    except OSError:
        for s in servers:
            s.close()
        raise
    return servers
