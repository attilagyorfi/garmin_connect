"""Számlázz.hu invoice after a paid Stripe invoice (Pro 4/5).

The Számlázz.hu call is always replaced; no test sends anything anywhere. The SQL runs against a real Postgres only
when HYBRID_TEST_DATABASE_URL points to a disposable database (skipped otherwise, e.g. in CI).
"""
import os
import threading
import urllib.error
import uuid
import xml.etree.ElementTree as ET
from datetime import date

import pytest

import szamlazz

KEY = "dummy-agent-key"
PAID_AT = 1_800_000_000  # 2027-01-15
NS = {"s": szamlazz.NAMESPACE}


def stripe_invoice(**changes):
    obj = {
        "id": "in_1", "object": "invoice", "amount_paid": 299000, "currency": "huf", "created": PAID_AT,
        "status_transitions": {"paid_at": PAID_AT},
        "customer_name": "Teszt Elek", "customer_email": "teszt@example.test",
        "customer_address": {"country": "HU", "postal_code": "1111", "city": "Budapest",
                             "line1": "Fő utca 1.", "line2": "2. emelet"},
        "lines": {"data": [{"period": {"start": PAID_AT, "end": PAID_AT + 31 * 86400}}]},
    }
    obj.update(changes)
    return obj


SUCCESS = ({"szlahu_szamlaszam": "E-HYB-2027-1"},
           b'<?xml version="1.0"?><xmlszamlavalasz xmlns="http://www.szamlazz.hu/xmlszamlavalasz">'
           b"<sikeres>true</sikeres><szamlaszam>E-HYB-2027-1</szamlaszam></xmlszamlavalasz>")


class FakeSzamlazz:
    def __init__(self, answer=SUCCESS, error=None):
        self.answer, self.error, self.calls = answer, error, []

    def __call__(self, xml):
        self.calls.append(xml)
        if self.error:
            raise self.error
        return self.answer


class FakeDb:
    """Keeps the claimed ids, so a second claim of the same Stripe invoice fails like the primary key would."""

    def __init__(self, claimed=None):
        self.claimed = {} if claimed is None else claimed
        self.calls, self.committed, self.closed, self._last = [], 0, False, None

    def execute(self, sql, params=None):
        flat = " ".join(sql.split())
        self.calls.append((flat, params))
        self._last = None
        if flat.startswith("INSERT INTO hybrid_invoices"):
            if params[0] not in self.claimed:
                self.claimed[params[0]] = {"status": "pending"}
                self._last = (params[0],)
        elif flat.startswith("UPDATE hybrid_invoices"):
            self.claimed[params[3]] = {"status": params[0], "number": params[1], "error": params[2]}
        return self

    def fetchone(self):
        return self._last

    def commit(self):
        self.committed += 1

    def rollback(self):
        pass

    def close(self):
        self.closed = True


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setenv("SZAMLAZZ_AGENT_KEY", KEY)
    monkeypatch.delenv("SZAMLAZZ_AFAKULCS", raising=False)
    monkeypatch.setattr(szamlazz, "szamlazz_post", lambda xml: pytest.fail("valódi Számlázz.hu-hívás"))
    monkeypatch.setattr(szamlazz, "connect", lambda: pytest.fail("adatbázis-hozzáférés"))


@pytest.fixture
def db(monkeypatch):
    fake = FakeDb()
    monkeypatch.setattr(szamlazz, "connect", lambda: fake)
    monkeypatch.setattr(szamlazz, "_initialize", lambda _db: None)
    return fake


def issue(obj=None, fake=None):
    return szamlazz.issue_for_paid_invoice(obj or stripe_invoice(), today=date(2027, 1, 15))


# --- pure parts -------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("gross,vat,net,vat_amount", [
    (2990, "27", 2354, 636), (29900, "27", 23543, 6357), (2990, "5", 2848, 142),
    (2990, "0", 2990, 0), (2990, "AAM", 2990, 0),
])
def test_gross_price_is_split_and_adds_up(gross, vat, net, vat_amount):
    assert szamlazz.split_gross(gross, vat) == (net, vat_amount)


def test_invoice_data_reads_stripe_invoice():
    data = szamlazz.invoice_data(stripe_invoice())
    assert data["stripe_invoice_id"] == "in_1" and data["gross"] == 2990
    assert data["paid_on"] == date(2027, 1, 15) and data["period"] == (date(2027, 1, 15), date(2027, 2, 15))
    assert data["buyer"]["street"] == "Fő utca 1., 2. emelet" and data["buyer"]["country"] == "HU"


@pytest.mark.parametrize("changes", [
    {"amount_paid": 0}, {"amount_paid": -100}, {"amount_paid": True}, {"amount_paid": "299000"},
    {"currency": "eur"}, {"id": "ch_1"}, {"id": None},
])
def test_not_a_payment_to_invoice(changes):
    assert szamlazz.invoice_data(stripe_invoice(**changes)) is None


