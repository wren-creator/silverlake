"""CRTGDG, DLTGDG, ADDGDG, CMTGDG, ABTGDG, WRKGDG, and the (0)/(+1)/(-1) relative-generation
syntax this is all previewing (system/gdg.py). Simulated only: there is nothing here to diff
against a real system, so these tests check the behavior this project itself defines, the same
way test_dataarea_commands.py checks CRTDTAARA/CHGDTAARA/DLTDTAARA."""

import pytest

from silverlake.cl.commands import execute
from silverlake.cl.parser import parse
from silverlake.cl.session import Session
from silverlake.system import gdg, profiles


@pytest.fixture
def store():
    return profiles.load()


def run(store, user, line, lib="SCRATCH"):
    out = execute(store, store.get(user), line, Session.for_profile(lib))
    return out.message.line() if out.message else out


def base(store, name="CUSTBASE", lib="SCRATCH"):
    return store.objects[(lib, name, "*GDG")]


def test_crtgdg_creates_a_gdg_base_with_the_right_defaults(store):
    assert "created in library SCRATCH" in run(
        store, "STUDENT", "CRTGDG GDGBASE(CUSTBASE) LIB(SCRATCH) LIMIT(3)")
    o = base(store)
    assert o.owner == "STUDENT" and o.type == "*GDG"
    assert o.data == {"limit": 3, "scratch": True, "empty": False, "next_absolute": 1,
                       "pending": None, "generations": [], "orphaned": []}


def test_crtgdg_refuses_a_duplicate(store):
    run(store, "STUDENT", "CRTGDG GDGBASE(CUSTBASE) LIB(SCRATCH) LIMIT(3)")
    assert "already exists" in run(store, "STUDENT", "CRTGDG GDGBASE(CUSTBASE) LIB(SCRATCH) LIMIT(3)")


def test_crtgdg_refuses_a_library_that_does_not_exist(store):
    assert "CPF2209" in run(store, "STUDENT", "CRTGDG GDGBASE(CUSTBASE) LIB(NOLIB) LIMIT(3)")


def test_limit_out_of_range_is_refused(store):
    assert "not valid" in run(store, "STUDENT", "CRTGDG GDGBASE(CUSTBASE) LIB(SCRATCH) LIMIT(0)")
    assert "not valid" in run(store, "STUDENT", "CRTGDG GDGBASE(CUSTBASE) LIB(SCRATCH) LIMIT(10000)")


def test_addgdg_reserves_without_cataloging(store):
    run(store, "STUDENT", "CRTGDG GDGBASE(CUSTBASE) LIB(SCRATCH) LIMIT(3)")
    msg = run(store, "STUDENT", "ADDGDG GDGBASE(CUSTBASE)")
    assert msg == "Generation reserved: SCRATCH/CUSTBASE0001"
    o = base(store)
    assert o.data["generations"] == [] and o.data["pending"]["object_name"] == "CUSTBASE0001"


def test_addgdg_twice_without_committing_is_refused(store):
    run(store, "STUDENT", "CRTGDG GDGBASE(CUSTBASE) LIB(SCRATCH) LIMIT(3)")
    run(store, "STUDENT", "ADDGDG GDGBASE(CUSTBASE)")
    assert "already has an uncommitted" in run(store, "STUDENT", "ADDGDG GDGBASE(CUSTBASE)")


def test_cmtgdg_catalogs_the_pending_generation(store):
    run(store, "STUDENT", "CRTGDG GDGBASE(CUSTBASE) LIB(SCRATCH) LIMIT(3)")
    run(store, "STUDENT", "ADDGDG GDGBASE(CUSTBASE)")
    assert "committed as (0)" in run(store, "STUDENT", "CMTGDG GDGBASE(CUSTBASE)")
    o = base(store)
    assert o.data["pending"] is None and [g["object_name"] for g in o.data["generations"]] == ["CUSTBASE0001"]


