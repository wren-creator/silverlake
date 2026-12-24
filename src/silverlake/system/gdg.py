"""CRTGDG, DLTGDG, ADDGDG, CMTGDG, ABTGDG, WRKGDG: a simulated bridge for relative-generation
dataset references, `(0)`/`(+1)`/`(-1)` syntax, and SCRATCH/NOSCRATCH, EMPTY/NOEMPTY roll-off.

**Not native to IBM i, and nothing here is read off a real system or diffed against PUB400 (see
docs/oracle.md).** Real IBM i has no Generation Data Group concept; it versions data through
journaling, commitment control, or application logic, not a catalog. Every rule below is this
project's own forward-looking design, previewing a separately licensed product that runs the same
syntax on real IBM i through native ILE RPG and CL. Teach it as that: a bridge Silverlake
demonstrates for free, not how a real IBM i behaves today.

Modeled as a `*GDG` object (objects.py's TYPES), so it gets ordinary object authority, GRTOBJAUT,
DSPOBJAUT and WRKOBJ for free, the same as any other object type here, rather than needing its own
parallel mechanism. A base's generations and pending reservation live in its own `data` dict
instead of as separate objects, since nothing else here needs to address a single generation on
its own.

LIMIT/SCRATCH/EMPTY mirror z/OS's GDG base attributes. A `(+1)` reference is a reservation, not a
real generation, until CMTGDG commits it: this mirrors why a real GDG's catalog entry only updates
at job-step end, not at allocation time. There is no job step here that outlives a single command
the way a real batch job does, so CMTGDG/ABTGDG are explicit commands rather than anything
automatic — the same simplification the licensed product's own v1 design makes on purpose."""

from __future__ import annotations

import re
from datetime import datetime

from . import messages
from .authority import Auth, SecuredObject, SpecialAuthority as SA
from .objects import Done, _no, _ok, authority_to_library, create_authority, locate
from .profiles import Profile, ProfileStore

REF = re.compile(r"^(?:(?P<lib>[A-Z@#$][A-Z0-9@#$_]{0,9})/)?(?P<base>[A-Z@#$][A-Z0-9@#$_]{0,9})"
                 r"\((?P<rel>[+-]?\d+)\)$")


def parse_ref(token: str) -> tuple[str | None, str, int] | None:
    """`LIB/BASE(+1)`, `BASE(0)`, `BASE(-2)`. None for anything else, so a caller can fall back to
    ordinary qualified-name handling for every other token. Real IBM i qualified names have no
    parentheses in them; this syntax is the thing being previewed, not something a real system's
    command parser accepts."""
    m = REF.match(token.upper())
    if m is None:
        return None
    return m.group("lib"), m.group("base"), int(m.group("rel"))


def _locate(store: ProfileStore, actor: Profile, name: str, search: list[str]):
    return locate(store, actor, name, "*GDG", search)


def _allobj(store: ProfileStore, actor: Profile) -> bool:
    return SA.ALLOBJ in store.special_authorities(actor)


def create_base(store: ProfileStore, actor: Profile, gdgbase: str, lib_name: str, limit: int,
                scratch: bool, empty: bool, text: str, aut: Auth | None) -> Done:
    gdgbase, lib_name = gdgbase.upper(), lib_name.upper()
    lib = store.find_library(lib_name)
    if lib is None:
        return _no(messages.library_not_found_for_object(lib_name))
    if not _allobj(store, actor) and Auth.ADD not in authority_to_library(store, actor, lib):
        return _no(messages.not_authorized_to_library(lib_name))
    if (lib_name, gdgbase, "*GDG") in store.objects:
        return _no(messages.object_already_exists(gdgbase, lib_name))
    public = aut if aut is not None else create_authority(store, lib_name)
    obj = SecuredObject(gdgbase, actor.name, public=public, library=lib_name, type="*GDG", text=text,
                        data={"limit": limit, "scratch": scratch, "empty": empty, "next_absolute": 1,
                              "pending": None, "generations": [], "orphaned": []})
    store.objects[obj.key] = obj
    store.on_change()
    return _ok(f"GDG base {gdgbase} created in library {lib_name}.")


def delete_base(store: ProfileStore, actor: Profile, gdgbase: str, search: list[str]) -> Done:
    obj, err = _locate(store, actor, gdgbase, search)
    if err:
        return _no(err)
    if obj.data["pending"] is not None:
        return _no(messages.syntax(f"GDG base {obj.name} has an uncommitted generation; "
                                   "run CMTGDG or ABTGDG first."))
    if not _allobj(store, actor) and Auth.OBJEXIST not in store.authority_to_object(actor, obj):
        return _no(messages.not_authorized_to_object_2189(obj.name, obj.library, "*GDG"))
    del store.objects[obj.key]
    store.on_change()
    return _ok(f"GDG base {obj.name} deleted.")


