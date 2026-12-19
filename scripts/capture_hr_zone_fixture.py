"""Save one Garmin HR-zone response as an anonymized test fixture.

Run it on your own machine, with your own Garmin session:

    python scripts/capture_hr_zone_fixture.py ACTIVITY_ID --name sajat_ora_futas

The script only reads. It asks Garmin for the heart-rate zones of one cardio activity
(``get_activity_hr_in_timezones``), keeps only the zone structure and the numbers, and
appends the result to ``tests/fixtures/hr_zone_payloads.json`` with the
``anonymized_real_device_shape`` origin. IDs, timestamps, names and device data are dropped.
Before saving it prints exactly what it kept, and asks before writing. Nothing is sent anywhere.

Login uses the local developer session of ``GarminSync``: ``GARMINTOKENS`` or
``GARMIN_EMAIL`` / ``GARMIN_PASSWORD`` from the environment or ``.env.local``, or the token
store under ``data/.garmin_tokens``.
"""
from __future__ import annotations

import argparse
import json
import math
import re
import sys
import textwrap
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from analytics import extract_hr_zone_minutes  # noqa: E402

DEFAULT_OUTPUT = ROOT / "tests" / "fixtures" / "hr_zone_payloads.json"
ORIGIN = "anonymized_real_device_shape"

# Containers the parser looks into (analytics.extract_hr_zone_minutes).
ENVELOPE_KEYS = frozenset({"hrTimeInZones", "heartRateZones", "zones", "zoneData", "timeInZones", "data", "result"})
# Fields kept inside one zone entry, in the parser's reading order. Numbers only.
ZONE_ID_KEYS = ("zoneNumber", "zoneIndex", "zone")
SECONDS_KEYS = ("secsInZone", "seconds", "duration", "value", "timeInZone", "timeInZoneSeconds", "totalSeconds")
MINUTES_KEYS = ("minutes", "minsInZone", "timeInZoneMinutes")
BOUNDARY_KEYS = ("zoneLowBoundary", "zoneHighBoundary")
# Plausibility limits: an epoch timestamp or a numeric ID never fits these, so it cannot slip through.
MAX_SECONDS = 7 * 24 * 3600
MAX_MINUTES = 7 * 24 * 60
MAX_BPM = 250
_ZONE_LIKE_KEY = re.compile(r"(?:hrtimeinzone|heartratezone|hrzone|timeinzone|zone)?[1-5]")
_ZONE_LABEL = re.compile(r"zone_?[1-5]", re.IGNORECASE)
_NAME = re.compile(r"[a-z0-9_]{3,60}")


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


_SAFE_KEY = re.compile(r"(?:\[\])*[A-Za-z_]+[0-9]?(?:\[\])*|(?:\[\])+|\(gyökér\)")


def display_paths(paths: list[str]) -> list[str]:
    """Field paths for the console: list indexes collapsed, ID- or date-like key names masked."""
    shown = set()
    for path in paths:
        parts = re.sub(r"\[\d+\]", "[]", path).split(".")
        shown.add(".".join(part if _SAFE_KEY.fullmatch(part) else "<szám/dátum kulcs>" for part in parts))
    return sorted(shown)


def _within(value: Any, low: float, high: float) -> bool:
    return _is_number(value) and low <= value <= high


def _zone_like(key: str) -> bool:
    return _ZONE_LIKE_KEY.fullmatch(re.sub(r"[^a-z0-9]", "", key.lower())) is not None


