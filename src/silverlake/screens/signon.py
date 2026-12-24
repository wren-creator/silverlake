"""The sign-on screen and the session controller that sits behind it.

The layout is the stock one, taken from two sources that agree: a photo of a
default sign-on display (the status bar read 6/53, which fixes the field column
exactly) and a PUB400 capture, whose right hand block is stock. The wording is
ours. Real sign-on checks arrive in Phase 3.

Layout (0-based rows and columns):
  row 0          title
  rows 1-3       System / Subsystem / Display, labels at col 47, values at col 69
  rows 5-9       User, Password, Program/procedure, Menu, Current library,
                 labels at col 14, input fields at col 52
  row 23         copyright line at col 39, or the message when there is one
Label columns are read off a photo and good to about one column. The field
column, the right hand block, and the copyright column are exact.
"""

from dataclasses import dataclass
from datetime import datetime

from ..cl import commands
from ..proto import datastream as ds
from ..system import admin, autls, jobctl, menus, messages, msgq, objects, profiles, rpg, spool
from ..system.authority import ALL, CHANGE, EXCLUDE, Auth, name_auth
from ..system.profiles import Profile, ProfileStore
from ..cl.session import Session
from .menu import command_entry_screen, menu_screen
from .gdg import wrkgdg_screen
from .model import Input, Screen, Text
from .objects import (DSPLIBL_ROWS, DspObjAut, EditAutl, add_autl_users_screen, dsplibl_screen, dspautl_screen,
                       slscenario_screen)
from .worklists import (DETAIL_VIEWS, EditAuth, WorkList, add_users_screen, confirm_delete_screen,
                        confirm_delete_autls_screen, dspobjd_basic_screen,
                        WRKJOB_OPTIONS, WRKJOB_PAGE2, WRKJOB_PAGE3, dsppgm_screen, dsppgmref_screen, DSPJOB_PAGE2, dspjob_screen, dspjoblog_screen, jobdef_screen, jobrun_screen, jobstatus_screen, chgsplfa_screen, sndnetsplf_screen, printstatus_screen, callstack_screen, joblocks_screen, openfiles_screen, overrides_screen, commit_screen, dspmsg_screen, message_lines as dspmsg_lines, wrkjob_screen, dspobjd_screen, dspsplf_screen, objects_in_list_screen, spoolattr_screen, writers_screen, printers_screen)
from . import jobextra, pdm, pfm, prompt
from . import pase as paseui
from .usrprf import PAGE_SIZE, dspusrprf_screen, wrkusrprf_pages, wrkusrprf_screen

SYSTEM_NAME = "SILVERLK"
SUBSYSTEM = "QINTER"

TITLE_COL = 34         # estimated from the photo, centered about col 37
INFO_LABEL_COL = 47
INFO_VALUE_COL = 69
LABEL_COL = 14
LABEL_WIDTH = 35       # label and its dots run to col 48, the field starts at col 52
FIELD_COL = 52

# Colors from the PUB400 capture. A monochrome photo cannot confirm them.
INFO_LABEL_ATTR = ds.ATTR_BLUE
INFO_VALUE_ATTR = ds.ATTR_TURQUOISE


def dotted(label: str, width: int = LABEL_WIDTH) -> str:
    """A label followed by alternating dots, the last dot on the last column,
    the way IBM i prompts line up."""
    chars = list(label.ljust(width))
    for i in range(width - 1, len(label), -2):
        chars[i] = "."
    return "".join(chars)


def signon_screen(display: str, message: str = "", user: str = "") -> Screen:
    rows: list[Text | Input] = [
        Text(0, TITLE_COL, "Sign On", ds.ATTR_WHITE),
        Text(1, INFO_LABEL_COL, "System  . . . . . :", INFO_LABEL_ATTR),
        Text(1, INFO_VALUE_COL, SYSTEM_NAME, INFO_VALUE_ATTR),
        Text(2, INFO_LABEL_COL, "Subsystem . . . . :", INFO_LABEL_ATTR),
        Text(2, INFO_VALUE_COL, SUBSYSTEM, INFO_VALUE_ATTR),
        Text(3, INFO_LABEL_COL, "Display . . . . . :", INFO_LABEL_ATTR),
        Text(3, INFO_VALUE_COL, display, INFO_VALUE_ATTR),
        Text(5, LABEL_COL, dotted("User")),
        Input(5, FIELD_COL, 10, "user", monocase=True, value=user),
        Text(6, LABEL_COL, dotted("Password")),
        Input(6, FIELD_COL, 10, "password", hidden=True),
        Text(7, LABEL_COL, dotted("Program/procedure")),
        Input(7, FIELD_COL, 10, "program", monocase=True),
        Text(8, LABEL_COL, dotted("Menu")),
        Input(8, FIELD_COL, 10, "menu", monocase=True),
        Text(9, LABEL_COL, dotted("Current library")),
        Input(9, FIELD_COL, 10, "library", monocase=True),
    ]
    # A real IBM i puts the message on the bottom row, in white, and it takes
    # the place of the copyright line there (seen in a PUB400 capture).
    if message:
        rows.append(Text(23, 0, message[:80], ds.ATTR_WHITE))
    else:
        rows.append(Text(23, 39, "SILVERLAKE SIMULATION. NOT IBM.", ds.ATTR_WHITE))
    return Screen(rows, cursor="user")


def change_password_screen(profile: Profile, last_changed: str | None, message: str = "") -> Screen:
    """Shown instead of a session when the password has expired. The layout and wording
    are ours, not read off a real host."""
    rows: list[Text | Input] = [
        Text(0, 33, "Change Password", ds.ATTR_WHITE),
        Text(2, 2, "Your password has expired. You must enter a new password to sign on."),
        Text(4, 2, "User  . . . . . . . . . . . . . . . :"),
        Text(4, 41, profile.name, INFO_VALUE_ATTR),
        Text(5, 2, "Password last changed . . . . . . . :"),
        Text(5, 41, last_changed or "unknown", INFO_VALUE_ATTR),
        Text(7, 2, dotted("Current password", 37)),
        Input(7, 41, 10, "current", hidden=True),
        Text(8, 2, dotted("New password", 37)),
        Input(8, 41, 10, "new", hidden=True),
        Text(9, 2, dotted("New password (to verify)", 37)),
        Input(9, 41, 10, "verify", hidden=True),
        Text(23, 2, "F3=Exit", ds.ATTR_BLUE),
    ]
    if message:
        rows.append(Text(22, 0, message[:80], ds.ATTR_WHITE))
    return Screen(rows, cursor="current")


@dataclass
class _AutlRow:
    """An authorization list, shaped like an object row so the confirm screen can show it."""
    autl: object
    type: str = "*AUTL"
    library: str = "QSYS"

    @property
    def name(self) -> str:
        return self.autl.name

    @property
    def text(self) -> str:
        return self.autl.text


def _gdg_rows(obj) -> list[tuple[str, str, str]]:
    """WRKGDG's rows: committed generations newest first, then any pending (+1), then any
    orphaned (NOSCRATCH roll-off) generations. system/gdg.py's data dict, read-only here."""
    rows: list[tuple[str, str, str]] = []
    gens = obj.data["generations"]
    for offset, gen in enumerate(reversed(gens)):
        rows.append((f"({-offset})", gen["object_name"], f"created {gen['created']}"))
    pending = obj.data["pending"]
    if pending is not None:
        rows.append(("(+1)", pending["object_name"], "reserved, not yet committed"))
    for gen in obj.data["orphaned"]:
        rows.append(("", gen["object_name"], "orphaned (NOSCRATCH roll-off)"))
    return rows


def _plist(rows: list, renderer, per_page: int) -> tuple:
    """A paged list with no options. The renderer carries its own page size so Roll and the
    Top and Bottom keys know where the last page is."""
    renderer.per_page = per_page
    return ("plist", rows, 0, renderer)


