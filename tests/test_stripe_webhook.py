"""Stripe webhook (Pro 3/5): signature, repeated and out-of-order delivery, the four lifecycle events, trial end.

Unit tests use a fake database. The SQL itself runs against a real Postgres only when HYBRID_TEST_DATABASE_URL points
to a disposable database (skipped otherwise, e.g. in CI); no test ever calls Stripe.
"""
import hashlib
import hmac
import importlib.util
import json
import os
import time
import uuid
from datetime import datetime, timedelta, timezone
from io import BytesIO
from pathlib import Path

import pytest

import stripe_webhook
import subscriptions
import szamlazz

SECRET = "whsec_test_dummy"
INVOICED = []  # Stripe invoices handed to Számlázz.hu (Pro 4/5); the real call is replaced in every test
USER_ID = "11111111-1111-1111-1111-111111111111"
NOW = 1_800_000_000


def sign(payload: bytes, secret: str = SECRET, timestamp: int = NOW) -> str:
    digest = hmac.new(secret.encode(), f"{timestamp}.".encode() + payload, hashlib.sha256).hexdigest()
    return f"t={timestamp},v1={digest}"


def subscription(status="active", *, sub_id="sub_1", user_id=USER_ID, period_end=NOW + 30 * 86400, trial_end=None,
                 items_period=False):
    obj = {
        "id": sub_id, "object": "subscription", "status": status, "customer": "cus_1",
        "metadata": {"user_id": user_id, "plan": "monthly"} if user_id else {},
        "trial_end": trial_end,
        "items": {"data": [{"price": {"id": "price_month"}}]},
    }
    if items_period:
        obj["items"]["data"][0]["current_period_end"] = period_end
    else:
        obj["current_period_end"] = period_end
    return obj


def event(kind, obj, *, event_id="evt_1", created=NOW, livemode=False):
    return json.dumps({"id": event_id, "type": kind, "created": created, "livemode": livemode,
                       "data": {"object": obj}}).encode()


def invoice(*, sub_id="sub_1", period_end=NOW + 60 * 86400, amount=2990, new_api=False):
    obj = {"id": "in_1", "object": "invoice", "amount_paid": amount,
           "lines": {"data": [{"period": {"start": NOW, "end": period_end}}]}}
    if new_api:
        obj["parent"] = {"subscription_details": {"subscription": sub_id}}
    else:
        obj["subscription"] = sub_id
    return obj


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setenv("STRIPE_WEBHOOK_SECRET", SECRET)
    monkeypatch.delenv("STRIPE_PRICE_MONTHLY", raising=False)
    monkeypatch.setattr(stripe_webhook, "connect", lambda: pytest.fail("adatbázis-hozzáférés"))
    monkeypatch.setattr(szamlazz, "issue_for_paid_invoice", INVOICED.append)
    INVOICED.clear()


# --- signature --------------------------------------------------------------------------------------------------------

def test_valid_signature_passes():
    stripe_webhook.verify_signature(b"{}", sign(b"{}"), SECRET, now=NOW)


def test_one_of_several_signatures_may_match():
    header = sign(b"{}").replace("v1=", "v1=deadbeef,v1=")
    stripe_webhook.verify_signature(b"{}", header, SECRET, now=NOW)


@pytest.mark.parametrize("header", [None, "", "t=abc,v1=00", f"t={NOW}", "v1=00", f"t={NOW},v0=00"])
def test_missing_or_malformed_signature_is_rejected(header):
    with pytest.raises(stripe_webhook.WebhookError) as info:
        stripe_webhook.verify_signature(b"{}", header, SECRET, now=NOW)
    assert info.value.status == 400


def test_non_ascii_signature_is_rejected_not_crashing():
    with pytest.raises(stripe_webhook.WebhookError) as info:
        stripe_webhook.verify_signature(b"{}", f"t={NOW},v1=\u00e9\u00e9", SECRET, now=NOW)
    assert info.value.status == 400


def test_wrong_secret_or_changed_body_is_rejected():
    with pytest.raises(stripe_webhook.WebhookError):
        stripe_webhook.verify_signature(b"{}", sign(b"{}", secret="whsec_other"), SECRET, now=NOW)
    with pytest.raises(stripe_webhook.WebhookError):
        stripe_webhook.verify_signature(b'{"a":1}', sign(b"{}"), SECRET, now=NOW)