def reserve(store: ProfileStore, actor: Profile, gdgbase: str, search: list[str]) -> Done:
    """ADDGDG: (+1). Returns the real object name to write to, in the Done's text."""
    obj, err = _locate(store, actor, gdgbase, search)
    if err:
        return _no(err)
    if not _allobj(store, actor) and Auth.ADD not in store.authority_to_object(actor, obj):
        return _no(messages.not_authorized_to_object_2189(obj.name, obj.library, "*GDG"))
    if obj.data["pending"] is not None:
        return _no(messages.syntax(f"GDG base {obj.name} already has an uncommitted (+1) generation."))
    absnum = obj.data["next_absolute"]
    gen = {"absolute_number": absnum, "object_name": f"{obj.name}{absnum:04d}",
           "created": datetime.now().isoformat(timespec="seconds"), "record_count": 0}
    obj.data["pending"] = gen
    obj.data["next_absolute"] = absnum + 1
    store.on_change()
    return _ok(f"Generation reserved: {obj.library}/{gen['object_name']}")


def commit(store: ProfileStore, actor: Profile, gdgbase: str, search: list[str]) -> Done:
    obj, err = _locate(store, actor, gdgbase, search)
    if err:
        return _no(err)
    if obj.data["pending"] is None:
        return _no(messages.syntax(f"GDG base {obj.name} has no uncommitted generation to commit."))
    gen = obj.data["pending"]
    obj.data["pending"] = None
    obj.data["generations"].append(gen)
    _roll_off(obj)
    store.on_change()
    return _ok(f"GDG base {obj.name}: generation {gen['object_name']} committed as (0).")


def abort(store: ProfileStore, actor: Profile, gdgbase: str, search: list[str]) -> Done:
    obj, err = _locate(store, actor, gdgbase, search)
    if err:
        return _no(err)
    if obj.data["pending"] is None:
        return _no(messages.syntax(f"GDG base {obj.name} has no uncommitted generation to abort."))
    obj.data["pending"] = None
    store.on_change()
    return _ok(f"GDG base {obj.name}: pending generation aborted, not cataloged.")


def resolve(store: ProfileStore, actor: Profile, gdgbase: str, relative: int,
           search: list[str]) -> tuple[str, str] | Done:
    """(0), (-1), (-2)... -> (library, object_name). A (+1) reference must go through reserve(),
    never resolve(): it isn't real until CMTGDG commits it. Returns a failed Done on any error, so
    a caller can test the result the same way as the other functions here."""
    if relative > 0:
        return _no(messages.syntax("A (+n) reference must be reserved with ADDGDG, not resolved."))
    obj, err = _locate(store, actor, gdgbase, search)
    if err:
        return _no(err)
    gens = obj.data["generations"]
    if not gens:
        return _no(messages.syntax(f"GDG base {obj.name} has no generations yet."))
    index = len(gens) - 1 + relative
    if index < 0:
        return _no(messages.syntax(f"GDG base {obj.name} has no generation at relative ({relative})."))
    return obj.library, gens[index]["object_name"]


def resolve_target(store: ProfileStore, actor: Profile, target: str, search: list[str]) -> str | Done:
    """Sits in front of overrides.target()'s result: if `target` is a relative-generation
    reference (`LIB/BASE(+1)`, `BASE(0)`, ...), resolve it to a real `LIB/OBJ` string; any other
    target is returned unchanged, so an ordinary OVRDBF is unaffected. A `(+1)` here goes through
    reserve(), same as ADDGDG, since opening a file for output against a `(+1)` reference is how a
    real job would get its new generation to write to. Returns a failed Done on a bad reference,
    the same way every other function here reports an error, rather than raising."""
    ref = parse_ref(target)
    if ref is None:
        return target
    lib, base, relative = ref
    qualified = f"{lib}/{base}" if lib else base
    if relative > 0:
        reserved = reserve(store, actor, qualified, search)
        return reserved if not reserved.ok else reserved.message.text.removeprefix("Generation reserved: ")
    result = resolve(store, actor, qualified, relative, search)
    if isinstance(result, Done):
        return result
    library, object_name = result
    return f"{library}/{object_name}"


def _roll_off(obj: SecuredObject) -> None:
    """NOEMPTY (the default): once past LIMIT, drop the single oldest generation, one per commit,
    same as a real GDG base rolling off one at a time. EMPTY: once past LIMIT, drop every
    generation older than the one just committed in one pass, emptying the group down to just the
    newest, rather than rolling off one at a time. Both read LIMIT the same way; only how much
    they drop once it's exceeded differs."""
    gens = obj.data["generations"]
    if len(gens) <= obj.data["limit"]:
        return
    rolled, gens[:] = (gens[:-1], gens[-1:]) if obj.data["empty"] else ([gens[0]], gens[1:])
    for gen in rolled:
        _retire(obj, gen)


def _retire(obj: SecuredObject, gen: dict) -> None:
    if not obj.data["scratch"]:
        obj.data["orphaned"].append(gen)


def listing(store: ProfileStore, actor: Profile, gdgbase: str, search: list[str]) -> tuple[SecuredObject, None] | tuple[None, messages.Message]:
    """WRKGDG's data: the base object itself, whose `data` dict already carries everything to
    display (current generations, any pending reservation, any orphaned ones)."""
    obj, err = _locate(store, actor, gdgbase, search)
    if err:
        return None, err
    if not _allobj(store, actor) and store.authority_to_object(actor, obj) == Auth.NONE:
        return None, messages.not_authorized_to_object_2189(obj.name, obj.library, "*GDG")
    return obj, None
