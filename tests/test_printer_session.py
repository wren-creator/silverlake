"""CVE-2026-77153: a TN5250E printer-class session, pre-fix attaches to its named output queue
with no credential and no authority check, post-fix needs the auto-sign-on NEW-ENVIRON
variables (USER/IBMSUBSPW) and authority to the queue, same as WRKOUTQ already checks."""

import asyncio

from silverlake import scenarios
from silverlake.net import server as srv
from silverlake.proto import telnet as tn
from silverlake.screens.signon import SignonController
from silverlake.system import printersession, profiles, state
from silverlake.system.authority import Auth

REG = scenarios.registry()


def test_the_secure_state_survives_a_save_and_reload(tmp_path):
    """Regression: state.to_dict() used to hand-list every System field, so a new one could
    flip in memory (scenarios.apply) and still come back False after the save/reload a real
    ./scenario.sh set does (silverlake/system/state.py)."""
    st, db = state.open_store(None, tmp_path)
    scenarios.apply(st, REG["printer-session-auth"], "secure")
    st.on_change()
    db.close()
    st2, db2 = state.open_store(None, tmp_path)
    assert st2.system.printer_session_requires_auth is True
    db2.close()


def test_is_printer_terminal_recognizes_the_device_classes_not_display_types():
    assert srv.is_printer_terminal("IBM-3812-1")
    assert srv.is_printer_terminal("ibm-5553-b01")
    assert not srv.is_printer_terminal("IBM-3179-2")
    assert not srv.is_printer_terminal("IBM-3477-FC")


def test_attach_pre_fix_needs_no_credential_at_all():
    store = profiles.load()
    ok, reason = printersession.attach(store, "APPLIB/HROUTQ", {})
    assert ok and "no credential or authority check" in reason


def test_attach_pre_fix_refuses_an_unknown_queue():
    store = profiles.load()
    ok, reason = printersession.attach(store, "NOSUCHQ", {})
    assert not ok and "no such output queue" in reason


def test_attach_refuses_with_no_device_name_in_either_state():
    store = profiles.load()
    assert printersession.attach(store, "", {})[0] is False
    store.system.printer_session_requires_auth = True
    assert printersession.attach(store, "", {})[0] is False


def test_attach_post_fix_refuses_with_no_credential():
    store = profiles.load()
    store.system.printer_session_requires_auth = True
    ok, reason = printersession.attach(store, "APPLIB/HROUTQ", {})
    assert not ok and "no auto-sign-on credential" in reason


def test_attach_post_fix_refuses_a_bad_password():
    store = profiles.load()
    store.system.printer_session_requires_auth = True
    ok, reason = printersession.attach(store, "APPLIB/HROUTQ", {"USER": "student", "IBMSUBSPW": "wrong"})
    assert not ok and "sign-on check failed" in reason


def test_attach_post_fix_refuses_a_valid_profile_with_no_authority_to_the_queue():
    store = profiles.load()
    store.system.printer_session_requires_auth = True
    assert Auth.READ not in store.authority_to_object(store.get("STUDENT"), store.objects[("APPLIB", "HROUTQ", "*OUTQ")])
    ok, reason = printersession.attach(store, "APPLIB/HROUTQ", {"USER": "student", "IBMSUBSPW": "student"})
    assert not ok and "signed on, but" in reason and "Not authorized to output queue" in reason


def test_attach_post_fix_accepts_a_valid_profile_authorized_to_the_queue():
    store = profiles.load()
    store.system.printer_session_requires_auth = True
    ok, reason = printersession.attach(store, "APPLIB/PAYOUTQ", {"USER": "secadmin", "IBMSUBSPW": "SECADMIN"})
    assert ok and "signed on and authorized to APPLIB/PAYOUTQ" in reason


def test_attach_post_fix_three_bad_passwords_disable_the_profile_same_as_interactive():
    store = profiles.load()
    store.system.printer_session_requires_auth = True
    for _ in range(3):
        printersession.attach(store, "APPLIB/HROUTQ", {"USER": "student", "IBMSUBSPW": "wrong"})
    assert store.get("STUDENT").status == "*DISABLED"


