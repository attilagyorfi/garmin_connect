"""Automatic invoice for every paid Stripe invoice through the Számlázz.hu Számla Agent API (Pro 4/5).

The Stripe webhook calls `issue_for_paid_invoice` after it has stored an `invoice.paid` event. The invoice is a
paid (`fizetve`) e-invoice in HUF; Számlázz.hu numbers it, reports it to NAV and e-mails it to the buyer.

One payment, one invoice: the Stripe invoice id is claimed in `hybrid_invoices` (primary key) before Számlázz.hu is
called, so a repeated or parallel delivery never issues a second invoice. A failed or timed-out call is never retried
automatically, because Számlázz.hu may have issued the invoice anyway; the row stays `failed` or `pending` and the
log says so, for a manual check. The table holds no personal data, only ids, status and the invoice number.

Without `SZAMLAZZ_AGENT_KEY` nothing is issued, nothing is written and a log line says so; the payment itself is
never affected. The call uses the standard library, no new dependency. Schema change is additive: one new table.
"""
from __future__ import annotations

import logging
import os
import re
import urllib.error
import urllib.request
import uuid
import xml.etree.ElementTree as ET
from datetime import date, datetime, timezone
from typing import Any, Callable

from cloud_cache import SCHEMA_READY, connect

SZAMLAZZ_URL = "https://www.szamlazz.hu/szamla/"
TIMEOUT_SECONDS = 15
NAMESPACE = "http://www.szamlazz.hu/xmlszamla"
SCHEMA_LOCATION = f"{NAMESPACE} https://www.szamlazz.hu/szamla/docs/xsds/agent/xmlszamla.xsd"
ITEM_NAME = "Hybrid Athlete Pro előfizetés"
# Percent rates are computed from the gross price; the text codes (e.g. AAM: alanyi adómentes) mean no VAT.
VAT_PERCENTS = ("27", "18", "5", "0")
VAT_EXEMPT_CODES = ("AAM", "TAM")
DEFAULT_VAT = "27"
STATUSES = ("pending", "issued", "failed")

log = logging.getLogger(__name__)

try:
    from zoneinfo import ZoneInfo

    BUDAPEST = ZoneInfo("Europe/Budapest")
except Exception:  # pragma: no cover - only without a tz database
    BUDAPEST = timezone.utc


def agent_key() -> str:
    return os.getenv("SZAMLAZZ_AGENT_KEY", "").strip()


def vat_setting() -> str | None:
    """`SZAMLAZZ_AFAKULCS`, 27 by default. An unknown value returns None, so no invoice goes out with a wrong rate."""
    value = os.getenv("SZAMLAZZ_AFAKULCS", "").strip().upper() or DEFAULT_VAT
    return value if value in VAT_PERCENTS + VAT_EXEMPT_CODES else None


# --- pure parts -------------------------------------------------------------------------------------------------------

def _day(value: Any) -> date | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 < value < 253402300799:
        return None
    return datetime.fromtimestamp(value, tz=timezone.utc).astimezone(BUDAPEST).date()


def _text(value: Any, limit: int = 200) -> str:
    return " ".join(str(value).split())[:limit] if isinstance(value, str) else ""


def split_gross(gross: int, vat: str) -> tuple[int, int]:
    """Net and VAT amount of a gross HUF price. The two always add up to the gross."""
    if vat in VAT_EXEMPT_CODES:
        return gross, 0
    rate = int(vat)
    net = (gross * 100 * 2 + (100 + rate)) // (2 * (100 + rate))  # round half up, integers only
    return net, gross - net


