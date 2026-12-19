"""Pro subscription state and the `has_pro` check (Pro 1/5).

Everything sits behind the `PRO_ENABLED` switch, which is off unless the environment says otherwise. While it is off,
`has_pro` answers True for everyone without touching the database, so the app works exactly as before the Pro
package existed. Payment (Stripe Checkout, webhooks) comes in later steps; this module only stores and reads state.

The table is additive: a new `hybrid_subscriptions` table, nothing in existing tables changes.
"""
from __future__ import annotations

import os
from datetime import datetime, timezone
from typing import Any

from cloud_cache import SCHEMA_READY, connect

PLANS = ("monthly", "yearly")
# Stripe subscription statuses we store. Only ACCESS_STATUSES unlock Pro, and only until their end date.
STATUSES = ("trialing", "active", "past_due", "canceled", "incomplete", "incomplete_expired", "unpaid", "paused")
ACCESS_STATUSES = ("trialing", "active")
# Pro features, as the API and the frontend name them. Everything else stays free.
PRO_FEATURES = ("assistant", "event_plans", "benchmarks", "weekly_report")
LOCKED_MESSAGE = "Ez a Pro csomag része. Előfizetéssel eléred. Az adataid közben is megmaradnak."


def pro_enabled() -> bool:
    """The PRO_ENABLED switch. Anything but an explicit yes keeps Pro off, so a typo never locks people out."""
    return os.getenv("PRO_ENABLED", "").strip().lower() in {"1", "true", "yes", "on"}


def _initialize(db: Any) -> None:
    if "subscriptions" in SCHEMA_READY:
        return
    # Concurrent first requests would race on CREATE TABLE IF NOT EXISTS; serialize the DDL.
    db.execute("SELECT pg_advisory_xact_lock(hashtext('schema:hybrid_subscriptions'))")
    db.execute(f"""
        CREATE TABLE IF NOT EXISTS hybrid_subscriptions (
            user_id UUID PRIMARY KEY REFERENCES hybrid_users(id) ON DELETE CASCADE,
            plan TEXT CHECK (plan IN ({", ".join(f"'{plan}'" for plan in PLANS)})),
            status TEXT NOT NULL CHECK (status IN ({", ".join(f"'{status}'" for status in STATUSES)})),
            trial_ends_at TIMESTAMPTZ,
            current_period_ends_at TIMESTAMPTZ,
            stripe_customer_id TEXT UNIQUE,
            stripe_subscription_id TEXT UNIQUE,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        )
    """)
    db.commit()
    SCHEMA_READY.add("subscriptions")


def _aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def subscription_grants_pro(row: dict[str, Any] | None, now: datetime | None = None) -> bool:
    """Pure rule: a trial counts until trial_ends_at, a paid plan until current_period_ends_at.

    A missing end date never grants open-ended access: the webhook (Pro 3/5) always writes one.
    """
    if not row or row.get("status") not in ACCESS_STATUSES:
        return False
    now = _aware(now) or datetime.now(timezone.utc)
    ends_at = _aware(row.get("trial_ends_at") if row["status"] == "trialing" else row.get("current_period_ends_at"))
    return ends_at is not None and ends_at > now


def load_subscription(user_id: str) -> dict[str, Any] | None:
    db = connect()
    try:
        _initialize(db)
        row = db.execute(
            """SELECT plan, status, trial_ends_at, current_period_ends_at
               FROM hybrid_subscriptions WHERE user_id = %s""",
            (str(user_id),),
        ).fetchone()
        if not row:
            return None
        return {"plan": row[0], "status": row[1], "trial_ends_at": row[2], "current_period_ends_at": row[3]}
    finally:
        db.close()


def has_pro(user: dict[str, Any] | None, now: datetime | None = None) -> bool:
    """True if the user may use Pro features. With PRO_ENABLED off this is always True and reads nothing."""
    if not pro_enabled():
        return True
    if not user or not user.get("id"):
        return False
    return subscription_grants_pro(load_subscription(user["id"]), now)


def pro_status(user: dict[str, Any] | None) -> dict[str, Any]:
    """What the frontend needs: is the switch on, does this user have Pro, which features are locked."""
    enabled = pro_enabled()
    active = has_pro(user)
    return {"enabled": enabled, "active": active, "locked": [] if active else list(PRO_FEATURES)}