@pytest.mark.parametrize("age", [301, -301, 3600])
def test_old_or_future_signature_is_rejected(age):
    with pytest.raises(stripe_webhook.WebhookError):
        stripe_webhook.verify_signature(b"{}", sign(b"{}", timestamp=NOW - age), SECRET, now=NOW)


def test_missing_secret_processes_nothing(monkeypatch):
    monkeypatch.delenv("STRIPE_WEBHOOK_SECRET")
    payload = event("customer.subscription.created", subscription())
    with pytest.raises(stripe_webhook.WebhookError) as info:
        stripe_webhook.handle_event(payload, sign(payload), now=NOW)
    assert info.value.status == 503


# --- parsing ----------------------------------------------------------------------------------------------------------

def test_subscription_state_reads_old_and_new_api_shapes():
    old = stripe_webhook.subscription_state(subscription())
    new = stripe_webhook.subscription_state(subscription(items_period=True))
    assert old == new
    assert old["user_id"] == USER_ID and old["plan"] == "monthly" and old["status"] == "active"
    assert old["current_period_ends_at"] == datetime.fromtimestamp(NOW + 30 * 86400, tz=timezone.utc)
    assert old["stripe_customer_id"] == "cus_1" and old["stripe_subscription_id"] == "sub_1"


def test_plan_falls_back_to_price_id(monkeypatch):
    monkeypatch.setenv("STRIPE_PRICE_MONTHLY", "price_month")
    obj = subscription()
    obj["metadata"].pop("plan")
    assert stripe_webhook.subscription_state(obj)["plan"] == "monthly"


@pytest.mark.parametrize("change", [{"status": "weird"}, {"id": "not_a_sub"}, {"id": None}])
def test_unusable_subscription_is_skipped(change):
    assert stripe_webhook.subscription_state({**subscription(), **change}) is None


def test_bad_user_id_in_metadata_is_dropped():
    assert stripe_webhook.subscription_state(subscription(user_id="x'; DROP TABLE"))["user_id"] is None


def test_invoice_state_old_and_new_api():
    assert stripe_webhook.invoice_state(invoice())["stripe_subscription_id"] == "sub_1"
    assert stripe_webhook.invoice_state(invoice(new_api=True))["stripe_subscription_id"] == "sub_1"
    assert stripe_webhook.invoice_state({"id": "in_1", "lines": {"data": []}}) is None


# --- delivery flow with a fake database -------------------------------------------------------------------------------

class FakeDb:
    def __init__(self, seen=()):
        self.seen, self.calls, self.committed, self.rolled_back, self.closed = set(seen), [], 0, 0, False
        self._last = None

    def execute(self, sql, params=None):
        self.calls.append((" ".join(sql.split()), params))
        if sql.startswith("INSERT INTO hybrid_stripe_events"):
            self._last = None if params[0] in self.seen else (params[0],)
            self.seen.add(params[0])
        else:
            self._last = None
        return self

    def fetchone(self):
        return self._last

    def commit(self):
        self.committed += 1

    def rollback(self):
        self.rolled_back += 1

    def close(self):
        self.closed = True


@pytest.fixture
def db(monkeypatch):
    fake = FakeDb()
    monkeypatch.setattr(stripe_webhook, "connect", lambda: fake)
    monkeypatch.setattr(stripe_webhook, "_initialize", lambda _db: None)
    return fake


def _deliver(payload):
    return stripe_webhook.handle_event(payload, sign(payload), now=NOW)


def _writes(db):
    return [(sql, params) for sql, params in db.calls if sql.startswith(("INSERT INTO hybrid_subscriptions", "UPDATE"))]


def test_created_event_upserts_the_subscription(db):
    assert _deliver(event("customer.subscription.created", subscription())) == "applied"
    (sql, params), = _writes(db)
    assert "ON CONFLICT (user_id) DO UPDATE" in sql and "stripe_event_created < EXCLUDED.stripe_event_created" in sql
    assert params["user_id"] == USER_ID and params["status"] == "active"
    assert params["event_created"] == datetime.fromtimestamp(NOW, tz=timezone.utc)
    assert db.committed == 1 and db.closed


