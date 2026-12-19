import importlib.util
import json
import urllib.error
from io import BytesIO
from pathlib import Path

import pytest

import billing
import subscriptions

USER = {"id": "11111111-1111-1111-1111-111111111111", "email": "teszt@example.test"}
BASE = "https://app.example.test"


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for name in ("PRO_ENABLED", "STRIPE_SECRET_KEY", "STRIPE_PRICE_MONTHLY", "STRIPE_PRICE_YEARLY"):
        monkeypatch.delenv(name, raising=False)
    # No test may reach Stripe or the database unless it says so.
    monkeypatch.setattr(billing, "stripe_post", lambda *a, **k: pytest.fail("valódi Stripe-hívás"))
    monkeypatch.setattr(billing, "connect", lambda: pytest.fail("adatbázis-olvasás"))


@pytest.fixture
def configured(monkeypatch):
    monkeypatch.setenv("PRO_ENABLED", "1")
    monkeypatch.setenv("STRIPE_SECRET_KEY", "sk_test_dummy")
    monkeypatch.setenv("STRIPE_PRICE_MONTHLY", "price_month")
    monkeypatch.setenv("STRIPE_PRICE_YEARLY", "price_year")


class FakeStripe:
    def __init__(self, answer=None):
        self.calls, self.answer = [], answer or {"url": "https://checkout.stripe.com/c/pay/cs_test_1"}

    def __call__(self, path, fields):
        self.calls.append((path, dict(fields)))
        return self.answer


# --- configuration ---------------------------------------------------------------------------------------------------

def test_not_configured_without_keys():
    assert billing.stripe_configured() is False


@pytest.mark.parametrize("key", ["sk_live_real", "pk_test_public", "whatever"])
def test_only_test_mode_secret_keys_count(monkeypatch, configured, key):
    monkeypatch.setenv("STRIPE_SECRET_KEY", key)
    assert billing.stripe_configured() is False


def test_missing_price_means_not_configured(monkeypatch, configured):
    monkeypatch.delenv("STRIPE_PRICE_YEARLY")
    assert billing.stripe_configured() is False


def test_configured_with_test_key_and_prices(configured):
    assert billing.stripe_configured() is True
    assert billing.checkout_available() is True


def test_switch_off_hides_payment_even_with_keys(monkeypatch, configured):
    monkeypatch.delenv("PRO_ENABLED")
    assert billing.checkout_available() is False
    assert billing.billing_status(USER) == {"enabled": False, "available": False}


def test_status_without_keys_reads_nothing(monkeypatch):
    monkeypatch.setenv("PRO_ENABLED", "1")
    status = billing.billing_status(USER)
    assert status["enabled"] is True and status["available"] is False
    assert status["subscribed"] is False and status["canManage"] is False and status["paymentIssue"] is False


def test_status_with_subscription(monkeypatch, configured):
    monkeypatch.setattr(billing, "load_billing_record", lambda user_id: {
        "status": "active", "stripe_customer_id": "cus_1", "stripe_subscription_id": "sub_1"})
    status = billing.billing_status(USER)
    assert status == {"enabled": True, "available": True, "prices": {"monthly": 2990, "yearly": 29900},
                      "subscribed": True, "canManage": True, "paymentIssue": False}


# --- checkout and portal ---------------------------------------------------------------------------------------------

def test_checkout_unavailable_without_keys(monkeypatch):
    monkeypatch.setenv("PRO_ENABLED", "1")
    with pytest.raises(billing.BillingError) as error:
        billing.create_checkout_url(USER, "monthly", BASE)
    assert error.value.status == 404 and error.value.code == "billing_unavailable"


@pytest.mark.parametrize("plan, price", [("monthly", "price_month"), ("yearly", "price_year")])
def test_checkout_sends_plan_and_user_link(monkeypatch, configured, plan, price):
    fake = FakeStripe()
    monkeypatch.setattr(billing, "stripe_post", fake)
    monkeypatch.setattr(billing, "load_billing_record", lambda user_id: None)
    assert billing.create_checkout_url(USER, plan, BASE) == "https://checkout.stripe.com/c/pay/cs_test_1"
    path, fields = fake.calls[0]
    assert path == "/checkout/sessions"
    assert fields["mode"] == "subscription"
    assert fields["line_items[0][price]"] == price and fields["line_items[0][quantity]"] == "1"
    # The webhook (Pro 3/5) links the payment to the user through these.
    assert fields["client_reference_id"] == USER["id"]
    assert fields["metadata[user_id]"] == USER["id"] and fields["subscription_data[metadata][user_id]"] == USER["id"]
    assert fields["subscription_data[metadata][plan]"] == plan
    assert fields["customer_email"] == USER["email"] and "customer" not in fields
    assert fields["success_url"] == f"{BASE}/?pro=success" and fields["cancel_url"] == f"{BASE}/?pro=cancel"
    assert fields["locale"] == "hu"
    # The Számlázz.hu invoice (Pro 4/5) needs a name and an address.
    assert fields["billing_address_collection"] == "required"


