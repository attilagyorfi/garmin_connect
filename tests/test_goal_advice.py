"""Goal-aligned advice: built from fixture frames, no network, no AI."""
import json
import re
import warnings
from datetime import date, timedelta
from io import BytesIO
from unittest.mock import Mock

import pandas as pd
import pytest

import goal_advice
from analytics import build_daily_frames
from dashboard_api import build_dashboard_payload
from garmin_sync import demo_data
from goal_advice import advice_from_snapshot, analytics_goal, build_goal_advice, frames_from_inputs, goal_inputs_payload, goal_key


TODAY = date(2026, 12, 9)
BASE = {"name": "Teszt", "goal": "Hibrid teljesítmény", "eventName": "", "eventDate": "", "eventType": "", "weeklyHours": 8, "strengthRatio": 30}
FORBIDDEN = re.compile(r"várható idő|\b\d{1,2}:\d{2}\b|orvos|diagnózis|deload|taper|readiness|volumen|\w+_\w+", re.IGNORECASE)


def day(offset):
    return TODAY - timedelta(days=offset)


def activities(rows):
    data = pd.DataFrame([{
        "activity_id": f"a{index}", "date": pd.Timestamp(day(offset)), "modality": modality, "duration_min": minutes,
        "distance_km": km, "ascent_m": ascent, "descent_m": descent,
    } for index, (offset, modality, minutes, km, ascent, descent) in enumerate(rows)], columns=goal_advice.ACTIVITY_COLUMNS)
    data["date"] = pd.to_datetime(data["date"])
    return data


def frame(days=14, last_offset=0, load=50.0, tsb=0.0):
    index = pd.DatetimeIndex([pd.Timestamp(day(last_offset + days - 1 - i)) for i in range(days)], name="date")
    return pd.DataFrame({"hybrid_load": load, "hybrid_tsb": tsb, "hrv": 60.0, "resting_hr": 50.0, "sleep_score": 80.0}, index=index)


def running_block(shift=0):
    """Eight runs and two strength sessions in the last 4 weeks; the longest run is 95 minutes."""
    runs = [(shift + offset, "Cardio", 45, 8.0, 40, 40) for offset in (1, 4, 8, 11, 15, 18, 22)]
    return activities(runs + [(shift + 6, "Cardio", 95, 16.0, 60, 60), (shift + 3, "Strength / Functional", 50, 0, 0, 0), (shift + 10, "Strength / Functional", 50, 0, 0, 0)])


def marathon(days_left):
    return {**BASE, "goal": "Futóteljesítmény", "eventType": "marathon", "eventName": "Budapest Maraton", "eventDate": (TODAY + timedelta(days=days_left)).isoformat()}


def texts(advice):
    return " ".join(point["text"] for point in advice["points"])


def assert_clean(advice):
    assert 2 <= len(advice["points"]) <= 4, advice["points"]
    for point in advice["points"]:
        assert not FORBIDDEN.search(point["text"]), point["text"]


def test_profile_fields_are_translated_to_the_analytics_keys():
    goal = analytics_goal({**BASE, "eventType": "hike", "eventDate": "2027-03-01", "hikeKm": 18, "hikeGainM": 1200})
    assert goal == {"event_date": "2027-03-01", "event_type": "hegyi túra", "distance_km": 18.0, "elevation_m": 1200.0}
    assert analytics_goal(marathon(70))["distance_km"] == 42.2
    assert analytics_goal({**BASE, "eventDate": "nem dátum"})["event_date"] is None


def test_marathon_in_ten_weeks_counts_down_and_names_the_gaps_with_numbers():
    advice = build_goal_advice(marathon(70), running_block(), frame(), today=TODAY)
    assert advice["kind"] == "event" and advice["confidence"] == "normal" and advice["dataStatus"] == "fresh"
    assert advice["goalKey"] == goal_key(marathon(70))
    body = texts(advice)
    assert "70 nap, vagyis 10 hét van hátra a maratonig." in body
    assert "a leghosszabb állóképességi edzésed 95 perc volt" in body
    assert "4 hét alatt 72 km-t tettél meg az állóképességi edzéseiden." in body
    assert "legalább 63,3 km kellene" not in body and "legalább 63 km kellene" not in body  # 72 km is above 1.5 × 42.2
    assert "4 hét alatt 2 erőedzésed volt. Heti egy rövid erőedzés" in body
    assert all(point["figure"] for point in advice["points"])
    assert_clean(advice)