# -- end to end over a real socket, same shape as test_server.py --------------------------------

class PrinterClient:
    def __init__(self, reader, writer, terminal, environ=None):
        self.r, self.w = reader, writer
        self.parser = tn.Parser()
        self.terminal, self.environ = terminal, environ or {}
        self.closed = False

    async def wait_closed_or_idle(self, timeout=1.0):
        try:
            async def loop():
                while True:
                    chunk = await self.r.read(4096)
                    if not chunk:
                        self.closed = True
                        return
                    for ev in self.parser.feed(chunk):
                        self._react(ev)
            await asyncio.wait_for(loop(), timeout)
        except TimeoutError:
            pass

    def _react(self, ev):
        if isinstance(ev, tn.Command):
            if ev.verb == tn.DO:
                self.w.write(tn.command(tn.WILL, ev.opt))
            elif ev.verb == tn.WILL:
                self.w.write(tn.command(tn.DO, ev.opt))
        elif isinstance(ev, tn.Subneg):
            d = ev.data
            if d[0] == tn.OPT_TTYPE and d[1] == tn.TTYPE_SEND:
                self.w.write(tn.subneg(bytes([tn.OPT_TTYPE, tn.TTYPE_IS]) + self.terminal.encode()))
            elif d[0] == tn.OPT_NEWENV and d[1] == tn.ENV_SEND:
                body = bytes([tn.OPT_NEWENV, tn.ENV_IS])
                for k, v in self.environ.items():
                    body += bytes([tn.ENV_USERVAR]) + k.encode() + bytes([tn.ENV_VALUE]) + v.encode()
                self.w.write(tn.subneg(body))


async def _with_printer_session(fn, store, **client_kw):
    make_printer_session = lambda devname, environ: printersession.attach(store, devname, environ)
    server = await srv.serve("127.0.0.1", 0, make_controller=lambda d: SignonController(d, store),
                             make_printer_session=make_printer_session)
    port = server.sockets[0].getsockname()[1]
    try:
        reader, writer = await asyncio.open_connection("127.0.0.1", port)
        client = PrinterClient(reader, writer, **client_kw)
        try:
            await fn(client)
        finally:
            writer.close()
    finally:
        server.close()
        await server.wait_closed()


def test_pre_fix_printer_session_stays_attached_with_no_credential():
    store = profiles.load()

    async def fn(c):
        await c.wait_closed_or_idle()
        assert not c.closed

    asyncio.run(_with_printer_session(fn, store, terminal="IBM-3812-1", environ={"DEVNAME": "APPLIB/HROUTQ"}))


def test_post_fix_printer_session_is_closed_with_no_credential():
    store = profiles.load()
    store.system.printer_session_requires_auth = True

    async def fn(c):
        await c.wait_closed_or_idle()
        assert c.closed

    asyncio.run(_with_printer_session(fn, store, terminal="IBM-3812-1", environ={"DEVNAME": "APPLIB/HROUTQ"}))


def test_post_fix_printer_session_attaches_with_a_valid_authorized_credential():
    store = profiles.load()
    store.system.printer_session_requires_auth = True

    async def fn(c):
        await c.wait_closed_or_idle()
        assert not c.closed

    asyncio.run(_with_printer_session(fn, store, terminal="IBM-3812-1",
                                      environ={"DEVNAME": "APPLIB/PAYOUTQ", "USER": "secadmin", "IBMSUBSPW": "SECADMIN"}))


def test_an_interactive_terminal_type_is_unaffected():
    store = profiles.load()
    store.system.printer_session_requires_auth = True

    async def fn(c):
        await c.wait_closed_or_idle()
        assert not c.closed    # the normal sign-on screen path, not the printer-session one

    asyncio.run(_with_printer_session(fn, store, terminal="IBM-3179-2"))
