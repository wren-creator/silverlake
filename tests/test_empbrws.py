"""EMPBRWS: a subfile browse of STAFF, with a WINDOW format confirming F3. The first program to use
rpgle_library's subfile/window support, so these tests exercise the host side of that: paging a
subfile without a round trip into the program, and compositing a window over what was on screen."""

import pytest

from silverlake.screens.model import Input, Text
from silverlake.screens.signon import SignonController
from silverlake.system import profiles


@pytest.fixture
def store():
    return profiles.load()


def signed(store, user="STUDENT"):
    c = SignonController("QPADEV0101", store)
    c.handle("ENTER", {"user": user, "password": user})
    c.handle("ENTER", {"command": "ADDLIBLE APPLIB"})
    return c


def texts(s):
    return [f.text for f in s.fields if isinstance(f, Text)]


def test_the_subfile_shows_every_staff_record(store):
    c = signed(store)
    s = c.handle("ENTER", {"command": "CALL PGM(EMPBRWS)"})
    shown = " ".join(texts(s))
    assert "Employee Browse" in shown
    for name in ("Alvarez, Marta", "Bishop, Tom", "Chen, Priya", "Dunn, Kevin", "Ellis, Rosa", "Ford, Gil"):
        assert name in shown


def test_rollup_and_rolldown_do_not_call_back_into_the_program(store):
    c = signed(store)
    s1 = c.handle("ENTER", {"command": "CALL PGM(EMPBRWS)"})
    before = len(c.session.joblog)
    s2 = c.handle("ROLLUP", {})         # only six rows load, one page already, so paging holds still
    assert texts(s1) == texts(s2)
    c.handle("ROLLDOWN", {})
    assert len(c.session.joblog) == before        # neither roll key ever reached the program


def test_f3_opens_a_window_over_the_subfile_without_clearing_it(store):
    c = signed(store)
    c.handle("ENTER", {"command": "CALL PGM(EMPBRWS)"})
    s = c.handle("F3", {})
    shown = texts(s)
    assert "Alvarez, Marta      " in shown          # the subfile is still there, under the window
    assert "Really exit? (Y/N)" in shown
    assert any(isinstance(f, Input) and f.name == "ans" for f in s.fields)
    assert s.cursor == "ans"


def test_answering_n_returns_to_the_subfile(store):
    c = signed(store)
    c.handle("ENTER", {"command": "CALL PGM(EMPBRWS)"})
    c.handle("F3", {})
    s = c.handle("ENTER", {"ans": "N"})
    assert "Really exit?" not in " ".join(texts(s))
    assert "Alvarez, Marta      " in texts(s)


def test_answering_y_ends_the_program(store):
    c = signed(store)
    c.handle("ENTER", {"command": "CALL PGM(EMPBRWS)"})
    c.handle("F3", {})
    s = c.handle("ENTER", {"ans": "Y"})
    assert "Silverlake Main Menu" in " ".join(texts(s))   # back at MAIN, the program ended
