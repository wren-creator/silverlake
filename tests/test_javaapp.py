"""MYAPP, the payroll web front end: the static leak, the injectable search, and their fixes."""

import pytest

from silverlake import flags, scenarios
from silverlake.net import javaapp
from silverlake.net.javaapp import EMPLOYEES_PATH, LEAK_PATH, Request
from silverlake.system import profiles

REG = scenarios.registry()


@pytest.fixture
def store():
    return profiles.load()


def get(store, url):
    return javaapp.handle(Request("GET", url), store)


def test_the_home_page_answers_with_no_sign_in(store):
    resp = get(store, "/MYAPP")
    assert resp.status == 200 and "Payroll" in resp.body


def test_the_leaked_file_names_a_real_profile_and_the_flag_is_reachable_through_it(store):
    resp = get(store, LEAK_PATH)
    assert resp.status == 200
    assert "user=WEBSVC" in resp.body and "password=" in resp.body
    assert "WEBSVC" in store.profiles


def test_an_unknown_path_is_404(store):
    assert get(store, "/MYAPP/does-not-exist").status == 404


def test_the_fix_pulls_the_file(store):
    scenarios.apply(store, REG["myapp-config-leak"], "secure")
    assert get(store, LEAK_PATH).status == 404


def test_the_leaked_password_signs_on_as_websvc_which_can_then_read_its_own_queue(store):
    from silverlake.screens.model import Text
    from silverlake.screens.signon import SignonController
    password = next(line.split("=", 1)[1] for line in get(store, LEAK_PATH).body.splitlines()
                    if line.startswith("password="))
    c = SignonController("QPADEV0191", store)
    c.handle("ENTER", {"user": "WEBSVC", "password": password})
    reply = c.handle("ENTER", {"command": "DSPMSG MSGQ(WEBSVC)"})
    text = " | ".join(f.text for f in reply.fields if isinstance(f, Text))
    assert flags.flag("myapp-config-leak") in text


def test_an_ordinary_department_search_returns_only_that_department(store):
    resp = get(store, EMPLOYEES_PATH + "?dept=ENG")
    assert resp.status == 200 and "Alvarez" in resp.body and "Ford" not in resp.body


def test_the_search_is_injectable_and_dumps_every_salary_with_no_credential(store):
    resp = get(store, EMPLOYEES_PATH + "?dept=ENG' OR '1'='1")
    assert resp.status == 200 and "Ford" in resp.body and "240000" in resp.body


def test_the_fix_parameterizes_the_search(store):
    scenarios.apply(store, REG["myapp-config-leak"], "secure")
    resp = get(store, EMPLOYEES_PATH + "?dept=ENG' OR '1'='1")
    assert resp.status == 200 and "Ford" not in resp.body and "Alvarez" not in resp.body


def test_a_malformed_injection_attempt_fails_quietly(store):
    resp = get(store, EMPLOYEES_PATH + "?dept=ENG'; DROP TABLE PAYROLL")
    assert resp.status == 200 and "Ford" not in resp.body