class SignonController:
    """One per connection. Checks the sign-on against the profile store, then
    runs the command line. Views (DSPUSRPRF, WRKUSRPRF) are kept as small state
    so F3 and F12 know where to go back to."""

    def __init__(self, display: str, store: ProfileStore | None = None) -> None:
        self.display = display
        self.store = store or profiles.load()
        self.profile: Profile | None = None
        self.session = Session()
        # ("dsp", Profile, list view or None), ("wrk", rows, page), or
        # ("plist", rows, page, renderer) for a list with paging and no options
        self.view: tuple | None = None
        # views a work list opened (option 5 and the like), so Enter and F3 come back to the list
        self.parents: list[tuple] = []
        # (profile, sign-on values) while the Change Password display is up
        self.pending_password: tuple[Profile, dict[str, str]] | None = None
        self.job_top = 0       # first lock shown on the job locks display
        self.job_alt = False   # the F11 view of the call stack, open files or locks display
        self.prompt_values: dict[str, str] = {}      # what is typed on the Change Spooled File Attributes prompt

    def first(self) -> Screen:
        return signon_screen(self.display)

    def close(self) -> None:
        """The connection is gone. Count the session out."""
        self._sign_off()

    def _sign_off(self) -> None:
        if self.view and self.view[0] == "rpgview":
            self.view[1].close()                   # a program on the screen goes with the session
        self._release_widgets()                    # and so does an editor, which holds its member
        if self.profile is not None:
            self.store.sign_off(self.profile)
            if self.session.job is not None:
                objects.drop_temp(self.store, self.session.job.qualified)      # QTEMP goes with the job
            spool.write_joblog(self.store, self.session.job, self.session.joblog)
            self.store.jobs.end(self.session.job)
        self.profile = None
        self.view = None
        self.parents.clear()

    def handle(self, aid: str, values: dict[str, str]) -> Screen:
        if self.profile is not None:
            if self.session.job is not None and self.session.job.ending:      # ENDJOB, run by someone else
                self._sign_off()
                return signon_screen(self.display)
            return self._home(aid, values)
        if self.pending_password is not None:
            return self._change_password(aid, values)
        user = values.get("user", "").strip()
        if not user:
            return signon_screen(self.display)
        result = self.store.check_signon(user, values.get("password", ""))
        if result.profile is None:
            return signon_screen(self.display, result.message.line(), user.upper())
        if result.must_change_password:
            self.pending_password = (result.profile, {**values, "password": values.get("password", "")})
            return change_password_screen(result.profile, result.profile.password_changed)
        return self._start(result.profile, values)

    def _change_password(self, aid: str, values: dict[str, str]) -> Screen:
        profile, signon = self.pending_password
        if aid in ("F3", "F12"):
            self.pending_password = None
            return signon_screen(self.display)
        err = self.store.change_password(profile, values.get("current", ""), values.get("new", ""),
                                         values.get("verify", ""))
        if err:
            return change_password_screen(profile, profile.password_changed, err.line())
        self.pending_password = None
        return self._start(profile, signon)

    # -- sign-on values ---------------------------------------------------------------

    def _refuse(self, profile: Profile, what: str) -> Screen:
        return signon_screen(self.display, messages.signon_value_not_allowed(what).line(), profile.name)

    def _start(self, profile: Profile, values: dict[str, str]) -> Screen:
        """Honor the program, menu and library typed at sign-on, as limited capabilities
        allows (IBM LMTCPB: *PARTIAL locks program and current library, *YES the menu too)."""
        typed = {k: values.get(k, "").strip().upper() for k in ("program", "menu", "library")}
        lmt = profile.limited_capabilities
        if typed["program"] and lmt in ("*PARTIAL", "*YES"):
            return self._refuse(profile, "Program")
        if typed["menu"] and lmt == "*YES":
            return self._refuse(profile, "Menu")
        if typed["library"] and lmt in ("*PARTIAL", "*YES"):
            return self._refuse(profile, "Current library")
        library = typed["library"] or profile.current_library
        if typed["library"] and self.store.find_library(typed["library"]) is None:
            return signon_screen(self.display, messages.library_not_found(typed["library"]).line(), profile.name)
        program = typed["program"] or profile.initial_program
        menu = typed["menu"] or profile.initial_menu
        if program not in ("*NONE", "QCMD", "QSYS/QCMD"):
            return signon_screen(self.display, messages.program_not_found(program).line(), profile.name)
        if program == "*NONE" and menu == "*SIGNOFF":
            return signon_screen(self.display)

        self.profile = profile
        self.session = Session.for_profile(library)
        self.store.sign_on(profile)
        self.session.job = self.store.jobs.start_interactive(
            profile.name, self.display, max((int(f.job_number) for f in self.store.spool), default=0))
        self.session.job.log = self.session.joblog
        self.session.job.info = self.session
        warning = self.store.expiry_warning(profile)
        if program != "*NONE":
            self.session.mode = "cmdentry"
            return self._base(warning)
        obj, err = objects.use_object(self.store, profile, menu, "*MENU", self.session.search_order())
        if err:
            self.session.mode = "cmdentry"        # nowhere to land: command entry, with the reason
            return self._base(err.text)
        self.session.push_menu((obj.library, obj.name), False)
        return self._base(warning)

    # -- the base display: a menu or command entry ------------------------------------------

    def _menu(self) -> tuple[str, menus.Menu]:
        library, name = self.session.menu_stack[-1]
        return name, menus.parse(self.store.objects[(library, name, "*MENU")].data, name)

    def _base(self, message: str = "") -> Screen:
        if self.session.mode == "cmdentry" or not self.session.menu_stack:
            return command_entry_screen(self.session.history, message)
        name, menu = self._menu()
        return menu_screen(SYSTEM_NAME, name, menu, message)

    # -- after sign-on ----------------------------------------------------------

    def _home(self, aid: str, values: dict[str, str]) -> Screen:
        if self.view is not None:
            return self._in_view(aid, values)
        sess = self.session
        if not sess.menu_stack:
            sess.mode = "cmdentry"          # no menu to look at
        if aid in ("F3", "F12"):
            if sess.mode == "cmdentry":
                if sess.menu_stack:
                    sess.mode = "menu"
                    return self._base()
                self._sign_off()
                return signon_screen(self.display)
            if aid == "F12":
                sess.cancel()
            else:
                origin = sess.exit()
                if origin:
                    sess.mode = origin
            return self._base()
        line = values.get("command", "").strip()
        if aid == "F4":
            return self._prompt(line)
        if not line:
            return self._base()
        if sess.mode == "menu":
            item = self._menu()[1].find(line)
            if item is not None:
                return self._run(item.cmd)
            if self.profile.limited_capabilities == "*YES":
                return self._base(messages.command_line_not_allowed().line())
        return self._run(line)

    def _prompt(self, line: str) -> Screen:
        """F4 on the command line: the prompt for the command typed there, when it has one."""
        if (refused := prompt.Prompt.refused(self._ctx(), line)):
            return self._base(refused)
        widget = prompt.Prompt.for_command(self._ctx(), line)
        if widget is None:
            return self._base("F4 prompting is not built for that command." if line else "")
        self.parents.clear()
        self.view = ("widget", widget)
        return self._draw_view()

    def _log(self, line: str, outcome: "commands.Outcome") -> None:
        """What the job log will say: the command, and the message it raised."""
        now = datetime.now()
        self.session.joblog.append((now, "command", line))
        if outcome.message and outcome.message.text:
            self.session.joblog.append((now, "message", outcome.message.text))

    def _run(self, line: str) -> Screen:
        outcome = commands.execute(self.store, self.profile, line, self.session)
        self._log(line, outcome)
        return self._apply(outcome, line)

    def _apply(self, outcome: commands.Outcome, line: str) -> Screen:
        sess = self.session
        text = outcome.message.text if outcome.message else ""
        if sess.mode == "cmdentry":
            sess.history.append("> " + line)
            if text:
                sess.history.append(text)
        if outcome.signoff:
            self._sign_off()
            return signon_screen(self.display)
        if outcome.view:
            if outcome.view[0] == "strseu":                 # opening the editor can be refused (in use, no authority)
                ed, why = pdm.Editor.open(self._ctx(), outcome.view[1], outcome.view[2], browse=outcome.view[3],
                                          new=True, type_=outcome.view[4])
                if why:
                    return self._base(why)
                outcome.view = ("strseu", ed)
            self.view = self._open_view(outcome.view)
            return self._draw_view()
        if outcome.go:
            menu, rtnpnt = outcome.go
            sess.push_menu((menu.library, menu.name), bool(rtnpnt), sess.mode)
            sess.mode = "menu"
            return self._base()
        if outcome.cmdentry:
            sess.mode = "cmdentry"
            return self._base()
        return self._base(text)

    def _open_view(self, spec: tuple) -> tuple:
        kind = spec[0]
        if kind == "dspusrprf":
            return ("dsp", spec[1], None)
        if kind == "wrkusrprf":
            return ("wrk", spec[1], 0)
        if kind == "dsplibl":
            entries = spec[1].entries()
            return _plist(entries, lambda rows, page: dsplibl_screen(self.store, rows, page), DSPLIBL_ROWS)
        if kind == "wrklib":
            return ("work", WorkList("libs", spec[1], spec[2]))
        if kind == "dspobjaut":
            return ("dspauth", DspObjAut(spec[1], spec[2]))
        if kind == "slslist":
            mode = spec[2]
            return ("plist", spec[1], 0, lambda rows, page: slscenario_screen(mode, rows, page))
        if kind == "dspautl":
            autl = spec[1]
            return _plist(spec[2], lambda rows, page: dspautl_screen(autl, rows, page), 11)
        if kind == "wrkautl":
            return ("work", WorkList("autls", spec[1], spec[2]))
        if kind == "edtautl":
            return ("editautl", EditAutl(spec[1]))
        if kind == "wrkobj":
            return ("work", WorkList(spec[2], spec[1], spec[4], owner=spec[3] or ""))
        if kind == "wrksplf":
            return ("work", WorkList("spool", spec[1], spec[2]))
        if kind == "wrkoutq":
            return ("work", WorkList("outq", spec[2], spec[3], queue=(spec[1].name, spec[1].library),
                                     status=spec[1].data.get("status", "RLS")))
        if kind == "dspsplf":
            return ("spoolview", spec[1], 0)
        if kind == "dspmsg":
            return ("msgview", spec[1], 0)
        if kind == "dspjoblog":
            return ("joblogview", spec[1], 0)
        if kind == "wrkjob":
            return ("wrkjobview", spec[1], 0)
        if kind == "dspjob":
            return ("dspjobview", spec[1], 0)
        if kind == "jobpage":
            return ("jobpageview", spec[1], spec[2])
        if kind == "rpgrun":
            return ("rpgview", spec[1])
        if kind == "strpdm":
            return ("widget", pdm.PdmMenu(self._ctx()))
        if kind == "wrkmbrpdm":
            return ("widget", pdm.MemberList(self._ctx(), spec[1], spec[2]))
        if kind == "wrkobjpdm":
            return ("widget", pdm.ObjectList(self._ctx(), spec[1], spec[2]))
        if kind == "strseu":
            return ("widget", spec[1])
        if kind == "dsppfm":
            return ("widget", pfm.PfmView(self._ctx(), spec[1]))
        if kind == "pase":
            return ("widget", paseui.PaseTerm(self._ctx()))
        if kind == "dsppgm":
            return _plist([0, 1], lambda rows, page: dsppgm_screen(spec[1], page), 1)
        if kind == "dsppgmref":
            return _plist(spec[2], lambda rows, page: dsppgmref_screen(spec[1], rows), 15)
        if kind == "wrkactjob":
            sbs = spec[1]
            own = self.session.job.qualified if self.session.job else ""
            return ("work", WorkList("jobs", self.store.jobs.active(sbs), lambda: self.store.jobs.active(sbs), owner=own))
        if kind == "edtobjaut":
            return ("edit", EditAuth(spec[1]))
        if kind == "dspobjd":
            return ("dobjd", spec[1], spec[2], 0)
        if kind == "autlobjs":
            name = spec[1]
            return _plist(spec[2], lambda rows, page: objects_in_list_screen(name, rows, page), 10)
        if kind == "dspovr":
            return ("dspovrview", spec[1], spec[2])
        if kind == "wrkgdg":
            obj = spec[1]
            return _plist(_gdg_rows(obj), lambda rows, page: wrkgdg_screen(obj, rows, page), 12)
        raise AssertionError(kind)

    def _draw_view(self, message: str = "") -> Screen:
        if self.view[0] == "dsp":
            return dspusrprf_screen(self.store, self.view[1])
        if self.view[0] == "plist":
            return self.view[3](self.view[1], self.view[2])
        if self.view[0] == "work":
            return self.view[1].screen(message)
        if self.view[0] in ("edit", "dspauth", "editautl"):
            return self.view[1].screen(message)
        if self.view[0] == "confirm":
            _, wl, deletes = self.view
            return confirm_delete_autls_screen(deletes) if wl.kind == "autls" else confirm_delete_screen(deletes)
        if self.view[0] == "dobjd":
            _, obj, detail, page = self.view
            if detail == "*BASIC":
                return dspobjd_basic_screen(obj, message)
            return dspobjd_screen(obj, detail, SYSTEM_NAME, page)
        if self.view[0] == "dspovrview":
            return overrides_screen(self.view[1], SYSTEM_NAME, message, self.view[2])
        if self.view[0] == "rpgview":
            run = self.view[1]
            screen = rpg.to_screen(run.data, message, sfl_top=run.sfl_top)
            if run.data.window is not None and run.under is not None:
                return rpg.with_window(run.under, screen, run.data.window)
            run.under = screen
            return screen
        if self.view[0] == "widget":
            return self.view[1].screen(message)
        if self.view[0] == "spoolview":
            return dspsplf_screen(self.view[1], self.view[2], message)
        if self.view[0] == "joblogview":
            return dspjoblog_screen(self.view[1], jobctl.log_lines(self.view[1]), SYSTEM_NAME, self.view[2], message)
        if self.view[0] == "wrkjobview":
            return wrkjob_screen(self.view[1], SYSTEM_NAME, message, self.view[2])
        if self.view[0] == "dspjobview":
            return dspjob_screen(self.view[1], SYSTEM_NAME, message, self.view[2])
        if self.view[0] == "jobpageview":
            key, job = self.view[2], self.view[1]
            if key in ("1", "1b", "2", "2b"):
                page = jobstatus_screen if key[0] == "1" else jobdef_screen
                return page(job, SYSTEM_NAME, message, int(key.endswith("b")))
            if key in ("locks", "wlocks"):
                return joblocks_screen(job, SYSTEM_NAME, self.job_top, message, key == "wlocks", self.job_alt)
            if key in ("stack", "files"):
                return (callstack_screen if key == "stack" else openfiles_screen)(job, SYSTEM_NAME, message, self.job_alt)
            if key == "chgjob":
                return jobextra.chgjob_screen(job, message, self.prompt_values)
            if key in ("wmutex", "wthreads"):
                return {"wmutex": jobextra.mutex_screen, "wthreads": jobextra.threads_screen}[key](
                    job, SYSTEM_NAME, message, True)
            extra = {"comm": jobextra.comm_screen, "actgrp": jobextra.actgrp_screen, "mutex": jobextra.mutex_screen,
                     "threads": jobextra.threads_screen, "mlb": jobextra.mlb_screen, "env": jobextra.env_screen,
                     "reclocks": jobextra.reclocks_screen}
            if key in extra:
                return extra[key](job, SYSTEM_NAME, message)
            page = {"3": jobrun_screen, "overrides": overrides_screen, "commit": commit_screen}[key]
            return page(job, SYSTEM_NAME, message)
        if self.view[0] == "msgview":
            return dspmsg_screen(self.view[1], SYSTEM_NAME, self.view[2], message)
        if self.view[0] == "spoolattr":
            return spoolattr_screen(self.view[1], SYSTEM_NAME)
        if self.view[0] == "splprompt":
            _, which, f = self.view
            if which == "chg":
                return chgsplfa_screen(f, message, self.prompt_values)
            return sndnetsplf_screen(f, message) if which == "send" else printstatus_screen(f, SYSTEM_NAME, message)
        if self.view[0] == "add":
            return add_users_screen(self.view[1].obj, self.view[2], message)
        if self.view[0] == "addautl":
            return add_autl_users_screen(self.view[1].autl, self.view[2], message)
        if self.view[0] in ("writers", "printers"):
            return (writers_screen if self.view[0] == "writers" else printers_screen)(message)
        return wrkusrprf_screen(self.view[1], self.view[2], message)

    def _in_view(self, aid: str, values: dict[str, str]) -> Screen:
        kind = self.view[0]
        if kind == "plist":
            _, rows, page, renderer = self.view
            last = max(1, -(-len(rows) // getattr(renderer, "per_page", PAGE_SIZE))) - 1
            if aid in ("ROLLUP", "ROLLDOWN"):
                step = 1 if aid == "ROLLUP" else -1
                self.view = ("plist", rows, max(0, min(page + step, last)), renderer)
                return self._draw_view()
            if aid in ("F17", "F18") and getattr(renderer, "per_page", None) == DSPLIBL_ROWS:
                self.view = ("plist", rows, 0 if aid == "F17" else last, renderer)
                return self._draw_view()
            return self._close_view()            # Enter, F3 and F12 all go back
        if kind == "work":
            return self._in_work(aid, values)
        if kind == "edit":
            return self._in_edit(aid, values)
        if kind == "dspauth":
            return self._in_dspauth(aid)
        if kind == "editautl":
            return self._in_editautl(aid, values)
        if kind == "addautl":
            return self._in_addautl(aid, values)
        if kind == "confirm":
            return self._in_confirm(aid)
        if kind == "dobjd":
            return self._in_dobjd(aid, values)
        if kind == "add":
            return self._in_add(aid, values)
        if kind == "rpgview":
            return self._in_rpg(aid, values)
        if kind == "widget":
            return self._in_widget(aid, values)
        if kind == "spoolview":
            return self._in_spoolview(aid)
        if kind == "splprompt":
            return self._in_splprompt(aid, values)
        if kind == "msgview":
            return self._in_msgview(aid)
        if kind == "joblogview":
            return self._in_joblog(aid)
        if kind in ("wrkjobview", "dspjobview"):
            return self._in_wrkjob(aid, values)
        if kind == "jobpageview":
            return self._in_jobpage(aid, values)
        if kind == "spoolattr":
            if aid == "F3":
                self.view = None
                self.parents.clear()
                return self._base()
            return self._close_view()
        if kind in ("writers", "printers"):
            if aid == "F3":
                self.view = None
                self.parents.clear()
                return self._base()
            return self._close_view()          # F12, or anything else: back to the output queue
        if aid == "F3" or (kind == "wrk" and aid == "F12"):
            self.view = None
            return self._base()
        if kind == "dsp":
            self.view = self.view[2]       # back to the list we came from, if any
            if self.view is not None:
                return self._draw_view()
            return self._base()
        if aid == "F12":
            self.view = None
            return self._base()
        _, rows, page = self.view
        if aid in ("ROLLUP", "ROLLDOWN"):
            step = 1 if aid == "ROLLUP" else -1
            self.view = ("wrk", rows, max(0, min(page + step, wrkusrprf_pages(len(rows)) - 1)))
            return self._draw_view()
        for i in range(PAGE_SIZE):
            opt = values.get(f"opt{i}", "").strip()
            if not opt:
                continue
            index = page * PAGE_SIZE + i
            if opt != "5":
                return self._draw_view(f"Option {opt} is not valid.")
            target, err = admin.display(self.store, self.profile, rows[index].name)
            if err:
                return self._draw_view(err.text)
            self.view = ("dsp", target, self.view)
            return self._draw_view()
        return self._draw_view()

    def _close_view(self) -> Screen:
        """Back to the work list that opened this view, or to the menu."""
        self.view = self.parents.pop() if self.parents else None
        self.job_alt = False
        self.prompt_values = {}
        return self._draw_view() if self.view is not None else self._base()

    # -- the work lists (WRKOBJ, WRKOBJOWN, WRKAUTL) --------------------------------------------

    def _in_work(self, aid: str, values: dict[str, str]) -> Screen:
        wl: WorkList = self.view[1]
        if aid == "F12":
            return self._close_view()          # one level back: the screen that opened this list, or the menu
        if aid == "F3":
            self.view = None
            self.parents.clear()
            return self._base()
        if aid in ("ROLLUP", "ROLLDOWN"):
            wl.page += 1 if aid == "ROLLUP" else -1
            wl.shown()
            return self._draw_view()
        if aid in ("F17", "F18") and wl.kind == "owner":          # Top and Bottom, as that display labels them
            wl.page = 0 if aid == "F17" else wl.pages - 1
            return self._draw_view()
        if aid == "F5":
            wl.refresh()
            if wl.kind == "outq":
                q = self.store.objects.get((wl.queue[1], wl.queue[0], "*OUTQ"))
                if q is not None:
                    wl.status = q.data.get("status", "RLS")
            return self._draw_view()
        if wl.kind == "outq" and aid in ("F11", "F20", "F22", "F24"):
            if aid == "F11":
                wl.view2 = not wl.view2
                return self._draw_view()
            if aid == "F24":
                wl.alt_keys = not wl.alt_keys
                return self._draw_view()
            self.parents.append(self.view)
            self.view = ("writers" if aid == "F20" else "printers",)
            return self._draw_view()
        if wl.kind == "owner" and aid == "F11":
            wl.view2 = not wl.view2
            return self._draw_view()
        if wl.kind == "owner" and aid == "F22":              # captured: refused with no row's name field selected
            return self._draw_view("Cursor not in valid position.")
        param = values.get("command", "").strip()
        picks = [(i, values.get(f"opt{i}", "").strip()) for i in range(wl.per_page)]
        picks = [(wl.page * wl.per_page + i, opt) for i, opt in picks if opt and wl.page * wl.per_page + i < len(wl.rows)]
        new_opt, new_name = values.get("optnew", "").strip(), values.get("newname", "").strip()
        if wl.kind == "autls" and (new_opt or new_name):
            if new_opt != "1" or not new_name:
                return self._draw_view("Option 1 needs a name for the new list." if new_opt == "1" or new_name
                                       else f"Option {new_opt} is not valid.")
            return self._work_exec(wl, f"CRTAUTL AUTL({new_name})")
        deletes = [wl.rows[i] if wl.kind != "autls" else _AutlRow(wl.rows[i]) for i, opt in picks if opt == "4"]
        if deletes and wl.kind in ("objects", "owner", "autls"):
            wl.retained = {i: opt for i, opt in picks}
            self.parents.append(self.view)
            self.view = ("confirm", wl, deletes)
            return self._draw_view()
        if picks:
            index, opt = picks[0]
            line, problem = self._work_option(wl, wl.rows[index], opt, param)
            if problem:
                return self._draw_view(problem)
            return self._work_exec(wl, line)
        if param:
            return self._work_exec(wl, param)
        return self._draw_view()

    def _work_option(self, wl: WorkList, row, opt: str, param: str) -> tuple[str | None, str]:
        """The command a work list option runs. The options the command line parameters feed
        are the ones the real display names ("Parameters for options 5, 7 and 13")."""
        if wl.kind in ("spool", "outq"):
            if opt in ("5", "8"):
                from ..system import spool
                f = row
                if not spool.can_display(self.store, self.profile, f):
                    return None, "Not authorized to spooled file."
                return f"@SPOOL{opt} {self.store.spool.index(f)}", ""
            ref = f"FILE({row.name}) JOB({row.job}) SPLNBR({row.file_no})"
            if opt in ("3", "6"):
                return f"{'HLDSPLF' if opt == '3' else 'RLSSPLF'} {ref}", ""
            if opt == "4":
                return f"DLTSPLF {ref}", ""
            if opt == "7":
                from ..system import spool
                return None, spool.no_messages(row)
            if opt in ("1", "2", "9"):
                from ..system import spool
                allowed = spool.can_control if opt == "2" else spool.can_display
                if not allowed(self.store, self.profile, row):
                    return None, "Not authorized to spooled file."
                return f"@SPOOL{opt} {self.store.spool.index(row)}", ""
            return None, f"Option {opt} is not valid."
        if wl.kind == "libs":
            if opt == "12":
                return f"WRKOBJ OBJ({row.name}/*ALL)", ""
            if opt in ("1", "2", "3", "4", "5", "6", "8", "9", "10", "11", "14"):
                return None, f"Option {opt} is not available in Silverlake yet."
            return None, f"Option {opt} is not valid."
        if wl.kind == "jobs":
            if row.type != "SBS":
                ref = f"JOB({row.qualified})"
                if opt == "5":
                    return f"WRKJOB {ref}", ""
                if opt == "8":
                    return f"WRKSPLF SELECT(*ALL) {ref}", ""
                if opt == "3":
                    return f"HLDJOB {ref}", ""
                if opt == "6":
                    return f"RLSJOB {ref}", ""
                if opt == "4":
                    return f"ENDJOB {ref}", ""
                if opt == "2":
                    return (f"CHGJOB {ref} {param}", "") if param else (f"@CHGJOB {row.qualified}", "")
            if opt in ("2", "3", "4", "5", "6", "7", "8", "13"):
                return None, f"Option {opt} is not available in Silverlake yet."
            return None, f"Option {opt} is not valid."
        if wl.kind == "autls":
            if opt == "2":
                return f"EDTAUTL AUTL({row.name})", ""
            if opt == "5":
                return f"DSPAUTL AUTL({row.name})", ""
            if opt == "8":
                return f"@AUTLOBJS {row.name}", ""
            if opt == "13":
                return f"@AUTLTEXT {row.name} {param}", ""
            if opt == "9":
                return None, "No documents or folders are secured by the list."
        else:
            ref = f"OBJ({row.library}/{row.name}) OBJTYPE({row.type})"
            if opt == "5":
                return f"DSPOBJAUT {ref}", ""
            if opt == "2":
                return f"EDTOBJAUT {ref}", ""
            if opt == "8":
                return f"DSPOBJD {ref} DETAIL(*FULL)", ""
            if opt == "3" and wl.kind == "objects":
                return f"@DUPOBJ {row.library}/{row.name} {row.type}", ""
            if opt == "7":
                return (f"RNMOBJ {ref} NEWOBJ({param.split()[0]})", "") if param else \
                    (None, "Type the new name on the command line for option 7.")
            if opt == "13" and wl.kind == "objects":
                return f"CHGOBJD {ref} TEXT('{param.replace(chr(39), chr(39) * 2)}')", ""
            if opt == "9" and wl.kind == "owner":
                return (f"CHGOBJOWN {ref} NEWOWN({param.split()[0]})", "") if param else \
                    (None, "Type the new owner on the command line for option 9.")
        if opt in ("1", "2", "3", "4", "8", "9", "13"):
            return None, f"Option {opt} is not available in Silverlake yet."
        return None, f"Option {opt} is not valid."

    def _work_exec(self, wl: WorkList, line: str) -> Screen:
        if line.startswith("@SPOOL"):                           # options 5 and 8 on Work with Spooled Files
            f = self.store.spool[int(line.split()[1])]
            self.parents.append(self.view)
            self.view = {"@SPOOL5": ("spoolview", f, 0), "@SPOOL8": ("spoolattr", f), "@SPOOL1": ("splprompt", "send", f),
                         "@SPOOL2": ("splprompt", "chg", f), "@SPOOL9": ("splprompt", "status", f)}[line.split()[0]]
            return self._draw_view()
        if line.startswith("@DUPOBJ "):                         # option 3: the Create Duplicate Object prompt
            qualified, typ = line.split()[1:]
            refused = prompt.Prompt.refused(self._ctx(), "CRTDUPOBJ")
            if refused:
                return self._draw_view(refused)
            lib, name = qualified.split("/")
            obj = self.store.objects.get((lib, name, typ))
            if obj is None:
                return self._draw_view(f"Object {name} in {lib} type {typ} not found.")
            self.parents.append(self.view)
            self.view = ("widget", prompt.Prompt.for_duplicate(self._ctx(), obj))
            return self._draw_view()
        if line.startswith("@CHGJOB "):                         # option 2 with nothing typed: the Change Job prompt
            job = next(j for j in self.store.jobs.jobs if j.qualified == line.split()[1])
            self.parents.append(self.view)
            self.job_alt = False
            self.prompt_values = {}
            self.view = ("jobpageview", job, "chgjob")
            return self._draw_view()
        if line.startswith("@AUTLTEXT "):                       # option 13: change the list's text
            _, name, text = (line.split(None, 2) + [""])[:3]
            wl.retained = {}
            done = autls.change_text(self.store, self.profile, name, text)
            wl.refresh()
            return self._draw_view(done.message.text)
        if line.startswith("@AUTLOBJS "):                       # option 8: objects the list secures
            name = line.split()[1]
            cmd = self.store.objects.get(("QSYS", "DSPAUTL", "*CMD"))
            if cmd is None or commands.USE & ~self.store.authority_to_object(self.profile, cmd):
                return self._draw_view(messages.not_authorized_to_command("DSPAUTL").text)
            from ..system import objlist
            self.parents.append(self.view)
            self.view = self._open_view(("autlobjs", name, objlist.objects_secured_by(self.store, self.profile, name)))
            return self._draw_view()
        outcome = commands.execute(self.store, self.profile, line, self.session)
        self._log(line, outcome)
        if outcome.view:
            self.parents.append(self.view)
            self.view = self._open_view(outcome.view)
            return self._draw_view()
        if outcome.signoff or outcome.go or outcome.cmdentry:
            self.view = None
            self.parents.clear()
            return self._apply(outcome, line)
        wl.refresh()
        return self._draw_view(outcome.message.text if outcome.message else "")

    # -- Confirm Delete of Objects and Edit Object Authority ------------------------------------------

    DELETE_LINE = {"*LIB": "DLTLIB LIB({name})", "*FILE": "DLTF FILE({lib}/{name})",
                   "*CMD": "DLTCMD CMD({lib}/{name})", "*MENU": "DLTMNU MENU({lib}/{name})",
                   "*PGM": "DLTPGM PGM({lib}/{name})", "*MSGQ": "DLTMSGQ MSGQ({lib}/{name})", "*OUTQ": "DLTOUTQ OUTQ({lib}/{name})", "*AUTL": "DLTAUTL AUTL({name})",
                   "*DTAARA": "DLTDTAARA DTAARA({lib}/{name})", "*USRSPC": "DLTUSRSPC USRSPC({lib}/{name})"}

    def _in_confirm(self, aid: str) -> Screen:
        """F12 returns to the list with the options still typed. Enter deletes."""
        wl: WorkList = self.view[1]
        picks = self.view[2]
        self.view = self.parents.pop()
        if aid != "ENTER":
            return self._draw_view()
        wl.retained = {}
        done, last = 0, ""
        for obj in picks:
            line = self.DELETE_LINE[obj.type].format(name=obj.name, lib=obj.library)
            outcome = commands.execute(self.store, self.profile, line, self.session)
            text = outcome.message.text if outcome.message else ""
            if text.endswith("deleted."):
                done += 1
            last = text
        wl.refresh()
        message = last if len(picks) == 1 else (f"{done} objects deleted." + (f" {last}" if done < len(picks) else ""))
        return self._draw_view(message)

    def _in_joblog(self, aid: str) -> Screen:
        _, job, top = self.view
        if aid == "F3":
            self.view = None
            self.parents.clear()
            return self._base()
        lines = len(jobctl.log_lines(job))
        last = max(0, lines - 1) // 14 * 14
        if aid in ("ROLLUP", "ROLLDOWN", "F17", "F18"):
            top = {"ROLLUP": top + 14, "ROLLDOWN": top - 14, "F17": 0, "F18": last}[aid]
            self.view = ("joblogview", job, max(0, min(top, last)))
            return self._draw_view()
        if aid == "F5":
            return self._draw_view()
        if aid == "F10":
            return self._draw_view("F10 is not available in Silverlake yet.")
        return self._close_view()

    WRKJOB_RUNS = {"1": ("jobpage", "1"), "2": ("jobpage", "2"), "3": ("jobpage", "3"), "4": "WRKSPLF SELECT(*ALL) JOB({job})",
                   "10": "DSPJOBLOG JOB({job})", "11": ("jobpage", "stack"), "12": ("jobpage", "locks"),
                   "13": None, "14": ("jobpage", "files"), "15": ("jobpage", "overrides"),
                   "16": ("jobpage", "commit"),
                   "17": ("jobpage", "comm"), "18": ("jobpage", "actgrp"), "19": ("jobpage", "mutex"),
                   "20": ("jobpage", "threads"), "21": ("jobpage", "mlb"), "22": ("jobpage", "env"),
                   "40": ("jobpage", "chgjob"), "41": "ENDJOB JOB({job})", "42": "HLDJOB JOB({job})",
                   "43": "RLSJOB JOB({job})"}       # 30 and 45 are drawn and not built
    PAGE2_ONLY = {"40", "41", "42"}       # Work with Job's second page only

    def _in_wrkjob(self, aid: str, values: dict[str, str]) -> Screen:
        """Work with Job and Display Job share their options. On Work with Job the selection goes on
        the command line: a number picks an option, anything else runs as a command. Display Job has
        a two character selection field and takes numbers only. Options 1 to 4, 10 to 12 and 14 to 16
        are built, 13 only for your own job, 41 and 42 run ENDJOB and HLDJOB on the job, and the rest
        say so. Roll moves between the two captured pages of the menu."""
        kind, job, page = self.view
        if aid == "F3":
            self.view = None
            self.parents.clear()
            return self._base()
        if aid == "F12":
            return self._close_view()
        if aid in ("ROLLUP", "ROLLDOWN"):
            top = 2 if kind == "wrkjobview" else 1
            want = min(top, page + 1) if aid == "ROLLUP" else max(0, page - 1)
            self.view = (kind, job, want)
            return self._draw_view()
        if kind == "wrkjobview" and aid in ("F4", "F9"):
            return self._draw_view(f"{aid} is not available in Silverlake yet.")
        line = values.get("selection" if kind == "dspjobview" else "command", "").strip()
        if not line or (kind == "dspjobview" and aid != "ENTER"):
            return self._draw_view()
        if line.isdigit() or kind == "dspjobview":
            valid = {t.split(".")[0] for _, _, t in (WRKJOB_OPTIONS + WRKJOB_PAGE2 + WRKJOB_PAGE3)}
            if kind == "dspjobview":
                valid = {t.split(".")[0] for _, _, t in (WRKJOB_OPTIONS + DSPJOB_PAGE2)}
            if line not in valid:
                return self._draw_view(f"Option {line} is not valid.")
            template = self.WRKJOB_RUNS.get(line)
            if line == "13" and job is self.session.job:
                template = "DSPLIBL"
            if kind == "wrkjobview":
                template = {"12": ("jobpage", "wlocks"), "19": ("jobpage", "wmutex"),
                            "20": ("jobpage", "wthreads")}.get(line, template)
            if template is None:
                return self._draw_view(f"Option {line} is not available in Silverlake yet.")
            if isinstance(template, tuple):
                self.parents.append(self.view)
                self.job_top = 0
                self.job_alt = False
                self.prompt_values = {}
                self.view = self._open_view(("jobpage", job, template[1]))
                return self._draw_view()
            line = template.format(job=job.qualified)
        outcome = commands.execute(self.store, self.profile, line, self.session)
        self._log(line, outcome)
        if outcome.view:
            self.parents.append(self.view)
            self.view = self._open_view(outcome.view)
            return self._draw_view()
        if outcome.signoff or outcome.go or outcome.cmdentry:
            self.view = None
            self.parents.clear()
            return self._apply(outcome, line)
        return self._draw_view(outcome.message.text if outcome.message else "")

    def _ctx(self) -> "pdm.Context":
        return pdm.Context(self.store, self.profile, self.session, self._exec)

    def _exec(self, line: str) -> "commands.Outcome":
        """Run a command for a widget: logged like the command line does, and nothing drawn."""
        outcome = commands.execute(self.store, self.profile, line, self.session)
        self._log(line, outcome)
        return outcome

    def _release_widgets(self) -> None:
        for view in [self.view, *self.parents]:
            if view and view[0] == "widget" and hasattr(view[1], "release"):
                view[1].release()

    def _in_widget(self, aid: str, values: dict[str, str]) -> Screen:
        """PDM and the editor answer keys themselves and say where to go next."""
        step = self.view[1].handle(aid, values)
        if step.go == "open":
            self.parents.append(self.view)
            self.view = ("widget", step.widget)
            return self._draw_view(step.message)
        if step.go == "view":
            self.parents.append(self.view)
            self.view = self._open_view(step.widget)
            return self._draw_view(step.message)
        if step.go == "menu":
            self._release_widgets()
            self.view = None
            self.parents.clear()
            return self._base(step.message)
        if step.go == "back":
            self.view = self.parents.pop() if self.parents else None
            if self.view is not None:
                if self.view[0] == "work":                         # what a prompt made shows on the list under it
                    self.view[1].refresh()
                return self._draw_view(step.message)
            return self._base(step.message)
        return self._draw_view(step.message)

    def _in_rpg(self, aid: str, values: dict[str, str]) -> Screen:
        """A running RPG program owns the screen. Enter and any function key its display file names go to
        the program, anything else is refused where it stands (a real keyboard would lock). The program
        decides when to end, so F3 means nothing unless it asked for it. Signing off, or the session
        being ended, closes the program with the screen."""
        run = self.view[1]
        data = run.data
        if data.subfile is not None and aid in ("ROLLUP", "ROLLDOWN"):
            last = max(0, len(data.subfile.rows) - data.subfile.page_size)
            step = data.subfile.page_size if aid == "ROLLUP" else -data.subfile.page_size
            run.sfl_top = max(0, min(run.sfl_top + step, last))
            return self._draw_view()
        if not rpg.usable_key(data, aid):
            return self._draw_view("Function key not allowed.")
        bad = rpg.bad_numeric(data, values)
        if bad:
            return self._draw_view(f"Field {bad.upper()} takes numbers only.")
        run.send(aid, values)
        run.sfl_top = 0        # a real round trip starts back at the top of whatever the program just loaded
        if not run.done:
            return self._draw_view()
        self.view = None
        self.parents.clear()
        if run.error:
            text = messages.function_check(run.obj.name, run.error).text
            self.session.joblog.append((datetime.now(), "message", text))
            return self._base(text)
        return self._base()

    def _in_chgjob(self, aid: str, values: dict[str, str]) -> Screen:
        """The Change Job prompt. Enter runs CHGJOB with what was changed (JOBPTY, OUTPTY and RUNPTY, the three
        that exist here), so the same rules and the same job log line apply. Print device and output queue are
        accepted and ignored with a message. F12 and F3 leave, F5 puts the values back."""
        job = self.view[1]
        if aid == "F5":
            self.prompt_values = {}
            return self._draw_view()
        if aid != "ENTER":
            return self._draw_view()
        typed = {k: values.get(k, "").strip().upper() for k in ("JOBPTY", "OUTPTY", "PRTDEV", "OUTQ", "OUTQLIB", "RUNPTY")}
        self.prompt_values = typed
        if (typed["PRTDEV"] not in ("", "PRT01") or typed["OUTQ"] not in ("", job.user)
                or typed["OUTQLIB"] not in ("", "QGPL")):
            return self._draw_view("Print device and output queue are not modeled.")
        line = f"CHGJOB JOB({job.qualified})"
        for key in ("JOBPTY", "OUTPTY", "RUNPTY"):
            if typed[key] and typed[key] not in ("*SAME", job.attrs[key] if key == "OUTPTY" else "*SAME"):
                line += f" {key}({typed[key]})"
        if line.endswith(")") and "JOBPTY(" not in line and "OUTPTY(" not in line and "RUNPTY(" not in line:
            return self._draw_view("No changes made.")
        outcome = commands.execute(self.store, self.profile, line, self.session)
        self._log(line, outcome)
        text = outcome.message.text if outcome.message else ""
        if text.endswith("changed."):
            self.prompt_values = {}
            self.view = self.parents.pop() if self.parents else None
            return self._draw_view(text) if self.view is not None else self._base(text)
        return self._draw_view(text)

    def _in_jobpage(self, aid: str, values: dict[str, str] | None = None) -> Screen:
        """The attribute pages and the detail displays: F5 redraws, F16 goes back to the job menu, F3
        leaves, Enter and F12 go back one level. Roll moves between the two pages of the status and
        definition displays, and through the locks."""
        if aid == "F3":
            self.view = None
            self.parents.clear()
            return self._base()
        if aid == "F5":
            return self._draw_view()
        key = self.view[2]
        if key == "chgjob" and aid not in ("F12", "F16"):
            return self._in_chgjob(aid, values or {})
        if aid == "F11" and key in ("stack", "files", "locks", "wlocks"):
            self.job_alt = not self.job_alt
            return self._draw_view()
        if aid == "F10" and key in ("locks", "wlocks"):
            self.parents.append(self.view)
            self.view = ("jobpageview", self.view[1], "reclocks")
            return self._draw_view()
        if aid in ("ROLLUP", "ROLLDOWN"):
            if key in ("1", "2") and aid == "ROLLUP":
                self.view = ("jobpageview", self.view[1], key + "b")
            elif key in ("1b", "2b") and aid == "ROLLDOWN":
                self.view = ("jobpageview", self.view[1], key[0])
            elif key in ("locks", "wlocks"):
                self.job_top = max(0, self.job_top + (9 if aid == "ROLLUP" else -9))
            return self._draw_view()
        if aid in ("F17", "F18") and key == "stack":
            return self._draw_view()
        if aid == "F16":
            while self.parents and self.view[0] not in ("wrkjobview", "dspjobview"):
                self.view = self.parents.pop()
            return self._draw_view()
        return self._close_view()

    def _in_msgview(self, aid: str) -> Screen:
        _, q, top = self.view
        if aid == "F3":
            self.view = None
            self.parents.clear()
            return self._base()
        if aid in ("ROLLUP", "ROLLDOWN"):
            last = max(0, len(dspmsg_lines(q)) - 1) // 13 * 13
            self.view = ("msgview", q, max(0, min(top + (13 if aid == "ROLLUP" else -13), last)))
            return self._draw_view()
        if aid in ("F13", "F16"):
            if not msgq.can_change(self.store, self.profile, q):
                return self._draw_view(msgq.not_authorized(q).text)
            msgq.messages_of(q).clear()
            self.store.on_change()
            self.view = ("msgview", q, 0)
            return self._draw_view("All messages removed." if aid == "F13" else "Messages removed.")
        if aid in ("F11", "F24"):
            return self._draw_view(f"{aid} is not available in Silverlake yet.")
        return self._close_view()

    def _in_splprompt(self, aid: str, values: dict[str, str]) -> Screen:
        """The three displays behind options 1, 2 and 9 of a spooled file list. F12 goes back to the
        list, F3 leaves, F5 redraws. Enter on the change prompt applies COPIES and FORM TYPE through
        CHGSPLFA (the printer, sequence and restart values are not modeled), Enter on the send
        prompt says nothing can be sent, and Enter on the status display goes back."""
        _, which, f = self.view
        if aid == "F3":
            self.view = None
            self.parents.clear()
            self.prompt_values = {}
            return self._base()
        if aid == "F12" or (which == "status" and aid == "ENTER"):
            self.prompt_values = {}
            return self._close_view()
        if aid == "F5":
            self.prompt_values = {}
            return self._draw_view()
        if aid in ("ROLLUP", "ROLLDOWN"):
            return self._draw_view("Page two is not available in Silverlake yet." if which == "chg" else "")
        if aid != "ENTER":
            return self._draw_view()
        if which == "send":
            return self._draw_view("Network spooling is not modeled. Nothing was sent.")
        typed = {k: values.get(k, "").strip() for k in ("dev", "prtseq", "formtype", "copies", "restart")}
        self.prompt_values = typed
        if (typed["dev"].upper() not in ("*OUTQ", "") or typed["prtseq"].upper() not in ("*SAME", "")
                or typed["restart"].upper() not in ("*STRPAGE", "")):
            return self._draw_view("Printer, print sequence and restart are not modeled.")
        line = f"CHGSPLFA FILE({f.name}) JOB({f.job}) SPLNBR({f.file_no})"
        if typed["formtype"] and typed["formtype"].upper() != f.form_type:
            line += f" FORMTYPE({typed['formtype']})"
        if typed["copies"] and typed["copies"] != str(f.copies):
            line += f" COPIES({typed['copies']})"
        if line.endswith(f"SPLNBR({f.file_no})"):
            return self._draw_view("No changes made.")
        outcome = commands.execute(self.store, self.profile, line, self.session)
        self._log(line, outcome)
        text = outcome.message.text if outcome.message else ""
        if outcome.message and outcome.message.id and not text.startswith("Attributes of"):
            return self._draw_view(text)
        if outcome.message and text.startswith(("COPIES", "Value", "Not auth")):
            return self._draw_view(text)
        self.prompt_values = {}
        self.view = self.parents.pop()
        wl = self.view[1]
        wl.refresh()
        return self._draw_view(text)

    def _in_spoolview(self, aid: str) -> Screen:
        _, f, top = self.view
        if aid == "F3":
            self.view = None
            self.parents.clear()
            return self._base()
        if aid in ("ROLLUP", "ROLLDOWN"):
            top = max(0, min(top + (16 if aid == "ROLLUP" else -16), max(0, len(f.lines) - 1) // 16 * 16))
            self.view = ("spoolview", f, top)
            return self._draw_view()
        if aid in ("F19", "F20", "F24"):
            return self._draw_view(f"{aid} is not available in Silverlake yet.")
        return self._close_view()

    def _in_dobjd(self, aid: str, values: dict[str, str]) -> Screen:
        """Display Object Description. The Basic list takes 5 (the full display) and 8 (service
        attributes, not modeled). On the Full display Roll Up and Roll Down switch pages (Enter was not
        captured, so it goes back, like F12), and F3 leaves everything."""
        _, obj, detail, page = self.view
        if aid == "F3":
            self.view = None
            self.parents.clear()
            return self._base()
        if detail == "*BASIC":
            opt = values.get("opt0", "").strip()
            if aid == "ENTER" and opt:
                if opt == "5":
                    self.parents.append(self.view)
                    self.view = ("dobjd", obj, "*FULL", 0)
                    return self._draw_view()
                return self._draw_view("Option 8 is not available in Silverlake yet." if opt == "8"
                                       else f"Option {opt} is not valid.")
            return self._close_view()
        if aid in ("ROLLUP", "ROLLDOWN"):
            self.view = ("dobjd", obj, detail, 1 if aid == "ROLLUP" else 0)
            return self._draw_view()
        return self._close_view()

    def _in_add(self, aid: str, values: dict[str, str]) -> Screen:
        """Add New Users. Enter grants each typed row through GRTOBJAUT's own rules and returns to
        the edit display. The first refusal keeps you here with what you typed."""
        ea = self.view[1]
        if aid == "F3":
            self.view = None
            self.parents.clear()
            return self._base()
        if aid == "F12":
            return self._close_view()
        if aid != "ENTER":
            return self._draw_view(f"{aid} is not available in Silverlake yet.")
        typed = {i: (values.get(f"user{i}", "").strip().upper(), values.get(f"auth{i}", "").strip().upper())
                 for i in range(10)}
        typed = {i: v for i, v in typed.items() if v[0] or v[1]}
        self.view = ("add", ea, typed)
        obj, ref = ea.obj, f"{ea.obj.library}/{ea.obj.name}"
        for user, text in typed.values():
            if not user or not text:
                return self._draw_view("Type both a user and an authority on each row.")
            try:
                aut = commands.resolve_aut([text])
            except ValueError:
                return self._draw_view(f"Authority {text} is not valid.")
            if isinstance(aut, messages.Message):
                return self._draw_view(aut.text)
            done = objects.grant(self.store, self.profile, ref, obj.type, self.session, [user], aut, "*NONE", True)
            if not done.ok:
                return self._draw_view(done.message.text)
        self.view = self.parents.pop()
        return self._draw_view("Authorities changed." if typed else "")

    def _in_dspauth(self, aid: str) -> Screen:
        da: DspObjAut = self.view[1]
        if aid == "F3":
            self.view = None
            self.parents.clear()
            return self._base()
        if aid == "F12":
            return self._close_view()
        if aid in ("ROLLUP", "ROLLDOWN"):
            da.page = max(0, min(da.page + (1 if aid == "ROLLUP" else -1), da.pages - 1))
            return self._draw_view()
        if aid in ("F17", "F18"):
            da.page = 0 if aid == "F17" else da.pages - 1
            return self._draw_view()
        if aid == "F11":                                          # captured: plain, object rights, data rights, plain...
            da.detail = (da.detail + 1) % len(DETAIL_VIEWS)
            return self._draw_view()
        return self._close_view()                                 # Enter and anything else: back

    def _in_editautl(self, aid: str, values: dict[str, str]) -> Screen:
        ea: EditAutl = self.view[1]
        if aid == "F3":
            self.view = None
            self.parents.clear()
            return self._base()
        if aid == "F12":
            return self._close_view()
        if aid in ("ROLLUP", "ROLLDOWN"):
            ea.page += 1 if aid == "ROLLUP" else -1
            return self._draw_view()
        if aid == "F5":
            return self._draw_view()
        if aid == "F6":
            self.parents.append(self.view)
            self.view = ("addautl", ea, {})
            return self._draw_view()
        if aid in ("F11", "F24"):                        # real, captured keys; neither was ever pressed
            return self._draw_view()
        return self._draw_view(self._apply_autl_edits(ea, values))

    def _apply_autl_edits(self, ea: EditAutl, values: dict[str, str]) -> str:
        """Apply what was typed over the list's own entries, one row at a time, through the
        same rules ADDAUTLE/CHGAUTLE/RMVAUTLE already use. Ours: what the host does with a
        typed change here was never tried in the capture, so this follows Edit Object
        Authority's own reading of its page, which says just as little about it. Blank
        authority removes a user; *PUBLIC can't be removed, same as RMVAUTLE itself refuses."""
        name = ea.autl.name
        changed = False
        for i, (user, current) in enumerate(ea.shown()):
            if f"auth{i}" not in values and f"mgt{i}" not in values:
                continue
            text = values.get(f"auth{i}", "").strip().upper()
            mgt = bool(values.get(f"mgt{i}", "").strip())
            if not text:
                done = autls.remove_entry(self.store, self.profile, name, [user])
                if not done.ok:
                    return done.message.text
                changed = True
                continue
            current_text = name_auth(current & ~Auth.AUTLMGT) or "*EXCLUDE"
            if text == current_text and mgt == (Auth.AUTLMGT in current):
                continue
            try:
                aut = autls.resolve_aut(text.split() + (["*AUTLMGT"] if mgt else []))
            except ValueError:
                return f"Authority {text} is not valid."
            if isinstance(aut, messages.Message):
                return aut.text
            done = autls.change_entry(self.store, self.profile, name, [user], aut)
            if not done.ok:
                return done.message.text
            changed = True
        return "Authorities changed." if changed else ""

    def _in_addautl(self, aid: str, values: dict[str, str]) -> Screen:
        """Add New Users for an authorization list. Enter adds each typed row through
        ADDAUTLE's own rules and returns to the edit display. Ours: untyped in the capture,
        same reasoning Edit Object Authority's own Add New Users already uses. The first
        refusal keeps you here with what you typed."""
        ea = self.view[1]
        if aid == "F3":
            self.view = None
            self.parents.clear()
            return self._base()
        if aid == "F12":
            return self._close_view()
        if aid != "ENTER":
            return self._draw_view(f"{aid} is not available in Silverlake yet.")
        typed = {i: (values.get(f"user{i}", "").strip().upper(), values.get(f"auth{i}", "").strip().upper(),
                     bool(values.get(f"mgt{i}", "").strip())) for i in range(11)}
        typed = {i: v for i, v in typed.items() if v[0] or v[1] or v[2]}
        self.view = ("addautl", ea, {i: (u, a, m) for i, (u, a, m) in typed.items()})
        for user, text, mgt in typed.values():
            if not user or not text:
                return self._draw_view("Type both a user and an authority on each row.")
            try:
                aut = autls.resolve_aut(text.split() + (["*AUTLMGT"] if mgt else []))
            except ValueError:
                return self._draw_view(f"Authority {text} is not valid.")
            if isinstance(aut, messages.Message):
                return self._draw_view(aut.text)
            done = autls.add_entry(self.store, self.profile, ea.autl.name, [user], aut)
            if not done.ok:
                return self._draw_view(done.message.text)
        self.view = self.parents.pop()
        return self._draw_view("Authorities changed." if typed else "")

    def _in_edit(self, aid: str, values: dict[str, str]) -> Screen:
        ea: EditAuth = self.view[1]
        if aid == "F3":
            self.view = None
            self.parents.clear()
            return self._base()
        if aid == "F12":
            return self._close_view()
        if aid in ("ROLLUP", "ROLLDOWN"):
            ea.page += 1 if aid == "ROLLUP" else -1
            return self._draw_view()
        if aid in ("F17", "F18"):
            ea.page = 0 if aid == "F17" else ea.pages - 1
            return self._draw_view()
        if aid == "F6":
            self.parents.append(self.view)
            self.view = ("add", ea, {})
            return self._draw_view()
        if aid == "F11":                                          # captured: plain, object rights, data rights, plain...
            ea.detail = (ea.detail + 1) % len(DETAIL_VIEWS)
            return self._draw_view()
        if aid == "F10":                                          # captured: GRTOBJAUT, filled in for this object
            refused = prompt.Prompt.refused(self._ctx(), "GRTOBJAUT")
            if refused:
                return self._draw_view(refused)
            self.parents.append(self.view)
            self.view = ("widget", prompt.Prompt.for_grant_reference(self._ctx(), ea.obj))
            return self._draw_view()
        if aid == "F5":
            return self._draw_view()
        return self._draw_view(self._apply_edits(ea, values))

    def _apply_edits(self, ea: EditAuth, values: dict[str, str]) -> str:
        """Apply what was typed over the authorities, one change at a time through the same
        rules GRTOBJAUT and RVKOBJAUT use. Blank removes a user, which is our reading: the
        command page says nothing about it. The first refusal stops the rest."""
        obj, store, who = ea.obj, self.store, self.profile
        ref = f"{obj.library}/{obj.name}"
        changed = False
        cols = DETAIL_VIEWS[ea.detail].get("cols", [])
        for i, ((user, current), (_, held)) in enumerate(zip(ea.shown(), ea.shown_rights())):
            if f"auth{i}" not in values and not any(f"x{i}_{j}" in values for j in range(len(cols))):
                continue
            typed = values.get(f"auth{i}", current).strip().upper()
            if typed == current and cols:
                # Ours, the host's answer to a typed X was not captured: the marks on the row become exactly the
                # rights of that view, and the rights of the other views are left alone.
                marks = Auth.NONE
                for j, (_, _, _, right) in enumerate(cols):
                    if values.get(f"x{i}_{j}", "").strip():
                        marks |= right
                inview = Auth.NONE
                for _, _, _, right in cols:
                    inview |= right
                base = Auth.NONE if held is None else held            # *PUBLIC on *AUTL shows no marks
                added, removed = marks & ~base, (base & inview) & ~marks
                # Only the difference goes through the rules, so keeping *OBJMGT on a row (which only the owner may
                # hand out) is never asked for again just because another right changed.
                for run, aut in ((objects.grant, added), (objects.revoke, removed)):
                    if not aut:
                        continue
                    args = ([user], aut, "*NONE", False) if run is objects.grant else ([user], aut, "*NONE")
                    done = run(store, who, ref, obj.type, self.session, *args)
                    if not done.ok:
                        return done.message.text
                    changed = True
                continue
            if typed == current:
                continue
            if not typed:
                if user in ("*PUBLIC", obj.owner):
                    continue
                done = objects.revoke(store, who, ref, obj.type, self.session, [user], ALL, "*NONE")
            else:
                try:
                    aut = commands.resolve_aut([typed])
                except ValueError:
                    return f"Authority {typed} is not valid."
                if isinstance(aut, messages.Message):
                    return aut.text
                done = objects.grant(store, who, ref, obj.type, self.session, [user], aut, "*NONE", True)
            if not done.ok:
                return done.message.text
            changed = True
        typed = values.get("autl", "").strip().upper()
        if typed and typed != (obj.autl or "*NONE"):
            if typed == "*NONE":
                done = objects.revoke(store, who, ref, obj.type, self.session, [], EXCLUDE, obj.autl or "*NONE")
            else:
                done = objects.grant(store, who, ref, obj.type, self.session, [], CHANGE, typed, False)
            if not done.ok:
                return done.message.text
            changed = True
        return "Authorities changed." if changed else ""