def anonymize_hr_zone_payload(payload: Any) -> tuple[Any, list[str], list[str]]:
    """Keep only zone structure and numbers. Returns (clean payload, kept paths, dropped paths).

    Allowlist, not blocklist: every key that is not a known zone field is dropped, and the only
    string that survives is a zone label such as ``ZONE_2``. Per zone entry only the zone number,
    the first seconds and minutes field the parser reads, and the bpm boundaries remain, each
    within a plausible range.
    """
    kept: list[str] = []
    dropped: list[str] = []

    def zone_item(item: dict[str, Any], path: str) -> dict[str, Any]:
        allowed: dict[str, Any] = {}
        for key in ZONE_ID_KEYS:
            if key in item:
                value = item[key]
                if _within(value, 0, 9) or (key == "zone" and isinstance(value, str) and _ZONE_LABEL.fullmatch(value)):
                    allowed[key] = value
                break  # the parser reads only the first zone-id key present
        for keys, limit in ((SECONDS_KEYS, MAX_SECONDS), (MINUTES_KEYS, MAX_MINUTES)):
            key = next((key for key in keys if key in item and item[key] is not None), None)
            if key is not None and _within(item[key], 0, limit):
                allowed[key] = item[key]
        for key in BOUNDARY_KEYS:
            if _within(item.get(key), 0, MAX_BPM):
                allowed[key] = item[key]
        clean: dict[str, Any] = {}
        for key, value in item.items():
            child = f"{path}.{key}"
            if key in allowed:
                clean[key] = value
                kept.append(child)
            else:
                dropped.append(child)
        return clean

    def container(value: Any, path: str) -> Any:
        if isinstance(value, list):
            items = []
            for index, item in enumerate(value):
                child = f"{path}[{index}]"
                if _within(item, 0, MAX_SECONDS):
                    items.append(item)
                    kept.append(child)
                elif isinstance(item, dict):
                    items.append(zone_item(item, child))
                else:
                    dropped.append(child)
            return items
        if isinstance(value, dict):
            clean: dict[str, Any] = {}
            for key, item in value.items():
                child = f"{path}.{key}" if path else str(key)
                if key in ENVELOPE_KEYS and isinstance(item, (list, dict)):
                    clean[key] = container(item, child)
                elif _zone_like(str(key)) and _within(item, 0, MAX_SECONDS):
                    clean[key] = item
                    kept.append(child)
                elif _zone_like(str(key)) and isinstance(item, dict):
                    clean[key] = zone_item(item, child)
                else:
                    dropped.append(child)
            return clean
        dropped.append(path or "(gyökér)")
        return []

    return container(payload, ""), kept, dropped


def _only_safe_values(value: Any) -> bool:
    if isinstance(value, dict):
        return all(_only_safe_values(item) for item in value.values())
    if isinstance(value, list):
        return all(_only_safe_values(item) for item in value)
    return _is_number(value) or (isinstance(value, str) and _ZONE_LABEL.fullmatch(value) is not None)


def build_fixture_entry(name: str, payload: Any) -> tuple[dict[str, Any], list[str], list[str]]:
    if not _NAME.fullmatch(name):
        raise ValueError("A név 3–60 karakter legyen, csak kisbetű, szám és aláhúzás.")
    clean, kept, dropped = anonymize_hr_zone_payload(payload)
    if not _only_safe_values(clean):  # defensive: the allowlist above should make this impossible
        raise ValueError("Az anonimizált válaszban szöveges adat maradt. Nem mentem.")
    expected = extract_hr_zone_minutes(clean)
    if not any(expected):
        names = ", ".join(display_paths(dropped)) or "nincs"
        raise ValueError(
            "A feldolgozó nem talált zónapercet ebben a válaszban. Nem mentem. "
            f"Lehet, hogy a Garmin új formát küld. Elhagyott mezők: {names}"
        )
    if expected != extract_hr_zone_minutes(payload):
        raise ValueError("Az anonimizálás megváltoztatta a zónapercek értékét. Nem mentem, nézd meg a választ.")
    entry = {"name": name, "origin": ORIGIN, "payload": clean, "expected_minutes": expected}
    return entry, kept, dropped