def test_marathon_with_a_short_long_run_asks_for_one():
    short = activities([(offset, "Cardio", 40, 6.0, 0, 0) for offset in (1, 3, 5, 8, 12)])
    body = texts(build_goal_advice(marathon(70), short, frame(), today=TODAY))
    assert "leghosszabb állóképességi edzésed 40 perc volt. Hetente egyszer menj el egy legalább 90 perces" in body
    assert "4 hét alatt 30 km-t tettél meg az állóképességi edzéseiden. A célod alapján 4 hét alatt legalább 63 km kellene." in body


def test_marathon_in_two_weeks_recommends_easing_with_percent_and_days():
    advice = build_goal_advice(marathon(14), running_block(), frame(), today=TODAY)
    body = texts(advice)
    assert "14 nap múlva rajtolsz. Itt az ideje a visszaterhelésnek" in body
    assert "A következő 14 napban kb. 25%-kal kevesebbet eddz." in body
    assert advice["points"][0]["figure"] == "−25%"
    assert "Heti egy rövid erőedzés" not in body  # no new build-up work right before the start
    assert_clean(advice)
    assert "40%-kal" in texts(build_goal_advice(marathon(6), running_block(), frame(), today=TODAY))


def test_event_in_15_to_21_days_prepares_the_easing():
    body = texts(build_goal_advice(marathon(18), running_block(), frame(), today=TODAY))
    assert "18 nap múlva rajtolsz, a jövő héttől jön a visszaterhelés." in body
    assert "Ezen a héten még tartsd a szokásos terhelést." in body
    assert "%-kal kevesebbet" not in body


def test_repeated_fatigue_signals_suggest_a_lighter_week():
    loaded = frame(tsb=-25.0)
    loaded.iloc[-7:, loaded.columns.get_loc("hybrid_load")] = 90.0
    advice = build_goal_advice(marathon(70), running_block(), loaded, today=TODAY)
    body = texts(advice)
    assert "2 fáradtságjel is látszik egyszerre" in body and "7 napig eddz kb. 35%-kal kevesebbet" in body
    assert_clean(advice)


def test_mountain_goal_reports_score_gaps_and_metrics():
    profile = {**BASE, "goal": "Hegyi állóképesség", "eventType": "hike", "eventDate": (TODAY + timedelta(days=60)).isoformat(), "hikeKm": 20, "hikeGainM": 1200}
    hikes = activities([(2, "Cardio", 150, 12.0, 400, 400), (9, "Cardio", 120, 10.0, 300, 300), (16, "Cardio", 60, 8.0, 100, 100), (5, "Strength / Functional", 45, 0, 0, 0)])
    advice = build_goal_advice(profile, hikes, frame(), today=TODAY)
    assert advice["kind"] == "hike"
    body = texts(advice)
    assert "60 nap, vagyis 8 hét van hátra a túráig." in body
    assert re.search(r"A hegyi felkészültséged \d+ pont a 100-ból", body)
    assert "4 hét alatt 800 m szintet másztál. A célhoz kb. 1800 m kellene." in body
    assert "4 hét alatt 800 m-t mentél lefelé." in body
    assert "30 km" not in body  # 30 km covers 1.5 × 20 km, so distance is not among the gaps
    assert "Hátizsák" not in body  # pack weight is not recorded, so it is never reported as a gap
    assert_clean(advice)


def test_general_hybrid_goal_compares_weekly_frame_and_strength_share():
    block = activities([(offset, "Cardio", 60, 10.0, 0, 0) for offset in (1, 3, 6, 8, 10, 13, 15, 17, 20, 22, 24, 26)]
                       + [(offset, "Strength / Functional", 30, 0, 0, 0) for offset in (2, 9, 16, 23)])
    advice = build_goal_advice(BASE, block, frame(), today=TODAY)
    assert advice["kind"] == "general"
    body = texts(advice)
    assert "Az elmúlt 4 hétben átlag heti 3,5 órát edzettél, a kereted 8 óra. Ha belefér, tegyél be hetente még egy edzést." in body
    assert "Az edzésidőd 14%-a volt erőedzés, a célod 30%. Hetente egy állóképességi edzést cserélj erőedzésre." in body
    assert "napon edzettél" not in body  # 16 training days in 28: a new session still fits
    assert_clean(advice)