def test_repeated_delivery_changes_nothing(db):
    payload = event("customer.subscription.created", subscription())
    assert _deliver(payload) == "applied"
    assert _deliver(payload) == "duplicate"
    assert len(_writes(db)) == 1 and db.committed == 1 and db.rolled_back == 1


def test_failure_while_applying_keeps_the_event_retryable(db, monkeypatch):
    monkeypatch.setattr(stripe_webhook, "_apply", lambda *_: (_ for _ in ()).throw(RuntimeError("db down")))
    with pytest.raises(RuntimeError):
        _deliver(event("customer.subscription.created", subscription()))
    assert db.committed == 0 and db.rolled_back == 1 and db.closed


@pytest.mark.parametrize("kind, status", [
    ("customer.subscription.deleted", "canceled"),
    ("customer.subscription.updated", "past_due"),
    ("customer.subscription.paused", "paused"),
])
def test_cancel_failed_payment_and_trial_end_are_stored(db, kind, status):
    assert _deliver(event(kind, subscription(status))) == "applied"
    assert _writes(db)[0][1]["status"] == status


def test_renewal_invoice_moves_period_end(db):
    assert _deliver(event("invoice.paid", invoice(new_api=True))) == "applied"
    (sql, params), = _writes(db)
    assert "GREATEST" in sql and "status = 'active'" in sql.split("WHERE")[1]
    assert "SET status" not in sql and "stripe_event_created" not in sql
    assert params["stripe_subscription_id"] == "sub_1"
    assert params["period_end"] == datetime.fromtimestamp(NOW + 60 * 86400, tz=timezone.utc)


def test_paid_invoice_goes_to_invoicing_once_after_commit(db, monkeypatch):
    committed_before = []
    monkeypatch.setattr(szamlazz, "issue_for_paid_invoice", lambda obj: committed_before.append(db.committed) or INVOICED.append(obj))
    payload = event("invoice.paid", invoice())
    assert _deliver(payload) == "applied"
    assert _deliver(payload) == "duplicate"
    assert [obj["id"] for obj in INVOICED] == ["in_1"] and committed_before == [1]


def test_invoicing_error_never_fails_the_webhook(db, monkeypatch):
    def broken(obj):
        raise RuntimeError("számlázz.hu down")

    monkeypatch.setattr(szamlazz, "issue_for_paid_invoice", broken)
    assert _deliver(event("invoice.paid", invoice())) == "applied"
    assert db.committed == 1 and db.rolled_back == 0


def test_other_events_are_not_invoiced(db):
    _deliver(event("customer.subscription.created", subscription()))
    _deliver(event("invoice.payment_failed", invoice(), event_id="evt_2"))
    assert INVOICED == []


def test_zero_invoice_of_a_trial_is_not_a_payment(db):
    assert _deliver(event("invoice.paid", invoice(amount=0))) == "ignored"
    assert _writes(db) == []


def test_failed_invoice_alone_never_locks_a_paying_user(db):
    # E.g. a failed plan-change invoice: Stripe keeps the subscription active, so must we.
    assert _deliver(event("invoice.payment_failed", invoice())) == "ignored"
    assert _writes(db) == []


def test_same_second_events_rank_by_lifecycle_stage():
    sql = stripe_webhook._UPSERT_SUBSCRIPTION
    assert "s.stripe_event_created < EXCLUDED.stripe_event_created" in sql
    assert stripe_webhook.STATUS_RANK["incomplete"] < stripe_webhook.STATUS_RANK["active"]
    assert stripe_webhook.STATUS_RANK["active"] < stripe_webhook.STATUS_RANK["canceled"]


def test_id_conflict_with_another_user_is_acknowledged_without_changes(db, monkeypatch):
    from psycopg.errors import UniqueViolation

    monkeypatch.setattr(stripe_webhook, "_apply", lambda *_: (_ for _ in ()).throw(UniqueViolation("dup")))
    assert _deliver(event("customer.subscription.created", subscription())) == "conflict"
    assert db.rolled_back == 1 and db.committed == 1 and "evt_1" in db.seen
    assert _writes(db) == []


