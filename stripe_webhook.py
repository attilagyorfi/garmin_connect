"""Stripe webhook: keeps `hybrid_subscriptions` in sync with Stripe (Pro 3/5).

Handled events:
- `customer.subscription.created|updated|deleted|paused|resumed`: the subscription object is the source of truth
  (status, plan, trial end, period end). Trial expiry arrives here too: when a trial ends without payment Stripe
  moves the subscription to `paused` or `canceled`, and `has_pro` also stops a `trialing` row at its trial end.
- Renewal and failed payment: Stripe sends `customer.subscription.updated` with the new period end, or with
  `past_due` (which locks Pro until it is paid). Only these subscription events write the status.
- `invoice.paid` only moves the period end of an active subscription forward (never back, never the status), in case
  it arrives before the subscription event. `invoice.payment_failed` is logged and acknowledged: a failed plan-change
  invoice leaves the subscription active, so locking on it would shut out a paying user.

Every request must carry a valid `Stripe-Signature` (HMAC-SHA256 with `STRIPE_WEBHOOK_SECRET`, at most five minutes
old). Without the secret nothing is processed and Stripe gets 503, so it retries later.

Repeated delivery is safe: each event id is recorded in `hybrid_stripe_events` in the same transaction as the state
change, so a second delivery is acknowledged without touching anything. Out-of-order delivery is safe too: the row
remembers the `created` time of the last applied event, and an older event never overwrites a newer state.

After a new `invoice.paid` is stored, `szamlazz.issue_for_paid_invoice` issues the invoice (Pro 4/5). It runs after the
commit and any error there is only logged, so invoicing never makes the webhook fail or Stripe retry.

Schema changes are additive only: the new `hybrid_stripe_events` table and the new `stripe_event_created` column.
Live-mode events are ignored in this step, like live keys in Pro 2/5; going live is Pro 5/5.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import time
import uuid
from datetime import datetime, timezone
from typing import Any

from psycopg.errors import UniqueViolation

import szamlazz
from cloud_cache import SCHEMA_READY, connect
from subscriptions import ACCESS_STATUSES, PLANS, STATUSES, _initialize as _initialize_subscriptions

TOLERANCE_SECONDS = 300
SUBSCRIPTION_EVENTS = (
    "customer.subscription.created",
    "customer.subscription.updated",
    "customer.subscription.deleted",
    "customer.subscription.paused",
    "customer.subscription.resumed",
)
INVOICE_EVENTS = ("invoice.paid", "invoice.payment_failed")
# Stripe's `created` has one-second resolution and delivery order is not guaranteed. For two events of the same
# second the later stage of the lifecycle wins, so `created(incomplete)` never undoes `updated(active)`.
STATUS_RANK = {
    "incomplete": 0, "trialing": 1, "active": 2,
    "past_due": 3, "unpaid": 3, "paused": 3,
    "canceled": 4, "incomplete_expired": 4,
}


def _rank_sql(column: str) -> str:
    whens = " ".join(f"WHEN '{status}' THEN {rank}" for status, rank in STATUS_RANK.items())
    return f"(CASE {column} {whens} ELSE 0 END)"

log = logging.getLogger(__name__)


class WebhookError(RuntimeError):
    """Rejected request; the message is for logs and the HTTP answer, never contains payload data."""

    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.status = status


def webhook_secret() -> str:
    return os.getenv("STRIPE_WEBHOOK_SECRET", "").strip()


# --- signature --------------------------------------------------------------------------------------------------------

def verify_signature(payload: bytes, header: str | None, secret: str, now: float | None = None) -> None:
    """Stripe's scheme: `t=<unix>,v1=<hex hmac of "t.payload">`. Raises WebhookError when it does not match."""
    if not secret:
        raise WebhookError("webhook secret missing", 503)
    if not header:
        raise WebhookError("signature missing")
    timestamp, signatures = None, []
    for part in header.split(","):
        key, _, value = part.strip().partition("=")
        if key == "t":
            timestamp = value
        elif key == "v1" and value and value.isascii():
            signatures.append(value)
    if not timestamp or not timestamp.isdigit() or not signatures:
        raise WebhookError("signature malformed")
    now = time.time() if now is None else now
    if abs(now - int(timestamp)) > TOLERANCE_SECONDS:
        raise WebhookError("signature too old")
    expected = hmac.new(secret.encode("utf-8"), timestamp.encode("ascii") + b"." + payload, hashlib.sha256).hexdigest()
    if not any(hmac.compare_digest(expected, signature) for signature in signatures):
        raise WebhookError("signature mismatch")


# --- event parsing (pure) ---------------------------------------------------------------------------------------------

def _ts(value: Any) -> datetime | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 < value < 253402300799:
        return None
    return datetime.fromtimestamp(value, tz=timezone.utc)


def _id(value: Any, prefix: str) -> str | None:
    """Stripe ids may come expanded as objects; we only keep the id string."""
    if isinstance(value, dict):
        value = value.get("id")
    return value if isinstance(value, str) and value.startswith(prefix) else None