def test_near_daily_training_below_the_frame_lengthens_a_session_instead_of_adding_one():
    # 27 sessions on 25 different days, 5.5 hours a week against an 8-hour frame, much more strength than planned.
    strength = [(offset, "Strength / Functional", 50, 0, 0, 0) for offset in range(0, 15)]
    cardio = [(offset, "Cardio", 47.5, 7.0, 0, 0) for offset in [*range(15, 25), 2, 3]]
    block = activities(strength + cardio)
    assert len(block) == 27 and block["date"].nunique() == 25
    advice = build_goal_advice(BASE, block, frame(), today=TODAY)
    body = texts(advice)
    assert "Az elmúlt 4 hétben átlag heti 5,5 órát edzettél, a kereted 8 óra. 28 napból 25 napon edzettél, ezért ne tegyél be újat." in body
    assert "Inkább egy könnyű állóképességi edzésedet nyújtsd meg hetente 10-15 perccel." in body
    assert "Ha belefér" not in body and "erőedzésedet nyújtsd" not in body
    assert "Több az erő a tervezettnél. Egy erőedzés helyett menj el egy könnyű futásra." in body
    assert_clean(advice)

    # The same near-daily rhythm with too little strength lengthens a strength session, in line with the ratio advice.
    light = activities([(offset, "Cardio", 45, 7.0, 0, 0) for offset in range(0, 18)] + [(offset, "Strength / Functional", 30, 0, 0, 0) for offset in range(18, 22)])
    body = texts(build_goal_advice(BASE, light, frame(), today=TODAY))
    assert "28 napból 22 napon edzettél" in body and "Inkább egy erőedzésedet nyújtsd meg" in body
    assert "Hetente egy állóképességi edzést cserélj erőedzésre." in body


def test_stale_data_says_so_and_gives_no_confident_advice():
    advice = build_goal_advice(marathon(14), running_block(shift=10), frame(last_offset=10), today=TODAY)
    assert advice["confidence"] == "cautious" and advice["dataStatus"] == "stale" and advice["dataAgeDays"] == 10
    body = texts(advice)
    assert advice["points"][0]["text"] == "A legfrissebb adatod 10 napos (november 29.). Frissítsd a Garmin-adataidat, addig nem adunk biztos tanácsot."
    assert "%-kal" not in body and "Hetente" not in body and "Heti egy" not in body
    assert_clean(advice)


def test_sparse_data_says_so_and_gives_no_confident_advice():
    advice = build_goal_advice(BASE, activities([(1, "Cardio", 40, 6.0, 0, 0), (3, "Cardio", 30, 5.0, 0, 0)]), frame(), today=TODAY)
    assert advice["confidence"] == "cautious" and advice["dataStatus"] == "sparse"
    body = texts(advice)
    assert "Az elmúlt 4 hétből csak 2 edzésed van meg. Ennyiből még nem tudunk biztos tanácsot adni." in body
    assert "Ha belefér" not in body and "cserélj" not in body
    assert_clean(advice)


def test_no_data_at_all_is_cautious():
    advice = build_goal_advice(marathon(70), activities([]), frame(days=0), today=TODAY)
    assert advice["dataStatus"] == "missing" and advice["confidence"] == "cautious"
    assert_clean(advice)


def test_date_windows_use_an_explicit_unit():
    """NumPy deprecates unit-less timedeltas; a NumPy upgrade must not break the advice windows."""
    with warnings.catch_warnings():
        warnings.filterwarnings("error", message=".*'generic' unit for NumPy timedelta", category=DeprecationWarning)
        fresh = build_goal_advice(marathon(70), running_block(), frame(), today=TODAY)
        missing = build_goal_advice(marathon(70), activities([]), frame(days=0), today=TODAY)
    assert fresh["dataStatus"] == "fresh" and missing["dataStatus"] == "missing"


def test_goal_inputs_round_trip_through_the_snapshot_payload():
    wellness, acts = build_daily_frames(demo_data(120), {})
    inputs = json.loads(json.dumps(goal_inputs_payload(wellness, acts)))
    end = wellness.index[-1]
    assert inputs["referenceDate"] == end.date().isoformat()
    assert len(inputs["frame"]) == 14 and set(inputs["frame"][0]) == {"date", "hybrid_load", "hybrid_tsb", "hrv", "resting_hr", "sleep_score"}
    assert inputs["activities"] and set(inputs["activities"][0]) == {"activityId", "date", "modality", "durationMin", "distanceKm", "ascentM", "descentM"}
    assert all(item["date"] >= (end - pd.Timedelta(27, unit="D")).date().isoformat() for item in inputs["activities"])
    assert len(inputs["activities"]) == int((acts["date"] >= end - pd.Timedelta(27, unit="D")).sum())
    rebuilt, rebuilt_frame = frames_from_inputs(inputs)
    assert list(rebuilt.columns) == goal_advice.ACTIVITY_COLUMNS and len(rebuilt_frame) == 14
    advice = build_goal_advice(marathon(70), rebuilt, rebuilt_frame, today=end.date())
    assert advice["dataStatus"] in {"fresh", "sparse"}
    assert_clean(advice)