@pytest.mark.parametrize("changes", [
    {"customer_name": None}, {"customer_name": "   "}, {"customer_address": None},
    {"customer_address": {"country": "HU", "postal_code": "1111", "city": "Budapest"}},
])
def test_payment_without_name_or_address_is_flagged(changes):
    with pytest.raises(ValueError, match="missing_buyer_data"):
        szamlazz.invoice_data(stripe_invoice(**changes))


def test_xml_is_a_paid_huf_einvoice_with_escaped_buyer_data():
    data = szamlazz.invoice_data(stripe_invoice(customer_name="Kiss & <Társa>"))
    root = ET.fromstring(szamlazz.build_xml(data, KEY, "27", date(2027, 1, 16)))
    assert root.tag == f"{{{szamlazz.NAMESPACE}}}xmlszamla"
    get = lambda path: root.findtext(path, namespaces=NS)  # noqa: E731
    assert get("s:beallitasok/s:szamlaagentkulcs") == KEY and get("s:beallitasok/s:eszamla") == "true"
    assert get("s:fejlec/s:keltDatum") == "2027-01-16" and get("s:fejlec/s:teljesitesDatum") == "2027-01-15"
    assert get("s:fejlec/s:penznem") == "HUF" and get("s:fejlec/s:fizetve") == "true"
    assert get("s:fejlec/s:rendelesSzam") == "in_1"
    assert get("s:vevo/s:nev") == "Kiss & <Társa>" and get("s:vevo/s:irsz") == "1111"
    assert get("s:vevo/s:sendEmail") == "true" and root.find("s:vevo/s:orszag", NS) is None
    item = root.find("s:tetelek/s:tetel", NS)
    values = {child.tag.split("}")[1]: child.text for child in item}
    assert values["nettoErtek"] == "2354" and values["afaErtek"] == "636" and values["bruttoErtek"] == "2990"
    assert values["afakulcs"] == "27"
    # The XSD is a sequence: the header and item fields keep their documented order.
    header = [child.tag.split("}")[1] for child in root.find("s:fejlec", NS)]
    assert header == ["keltDatum", "teljesitesDatum", "fizetesiHataridoDatum", "fizmod", "penznem", "szamlaNyelve",
                      "megjegyzes", "rendelesSzam", "fizetve"]
    assert list(values) == ["megnevezes", "mennyiseg", "mennyisegiEgyseg", "nettoEgysegar", "afakulcs",
                            "nettoErtek", "afaErtek", "bruttoErtek"]


def test_foreign_buyer_gets_country_and_no_email_means_no_sending():
    data = szamlazz.invoice_data(stripe_invoice(customer_email=None, customer_address={
        "country": "at", "postal_code": "1010", "city": "Wien", "line1": "Ring 1"}))
    root = ET.fromstring(szamlazz.build_xml(data, KEY, "27", date(2027, 1, 15)))
    assert root.findtext("s:vevo/s:orszag", namespaces=NS) == "AT"
    assert root.findtext("s:vevo/s:sendEmail", namespaces=NS) == "false" and root.find("s:vevo/s:email", NS) is None


@pytest.mark.parametrize("headers,body,expected", [
    (*SUCCESS, ("E-HYB-2027-1", None)),
    ({}, SUCCESS[1], ("E-HYB-2027-1", None)),
    ({"szlahu_error_code": "3"}, b"", (None, "3")),
    ({}, b"<xmlszamlavalasz><sikeres>false</sikeres><hibakod>57</hibakod></xmlszamlavalasz>", (None, "57")),
    ({}, b"not xml", (None, "no_invoice_number")),
    ({}, b"", (None, "no_invoice_number")),
])
def test_response_parsing(headers, body, expected):
    assert szamlazz.parse_response(headers, body) == expected


# --- flow -------------------------------------------------------------------------------------------------------------

def test_paid_invoice_is_issued_once(db, monkeypatch):
    fake = FakeSzamlazz()
    monkeypatch.setattr(szamlazz, "szamlazz_post", fake)
    assert issue() == "issued"
    assert db.claimed["in_1"] == {"status": "issued", "number": "E-HYB-2027-1", "error": None}
    # Repeated notification for the same payment: no second call, no second invoice.
    assert issue() == "duplicate"
    assert len(fake.calls) == 1 and db.closed