def invoice_data(invoice: dict[str, Any]) -> dict[str, Any] | None:
    """What the Számlázz.hu invoice needs from a paid Stripe invoice, or None if it is not a payment to invoice.

    Raises ValueError("missing_buyer_data") for a real payment without a usable name and address.
    """
    invoice_id = invoice.get("id")
    amount = invoice.get("amount_paid")
    if not isinstance(invoice_id, str) or not invoice_id.startswith("in_"):
        return None
    if isinstance(amount, bool) or not isinstance(amount, int) or amount <= 0:
        return None  # a zero invoice (trial start) is not a payment
    if str(invoice.get("currency") or "").lower() != "huf":
        log.warning("szamlazz unsupported_currency")
        return None
    # Stripe expresses HUF with two decimals (2 990 Ft = 299000); the invoice is in whole forints.
    gross = (amount + 50) // 100
    paid_at = _day((invoice.get("status_transitions") or {}).get("paid_at")) or _day(invoice.get("created"))
    address = invoice.get("customer_address") if isinstance(invoice.get("customer_address"), dict) else {}
    street = ", ".join(part for part in (_text(address.get("line1")), _text(address.get("line2"))) if part)
    buyer = {
        "name": _text(invoice.get("customer_name")),
        "country": _text(address.get("country"), 2).upper(),
        "postal_code": _text(address.get("postal_code"), 20),
        "city": _text(address.get("city"), 100),
        "street": street[:200],
        "email": _text(invoice.get("customer_email"), 200),
    }
    if not all(buyer[key] for key in ("name", "postal_code", "city", "street")):
        raise ValueError("missing_buyer_data")
    lines = (invoice.get("lines") or {}).get("data") or []
    periods = [line.get("period") or {} for line in lines if isinstance(line, dict)]
    starts = [day for day in (_day(period.get("start")) for period in periods) if day]
    ends = [day for day in (_day(period.get("end")) for period in periods) if day]
    return {
        "stripe_invoice_id": invoice_id,
        "gross": gross,
        "paid_on": paid_at or datetime.now(BUDAPEST).date(),
        "period": (min(starts), max(ends)) if starts and ends else None,
        "buyer": buyer,
    }


def _add(parent: ET.Element, tag: str, value: Any) -> ET.Element:
    child = ET.SubElement(parent, tag)
    child.text = str(value)
    return child


def build_xml(data: dict[str, Any], key: str, vat: str, today: date) -> bytes:
    """The `xmlszamla` request. Element order follows the Számlázz.hu XSD."""
    root = ET.Element("xmlszamla", {
        "xmlns": NAMESPACE,
        "xmlns:xsi": "http://www.w3.org/2001/XMLSchema-instance",
        "xsi:schemaLocation": SCHEMA_LOCATION,
    })
    settings = ET.SubElement(root, "beallitasok")
    _add(settings, "szamlaagentkulcs", key)
    _add(settings, "eszamla", "true")
    _add(settings, "szamlaLetoltes", "false")
    _add(settings, "valaszVerzio", "2")

    paid_on = data["paid_on"].isoformat()
    header = ET.SubElement(root, "fejlec")
    _add(header, "keltDatum", today.isoformat())
    _add(header, "teljesitesDatum", paid_on)
    _add(header, "fizetesiHataridoDatum", paid_on)
    _add(header, "fizmod", "Bankkártya")
    _add(header, "penznem", "HUF")
    _add(header, "szamlaNyelve", "hu")
    note = "Stripe-on keresztül kártyával kifizetve."
    if data["period"]:
        start, end = data["period"]
        note = f"Időszak: {start:%Y.%m.%d.}–{end:%Y.%m.%d.} {note}"
    _add(header, "megjegyzes", note)
    _add(header, "rendelesSzam", data["stripe_invoice_id"])
    _add(header, "fizetve", "true")

    ET.SubElement(root, "elado")

    buyer = data["buyer"]
    customer = ET.SubElement(root, "vevo")
    _add(customer, "nev", buyer["name"])
    if buyer["country"] and buyer["country"] != "HU":
        _add(customer, "orszag", buyer["country"])
    _add(customer, "irsz", buyer["postal_code"])
    _add(customer, "telepules", buyer["city"])
    _add(customer, "cim", buyer["street"])
    if buyer["email"]:
        _add(customer, "email", buyer["email"])
    _add(customer, "sendEmail", "true" if buyer["email"] else "false")
    _add(customer, "adoalany", "-1")  # private person without a tax number; Checkout collects no tax id

    net, vat_amount = split_gross(data["gross"], vat)
    items = ET.SubElement(root, "tetelek")
    item = ET.SubElement(items, "tetel")
    _add(item, "megnevezes", ITEM_NAME)
    _add(item, "mennyiseg", "1")
    _add(item, "mennyisegiEgyseg", "db")
    _add(item, "nettoEgysegar", net)
    _add(item, "afakulcs", vat)
    _add(item, "nettoErtek", net)
    _add(item, "afaErtek", vat_amount)
    _add(item, "bruttoErtek", data["gross"])
    return b'<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding="utf-8", xml_declaration=False)


def _error_code(value: Any) -> str:
    code = re.sub(r"[^0-9A-Za-z_]", "", str(value or ""))[:32]
    return code or "unknown"


