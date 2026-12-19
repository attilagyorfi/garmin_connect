import importlib.util
import json
from datetime import datetime, timedelta, timezone
from io import BytesIO
from pathlib import Path

import pytest

import subscriptions
from subscriptions import PRO_FEATURES, has_pro, pro_enabled, pro_status, subscription_grants_pro

NOW = datetime(2026, 12, 19, 12, 0, tzinfo=timezone.utc)
LATER, EARLIER = NOW + timedelta(days=3), NOW - timedelta(seconds=1)


@pytest.fixture(autouse=True)
def _pro_off_by_default(monkeypatch):
    monkeypatch.delenv("PRO_ENABLED", raising=False)


def _no_database(*_args, **_kwargs):
    raise AssertionError("PRO_ENABLED kikapcsolva nem szabad adatbázist olvasni")


@pytest.mark.parametrize("value", ["", "0", "false", "no", "off", "ture", "enabled"])
def test_switch_is_off_unless_explicitly_on(monkeypatch, value):
    monkeypatch.setenv("PRO_ENABLED", value)
    assert pro_enabled() is False


@pytest.mark.parametrize("value", ["1", "true", "TRUE", " yes ", "on"])
def test_switch_turns_on_only_for_explicit_yes(monkeypatch, value):
    monkeypatch.setenv("PRO_ENABLED", value)
    assert pro_enabled() is True


def test_switch_off_everyone_has_pro_without_database(monkeypatch):
    monkeypatch.setattr(subscriptions, "connect", _no_database)
    monkeypatch.setattr(subscriptions, "load_subscription", _no_database)
    assert has_pro({"id": "u1"}) is True
    assert pro_status({"id": "u1"}) == {"enabled": False, "active": True, "locked": []}


@pytest.mark.parametrize("row, expected", [
    (None, False),
    ({"status": "trialing", "trial_ends_at": LATER}, True),
    ({"status": "trialing", "trial_ends_at": EARLIER}, False),
    ({"status": "trialing", "trial_ends_at": None}, False),
    # A trial is judged by its own end, not by a stray period end.
    ({"status": "trialing", "trial_ends_at": EARLIER, "current_period_ends_at": LATER}, False),
    ({"status": "active", "current_period_ends_at": LATER}, True),
    ({"status": "active", "current_period_ends_at": EARLIER}, False),
    ({"status": "active", "current_period_ends_at": None}, False),
    ({"status": "canceled", "current_period_ends_at": LATER}, False),
    ({"status": "past_due", "current_period_ends_at": LATER}, False),
    ({"status": "unpaid", "current_period_ends_at": LATER}, False),
    # Naive timestamps from the driver are read as UTC.
    ({"status": "active", "current_period_ends_at": LATER.replace(tzinfo=None)}, True),
])
def test_subscription_rule(row, expected):
    assert subscription_grants_pro(row, NOW) is expected


def test_switch_on_reads_the_users_subscription(monkeypatch):
    monkeypatch.setenv("PRO_ENABLED", "1")
    rows = {"paid": {"status": "active", "current_period_ends_at": datetime.now(timezone.utc) + timedelta(days=30)}}
    monkeypatch.setattr(subscriptions, "load_subscription", lambda user_id: rows.get(user_id))
    assert has_pro({"id": "paid"}) is True
    assert has_pro({"id": "free"}) is False
    assert has_pro(None) is False
    assert pro_status({"id": "free"}) == {"enabled": True, "active": False, "locked": list(PRO_FEATURES)}
    assert pro_status({"id": "paid"}) == {"enabled": True, "active": True, "locked": []}


class FakeDb:
    def __init__(self, row=None):
        self.statements, self.row, self.closed, self.committed = [], row, False, False

    def execute(self, sql, params=None):
        self.statements.append((" ".join(sql.split()), params))
        return self

    def fetchone(self):
        return self.row

    def commit(self):
        self.committed = True

    def close(self):
        self.closed = True


def test_migration_only_adds_a_new_table(monkeypatch):
    monkeypatch.setattr(subscriptions, "SCHEMA_READY", set())
    db = FakeDb()
    subscriptions._initialize(db)
    ddl = " ".join(sql for sql, _ in db.statements).upper()
    assert "CREATE TABLE IF NOT EXISTS HYBRID_SUBSCRIPTIONS" in ddl
    for forbidden in ("DROP ", "ALTER ", "DELETE FROM", "UPDATE HYBRID", "TRUNCATE"):
        assert forbidden not in ddl
    for column in ("USER_ID", "PLAN", "STATUS", "TRIAL_ENDS_AT", "CURRENT_PERIOD_ENDS_AT", "STRIPE_CUSTOMER_ID", "STRIPE_SUBSCRIPTION_ID"):
        assert column in ddl
    assert db.committed
    # Once per warm process.
    again = FakeDb()
    subscriptions._initialize(again)
    assert again.statements == []


def test_load_subscription_maps_row_and_closes(monkeypatch):
    monkeypatch.setattr(subscriptions, "SCHEMA_READY", {"subscriptions"})
    db = FakeDb(row=("yearly", "active", None, LATER))
    monkeypatch.setattr(subscriptions, "connect", lambda: db)
    assert subscriptions.load_subscription("u1") == {
        "plan": "yearly", "status": "active", "trial_ends_at": None, "current_period_ends_at": LATER,
    }
    assert db.statements[-1][1] == ("u1",)
    assert db.closed