def test_parallel_deliveries_issue_one_invoice(monkeypatch):
    claimed, lock, fakes = {}, threading.Lock(), FakeSzamlazz()

    class LockedDb(FakeDb):
        def execute(self, sql, params=None):
            with lock:
                return super().execute(sql, params)

    monkeypatch.setattr(szamlazz, "connect", lambda: LockedDb(claimed))
    monkeypatch.setattr(szamlazz, "_initialize", lambda _db: None)
    monkeypatch.setattr(szamlazz, "szamlazz_post", fakes)
    results = []
    threads = [threading.Thread(target=lambda: results.append(issue())) for _ in range(5)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sorted(results) == ["duplicate"] * 4 + ["issued"] and len(fakes.calls) == 1


def test_missing_key_issues_nothing_and_logs(monkeypatch, caplog):
    monkeypatch.delenv("SZAMLAZZ_AGENT_KEY")
    assert issue() == "skipped"
    assert "no_agent_key" in caplog.text


def test_unknown_vat_setting_issues_nothing(monkeypatch, caplog):
    monkeypatch.setenv("SZAMLAZZ_AFAKULCS", "26")
    assert issue() == "skipped" and "bad_vat_setting" in caplog.text


def test_vat_exempt_setting_is_used(db, monkeypatch):
    monkeypatch.setenv("SZAMLAZZ_AFAKULCS", "aam")
    fake = FakeSzamlazz()
    monkeypatch.setattr(szamlazz, "szamlazz_post", fake)
    assert issue() == "issued"
    root = ET.fromstring(fake.calls[0])
    assert root.findtext("s:tetelek/s:tetel/s:afakulcs", namespaces=NS) == "AAM"
    assert root.findtext("s:tetelek/s:tetel/s:nettoErtek", namespaces=NS) == "2990"


def test_zero_or_foreign_currency_invoice_needs_no_database():
    assert issue(stripe_invoice(amount_paid=0)) == "ignored"
    assert issue(stripe_invoice(currency="usd")) == "ignored"


def test_missing_buyer_data_is_recorded_as_failed_without_calling(db, caplog):
    assert issue(stripe_invoice(customer_address=None)) == "failed"
    assert db.claimed["in_1"]["error"] == "missing_buyer_data" and "missing_buyer_data" in caplog.text


@pytest.mark.parametrize("error", [urllib.error.URLError("down"), TimeoutError(), OSError("reset")])
def test_unreachable_szamlazz_is_failed_and_never_retried(db, monkeypatch, error):
    fake = FakeSzamlazz(error=error)
    monkeypatch.setattr(szamlazz, "szamlazz_post", fake)
    assert issue() == "failed" and db.claimed["in_1"]["error"] == "unreachable"
    # It may have been issued anyway, so a second delivery does not try again.
    assert issue() == "duplicate" and len(fake.calls) == 1


def test_rejected_invoice_keeps_the_error_code_only(db, monkeypatch, caplog):
    monkeypatch.setattr(szamlazz, "szamlazz_post", FakeSzamlazz(({"szlahu_error_code": "7"}, b"")))
    assert issue() == "failed" and db.claimed["in_1"]["error"] == "7"
    assert KEY not in caplog.text and "Teszt Elek" not in caplog.text


def test_default_post_sends_multipart_xml(monkeypatch):
    seen = {}

    class Response:
        headers = {"szlahu_szamlaszam": "E-1"}

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self, limit):
            return b""

    def fake_urlopen(request, timeout):
        seen["url"], seen["body"], seen["type"], seen["timeout"] = (
            request.full_url, request.data, request.get_header("Content-type"), timeout)
        return Response()

    monkeypatch.setattr(szamlazz.urllib.request, "urlopen", fake_urlopen)
    headers, _ = szamlazz._default_post(b"<xmlszamla/>")
    assert headers == {"szlahu_szamlaszam": "E-1"} and seen["url"] == szamlazz.SZAMLAZZ_URL
    assert seen["type"].startswith("multipart/form-data; boundary=")
    assert b'name="action-xmlagentxmlfile"' in seen["body"] and b"<xmlszamla/>" in seen["body"]
    assert seen["timeout"] == szamlazz.TIMEOUT_SECONDS


# --- real Postgres (opt-in) -------------------------------------------------------------------------------------------

PG_URL = os.getenv("HYBRID_TEST_DATABASE_URL")


@pytest.mark.skipif(not PG_URL, reason="HYBRID_TEST_DATABASE_URL nincs megadva")
def test_one_invoice_per_payment_against_real_postgres(monkeypatch):
    import psycopg

    monkeypatch.setattr(szamlazz, "connect", lambda: psycopg.connect(PG_URL))
    szamlazz.SCHEMA_READY.discard("invoices")
    fake = FakeSzamlazz()
    monkeypatch.setattr(szamlazz, "szamlazz_post", fake)
    invoice_id = f"in_{uuid.uuid4().hex[:12]}"
    try:
        assert issue(stripe_invoice(id=invoice_id)) == "issued"
        szamlazz.SCHEMA_READY.discard("invoices")  # a cold start runs the additive DDL again without harm
        assert issue(stripe_invoice(id=invoice_id)) == "duplicate"
        assert len(fake.calls) == 1
        with psycopg.connect(PG_URL) as conn:
            row = conn.execute("SELECT status, invoice_number, error_code FROM hybrid_invoices WHERE stripe_invoice_id = %s",
                               (invoice_id,)).fetchone()
        assert row == ("issued", "E-HYB-2027-1", None)
    finally:
        with psycopg.connect(PG_URL) as conn:
            conn.execute("DELETE FROM hybrid_invoices WHERE stripe_invoice_id = %s", (invoice_id,))
