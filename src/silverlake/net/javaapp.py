"""MYAPP, the Java web app the HTTP Server Administration console already lists as a seeded instance
("Payroll web front end", net/httpadmin.py). There is no real JVM here and never will be (docs/not-faked.md):
this is what a WebSphere or Liberty hosted app on IBM i looks like from outside it, and the two mistakes the
myapp-config-leak lesson teaches, not a container.

The first flaw: a datasource backup was left in the app's public content, outside what a servlet container
actually protects (it only ever protects paths literally under WEB-INF, so a stray copy beside it is just
another static file). It carries the JTOpen JDBC connection IBM i profile WEBSVC uses to reach APPLIB/PAYROLL,
in clear text, and the app itself asks for no sign-in to fetch it. Once the fix is applied (the file pulled,
`system.myapp_config_exposed` off) the path answers 404 like anything else that was never there.

The second: the team directory's department search (the one real feature this app has) drops the department
straight into the SQL text it runs against PAYROLL through that same WEBSVC connection, so it needs neither
the leaked password nor a 5250 session at all. `system.myapp_employees_sqli` off binds the parameter instead
of formatting it in, which is the actual fix (not touching WEBSVC's authority, since the app's own connection
is supposed to reach PAYROLL; the bug is in how the query is built, not in what the account may do).

`handle` is a pure function of a request, like httpadmin.handle, so tests need no sockets."""

from __future__ import annotations

import html
import sqlite3
from urllib.parse import parse_qsl

from ..system import dbfiles
from ..system.profiles import ProfileStore
from .httpadmin import Request, Response

SERVER_HEADER = "WebSphere Application Server/Liberty"
LEAK_PATH = "/MYAPP/config/db.properties.bak"
EMPLOYEES_PATH = "/MYAPP/employees"
DATASOURCE = (
    "# db.properties - payroll application datasource (DO NOT COMMIT)\n"
    "driver=com.ibm.as400.access.AS400JDBCDriver\n"
    "url=jdbc:as400://localhost;libraries=APPLIB;naming=sql\n"
    "user=WEBSVC\n"
    "password=Liberty#2026\n"
)


def _esc(s: object) -> str:
    return html.escape(str(s), quote=True)


def _reply(status: int, body: str = "", content_type: str = "text/html; charset=utf-8") -> Response:
    return Response(status, {"Server": SERVER_HEADER, "Content-Type": content_type}, body)


def _page(title: str, body: str) -> str:
    return (f"<!DOCTYPE html><html><head><meta charset=\"utf-8\"><title>{_esc(title)}</title></head>"
            f"<body><h1>MYAPP Payroll</h1>{body}"
            f"<footer>Powered by {_esc(SERVER_HEADER)}</footer></body></html>")


_NOT_FOUND = _page("Not found", "<p>The requested resource was not found.</p>")

_HOME_BODY = ('<p>Employee payroll self-service.</p>'
             '<form method="GET" action="' + EMPLOYEES_PATH + '">'
             '<label for="dept">Team directory, department</label> '
             '<input id="dept" name="dept" value="ENG">'
             '<button type="submit">Search</button>'
             '</form>')


def _search_employees(store: ProfileStore, dept: str) -> list[tuple]:
    """Every PAYROLL row whose DEPT matches, through the app's own WEBSVC connection: no 5250
    authority check here, the same as a real app's own pooled database connection."""
    payroll = store.objects.get(("APPLIB", "PAYROLL", "*FILE"))
    if payroll is None:
        return []
    conn = sqlite3.connect(":memory:")
    try:
        dbfiles.seed_table(conn, payroll)
        statement = "SELECT EMPNO, NAME, DEPT, SALARY FROM PAYROLL WHERE DEPT = "
        if store.system.myapp_employees_sqli:
            return conn.execute(statement + f"'{dept}'").fetchall()
        return conn.execute(statement + "?", (dept,)).fetchall()
    finally:
        conn.close()


def _employees(store: ProfileStore, dept: str) -> Response:
    try:
        rows = _search_employees(store, dept)
    except sqlite3.Error:          # a malformed injection attempt (bad syntax, a second statement) fails quietly
        rows = []
    body = ['<p><a href="/MYAPP">Team directory</a></p>',
           '<table><tr><th>Employee</th><th>Name</th><th>Dept</th><th>Salary</th></tr>']
    body += [f"<tr><td>{_esc(empno)}</td><td>{_esc(name)}</td><td>{_esc(d)}</td><td>{_esc(salary)}</td></tr>"
            for empno, name, d, salary in rows]
    body.append("</table>")
    return _reply(200, _page("Team directory", "".join(body)))


def handle(req: Request, store: ProfileStore, state=None, secure: bool = True) -> Response:
    base, _, query = req.url.partition("?")
    url = base.rstrip("/") or "/"
    if url in ("/", "/MYAPP"):
        return _reply(200, _page("Welcome", _HOME_BODY))
    if url == LEAK_PATH:
        if not store.system.myapp_config_exposed:
            return _reply(404, _NOT_FOUND)
        return _reply(200, DATASOURCE, content_type="text/plain; charset=utf-8")
    if url == EMPLOYEES_PATH:
        return _employees(store, dict(parse_qsl(query)).get("dept", ""))
    return _reply(404, _NOT_FOUND)
