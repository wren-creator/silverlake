"""WRKGDG's display. There is no real screen to capture here: GDGs are not a real IBM i concept
(system/gdg.py), so this layout and wording are entirely Silverlake's own, not inferred from or
modeled after anything IBM ships. Kept deliberately plain for that reason, rather than dressed up
to look like a captured panel it isn't."""

from ..proto import datastream as ds
from .model import Screen, Text

ROWS_SHOWN = 12


def _page_of(rows: list, page: int) -> tuple[int, int, list]:
    count = max(1, -(-len(rows) // ROWS_SHOWN))
    page = max(0, min(page, count - 1))
    return page, count, rows[page * ROWS_SHOWN:(page + 1) * ROWS_SHOWN]


def wrkgdg_screen(obj, rows: list[tuple[str, str, str]], page: int = 0) -> Screen:
    """`obj` is the *GDG SecuredObject (system/gdg.py); `rows` is
    [(relative_label, object_name, detail), ...], newest generation first, then any pending
    reservation, then any orphaned (NOSCRATCH roll-off) generations."""
    page, count, shown = _page_of(rows, page)
    out: list = [
        Text(0, 25, "Work with Generation Data Group", ds.ATTR_WHITE),
        Text(1, 1, f"GDG base . . . . . . . . :  {obj.name}", ds.ATTR_GREEN),
        Text(2, 1, f"Library  . . . . . . . . :  {obj.library}", ds.ATTR_GREEN),
        Text(3, 1, f"Limit  . . . . . . . . . :  {obj.data['limit']}", ds.ATTR_GREEN),
        Text(3, 40, f"Scratch  . . . :  {'*YES' if obj.data['scratch'] else '*NO'}", ds.ATTR_GREEN),
        Text(4, 1, f"Empty  . . . . . . . . . :  {'*YES' if obj.data['empty'] else '*NO'}", ds.ATTR_GREEN),
        Text(6, 1, "Rel", ds.ATTR_WHITE), Text(6, 6, "Object", ds.ATTR_WHITE),
        Text(6, 18, "Detail", ds.ATTR_WHITE),
    ]
    if not shown:
        out.append(Text(8, 3, "(No generations.)", ds.ATTR_BLUE))
    for i, (rel, name, detail) in enumerate(shown):
        r = 7 + i
        out += [Text(r, 1, rel, ds.ATTR_GREEN), Text(r, 6, name, ds.ATTR_GREEN),
                Text(r, 18, detail[:60], ds.ATTR_GREEN)]
    out.append(Text(21, 67, ("More..." if page < count - 1 else "Bottom").rjust(12), ds.ATTR_WHITE))
    out += [Text(22, 1, "F3=Exit", ds.ATTR_BLUE), Text(22, 11, "F12=Cancel", ds.ATTR_BLUE),
            Text(22, 24, "F17=Top", ds.ATTR_BLUE), Text(22, 34, "F18=Bottom", ds.ATTR_BLUE)]
    return Screen(out)