def test_dashboard_payload_contains_profile_independent_goal_inputs(tmp_path):
    payload = build_dashboard_payload(tmp_path, allow_demo=True)
    inputs = payload["goalInputs"]
    assert inputs["version"] == 1 and len(inputs["frame"]) == 14 and inputs["activities"]
    assert {"modality", "durationMin", "distanceKm", "ascentM", "descentM", "activityId"} <= set(inputs["activities"][0])
    assert "profile" not in json.dumps(inputs) and "goal_advice" not in payload


def test_old_snapshot_without_goal_inputs_asks_for_a_sync():
    advice = advice_from_snapshot({"today": "2026-12-01"}, {"profile": marathon(30)}, TODAY)
    assert advice["confidence"] == "cautious" and advice["dataStatus"] == "missing"
    assert advice["points"][0]["text"].startswith("Ehhez a tanácshoz frissíteni kell az adataidat.")
    assert "30 nap, vagyis 4 hét van hátra a maratonig." in texts(advice)
    assert_clean(advice)
    assert advice_from_snapshot({}, {"profile": None}, TODAY) is None


def call_dashboard(monkeypatch, snapshot, state=None, state_error=None):
    import api.dashboard as module

    monkeypatch.setattr(module, "current_user", lambda headers: {"id": "u1"})
    monkeypatch.setattr(module, "dashboard_snapshot", lambda user_id: snapshot)
    import user_state

    def load(user_id):
        if state_error:
            raise state_error
        return state

    monkeypatch.setattr(user_state, "load_state", load)
    monkeypatch.setattr(goal_advice, "budapest_today", lambda: TODAY)
    handler = object.__new__(module.handler)
    handler.headers, handler.wfile = {}, BytesIO()
    handler.send_response, handler.send_header, handler.end_headers = Mock(), Mock(), Mock()
    handler.do_GET()
    return handler.send_response.call_args.args[0], json.loads(handler.wfile.getvalue())


def test_dashboard_reads_the_current_profile_without_a_sync(monkeypatch):
    rows = running_block()
    inputs = {"version": 1, "activities": [{"activityId": row.activity_id, "date": row.date.date().isoformat(), "modality": row.modality, "durationMin": row.duration_min, "distanceKm": row.distance_km, "ascentM": row.ascent_m, "descentM": row.descent_m} for row in rows.itertuples()],
              "frame": [{"date": stamp.date().isoformat(), "hybrid_load": 50, "hybrid_tsb": 0, "hrv": 60, "resting_hr": 50, "sleep_score": 80} for stamp in frame().index]}
    status, body = call_dashboard(monkeypatch, {"today": "2026-12-08", "goalInputs": inputs}, {"profile": marathon(70), "checkins": {}, "feedback": {}})
    assert status == 200 and body["goal_advice"]["goalKey"] == goal_key(marathon(70))
    assert "70 nap, vagyis 10 hét" in texts(body["goal_advice"])
    status, body = call_dashboard(monkeypatch, {"today": "2026-12-08", "goalInputs": inputs}, {"profile": BASE, "checkins": {}, "feedback": {}})
    assert body["goal_advice"]["kind"] == "general" and body["goal_advice"]["goalKey"] == goal_key(BASE)


def test_dashboard_stays_200_when_the_advice_fails(monkeypatch):
    status, body = call_dashboard(monkeypatch, {"today": "2026-12-08", "goalInputs": {}}, state_error=RuntimeError("db"))
    assert status == 200 and body["goal_advice"] is None and body["today"] == "2026-12-08"
    status, body = call_dashboard(monkeypatch, {"today": "2026-12-08"}, {"profile": BASE})
    assert status == 200 and body["goal_advice"]["dataStatus"] == "missing"


@pytest.mark.parametrize("profile", [marathon(70), marathon(14), marathon(18), marathon(-3), BASE, {**BASE, "goal": "Erőfejlesztés"}, {**BASE, "eventType": "trek", "hikeKm": 15, "eventDate": "2027-01-05"}])
@pytest.mark.parametrize("data", ["fresh", "stale", "sparse"])
def test_no_forbidden_wording_in_any_case(profile, data):
    acts = {"fresh": running_block(), "stale": running_block(shift=10), "sparse": activities([(1, "Cardio", 30, 5.0, 0, 0)])}[data]
    assert_clean(build_goal_advice(profile, acts, frame(last_offset=10 if data == "stale" else 0, tsb=-25.0), today=TODAY))