def test_cmtgdg_with_nothing_pending_is_refused(store):
    run(store, "STUDENT", "CRTGDG GDGBASE(CUSTBASE) LIB(SCRATCH) LIMIT(3)")
    assert "no uncommitted generation" in run(store, "STUDENT", "CMTGDG GDGBASE(CUSTBASE)")


def test_abtgdg_discards_the_pending_generation(store):
    run(store, "STUDENT", "CRTGDG GDGBASE(CUSTBASE) LIB(SCRATCH) LIMIT(3)")
    run(store, "STUDENT", "ADDGDG GDGBASE(CUSTBASE)")
    assert "aborted, not cataloged" in run(store, "STUDENT", "ABTGDG GDGBASE(CUSTBASE)")
    o = base(store)
    assert o.data["pending"] is None and o.data["generations"] == []
    # the absolute counter does not rewind: an aborted CUSTBASE0001 is never reused
    run(store, "STUDENT", "ADDGDG GDGBASE(CUSTBASE)")
    assert base(store).data["pending"]["object_name"] == "CUSTBASE0002"


def test_dltgdg_refuses_while_a_generation_is_pending(store):
    run(store, "STUDENT", "CRTGDG GDGBASE(CUSTBASE) LIB(SCRATCH) LIMIT(3)")
    run(store, "STUDENT", "ADDGDG GDGBASE(CUSTBASE)")
    assert "uncommitted generation" in run(store, "STUDENT", "DLTGDG GDGBASE(CUSTBASE)")
    run(store, "STUDENT", "ABTGDG GDGBASE(CUSTBASE)")
    assert "deleted" in run(store, "STUDENT", "DLTGDG GDGBASE(CUSTBASE)")
    assert ("SCRATCH", "CUSTBASE", "*GDG") not in store.objects


def _cycle(store, n, lib="SCRATCH"):
    """ADDGDG+CMTGDG n times in a row."""
    for _ in range(n):
        run(store, "STUDENT", "ADDGDG GDGBASE(CUSTBASE)", lib)
        run(store, "STUDENT", "CMTGDG GDGBASE(CUSTBASE)", lib)


def test_scratch_yes_drops_the_oldest_generation_past_the_limit(store):
    run(store, "STUDENT", "CRTGDG GDGBASE(CUSTBASE) LIB(SCRATCH) LIMIT(2) SCRATCH(*YES)")
    _cycle(store, 4)
    o = base(store)
    assert [g["object_name"] for g in o.data["generations"]] == ["CUSTBASE0003", "CUSTBASE0004"]
    assert o.data["orphaned"] == []


def test_scratch_no_orphans_the_oldest_generation_past_the_limit(store):
    run(store, "STUDENT", "CRTGDG GDGBASE(CUSTBASE) LIB(SCRATCH) LIMIT(2) SCRATCH(*NO)")
    _cycle(store, 4)
    o = base(store)
    assert [g["object_name"] for g in o.data["generations"]] == ["CUSTBASE0003", "CUSTBASE0004"]
    assert [g["object_name"] for g in o.data["orphaned"]] == ["CUSTBASE0001", "CUSTBASE0002"]


def test_empty_yes_clears_the_whole_group_down_to_the_newest_past_the_limit(store):
    run(store, "STUDENT", "CRTGDG GDGBASE(CUSTBASE) LIB(SCRATCH) LIMIT(2) EMPTY(*YES)")
    _cycle(store, 2)
    o = base(store)
    assert [g["object_name"] for g in o.data["generations"]] == ["CUSTBASE0001", "CUSTBASE0002"]
    run(store, "STUDENT", "ADDGDG GDGBASE(CUSTBASE)")
    run(store, "STUDENT", "CMTGDG GDGBASE(CUSTBASE)")
    # past the limit: EMPTY drops every older generation at once, not just the single oldest
    assert [g["object_name"] for g in o.data["generations"]] == ["CUSTBASE0003"]