# --- endpoints -----------------------------------------------------------------------------------------------------

def _load(name):
    spec = importlib.util.spec_from_file_location(f"{name}_endpoint_pro", Path(__file__).parents[1] / "api" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Recorder:
    def __init__(self):
        self.status, self.headers, self.chunks = None, {}, []

    def write(self, data):
        self.chunks.append(data)

    def flush(self):
        pass

    def body(self):
        return json.loads(b"".join(self.chunks).decode("utf-8"))


def _handler(module, recorder, payload=None):
    raw = json.dumps(payload).encode("utf-8") if payload is not None else b""
    handler = object.__new__(module.handler)
    handler.headers = {"Content-Length": str(len(raw))}
    handler.rfile, handler.wfile = BytesIO(raw), recorder
    handler.send_response = lambda status: setattr(recorder, "status", status)
    handler.send_header = lambda key, value: recorder.headers.__setitem__(key, value)
    handler.end_headers = lambda: None
    return handler


@pytest.mark.parametrize("method, payload", [("do_GET", None), ("do_POST", {"action": "ask", "question": "Mi legyen ma?"})])
def test_assistant_locked_when_switch_on_without_pro(monkeypatch, method, payload):
    module = _load("assistant")
    monkeypatch.setattr(module, "current_user", lambda _headers: {"id": "u1"})
    monkeypatch.setattr(module, "has_pro", lambda user: False)
    monkeypatch.setattr(module, "ask", lambda *a, **k: pytest.fail("a zárolt Edzőtárs nem hívhatja a modellt"))
    monkeypatch.setattr(module, "load_assistant_state", lambda *a, **k: pytest.fail("zárolva nincs állapotolvasás"))
    recorder = Recorder()
    getattr(_handler(module, recorder, payload), method)()
    assert recorder.status == 403
    assert recorder.body()["code"] == "pro_required"


def test_assistant_open_with_switch_off(monkeypatch):
    module = _load("assistant")
    monkeypatch.setattr(subscriptions, "connect", _no_database)
    monkeypatch.setattr(module, "current_user", lambda _headers: {"id": "u1"})
    monkeypatch.setattr(module, "ask", lambda user_id, question: {"answer": "Könnyű futás.", "conversation": []})
    recorder = Recorder()
    _handler(module, recorder, {"action": "ask", "question": "Mi legyen ma?"}).do_POST()
    assert recorder.status == 200
    assert recorder.body()["answer"] == "Könnyű futás."


def _dashboard(monkeypatch):
    module = _load("dashboard")
    monkeypatch.setattr(module, "current_user", lambda _headers: {"id": "u1"})
    monkeypatch.setattr(module, "dashboard_snapshot", lambda user_id: {"readiness": 70, "benchmarks": {"cards": []}})
    monkeypatch.setattr(module, "goal_advice_for_user", lambda user_id, snapshot: {"points": []})
    return module


def test_dashboard_unchanged_with_switch_off(monkeypatch):
    module = _dashboard(monkeypatch)
    monkeypatch.setattr(subscriptions, "connect", _no_database)
    recorder = Recorder()
    _handler(module, recorder).do_GET()
    body = recorder.body()
    assert recorder.status == 200
    assert body["benchmarks"] == {"cards": []} and body["goal_advice"] == {"points": []}
    assert body["pro"] == {"enabled": False, "active": True, "locked": []}


def test_dashboard_hides_pro_parts_without_pro(monkeypatch):
    module = _dashboard(monkeypatch)
    monkeypatch.setenv("PRO_ENABLED", "1")
    monkeypatch.setattr(subscriptions, "load_subscription", lambda user_id: None)
    monkeypatch.setattr(module, "goal_advice_for_user", lambda *a: pytest.fail("zárolva nincs tanácsszámítás"))
    recorder = Recorder()
    _handler(module, recorder).do_GET()
    body = recorder.body()
    assert recorder.status == 200
    assert body["readiness"] == 70  # the free dashboard stays
    assert body["benchmarks"] is None and body["goal_advice"] is None
    assert body["pro"]["locked"] == list(PRO_FEATURES)


def test_dashboard_keeps_pro_parts_for_subscriber(monkeypatch):
    module = _dashboard(monkeypatch)
    monkeypatch.setenv("PRO_ENABLED", "1")
    monkeypatch.setattr(subscriptions, "load_subscription", lambda user_id: {
        "status": "trialing", "trial_ends_at": datetime.now(timezone.utc) + timedelta(days=14)})
    recorder = Recorder()
    _handler(module, recorder).do_GET()
    body = recorder.body()
    assert body["benchmarks"] == {"cards": []} and body["goal_advice"] == {"points": []}
    assert body["pro"] == {"enabled": True, "active": True, "locked": []}


def test_account_deletion_removes_the_subscription_row():
    # delete_account keeps an anonymous user tombstone, so ON DELETE CASCADE never fires: the table must be listed.
    import auth_store

    assert "hybrid_subscriptions" in auth_store.USER_DATA_TABLES