def _user_id(value: Any) -> str | None:
    try:
        return str(uuid.UUID(str(value))) if value else None
    except ValueError:
        return None


def _plan(subscription: dict[str, Any], items: list[Any]) -> str | None:
    metadata = subscription.get("metadata") or {}
    if metadata.get("plan") in PLANS:
        return metadata["plan"]
    price = (items[0].get("price") or {}) if items and isinstance(items[0], dict) else {}
    price_id = price.get("id") if isinstance(price, dict) else None
    for plan, env in (("monthly", "STRIPE_PRICE_MONTHLY"), ("yearly", "STRIPE_PRICE_YEARLY")):
        if price_id and price_id == os.getenv(env, "").strip():
            return plan
    return None


def subscription_state(subscription: dict[str, Any]) -> dict[str, Any] | None:
    """The row values a Stripe subscription object implies, or None if it cannot be applied."""
    status = subscription.get("status")
    subscription_id = _id(subscription.get("id"), "sub_")
    if status not in STATUSES or not subscription_id:
        return None
    items = ((subscription.get("items") or {}).get("data") or []) if isinstance(subscription.get("items"), dict) else []
    # Newer API versions moved the period end onto the subscription items.
    period_end = _ts(subscription.get("current_period_end"))
    if period_end is None and items and isinstance(items[0], dict):
        period_end = _ts(items[0].get("current_period_end"))
    return {
        "user_id": _user_id((subscription.get("metadata") or {}).get("user_id")),
        "plan": _plan(subscription, items),
        "status": status,
        "trial_ends_at": _ts(subscription.get("trial_end")),
        "current_period_ends_at": period_end,
        "stripe_customer_id": _id(subscription.get("customer"), "cus_"),
        "stripe_subscription_id": subscription_id,
    }


def invoice_state(invoice: dict[str, Any]) -> dict[str, Any] | None:
    """Subscription id and the period end an invoice covers, or None for invoices outside a subscription."""
    subscription_id = _id(invoice.get("subscription"), "sub_")
    if subscription_id is None:
        details = ((invoice.get("parent") or {}).get("subscription_details") or {})
        subscription_id = _id(details.get("subscription"), "sub_")
    if subscription_id is None:
        return None
    lines = (invoice.get("lines") or {}).get("data") or []
    ends = [_ts((line.get("period") or {}).get("end")) for line in lines if isinstance(line, dict)]
    ends = [end for end in ends if end is not None]
    amount_paid = invoice.get("amount_paid")
    return {
        "stripe_subscription_id": subscription_id,
        "period_end": max(ends) if ends else None,
        "amount_paid": amount_paid if isinstance(amount_paid, int) else 0,
    }


# --- database ---------------------------------------------------------------------------------------------------------

def _initialize(db: Any) -> None:
    _initialize_subscriptions(db)
    if "stripe_webhook" in SCHEMA_READY:
        return
    db.execute("SELECT pg_advisory_xact_lock(hashtext('schema:hybrid_stripe_events'))")
    # Additive only: a new table and a new nullable column.
    db.execute("""
        CREATE TABLE IF NOT EXISTS hybrid_stripe_events (
            event_id TEXT PRIMARY KEY,
            event_type TEXT NOT NULL,
            received_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        )
    """)
    # Check the catalog first so a warm schema never takes the ALTER TABLE lock.
    exists = db.execute(
        """SELECT 1 FROM information_schema.columns
           WHERE table_name = 'hybrid_subscriptions' AND column_name = 'stripe_event_created'""",
    ).fetchone()
    if not exists:
        db.execute("ALTER TABLE hybrid_subscriptions ADD COLUMN IF NOT EXISTS stripe_event_created TIMESTAMPTZ")
    db.commit()
    SCHEMA_READY.add("stripe_webhook")


# Applies a subscription snapshot. An older event never overwrites a newer one, and an event about a different,
# non-active subscription never replaces the one the user has now.
_UPSERT_SUBSCRIPTION = """
    INSERT INTO hybrid_subscriptions AS s (user_id, plan, status, trial_ends_at, current_period_ends_at,
        stripe_customer_id, stripe_subscription_id, stripe_event_created)
    SELECT u.id, %(plan)s, %(status)s, %(trial_ends_at)s, %(current_period_ends_at)s,
        %(stripe_customer_id)s, %(stripe_subscription_id)s, %(event_created)s
    FROM hybrid_users u WHERE u.id = %(user_id)s
    ON CONFLICT (user_id) DO UPDATE SET
        plan = COALESCE(EXCLUDED.plan, s.plan),
        status = EXCLUDED.status,
        trial_ends_at = EXCLUDED.trial_ends_at,
        current_period_ends_at = EXCLUDED.current_period_ends_at,
        stripe_customer_id = COALESCE(EXCLUDED.stripe_customer_id, s.stripe_customer_id),
        stripe_subscription_id = EXCLUDED.stripe_subscription_id,
        stripe_event_created = EXCLUDED.stripe_event_created,
        updated_at = NOW()
    WHERE (s.stripe_event_created IS NULL OR s.stripe_event_created < EXCLUDED.stripe_event_created
           OR (s.stripe_event_created = EXCLUDED.stripe_event_created
               AND """ + _rank_sql("EXCLUDED.status") + " >= " + _rank_sql("s.status") + """))
      AND (s.stripe_subscription_id IS NULL OR s.stripe_subscription_id = EXCLUDED.stripe_subscription_id
           OR EXCLUDED.status = ANY(%(access_statuses)s))
"""