def test_resolve_reads_relative_generations(store):
    run(store, "STUDENT", "CRTGDG GDGBASE(CUSTBASE) LIB(SCRATCH) LIMIT(5)")
    _cycle(store, 3)
    actor = store.get("STUDENT")
    search = Session.for_profile("SCRATCH").search_order()
    assert gdg.resolve(store, actor, "CUSTBASE", 0, search) == ("SCRATCH", "CUSTBASE0003")
    assert gdg.resolve(store, actor, "CUSTBASE", -1, search) == ("SCRATCH", "CUSTBASE0002")
    assert gdg.resolve(store, actor, "CUSTBASE", -2, search) == ("SCRATCH", "CUSTBASE0001")
    assert not gdg.resolve(store, actor, "CUSTBASE", -3, search).ok
    assert not gdg.resolve(store, actor, "CUSTBASE", 1, search).ok   # (+n) must go through reserve()


def test_wrkgdg_view_and_authority(store):
    run(store, "STUDENT", "CRTGDG GDGBASE(CUSTBASE) LIB(SCRATCH) LIMIT(3) AUT(*EXCLUDE)")
    out = execute(store, store.get("STUDENT"), "WRKGDG GDGBASE(CUSTBASE)", Session.for_profile("SCRATCH"))
    assert out.view == ("wrkgdg", base(store))
    other = execute(store, store.get("DEVELOPER"), "WRKGDG GDGBASE(CUSTBASE)", Session.for_profile("SCRATCH"))
    assert other.view is None and "not authorized" in other.message.line().lower()


def test_parser_accepts_the_gdg_relative_suffix_but_nothing_else_nested(store):
    p = parse("OVRDBF FILE(CUSTFILE) TOFILE(SCRATCH/CUSTBASE(0))")
    assert p.keywords["TOFILE"] == ["SCRATCH/CUSTBASE(0)"]
    p = parse("ADDGDG GDGBASE(CUSTBASE(+1))")           # even unqualified, still spliced onto the word
    assert p.positional == [] and p.keywords["GDGBASE"] == ["CUSTBASE(+1)"]
    with pytest.raises(Exception):
        parse("CRTPF FILE(SCRATCH/X) TEXT((nested))")


def test_ovrdbf_resolves_relative_generations_on_open(store):
    from silverlake.screens.signon import SignonController

    run(store, "STUDENT", "CRTGDG GDGBASE(CUSTBASE) LIB(SCRATCH) LIMIT(3)")
    _cycle(store, 2)

    c = SignonController("QPADEV0141", store)
    c.handle("ENTER", {"user": "STUDENT", "password": "STUDENT"})
    c.handle("ENTER", {"command": "OVRDBF FILE(CUSTFILE) TOFILE(SCRATCH/CUSTBASE(0))"})
    resolved = gdg.resolve_target(store, c.profile, c.session.overrides["CUSTFILE"]["to"],
                                  c.session.search_order())
    assert resolved == "SCRATCH/CUSTBASE0002"

    c.handle("ENTER", {"command": "OVRDBF FILE(CUSTFILE2) TOFILE(SCRATCH/CUSTBASE(+1))"})
    reserved = gdg.resolve_target(store, c.profile, c.session.overrides["CUSTFILE2"]["to"],
                                  c.session.search_order())
    assert reserved == "SCRATCH/CUSTBASE0003"
    assert base(store).data["pending"]["object_name"] == "CUSTBASE0003"


def test_ordinary_ovrdbf_is_unaffected_by_gdg_resolution(store):
    actor = store.get("STUDENT")
    search = Session.for_profile("SCRATCH").search_order()
    assert gdg.resolve_target(store, actor, "SCRATCH/MYFILE", search) == "SCRATCH/MYFILE"
    assert gdg.resolve_target(store, actor, "*FILE", search) == "*FILE"
