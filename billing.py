"""Stripe Checkout and customer portal in test mode (Pro 2/5).

Two calls to Stripe's REST API, made with the standard library so no new dependency is needed:
- a Checkout Session for a monthly or yearly subscription, and
- a customer portal session for someone who already pays.

Nothing here writes the database: the subscription row is filled by the webhook (Pro 3/5), which links the Stripe
customer to our user through `client_reference_id` and the `user_id` metadata set below.

Keys come from the environment. While they are missing, or while they are not test-mode keys, `stripe_configured()`
is False, the payment button is not shown and the endpoints answer "not available"; nothing else changes. Live keys
are refused on purpose in this step: going live is Pro 5/5.
"""
from __future__ import annotations

import json
import logging
import os
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable

from cloud_cache import connect
from subscriptions import PLANS, _initialize, pro_enabled

STRIPE_API = "https://api.stripe.com/v1"
TIMEOUT_SECONDS = 15
# Gross prices shown on the pricing card (Attila's decision, 2026-12-19). The charged amount comes from the Stripe Price.
PRICES_HUF = {"monthly": 2990, "yearly": 29900}
PRICE_ENV = {"monthly": "STRIPE_PRICE_MONTHLY", "yearly": "STRIPE_PRICE_YEARLY"}
# A subscription in these states is managed in the portal, not bought again.
MANAGED_STATUSES = ("active", "past_due", "unpaid", "paused")

log = logging.getLogger(__name__)


class BillingError(RuntimeError):
    """A user-facing Hungarian message and an HTTP status."""

    def __init__(self, message: str, status: int = 400, code: str = "") -> None:
        super().__init__(message)
        self.status, self.code = status, code


def _secret_key() -> str:
    return os.getenv("STRIPE_SECRET_KEY", "").strip()


def _price_id(plan: str) -> str:
    return os.getenv(PRICE_ENV[plan], "").strip()


def stripe_configured() -> bool:
    """True only with a test-mode secret key and both price IDs. A live key counts as not configured in this step."""
    key = _secret_key()
    if not key:
        return False
    if not key.startswith(("sk_test_", "rk_test_")):
        log.warning("STRIPE_SECRET_KEY is not a test-mode key; payment stays off until Pro 5/5.")
        return False
    return all(_price_id(plan).startswith("price_") for plan in PLANS)


def checkout_available() -> bool:
    return pro_enabled() and stripe_configured()


def load_billing_record(user_id: str) -> dict[str, Any] | None:
    db = connect()
    try:
        _initialize(db)
        row = db.execute(
            "SELECT status, stripe_customer_id, stripe_subscription_id FROM hybrid_subscriptions WHERE user_id = %s",
            (str(user_id),),
        ).fetchone()
        if not row:
            return None
        return {"status": row[0], "stripe_customer_id": row[1], "stripe_subscription_id": row[2]}
    finally:
        db.close()


def _default_post(path: str, fields: list[tuple[str, str]]) -> dict[str, Any]:
    request = urllib.request.Request(
        f"{STRIPE_API}{path}",
        data=urllib.parse.urlencode(fields).encode("ascii"),
        method="POST",
        headers={
            "Authorization": f"Bearer {_secret_key()}",
            "Content-Type": "application/x-www-form-urlencoded",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:  # noqa: S310 - fixed https host
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        # Log Stripe's error type only; the body may echo request data.
        try:
            kind = json.loads(exc.read().decode("utf-8")).get("error", {}).get("type", "")
        except Exception:
            kind = ""
        log.error("Stripe request failed: %s %s %s", path, exc.code, kind)
        raise BillingError("A fizetési oldal most nem érhető el. Próbáld újra pár perc múlva.", 502) from None
    except (urllib.error.URLError, TimeoutError, ValueError):
        log.error("Stripe request failed: %s unreachable", path)
        raise BillingError("A fizetési oldal most nem érhető el. Próbáld újra pár perc múlva.", 502) from None


# Replaced in tests, so no real Stripe call is ever made there.
stripe_post: Callable[..., dict[str, Any]] = _default_post


def _require_available() -> None:
    if not checkout_available():
        raise BillingError("Az előfizetés most nem érhető el.", 404, "billing_unavailable")


def _session_url(session: dict[str, Any]) -> str:
    url = str(session.get("url") or "")
    if not url.startswith("https://"):
        log.error("Stripe answered without a usable session URL.")
        raise BillingError("A fizetési oldal most nem érhető el. Próbáld újra pár perc múlva.", 502)
    return url


def create_checkout_url(user: dict[str, Any], plan: str, base_url: str) -> str:
    """Start a Stripe Checkout for the chosen plan; returns the hosted page's URL."""
    _require_available()
    if plan not in PLANS:
        raise BillingError("Válassz havi vagy éves csomagot.")
    user_id = str(user["id"])
    record = load_billing_record(user_id) or {}
    if record.get("stripe_subscription_id") and record.get("status") in MANAGED_STATUSES:
        raise BillingError("Már van előfizetésed. Az Előfizetés kezelése gombbal módosíthatod.", 409, "already_subscribed")
    fields = [
        ("mode", "subscription"),
        ("line_items[0][price]", _price_id(plan)),
        ("line_items[0][quantity]", "1"),
        ("client_reference_id", user_id),
        ("metadata[user_id]", user_id),
        ("metadata[plan]", plan),
        ("subscription_data[metadata][user_id]", user_id),
        ("subscription_data[metadata][plan]", plan),
        ("locale", "hu"),
        # The Számlázz.hu invoice (Pro 4/5) needs the buyer's name and address.
        ("billing_address_collection", "required"),
        ("success_url", f"{base_url}/?pro=success"),
        ("cancel_url", f"{base_url}/?pro=cancel"),
    ]
    if record.get("stripe_customer_id"):
        fields.append(("customer", record["stripe_customer_id"]))
        # Keep the name and address on the customer current, so the next invoice uses them.
        fields += [("customer_update[name]", "auto"), ("customer_update[address]", "auto")]
    elif user.get("email"):
        fields.append(("customer_email", str(user["email"])))
    return _session_url(stripe_post("/checkout/sessions", fields))


def create_portal_url(user: dict[str, Any], base_url: str) -> str:
    """Open the Stripe customer portal for someone who already has a Stripe customer."""
    _require_available()
    record = load_billing_record(str(user["id"])) or {}
    customer = record.get("stripe_customer_id")
    if not customer:
        raise BillingError("Még nincs előfizetésed, amit kezelni lehetne.", 409, "no_customer")
    return _session_url(stripe_post("/billing_portal/sessions", [("customer", customer), ("return_url", f"{base_url}/")]))


def billing_status(user: dict[str, Any]) -> dict[str, Any]:
    """What the pricing card needs. With PRO_ENABLED off it reads nothing and says so."""
    if not pro_enabled():
        return {"enabled": False, "available": False}
    available = stripe_configured()
    record = load_billing_record(str(user["id"])) if available else None
    record = record or {}
    return {
        "enabled": True,
        "available": available,
        "prices": PRICES_HUF,
        "subscribed": bool(record.get("stripe_subscription_id") and record.get("status") in MANAGED_STATUSES),
        "canManage": bool(record.get("stripe_customer_id")),
        "paymentIssue": record.get("status") in ("past_due", "unpaid"),
    }
