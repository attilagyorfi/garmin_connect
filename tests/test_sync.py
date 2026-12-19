from datetime import date, datetime

import pytest

from garmin_sync import GarminSync, GarminSyncError, demo_data


def test_demo_is_deterministic_for_metrics():
    first, second = demo_data(90), demo_data(90)
    assert first["wellness"] == second["wellness"]
    assert len(first["wellness"]) >= 90
    assert first["demo_feedback"] == second["demo_feedback"]


def test_missing_garmin_session_is_clear(monkeypatch, tmp_path):
    monkeypatch.delenv("GARMIN_EMAIL", raising=False)
    monkeypatch.delenv("GARMIN_PASSWORD", raising=False)
    monkeypatch.delenv("GARMINTOKENS", raising=False)
    with pytest.raises(GarminSyncError, match="Nincs érvényes Garmin-belépőkulcsod.*Beállításokban"):
        GarminSync(tmp_path).authenticate()


def test_cache_freshness(tmp_path):
    sync = GarminSync(tmp_path, ttl_hours=12)
    sync.save_cache({"synced_at": datetime.now().astimezone().isoformat(), "activities": [], "wellness": []})
    assert sync.cache_is_fresh()


def test_sync_enriches_cardio_activity_with_read_only_hr_zones(tmp_path):
    class FakeClient:
        def get_activities_by_date(self, *_args, **_kwargs):
            return [{"activityId": 7, "activityType": {"typeKey": "running"}, "startTimeLocal": "2026-08-14 08:00:00", "duration": 3600}]

        def get_activity_hr_in_timezones(self, activity_id):
            assert activity_id == "7"
            return [{"zoneNumber": 2, "secsInZone": 1800}]

        def get_hrv_data(self, _day):
            return {"hrvSummary": {"lastNightAvg": 55}}

        def get_sleep_data(self, _day):
            return {"dailySleepDTO": {"sleepScore": 80}}

        def get_heart_rates(self, _day):
            return {"restingHeartRate": 50}

    sync = GarminSync(tmp_path)
    sync.client = FakeClient()
    payload = sync.sync(30)
    assert payload["activities"][0]["hr_zone_minutes"][0]["zoneNumber"] == 2


def test_sync_skips_hr_zone_detail_when_summary_has_zone_seconds(tmp_path):
    calls = []

    class FakeClient:
        def get_activities_by_date(self, *_args, **_kwargs):
            return [
                {"activityId": 7, "activityType": {"typeKey": "running"}, "startTimeLocal": "2026-08-14 08:00:00", "duration": 3600, "hrTimeInZone_2": 1800},
                {"activityId": 8, "activityType": {"typeKey": "cycling"}, "startTimeLocal": "2026-08-15 08:00:00", "duration": 3600},
            ]

        def get_activity_hr_in_timezones(self, activity_id):
            calls.append(activity_id)
            return [{"zoneNumber": 2, "secsInZone": 1800}]

        def get_hrv_data(self, _day):
            return {}

        def get_sleep_data(self, _day):
            return {}

        def get_heart_rates(self, _day):
            return {}

    sync = GarminSync(tmp_path)
    sync.client = FakeClient()
    payload = sync.sync(30)
    assert calls == ["8"]
    assert payload["activities"][0].get("hr_zone_minutes") is None


def test_all_activities_uses_read_only_pagination(tmp_path):
    class FakeClient:
        def get_activities(self, start, limit):
            rows = [{"activityId": index} for index in range(5)]
            return rows[start:start + limit]

    sync = GarminSync(tmp_path)
    assert [item["activityId"] for item in sync._all_activities(FakeClient(), [], page_size=2)] == [0, 1, 2, 3, 4]


def test_full_history_sync_resumes_cached_wellness(tmp_path):
    class FakeClient:
        wellness_calls = 0

        def get_activities(self, start, _limit):
            return [{"activityId": 1, "activityType": {"typeKey": "running"}, "startTimeLocal": "2026-08-12 08:00:00", "duration": 3600}] if start == 0 else []

        def get_activity_hr_in_timezones(self, _activity_id):
            return []

        def get_hrv_data(self, _day):
            self.wellness_calls += 1
            return {"hrvSummary": {"lastNightAvg": 55}}

        def get_sleep_data(self, _day):
            return {"dailySleepDTO": {"sleepScore": 80}}

        def get_heart_rates(self, _day):
            return {"restingHeartRate": 50}

    client = FakeClient()
    sync = GarminSync(tmp_path)
    sync.client = client
    first = sync.sync(None)
    initial_calls = client.wellness_calls
    second = sync.sync(None)
    assert first["days"] == "all"
    assert first["backfill_in_progress"] is False
    expected_days = (date.today() - date(2026, 8, 12)).days + 1
    assert len(first["wellness"]) == expected_days
    # A mai napot minden szinkron frissíti; a történeti napokat a cache-ből használja.
    assert client.wellness_calls == initial_calls + 1
    assert second["activities"][0]["activityId"] == 1


def test_merge_preserves_enriched_cached_fields(tmp_path):
    sync = GarminSync(tmp_path)
    merged = sync._merge_records([{"activityId": 1, "hr_zone_minutes": [10]}], [{"activityId": 1, "duration": 60}], "activityId")
    assert merged == [{"activityId": 1, "hr_zone_minutes": [10], "duration": 60}]


def test_transient_authentication_failure_is_not_reported_as_bad_credentials(monkeypatch, tmp_path):
    class UnavailableGarmin:
        def __init__(self, *_args, **_kwargs):
            pass

        @staticmethod
        def login(_tokenstore):
            raise TimeoutError("Connection timed out")

    monkeypatch.setattr("garmin_sync.Garmin", UnavailableGarmin)
    with pytest.raises(GarminSyncError, match="átmenetileg nem elérhető"):
        GarminSync(tmp_path, tokenstore="encrypted-token-bundle").authenticate()


def test_cloud_mode_ignores_operator_environment_credentials(monkeypatch, tmp_path):
    logins = []

    class RecordingGarmin:
        def __init__(self, *args, **kwargs):
            logins.append(args)

        @staticmethod
        def login(_tokenstore):
            return None

    monkeypatch.setenv("GARMIN_EMAIL", "operator@example.test")
    monkeypatch.setenv("GARMIN_PASSWORD", "not-for-users")
    monkeypatch.setenv("GARMINTOKENS", "operator-session")
    monkeypatch.setattr("garmin_sync.Garmin", RecordingGarmin)
    with pytest.raises(GarminSyncError, match="Nincs érvényes Garmin-belépőkulcsod"):
        GarminSync(tmp_path, use_environment=False).authenticate()
    assert logins == []
    GarminSync(tmp_path).authenticate()  # local single-user developer tools keep using their own environment
    assert logins == [("operator@example.test", "not-for-users")]