def parse_response(headers: dict[str, str], body: bytes) -> tuple[str | None, str | None]:
    """(invoice number, error code): exactly one of them is set."""
    lowered = {key.lower(): value for key, value in headers.items()}
    if lowered.get("szlahu_error_code"):
        return None, _error_code(lowered["szlahu_error_code"])
    number = (lowered.get("szlahu_szamlaszam") or "").strip()
    success = None
    try:
        root = ET.fromstring(body) if body else None
    except ET.ParseError:
        root = None
    if root is not None:
        values = {element.tag.rsplit("}", 1)[-1]: (element.text or "").strip() for element in root.iter()}
        success = values.get("sikeres")
        number = number or values.get("szamlaszam", "")
        if success == "false" or values.get("hibakod"):
            return None, _error_code(values.get("hibakod"))
    if number and success != "false":
        return number[:64], None
    return None, "no_invoice_number"


def _default_post(xml: bytes) -> tuple[dict[str, str], bytes]:
    boundary = uuid.uuid4().hex
    body = (
        f"--{boundary}\r\n"
        'Content-Disposition: form-data; name="action-xmlagentxmlfile"; filename="szamla.xml"\r\n'
        "Content-Type: text/xml\r\n\r\n"
    ).encode("ascii") + xml + f"\r\n--{boundary}--\r\n".encode("ascii")
    request = urllib.request.Request(
        SZAMLAZZ_URL, data=body, method="POST",
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
    )
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:  # noqa: S310 - fixed https host
            return dict(response.headers.items()), response.read(256 * 1024)
    except urllib.error.HTTPError as exc:
        return dict(exc.headers.items()) if exc.headers else {}, b""


# Replaced in tests, so no real Számlázz.hu call is ever made there.
szamlazz_post: Callable[[bytes], tuple[dict[str, str], bytes]] = _default_post


# --- database ---------------------------------------------------------------------------------------------------------

def _initialize(db: Any) -> None:
    if "invoices" in SCHEMA_READY:
        return
    db.execute("SELECT pg_advisory_xact_lock(hashtext('schema:hybrid_invoices'))")
    # Additive only: a new table without personal data.
    db.execute(f"""
        CREATE TABLE IF NOT EXISTS hybrid_invoices (
            stripe_invoice_id TEXT PRIMARY KEY,
            status TEXT NOT NULL CHECK (status IN ({", ".join(f"'{status}'" for status in STATUSES)})),
            invoice_number TEXT,
            error_code TEXT,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        )
    """)
    db.commit()
    SCHEMA_READY.add("invoices")


def _finish(db: Any, invoice_id: str, status: str, number: str | None, error: str | None) -> None:
    db.execute(
        """UPDATE hybrid_invoices SET status = %s, invoice_number = %s, error_code = %s, updated_at = NOW()
           WHERE stripe_invoice_id = %s""",
        (status, number, error, invoice_id),
    )
    db.commit()


def issue_for_paid_invoice(invoice: dict[str, Any], today: date | None = None) -> str:
    """Issue the Számlázz.hu invoice for one paid Stripe invoice.

    Returns issued, duplicate, failed, skipped (no key or bad VAT setting) or ignored (nothing to invoice).
    Never raises for a Számlázz.hu problem; a database error is raised to the caller, which only logs it.
    """
    try:
        data = invoice_data(invoice)
    except ValueError as exc:
        data, problem = None, str(exc)
    else:
        problem = None
    invoice_id = invoice.get("id") if isinstance(invoice.get("id"), str) else None
    if data is None and problem is None:
        return "ignored"
    key, vat = agent_key(), vat_setting()
    if not key:
        log.warning("szamlazz skipped reason=no_agent_key")
        return "skipped"
    if vat is None:
        log.error("szamlazz skipped reason=bad_vat_setting")
        return "skipped"
    db = connect()
    try:
        _initialize(db)
        claimed = db.execute(
            """INSERT INTO hybrid_invoices (stripe_invoice_id, status) VALUES (%s, 'pending')
               ON CONFLICT DO NOTHING RETURNING stripe_invoice_id""",
            (invoice_id,),
        ).fetchone()
        db.commit()
        if not claimed:
            log.info("szamlazz duplicate")
            return "duplicate"
        if problem:
            _finish(db, invoice_id, "failed", None, problem)
            log.error("szamlazz failed code=%s", problem)
            return "failed"
        xml = build_xml(data, key, vat, today or datetime.now(BUDAPEST).date())
        try:
            headers, body = szamlazz_post(xml)
            number, error = parse_response(headers, body)
        except (urllib.error.URLError, TimeoutError, OSError, ValueError):
            # Maybe issued, maybe not: never retried automatically, checked by hand.
            number, error = None, "unreachable"
        if number:
            _finish(db, invoice_id, "issued", number, None)
            log.info("szamlazz issued")
            return "issued"
        _finish(db, invoice_id, "failed", None, error)
        log.error("szamlazz failed code=%s", error)
        return "failed"
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
