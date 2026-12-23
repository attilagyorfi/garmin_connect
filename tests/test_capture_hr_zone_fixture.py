import importlib.util
import json
from pathlib import Path

import pytest

from analytics import extract_hr_zone_minutes

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "capture_hr_zone_fixture.py"
_spec = importlib.util.spec_from_file_location("capture_hr_zone_fixture", SCRIPT)
capture = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(capture)

# Synthetic response in the shape of garminconnect's get_activity_hr_in_timezones, with
# made-up identifying extras that must never reach the fixture.
SECRET_VALUES = ("987654321", "2026-12-01T07:00:00.0", "Teszt Elek", "Forerunner 965", "3456789012", "teszt@example.test")
SYNTHETIC_RESPONSE = [
    {"zoneNumber": 1, "secsInZone": 240.5, "zoneLowBoundary": 95, "activityId": 987654321,
     "startTimeGMT": "2026-12-01T07:00:00.0", "ownerFullName": "Teszt Elek"},
    {"zoneNumber": 2, "secsInZone": 1200.0, "zoneLowBoundary": 114, "deviceName": "Forerunner 965",
     "deviceId": 3456789012, "isPrimary": True},
    {"zoneNumber": 3, "secsInZone": 900, "zoneLowBoundary": 133, "userProfilePk": 3456789012},
    {"zoneNumber": 4, "secsInZone": 300, "zoneLowBoundary": 152, "email": "teszt@example.test"},
    {"zoneNumber": 5, "secsInZone": 0, "zoneLowBoundary": 171, "extra": {"nested": "Teszt Elek"}},
]


def _flat_text(value):
    return json.dumps(value, ensure_ascii=False)


def test_anonymize_keeps_zone_structure_and_drops_everything_else():
    clean, kept, dropped = capture.anonymize_hr_zone_payload(SYNTHETIC_RESPONSE)
    assert clean == [
        {"zoneNumber": 1, "secsInZone": 240.5, "zoneLowBoundary": 95},
        {"zoneNumber": 2, "secsInZone": 1200.0, "zoneLowBoundary": 114},
        {"zoneNumber": 3, "secsInZone": 900, "zoneLowBoundary": 133},
        {"zoneNumber": 4, "secsInZone": 300, "zoneLowBoundary": 152},
        {"zoneNumber": 5, "secsInZone": 0, "zoneLowBoundary": 171},
    ]
    text = _flat_text(clean)
    for secret in SECRET_VALUES:
        assert secret not in text
    assert "[0].zoneNumber" in kept and "[0].activityId" in dropped and "[4].extra" in dropped
    assert extract_hr_zone_minutes(clean) == extract_hr_zone_minutes(SYNTHETIC_RESPONSE)


def test_anonymize_handles_envelopes_zone_keys_and_labels():
    payload = {
        "activityId": 987654321,
        "summaryDTO": {"startTimeLocal": "2026-12-01 08:00:00"},
        "data": {"hrTimeInZones": [
            {"zone": "ZONE_1", "seconds": 60, "label": "Teszt Elek"},
            {"zone": "Teszt Elek", "seconds": 120},
        ]},
    }
    clean, _kept, _dropped = capture.anonymize_hr_zone_payload(payload)
    assert clean == {"data": {"hrTimeInZones": [{"zone": "ZONE_1", "seconds": 60}, {"seconds": 120}]}}

    flat = {"activityId": 1, "hrTimeInZone_1": 300.0, "powerTimeInZone_2": 50, "zone2": {"minsInZone": 4, "deviceId": 9}, "isTrue": True}
    clean, _kept, _dropped = capture.anonymize_hr_zone_payload(flat)
    assert clean == {"hrTimeInZone_1": 300.0, "zone2": {"minsInZone": 4}}


@pytest.mark.parametrize("payload", [None, "nincs adat", [], {}])
def test_anonymize_empty_or_odd_responses(payload):
    clean, kept, _dropped = capture.anonymize_hr_zone_payload(payload)
    assert kept == []
    assert extract_hr_zone_minutes(clean) == [0.0] * 5


def test_build_entry_validates_name_and_computes_expected_minutes():
    entry, _kept, _dropped = capture.build_fixture_entry("szintetikus_proba_eset", SYNTHETIC_RESPONSE)
    assert entry["origin"] == "anonymized_real_device_shape"
    assert entry["expected_minutes"] == pytest.approx([240.5 / 60, 20.0, 15.0, 5.0, 0.0])
    for bad in ("Nagybetus", "ab", "szóköz van", "ékezet"):
        with pytest.raises(ValueError):
            capture.build_fixture_entry(bad, SYNTHETIC_RESPONSE)


def test_append_keeps_existing_formatting_and_rejects_duplicates(tmp_path):
    source = Path(__file__).with_name("fixtures") / "hr_zone_payloads.json"
    target = tmp_path / "hr_zone_payloads.json"
    original = source.read_text(encoding="utf-8")
    target.write_text(original, encoding="utf-8")
    entry, _kept, _dropped = capture.build_fixture_entry("szintetikus_proba_eset", SYNTHETIC_RESPONSE)
    capture.append_fixture(target, entry)
    written = target.read_text(encoding="utf-8")
    assert written.startswith(original.rstrip()[:-1].rstrip())
    assert json.loads(written) == json.loads(original) + [entry]
    with pytest.raises(ValueError):
        capture.append_fixture(target, entry)

    empty = tmp_path / "empty.json"
    empty.write_text("[]\n", encoding="utf-8")
    capture.append_fixture(empty, entry)
    assert json.loads(empty.read_text(encoding="utf-8")) == [entry]


