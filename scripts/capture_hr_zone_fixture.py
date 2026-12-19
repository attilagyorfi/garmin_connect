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
# Fields allowed inside one zone entry: zone number, time, zone boundaries. Numbers only.
ZONE_ITEM_KEYS = frozenset({
    "zoneNumber", "zoneIndex", "zone",
    "secsInZone", "seconds", "duration", "value", "timeInZone", "timeInZoneSeconds", "totalSeconds",
    "minutes", "minsInZone", "timeInZoneMinutes",
    "zoneLowBoundary", "zoneHighBoundary",
})
_ZONE_LIKE_KEY = re.compile(r"(?:hrtimeinzone|heartratezone|hrzone|timeinzone|zone)?[1-5]")
_ZONE_LABEL = re.compile(r"zone_?[1-5]", re.IGNORECASE)
_NAME = re.compile(r"[a-z0-9_]{3,60}")


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _zone_like(key: str) -> bool:
    return _ZONE_LIKE_KEY.fullmatch(re.sub(r"[^a-z0-9]", "", key.lower())) is not None


def anonymize_hr_zone_payload(payload: Any) -> tuple[Any, list[str], list[str]]:
    """Keep only zone structure and numbers. Returns (clean payload, kept paths, dropped paths).

    Allowlist, not blocklist: every key that is not a known zone field is dropped, and the only
    string that survives is a zone label such as ``ZONE_2``.
    """
    kept: list[str] = []
    dropped: list[str] = []

    def zone_item(item: dict[str, Any], path: str) -> dict[str, Any]:
        clean: dict[str, Any] = {}
        for key, value in item.items():
            child = f"{path}.{key}"
            if key in ZONE_ITEM_KEYS and _is_number(value):
                clean[key] = value
            elif key == "zone" and isinstance(value, str) and _ZONE_LABEL.fullmatch(value):
                clean[key] = value
            else:
                dropped.append(child)
                continue
            kept.append(child)
        return clean

    def container(value: Any, path: str) -> Any:
        if isinstance(value, list):
            items = []
            for index, item in enumerate(value):
                child = f"{path}[{index}]"
                if _is_number(item):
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
                elif _zone_like(str(key)) and _is_number(item):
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
    if expected != extract_hr_zone_minutes(payload):
        raise ValueError("Az anonimizálás megváltoztatta a zónapercek értékét. Nem mentem, nézd meg a választ.")
    entry = {"name": name, "origin": ORIGIN, "payload": clean, "expected_minutes": [round(value, 4) for value in expected]}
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

    client = GarminSync().authenticate()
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
        entry, kept, dropped = build_fixture_entry(args.name, fetch(activity_id))
    except ValueError as exc:
        print(exc)
        return 1
    except Exception as exc:  # noqa: BLE001 - only the error type is printed, no response data
        print(f"Nem sikerült lekérni a zónákat ({type(exc).__name__}). Nézd meg a Garmin-belépést, és próbáld újra.")
        return 1

    print("Ezt hagytam meg:")
    print(json.dumps(entry, indent=2, ensure_ascii=False))
    print(f"\nMeghagyott mezők ({len(kept)}): {', '.join(kept) or 'nincs'}")
    dropped_names = sorted({re.sub(r"\[\d+\]", "[]", path) for path in dropped})
    print(f"Elhagyott mezők ({len(dropped)}): {', '.join(dropped_names) or 'nincs'}")
    if not kept:
        print("\nFigyelem: a válaszban nem volt zónaadat. Üres esetként menteném.")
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
