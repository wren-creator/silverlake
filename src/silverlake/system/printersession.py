"""Printer-class TN5250E sessions: CVE-2026-77153 (lesson printer-session-auth, group D).

A real IBM i Telnet server hands out two kinds of 5250 session. Interactive always goes
through the sign-on screen. Printer exists so a client can get host print spooling with no
human at a keyboard, and historically never checked anything at all: the server took a
printer-class terminal-type negotiation (`IBM-3812-1` and similar, instead of a display type
like `IBM-3179-2`), attached the session to the named output queue, and let it run, because the
design assumed a printer session only ever pulls output an already-authenticated session
produced. CVE-2026-77153 is IBM making the printer session present a credential and checking
that profile's authority to the queue, the same as interactive sessions always have.

Two simplifications from the real protocol, written down so nobody mistakes this for the real
handshake:

- A real auto-sign-on exchanges IBMRSEED (a challenge) over NEW-ENVIRON and a DES-hashed
  response, never a plaintext password. Silverlake already abstracts that away on the
  interactive side too (`ProfileStore.check_signon` takes a plaintext password), so the fixed
  printer path reuses that exact check on the NEW-ENVIRON `USER`/`IBMSUBSPW` variables, rather
  than inventing a second abstraction for the same idea.
- There is no device description object in this model (docs/not-faked.md rules out real
  printing devices). A device name maps straight to an `*OUTQ` object of the same name, found
  the way `WRKOUTQ` finds one: bare for a queue in `OUTQ_SEARCH` (`QGPL`), `LIB/NAME` for
  anything else, since there is no job and so no real library list to search. The finding is
  about the authority check, not about modeling a device.

Secure mode's credential check is `ProfileStore.check_signon`, the same one interactive
sign-on uses, which means it also counts against `QMAXSIGN`: an unauthenticated printer-class
negotiation with repeated wrong passwords can disable a profile, exactly as repeated wrong
passwords at the sign-on screen already can. That is realistic, not a side effect to design
around, but it means a class demo should use its own throwaway attempt, not hammer a real
account's password from the printer-session path either.

Recognizing a printer-class terminal type (`IBM-3812-1` and friends, instead of a display type
like `IBM-3179-2`) is protocol knowledge the caller already has before reaching this module;
see `net/server.py`'s `is_printer_terminal`, the only place that list needs to live.
"""

from __future__ import annotations

from . import spool
from .profiles import ProfileStore

OUTQ_SEARCH = ["QGPL"]


def _locate_outq(store: ProfileStore, devname: str):
    """Same name resolution WRKOUTQ uses (spool.queue), with no authority check at all, for the
    pre-fix path: the real vulnerability is skipping the authority check, not skipping the
    lookup of which queue exists."""
    lib_name, _, name = devname.upper().rpartition("/")
    if lib_name in ("", "*LIBL"):
        found = next((lib for lib in OUTQ_SEARCH if (lib, name, "*OUTQ") in store.objects), None)
        if found is None:
            return None
        lib_name = found
    return store.objects.get((lib_name, name, "*OUTQ"))


def attach(store: ProfileStore, devname: str, environ: dict[str, str]) -> tuple[bool, str]:
    """Decide whether a printer-class session gets to attach. Returns (accepted, reason), for
    the server to log and, on a rejection, to close the connection over."""
    devname = (devname or "").strip()
    if not devname:
        return False, "no device name requested"

    if not store.system.printer_session_requires_auth:
        outq = _locate_outq(store, devname)
        if outq is None:
            return False, f"no such output queue {devname}"
        return True, f"attached to {outq.library}/{outq.name} with no credential or authority check (pre-fix behavior)"

    user = environ.get("USER", "").strip()
    password = environ.get("IBMSUBSPW", "")
    if not user or not password:
        return False, "no auto-sign-on credential presented (USER/IBMSUBSPW)"

    result = store.check_signon(user, password)
    if result.profile is None:
        return False, f"sign-on check failed for {user.upper()}"

    q, err = spool.queue(store, result.profile, devname, OUTQ_SEARCH)
    if q is None:
        return False, f"{user.upper()} signed on, but {devname}: {err.line() if err else 'not found'}"

    return True, f"{user.upper()} signed on and authorized to {q.library}/{q.name}"