def test_unknown_user_without_existing_row_is_acknowledged(db):
    assert _deliver(event("customer.subscription.created", subscription(user_id=None))) == "ignored"
    assert _writes(db) == [] and db.committed == 1


def test_other_and_live_events_are_ignored_without_database(monkeypatch):
    payload = event("charge.succeeded", {"id": "ch_1"})
    assert _deliver(payload) == "ignored"
    payload = event("customer.subscription.created", subscription(), livemode=True)
    assert _deliver(payload) == "ignored"


@pytest.mark.parametrize("body", [b"not json", b"[]", b'{"id": "evt_1"}', b'{"id":"evt_1","type":"x","data":{}}',
                                  b'{"id":"evt_1","type":"invoice.paid","data":{"object":{}}}'])
def test_malformed_event_is_rejected(body):
    with pytest.raises(stripe_webhook.WebhookError):
        _deliver(body)


# --- endpoint ---------------------------------------------------------------------------------------------------------

def _endpoint():
    spec = importlib.util.spec_from_file_location("stripe_webhook_endpoint", Path(__file__).parents[1] / "api" / "stripe_webhook.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _call(module, body, headers):
    answer = {"chunks": []}
    handler = object.__new__(module.handler)
    handler.headers = {"Content-Length": str(len(body)), **headers}
    handler.rfile, handler.wfile = BytesIO(body), type("W", (), {"write": lambda _s, d: answer["chunks"].append(d)})()
    handler.send_response = lambda status: answer.__setitem__("status", status)
    handler.send_header = lambda *_: None
    handler.end_headers = lambda: None
    handler.do_POST()
    return answer["status"], json.loads(b"".join(answer["chunks"]))


def test_endpoint_rejects_bad_signature():
    status, body = _call(_endpoint(), b"{}", {"Stripe-Signature": "t=1,v1=00"})
    assert status == 400 and body == {"error": "rejected"}


def test_endpoint_answers_503_without_secret(monkeypatch):
    monkeypatch.delenv("STRIPE_WEBHOOK_SECRET")
    status, _ = _call(_endpoint(), b"{}", {"Stripe-Signature": "t=1,v1=00"})
    assert status == 503


def test_endpoint_answers_503_on_database_error_so_stripe_retries(monkeypatch):
    module = _endpoint()
    monkeypatch.setattr(module, "handle_event", lambda *_: (_ for _ in ()).throw(RuntimeError("db down")))
    status, body = _call(module, b"{}", {})
    assert status == 503 and "db down" not in json.dumps(body)


def test_endpoint_acknowledges_valid_event(monkeypatch):
    module = _endpoint()
    monkeypatch.setattr(module, "handle_event", lambda payload, header: "applied")
    status, body = _call(module, b"{}", {})
    assert status == 200 and body == {"received": True, "result": "applied"}


def test_endpoint_refuses_oversized_body():
    status, _ = _call(_endpoint(), b"x" * (512 * 1024 + 1), {})
    assert status == 400


# --- real Postgres (opt-in) -------------------------------------------------------------------------------------------

PG_URL = os.getenv("HYBRID_TEST_DATABASE_URL")


@pytest.mark.skipif(not PG_URL, reason="HYBRID_TEST_DATABASE_URL nincs megadva")
def test_lifecycle_against_real_postgres(monkeypatch):
    import psycopg

    monkeypatch.setattr(stripe_webhook, "connect", lambda: psycopg.connect(PG_URL))
    monkeypatch.setattr(subscriptions, "connect", lambda: psycopg.connect(PG_URL))
    for key in ("subscriptions", "stripe_webhook"):
        stripe_webhook.SCHEMA_READY.discard(key)
    user_id = str(uuid.uuid4())
    sub_id = f"sub_{uuid.uuid4().hex[:12]}"
    with psycopg.connect(PG_URL) as conn:
        conn.execute("""CREATE TABLE IF NOT EXISTS hybrid_users (id UUID PRIMARY KEY, email TEXT NOT NULL UNIQUE,
                        password_hash TEXT NOT NULL, display_name TEXT NOT NULL,
                        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW())""")
        conn.execute("INSERT INTO hybrid_users (id, email, password_hash, display_name) VALUES (%s, %s, 'x', 'Teszt')",
                     (user_id, f"{user_id}@example.test"))
    now = int(time.time())

    def deliver(kind, obj, created):
        payload = event(kind, obj, event_id=f"evt_{uuid.uuid4().hex}", created=created)
        return stripe_webhook.handle_event(payload, sign(payload, timestamp=now), now=now), payload

    def row():
        return subscriptions.load_subscription(user_id)

    def grants(at=None):
        return subscriptions.subscription_grants_pro(row(), at or datetime.now(timezone.utc))

    try:
        sub = lambda status, **kw: subscription(status, sub_id=sub_id, user_id=user_id, **kw)  # noqa: E731
        # Trial without a card, then it ends unpaid.
        trial_end = now + 14 * 86400
        result, first = deliver("customer.subscription.created", sub("trialing", trial_end=trial_end), now)
        assert result == "applied" and row()["status"] == "trialing" and grants()
        assert not grants(datetime.fromtimestamp(trial_end + 1, tz=timezone.utc))
        # Same delivery twice: duplicate, nothing changes.
        assert stripe_webhook.handle_event(first, sign(first, timestamp=now), now=now) == "duplicate"
        deliver("customer.subscription.paused", sub("paused"), now + 10)
        assert row()["status"] == "paused" and not grants()
        # Pays, renews, a renewal fails, then cancels.
        deliver("customer.subscription.updated", sub("active", period_end=now + 30 * 86400), now + 20)
        assert grants()
        deliver("invoice.paid", invoice(sub_id=sub_id, period_end=now + 60 * 86400), now + 30)
        assert row()["current_period_ends_at"] == datetime.fromtimestamp(now + 60 * 86400, tz=timezone.utc)
        # An older event delivered late does not roll the state back.
        deliver("customer.subscription.updated", sub("past_due"), now + 15)
        assert row()["status"] == "active"
        deliver("invoice.payment_failed", invoice(sub_id=sub_id), now + 40)
        assert row()["status"] == "active" and grants()
        deliver("customer.subscription.updated", sub("past_due", period_end=now + 60 * 86400), now + 41)
        assert row()["status"] == "past_due" and not grants()
        # A paid invoice does not reopen a past_due row on its own; the subscription event does.
        deliver("invoice.paid", invoice(sub_id=sub_id, period_end=now + 90 * 86400), now + 42)
        assert row()["status"] == "past_due"
        deliver("customer.subscription.deleted", sub("canceled"), now + 50)
        assert row()["status"] == "canceled" and not grants()
        # An event for an old, ended subscription does not replace a newer active one.
        new_sub = subscription("active", sub_id=sub_id + "n", user_id=user_id, period_end=now + 30 * 86400)
        deliver("customer.subscription.created", new_sub, now + 60)
        deliver("customer.subscription.updated", sub("incomplete_expired"), now + 70)
        assert row()["status"] == "active" and grants()
        # Same second, delivered in reverse: created(incomplete) must not undo updated(active).
        third = sub_id + "x"
        deliver("customer.subscription.updated", subscription("active", sub_id=third, user_id=user_id,
                                                              period_end=now + 30 * 86400), now + 80)
        deliver("customer.subscription.created", subscription("incomplete", sub_id=third, user_id=user_id), now + 80)
        assert row()["status"] == "active" and grants()
        # ...but in the same second a cancellation still wins over active.
        deliver("customer.subscription.deleted", subscription("canceled", sub_id=third, user_id=user_id), now + 80)
        assert row()["status"] == "canceled"
        # Ids that belong to another user: acknowledged, nothing changes.
        other = str(uuid.uuid4())
        with psycopg.connect(PG_URL) as conn:
            conn.execute("INSERT INTO hybrid_users (id, email, password_hash, display_name) VALUES (%s, %s, 'x', 'T')",
                         (other, f"{other}@example.test"))
        try:
            result, _ = deliver("customer.subscription.created", subscription("active", sub_id=third, user_id=other), now + 90)
            assert result == "conflict" and subscriptions.load_subscription(other) is None
        finally:
            with psycopg.connect(PG_URL) as conn:
                conn.execute("DELETE FROM hybrid_users WHERE id = %s", (other,))
    finally:
        with psycopg.connect(PG_URL) as conn:
            conn.execute("DELETE FROM hybrid_users WHERE id = %s", (user_id,))