def test_checkout_reuses_existing_customer(monkeypatch, configured):
    fake = FakeStripe()
    monkeypatch.setattr(billing, "stripe_post", fake)
    monkeypatch.setattr(billing, "load_billing_record", lambda user_id: {
        "status": "canceled", "stripe_customer_id": "cus_9", "stripe_subscription_id": "sub_old"})
    billing.create_checkout_url(USER, "yearly", BASE)
    fields = fake.calls[0][1]
    assert fields["customer"] == "cus_9" and "customer_email" not in fields
    assert fields["customer_update[name]"] == "auto" and fields["customer_update[address]"] == "auto"


def test_checkout_rejects_unknown_plan(monkeypatch, configured):
    with pytest.raises(billing.BillingError) as error:
        billing.create_checkout_url(USER, "lifetime", BASE)
    assert error.value.status == 400


@pytest.mark.parametrize("status", ["active", "past_due"])
def test_no_second_subscription(monkeypatch, configured, status):
    monkeypatch.setattr(billing, "load_billing_record", lambda user_id: {
        "status": status, "stripe_customer_id": "cus_1", "stripe_subscription_id": "sub_1"})
    with pytest.raises(billing.BillingError) as error:
        billing.create_checkout_url(USER, "monthly", BASE)
    assert error.value.status == 409 and error.value.code == "already_subscribed"


def test_checkout_rejects_non_https_session_url(monkeypatch, configured):
    monkeypatch.setattr(billing, "stripe_post", FakeStripe({"url": "javascript:alert(1)"}))
    monkeypatch.setattr(billing, "load_billing_record", lambda user_id: None)
    with pytest.raises(billing.BillingError) as error:
        billing.create_checkout_url(USER, "monthly", BASE)
    assert error.value.status == 502


def test_portal_needs_a_customer(monkeypatch, configured):
    monkeypatch.setattr(billing, "load_billing_record", lambda user_id: None)
    with pytest.raises(billing.BillingError) as error:
        billing.create_portal_url(USER, BASE)
    assert error.value.status == 409 and error.value.code == "no_customer"


def test_portal_opens_for_customer(monkeypatch, configured):
    fake = FakeStripe({"url": "https://billing.stripe.com/p/session/test_1"})
    monkeypatch.setattr(billing, "stripe_post", fake)
    monkeypatch.setattr(billing, "load_billing_record", lambda user_id: {
        "status": "active", "stripe_customer_id": "cus_1", "stripe_subscription_id": "sub_1"})
    assert billing.create_portal_url(USER, BASE) == "https://billing.stripe.com/p/session/test_1"
    assert fake.calls == [("/billing_portal/sessions", {"customer": "cus_1", "return_url": f"{BASE}/"})]


# --- HTTP layer to Stripe --------------------------------------------------------------------------------------------

class _Response:
    def __init__(self, body):
        self.body = body

    def read(self):
        return self.body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def test_default_post_sends_form_with_bearer_key(monkeypatch, configured):
    seen = {}

    def fake_urlopen(request, timeout):
        seen.update(url=request.full_url, data=request.data, auth=request.get_header("Authorization"), timeout=timeout)
        return _Response(b'{"url": "https://checkout.stripe.com/x"}')

    monkeypatch.setattr(billing.urllib.request, "urlopen", fake_urlopen)
    assert billing._default_post("/checkout/sessions", [("mode", "subscription")]) == {"url": "https://checkout.stripe.com/x"}
    assert seen["url"] == "https://api.stripe.com/v1/checkout/sessions"
    assert seen["data"] == b"mode=subscription"
    assert seen["auth"] == "Bearer sk_test_dummy"
    assert seen["timeout"] == billing.TIMEOUT_SECONDS


