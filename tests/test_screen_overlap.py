"""A field's attribute byte always sits one wire cell before its own text or value (see
model.py's own docstring). That means a label ending right where the next field starts loses
its last character to that attribute byte, silently, on the wire -- the exact bug fixed in the
long-message "+" continuation marker shared by menu.py's _message, pdm.py's _msg, and worklists.py's
own inline copy of the same two lines (all three truncated to column 77, one cell too many, so the
"+" field's attribute cell at column 77 ate the message's own last character).

Two fields placed back to back legitimately share one boundary cell: the real convention (see
model.py and render.py's _input, which writes a plain attribute cell right after every Input so
the next run isn't swallowed) is that one field's closing attribute can double as the next field's
opening one. That is not data loss, since no field's attribute cell holds a real character. The
actual bug is a cell that is real content, a label's or a filled-in input's own character, getting
written by some *other* field's attribute byte. This module replays every screen that way: each
field's content run must never be touched by another field's attribute cell, and two fields'
content runs must never collide with each other."""

import pytest

from silverlake.screens.model import COLS, Input, Screen, Text
from silverlake.screens.signon import SignonController
from silverlake.system import profiles, source


def _cells(f: Text | Input) -> tuple[range, set[int]]:
    """A field's content run (real characters) and its attribute-only cells (never real characters,
    may legitimately coincide with another field's attribute cell)."""
    start = f.row * COLS + f.col
    attr_cell = start - 1
    if isinstance(f, Text):
        return range(start, start + len(f.text)), {attr_cell}
    return range(start, start + f.length), {attr_cell, start + f.length}


def overlaps(screen: Screen) -> list[tuple]:
    claimed = [(f, *_cells(f)) for f in screen.fields]
    found = []
    for i, (fa, content_a, attrs_a) in enumerate(claimed):
        for fb, content_b, attrs_b in claimed[i + 1:]:
            hit = (
                bool(set(content_a) & set(content_b))
                or any(c in content_b for c in attrs_a)
                or any(c in content_a for c in attrs_b)
            )
            if hit:
                found.append((fa, fb))
    return found


def assert_no_overlap(screen: Screen, where: str = "") -> None:
    screen.validate()
    found = overlaps(screen)
    assert not found, f"{where}: overlapping fields {found}"


@pytest.fixture
def store():
    return profiles.load()


def signed(store, user="QSECOFR", dev="QPADEV0001"):
    c = SignonController(dev, store)
    c.handle("ENTER", {"user": user, "password": user})
    return c


# -- regression cases: each is the exact path that produced a message over 77 characters ------------

def test_long_invalid_command_on_the_main_menu_does_not_overlap(store):
    c = signed(store)
    s = c.handle("ENTER", {"command": "X" * 90})
    assert_no_overlap(s, "main menu, long invalid command")


def test_long_invalid_command_on_a_worklist_does_not_overlap(store):
    c = signed(store)
    c.handle("ENTER", {"command": "WRKACTJOB"})
    assert c.view is not None and c.view[0] == "work"      # WRKOBJ's own rows can come up empty; jobs never do
    s = c.handle("ENTER", {"command": "X" * 90})
    assert_no_overlap(s, "WRKACTJOB worklist, long invalid command")


def test_long_invalid_seu_command_does_not_overlap(store):
    c = signed(store)
    c.handle("ENTER", {"command": "ADDLIBLE SCRATCH"})
    c.handle("ENTER", {"command": "CRTSRCPF FILE(SCRATCH/QRPGLESRC)"})
    source.put_member(store, store.objects[("SCRATCH", "QRPGLESRC", "*FILE")], "TEST", ["* hello"], "RPGLE")
    c.handle("ENTER", {"command": "STRSEU SRCFILE(SCRATCH/QRPGLESRC) SRCMBR(TEST)"})
    s = c.handle("ENTER", {"seu": "X" * 90})
    assert_no_overlap(s, "STRSEU command line, long invalid command")


# -- a broad walk, to catch the same bug anywhere else in the screen library -------------------------

def _screens(store):
    c = SignonController("QPADEV0001", store)
    c.handle("ENTER", {"user": "QSECOFR", "password": "QSECOFR"})
    for line in (
        "WRKOBJ OBJ(QGPL/*ALL) OBJTYPE(*LIB)", "WRKACTJOB", "DSPMSG MSGQ(*SYSOPR)", "WRKSPLF SELECT(*ALL)",
        "DSPJOBLOG", "DSPJOB", "WRKJOB", "DSPAUTL AUTL(QPWFSERVER)", "WRKUSRPRF", "DSPLIBL", "WRKLIB LIB(*ALL)",
        "STRPDM", "WRKOBJPDM", "WRKOUTQ", "WRKGDG", "DSPOBJD OBJ(QGPL/*ALL) OBJTYPE(*LIB)",
    ):
        yield line, c.handle("ENTER", {"command": line})
        while c.view is not None:
            c.handle("F12", {})


def test_a_broad_walk_of_real_screens_has_no_overlaps(store):
    seen = 0
    for line, s in _screens(store):
        seen += 1
        assert_no_overlap(s, line)
    assert seen > 10