# Monotonic: only extends the period of a subscription that is already active; status and ordering stay untouched.
_INVOICE_PAID = """
    UPDATE hybrid_subscriptions SET
        current_period_ends_at = GREATEST(COALESCE(current_period_ends_at, %(period_end)s), %(period_end)s),
        updated_at = NOW()
    WHERE stripe_subscription_id = %(stripe_subscription_id)s
      AND status = 'active'
"""


def _apply(db: Any, event: dict[str, Any]) -> str:
    kind = event["type"]
    obj = event["data"]["object"]
    created = _ts(event.get("created"))
    if kind in SUBSCRIPTION_EVENTS:
        state = subscription_state(obj)
        if state is None:
            return "ignored"
        if state["user_id"] is None:
            # Fall back to the row that already holds this subscription or customer.
            row = db.execute(
                """SELECT user_id FROM hybrid_subscriptions WHERE stripe_subscription_id = %s OR stripe_customer_id = %s
                   ORDER BY (stripe_subscription_id = %s) DESC NULLS LAST LIMIT 1""",
                (state["stripe_subscription_id"], state["stripe_customer_id"], state["stripe_subscription_id"]),
            ).fetchone()
            if not row:
                log.warning("stripe_webhook unknown_user type=%s", kind)
                return "ignored"
            state["user_id"] = str(row[0])
        db.execute(_UPSERT_SUBSCRIPTION, {**state, "event_created": created, "access_statuses": list(ACCESS_STATUSES)})
        return "applied"
    if kind in INVOICE_EVENTS:
        state = invoice_state(obj)
        if state is None:
            return "ignored"
        if kind == "invoice.payment_failed":
            # The status change, if any, comes with customer.subscription.updated.
            log.info("stripe_webhook payment_failed_seen")
            return "ignored"
        # A zero invoice (trial start) says nothing about payment; the subscription event carries that state.
        if state["amount_paid"] <= 0 or state["period_end"] is None:
            return "ignored"
        db.execute(_INVOICE_PAID, state)
        return "applied"
    return "ignored"


def handle_event(payload: bytes, signature_header: str | None, now: float | None = None) -> str:
    """Verify, deduplicate and apply one delivery. Returns applied, duplicate, ignored or conflict; raises WebhookError."""
    verify_signature(payload, signature_header, webhook_secret(), now)
    try:
        event = json.loads(payload.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise WebhookError("payload not json") from None
    if not isinstance(event, dict) or not isinstance(event.get("id"), str) or not isinstance(event.get("type"), str):
        raise WebhookError("payload not an event")
    if not isinstance((event.get("data") or {}).get("object"), dict):
        raise WebhookError("payload not an event")
    if _ts(event.get("created")) is None:
        raise WebhookError("payload without created time")
    if event.get("livemode") is True:
        log.warning("stripe_webhook live_event_ignored type=%s", event["type"])
        return "ignored"
    if event["type"] not in SUBSCRIPTION_EVENTS + INVOICE_EVENTS:
        return "ignored"
    db = connect()
    try:
        _initialize(db)
        inserted = db.execute(
            "INSERT INTO hybrid_stripe_events (event_id, event_type) VALUES (%s, %s) ON CONFLICT DO NOTHING RETURNING event_id",
            (event["id"], event["type"]),
        ).fetchone()
        if not inserted:
            db.rollback()
            return "duplicate"
        try:
            result = _apply(db, event)
        except UniqueViolation:
            # The Stripe ids already belong to another user's row. Retrying cannot fix that, so record the event
            # as seen, leave every row untouched and acknowledge it.
            db.rollback()
            db.execute("INSERT INTO hybrid_stripe_events (event_id, event_type) VALUES (%s, %s) ON CONFLICT DO NOTHING",
                       (event["id"], event["type"]))
            result = "conflict"
            log.warning("stripe_webhook id_conflict type=%s", event["type"])
        # The event id and the state change commit together: if applying fails, Stripe's retry is processed again.
        db.commit()
        log.info("stripe_webhook %s type=%s", result, event["type"])
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
    if event["type"] == "invoice.paid":
        _issue_invoice(event["data"]["object"])
    return result


def _issue_invoice(invoice: dict[str, Any]) -> None:
    """Pro 4/5: the payment is already stored; an invoicing problem is logged, never raised."""
    try:
        szamlazz.issue_for_paid_invoice(invoice)
    except Exception as exc:
        log.error("szamlazz error type=%s", type(exc).__name__)