def test_default_post_hides_stripe_errors(monkeypatch, configured, caplog):
    def failing(request, timeout):
        raise urllib.error.HTTPError(request.full_url, 400, "Bad", {}, BytesIO(b'{"error": {"type": "invalid_request_error", "message": "secret detail"}}'))

    monkeypatch.setattr(billing.urllib.request, "urlopen", failing)
    with pytest.raises(billing.BillingError) as error:
        billing._default_post("/checkout/sessions", [])
    assert error.value.status == 502
    assert "invalid_request_error" in caplog.text and "secret detail" not in caplog.text and "sk_test" not in caplog.text


def test_default_post_network_failure(monkeypatch, configured):
    monkeypatch.setattr(billing.urllib.request, "urlopen", lambda *a, **k: (_ for _ in ()).throw(urllib.error.URLError("down")))
    with pytest.raises(billing.BillingError):
        billing._default_post("/checkout/sessions", [])


def test_load_billing_record_reads_only(monkeypatch):
    class Db:
        def __init__(self):
            self.sql, self.closed = [], False

        def execute(self, sql, params=None):
            self.sql.append((sql, params))
            return self

        def fetchone(self):
            return ("active", "cus_1", "sub_1")

        def close(self):
            self.closed = True

    db = Db()
    monkeypatch.setattr(subscriptions, "SCHEMA_READY", {"subscriptions"})
    monkeypatch.setattr(billing, "connect", lambda: db)
    assert billing.load_billing_record(USER["id"]) == {
        "status": "active", "stripe_customer_id": "cus_1", "stripe_subscription_id": "sub_1"}
    assert all(sql.lstrip().upper().startswith("SELECT") for sql, _ in db.sql)
    assert db.sql[-1][1] == (USER["id"],)
    assert db.closed


# --- endpoint --------------------------------------------------------------------------------------------------------

def _endpoint():
    spec = importlib.util.spec_from_file_location("billing_endpoint", Path(__file__).parents[1] / "api" / "billing.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Recorder:
    def __init__(self):
        self.status, self.chunks = None, []

    def write(self, data):
        self.chunks.append(data)

    def body(self):
        return json.loads(b"".join(self.chunks).decode("utf-8"))


def _call(module, method, payload=None, user=USER):
    raw = json.dumps(payload).encode("utf-8") if payload is not None else b""
    recorder = Recorder()
    handler = object.__new__(module.handler)
    handler.headers = {"Content-Length": str(len(raw))}
    handler.rfile, handler.wfile = BytesIO(raw), recorder
    handler.send_response = lambda status: setattr(recorder, "status", status)
    handler.send_header = lambda key, value: None
    handler.end_headers = lambda: None
    module.current_user = lambda headers: user
    module._public_base_url = lambda headers: BASE
    getattr(handler, method)()
    return recorder


def test_endpoint_requires_login():
    module = _endpoint()
    assert _call(module, "do_GET", user=None).status == 401
    assert _call(module, "do_POST", {"action": "checkout", "plan": "monthly"}, user=None).status == 401


def test_endpoint_status_with_switch_off():
    recorder = _call(_endpoint(), "do_GET")
    assert recorder.status == 200 and recorder.body() == {"enabled": False, "available": False}


def test_endpoint_checkout_returns_url(monkeypatch, configured):
    monkeypatch.setattr(billing, "stripe_post", FakeStripe())
    monkeypatch.setattr(billing, "load_billing_record", lambda user_id: None)
    module = _endpoint()
    module.create_checkout_url = billing.create_checkout_url
    recorder = _call(module, "do_POST", {"action": "checkout", "plan": "yearly"})
    assert recorder.status == 200 and recorder.body() == {"url": "https://checkout.stripe.com/c/pay/cs_test_1"}


def test_endpoint_checkout_unavailable_without_keys(monkeypatch):
    monkeypatch.setenv("PRO_ENABLED", "1")
    recorder = _call(_endpoint(), "do_POST", {"action": "checkout", "plan": "monthly"})
    assert recorder.status == 404 and recorder.body()["code"] == "billing_unavailable"


@pytest.mark.parametrize("payload", [{"action": "refund"}, ["checkout"], {"action": "checkout", "plan": "x"}])
def test_endpoint_rejects_bad_requests(configured, payload):
    assert _call(_endpoint(), "do_POST", payload).status == 400


def test_status_flags_failed_payment(monkeypatch, configured):
    monkeypatch.setattr(billing, "load_billing_record", lambda user_id: {
        "status": "past_due", "stripe_customer_id": "cus_1", "stripe_subscription_id": "sub_1"})
    assert billing.billing_status(USER)["paymentIssue"] is True