def test_main_prints_kept_fields_and_saves_only_after_confirmation(tmp_path, capsys):
    target = tmp_path / "fixtures.json"
    target.write_text("[]\n", encoding="utf-8")
    calls = []

    def fake_fetch(activity_id):
        calls.append(activity_id)
        return SYNTHETIC_RESPONSE

    assert capture.main(["987654321", "--name", "sajat_ora", "--output", str(target)], fake_fetch, lambda _p: "n") == 0
    assert json.loads(target.read_text(encoding="utf-8")) == []
    output = capsys.readouterr().out
    assert "Ezt hagytam meg" in output and "[0].zoneNumber" in output and "Nem mentettem" in output
    assert "Teszt Elek" not in output and "Forerunner" not in output

    assert capture.main(["987654321", "--name", "sajat_ora", "--output", str(target)], fake_fetch, lambda _p: "i") == 0
    saved = target.read_text(encoding="utf-8")
    assert [item["name"] for item in json.loads(saved)] == ["sajat_ora"]
    for secret in SECRET_VALUES:
        assert secret not in saved
    assert calls == ["987654321", "987654321"]


def test_main_dry_run_and_input_checks(tmp_path, capsys):
    target = tmp_path / "fixtures.json"
    target.write_text("[]\n", encoding="utf-8")
    never = lambda _p: pytest.fail("dry run must not ask")  # noqa: E731
    assert capture.main(["123", "--name", "proba", "--output", str(target), "--dry-run"], lambda _a: SYNTHETIC_RESPONSE, never) == 0
    assert json.loads(target.read_text(encoding="utf-8")) == []
    assert capture.main(["abc", "--name", "proba"], lambda _a: pytest.fail("no fetch")) == 2
    assert capture.main(["123", "--name", "ora_123"], lambda _a: pytest.fail("no fetch")) == 2

    def failing(_activity_id):
        raise RuntimeError("Teszt Elek token=secret")

    assert capture.main(["123", "--name", "proba", "--output", str(target)], failing) == 1
    output = capsys.readouterr().out
    assert "RuntimeError" in output and "secret" not in output and "Teszt Elek" not in output


def test_numeric_timestamps_and_ids_do_not_slip_through():
    payload = [
        {"zoneNumber": 1, "secsInZone": 60, "value": 1701417600000, "zoneLowBoundary": 90, "zoneHighBoundary": 1701417600},
        {"zoneNumber": 2, "seconds": 120, "totalSeconds": 987654321},
    ]
    clean, _kept, dropped = capture.anonymize_hr_zone_payload(payload)
    assert clean == [{"zoneNumber": 1, "secsInZone": 60, "zoneLowBoundary": 90}, {"zoneNumber": 2, "seconds": 120}]
    assert "[0].value" in dropped and "[1].totalSeconds" in dropped
    clean, _kept, _dropped = capture.anonymize_hr_zone_payload({"1": 1701417600000, "2": 300, "result": [987654321]})
    assert clean == {"2": 300, "result": []}


@pytest.mark.parametrize("payload", [
    [{"zoneNum": 1, "timeSecs": 60}],
    [{"zoneNumber": 1, "secondsInZone": 60, "zoneLowBoundary": 90}],
    [],
])
def test_unknown_or_empty_shape_is_never_saved(tmp_path, capsys, payload):
    target = tmp_path / "fixtures.json"
    target.write_text("[]\n", encoding="utf-8")
    with pytest.raises(ValueError):
        capture.build_fixture_entry("ismeretlen", payload)
    assert capture.main(["123", "--name", "ismeretlen", "--output", str(target), "--yes"], lambda _a: payload) == 1
    assert json.loads(target.read_text(encoding="utf-8")) == []
    assert "nem talált zónapercet" in capsys.readouterr().out


def test_login_error_message_is_shown(capsys):
    from garmin_sync import GarminSyncError

    def locked(_activity_id):
        raise GarminSyncError("A Garmin átmenetileg korlátozta a belépést.")

    assert capture.main(["123", "--name", "proba"], locked) == 1
    assert "átmenetileg korlátozta" in capsys.readouterr().out


def test_saved_fixture_file_passes_the_analytics_fixture_check(tmp_path):
    source = Path(__file__).with_name("fixtures") / "hr_zone_payloads.json"
    target = tmp_path / "hr_zone_payloads.json"
    target.write_text(source.read_text(encoding="utf-8"), encoding="utf-8")
    uneven = [{"zoneNumber": number, "secsInZone": seconds} for number, seconds in enumerate([241, 1203.7, 905, 299, 0], start=1)]
    assert capture.main(["123", "--name", "egyenetlen", "--output", str(target), "--yes"], lambda _a: uneven) == 0
    for fixture in json.loads(target.read_text(encoding="utf-8")):
        assert extract_hr_zone_minutes(fixture["payload"]) == pytest.approx(fixture["expected_minutes"]), fixture["name"]


def test_console_masks_id_and_date_like_key_names(capsys):
    payload = {"987654321": {"x": 1}, "2026-12-01T07:00": 1, "activityId": 5, "zone2": {"seconds": 60, "deviceId": 9}}
    _clean, _kept, dropped = capture.anonymize_hr_zone_payload(payload)
    shown = capture.display_paths(dropped)
    assert shown == ["<szám/dátum kulcs>", "activityId", "zone2.deviceId"]
    assert capture.main(["123", "--name", "maszk", "--dry-run"], lambda _a: payload) == 0
    output = capsys.readouterr().out
    assert "987654321" not in output and "2026-12-01" not in output

    unknown = {"987654321": {"zoneNum": 1}}
    assert capture.main(["123", "--name", "maszk", "--dry-run"], lambda _a: unknown) == 1
    assert "987654321" not in capsys.readouterr().out
