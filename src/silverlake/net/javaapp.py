"""MYAPP, the Java web app the HTTP Server Administration console already lists as a seeded instance
("Payroll web front end", net/httpadmin.py). There is no real JVM here and never will be (docs/not-faked.md):
this is what a WebSphere or Liberty hosted app on IBM i looks like from outside it, and the mistake the
myapp-config-leak lesson teaches, not a container.

The deliberate flaw: a datasource backup was left in the app's public content, outside what a servlet
container actually protects (it only ever protects paths literally under WEB-INF, so a stray copy beside it
is just another static file). It carries the JTOpen JDBC connection IBM i profile WEBSVC uses to reach
APPLIB/PAYROLL, in clear text, and the app itself asks for no sign-in to fetch it: this is a static resource,
not a page the application's own login screen guards. Once the fix is applied (the file pulled, `system.
myapp_config_exposed` off) the path answers 404 like anything else that was never there.

`handle` is a pure function of a request, like httpadmin.handle, so tests need no sockets."""

from __future__ import annotations

import html

from ..system.profiles import ProfileStore
from .httpadmin import Request, Response

SERVER_HEADER = "WebSphere Application Server/Liberty"
LEAK_PATH = "/MYAPP/config/db.properties.bak"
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


def handle(req: Request, store: ProfileStore, state=None, secure: bool = True) -> Response:
    url = req.url.split("?", 1)[0].rstrip("/") or "/"
    if url in ("/", "/MYAPP"):
        return _reply(200, _page("Welcome", "<p>Employee payroll self-service.</p>"))
    if url == LEAK_PATH:
        if not store.system.myapp_config_exposed:
            return _reply(404, _NOT_FOUND)
        return _reply(200, DATASOURCE, content_type="text/plain; charset=utf-8")
    return _reply(404, _NOT_FOUND)