def append_fixture(path: Path, entry: dict[str, Any]) -> None:
    """Append without reformatting the hand-formatted fixture file."""
    text = path.read_text(encoding="utf-8")
    existing = json.loads(text)
    if not isinstance(existing, list):
        raise ValueError(f"{path} nem lista formátumú.")
    if any(item.get("name") == entry["name"] for item in existing):
        raise ValueError(f"Már van „{entry['name']}” nevű eset. Válassz másik nevet.")
    block = textwrap.indent(json.dumps(entry, indent=2, ensure_ascii=False), "  ")
    body = text.rstrip()
    if not body.endswith("]"):
        raise ValueError(f"{path} vége nem „]”.")
    head = body[:-1].rstrip()
    new_text = f"[\n{block}\n]\n" if not existing else f"{head},\n{block}\n]\n"
    if json.loads(new_text) != existing + [entry]:
        raise ValueError("A fájl összefűzése nem sikerült. Nem mentem.")
    path.write_text(new_text, encoding="utf-8")


def _fetch_from_garmin(activity_id: str) -> Any:
    try:
        from dotenv import load_dotenv
    except ImportError:
        pass
    else:
        load_dotenv(ROOT / ".env.local", override=False)
    from garmin_sync import GarminSync

    client = GarminSync(cache_dir=ROOT / "data").authenticate()
    return client.get_activity_hr_in_timezones(activity_id)


def main(
    argv: list[str] | None = None,
    fetch: Callable[[str], Any] = _fetch_from_garmin,
    confirm: Callable[[str], str] = input,
) -> int:
    parser = argparse.ArgumentParser(description="Egy kardióaktivitás pulzuszóna-válaszát anonimizálva menti tesztesetnek.")
    parser.add_argument("activity_id", help="a Garmin-aktivitás azonosítója (nem kerül a fájlba)")
    parser.add_argument("--name", required=True, help="az eset neve, pl. sajat_ora_futas (kisbetű, szám, aláhúzás)")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT, help="a fixture-fájl útvonala")
    parser.add_argument("--dry-run", action="store_true", help="csak kiírja az eredményt, nem ment")
    parser.add_argument("--yes", action="store_true", help="nem kérdez rá a mentésre")
    args = parser.parse_args(argv)

    activity_id = args.activity_id.strip()
    if not activity_id.isdigit():
        print("Az aktivitás azonosítója csak számjegy lehet.")
        return 2
    if activity_id in args.name:
        print("Az aktivitás azonosítója ne legyen benne a névben.")
        return 2
    try:
        payload = fetch(activity_id)
    except Exception as exc:  # noqa: BLE001 - only safe text is printed, no response data
        from garmin_sync import GarminSyncError

        if isinstance(exc, GarminSyncError):
            print(exc)  # fixed Hungarian messages (MFA, rate limit, outage), no secrets
        else:
            print(f"Nem sikerült lekérni a zónákat ({type(exc).__name__}). Nézd meg a Garmin-belépést, és próbáld újra.")
        return 1
    try:
        entry, kept, dropped = build_fixture_entry(args.name, payload)
    except ValueError as exc:
        print(exc)
        return 1

    print("Ezt hagytam meg:")
    print(json.dumps(entry, indent=2, ensure_ascii=False))
    print(f"\nMeghagyott mezők ({len(kept)}): {', '.join(kept) or 'nincs'}")
    dropped_names = display_paths(dropped)
    print(f"Elhagyott mezők ({len(dropped)}): {', '.join(dropped_names) or 'nincs'}")
    if args.dry_run:
        print("\nPróbafuttatás, nem mentettem.")
        return 0
    if not args.yes and confirm(f"\nMentsem ide: {args.output}? (i/n) ").strip().lower() not in ("i", "igen", "y", "yes"):
        print("Nem mentettem.")
        return 0
    try:
        append_fixture(args.output, entry)
    except (OSError, ValueError) as exc:
        print(f"Nem sikerült menteni: {exc}")
        return 1
    print("Elmentettem. Futtasd a teszteket: python -m pytest -q tests/test_analytics.py")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
