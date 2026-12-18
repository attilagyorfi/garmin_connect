"""Goal-aligned advice for the Cél page: deterministic, no AI call, no network.

The sync stores a small, profile-independent `goalInputs` block in the dashboard snapshot (the last 28 days of
activities and the last 14 daily load/recovery rows). On every dashboard read the advice is rebuilt from that block
and the user's *current* saved profile, so a goal change shows up without a new sync. The analytics engine
(event_preparation_analysis, deload_taper_recommendation, mountain_readiness) does the counting; this module only
picks the relevant numbers and writes short, plain Hungarian sentences. Raw analytics wording never reaches the UI.
"""
from __future__ import annotations

import logging
import math
from datetime import date
from typing import Any

import pandas as pd

from analytics import deload_taper_recommendation, event_preparation_analysis, mountain_readiness


ACTIVITY_DAYS, FRAME_DAYS, STALE_AFTER_DAYS, MIN_ACTIVITIES = 28, 14, 7, 4
# Training on 5 or more days a week on average (20 of 28 days): more time should come from longer sessions, not new ones.
BUSY_TRAINING_DAYS = 20
ACTIVITY_COLUMNS = ["activity_id", "date", "modality", "duration_min", "distance_km", "ascent_m", "descent_m"]
FRAME_COLUMNS = ["hybrid_load", "hybrid_tsb", "hrv", "resting_hr", "sleep_score"]
CARDIO, STRENGTH = "Cardio", "Strength / Functional"
# Profile eventType -> (name in a sentence, event_type for analytics, distance in km). Hikes take km/szint from the profile.
RACES = {"marathon": ("a maratonig", "maraton", 42.2), "half": ("a félmaratonig", "félmaraton", 21.1), "10k": ("a 10 km-es versenyig", "10 km", 10.0), "5k": ("az 5 km-es versenyig", "5 km", 5.0)}
HIKES = {"hike": ("a túráig", "hegyi túra"), "trek": ("a többnapos túráig", "trek")}
MONTHS = ["január", "február", "március", "április", "május", "június", "július", "augusztus", "szeptember", "október", "november", "december"]
# Fatigue signals from deload_taper_recommendation, in words.
SIGNALS = {
    "tartósan_alacsony_tsb": "napok óta nagy a fáradtságod a terhelési mérleg szerint",
    "gyors_terhelésnövekedés": "a múlt héthez képest több mint 20%-kal nőtt a terhelésed",
    "csökkenő_hrv": "csökken a HRV-d (a szívverések közti ingadozás)",
    "emelkedő_nyugalmi_pulzus": "emelkedik a nyugalmi pulzusod",
    "romló_alvás": "romlik az alvásod",
    "alacsony_motiváció": "több reggel alacsony volt a kedved edzeni",
    "ismételt_magas_rpe": "több edzést nagyon nehéznek éreztél",
}


def budapest_today() -> date:
    return pd.Timestamp.now(tz="Europe/Budapest").date()


def _num(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _fmt(value: float, digits: int = 0) -> str:
    """Hungarian number: decimal comma, no trailing ,0."""
    rounded = round(float(value), digits)
    text = f"{rounded:.{digits}f}".replace(".", ",") if digits else str(int(rounded))
    return text[:-2] if text.endswith(",0") else text


def _key_number(value: Any) -> str:
    number = _num(value)
    return "" if number is None else f"{number:g}"


def goal_key(profile: dict[str, Any] | None) -> str:
    """Identifies the goal an advice was written for. The frontend builds the same string (lib/goalAdvice.js)."""
    profile = profile or {}
    parts = [profile.get("goal") or "", profile.get("eventType") or "", profile.get("eventDate") or ""]
    parts += [_key_number(profile.get(key)) for key in ("hikeKm", "hikeGainM", "weeklyHours", "strengthRatio")]
    return "|".join(str(part) for part in parts)


def _event_day(profile: dict[str, Any]) -> date | None:
    try:
        return date.fromisoformat(str(profile.get("eventDate") or ""))
    except ValueError:
        return None


def analytics_goal(profile: dict[str, Any]) -> dict[str, Any]:
    """The profile's camelCase fields, translated explicitly to the analytics keys."""
    event_type = str(profile.get("eventType") or "")
    event_day = _event_day(profile)
    goal: dict[str, Any] = {"event_date": event_day.isoformat() if event_day else None}
    if event_type in RACES:
        goal.update(event_type=RACES[event_type][1], distance_km=RACES[event_type][2], elevation_m=None)
    elif event_type in HIKES:
        goal.update(event_type=HIKES[event_type][1], distance_km=_num(profile.get("hikeKm")), elevation_m=_num(profile.get("hikeGainM")))
    else:
        goal.update(event_type=str(profile.get("goal") or "").lower(), distance_km=None, elevation_m=None)
    return goal


def goal_kind(profile: dict[str, Any]) -> str:
    event_type = str(profile.get("eventType") or "")
    if event_type in RACES:
        return "event"
    if event_type in HIKES or profile.get("goal") == "Hegyi állóképesség":
        return "hike"
    return "general"


# --- snapshot side -------------------------------------------------------------------------------------------------

def _clean(value: Any) -> Any:
    if isinstance(value, (pd.Timestamp, date)):
        return value.isoformat()[:10]
    number = _num(value)
    return None if number is None else round(number, 2)


def goal_inputs_payload(wellness: pd.DataFrame, activities: pd.DataFrame) -> dict[str, Any]:
    """The profile-independent inputs the advice needs, stored with the dashboard snapshot at sync time."""
    end = wellness.index[-1].normalize() if not wellness.empty else pd.Timestamp(budapest_today())
    recent = activities[activities["date"] >= end - pd.Timedelta(ACTIVITY_DAYS - 1, unit="D")] if not activities.empty else activities
    rows = []
    for _, row in recent.sort_values("date").iterrows():
        rows.append({
            "activityId": str(row["activity_id"]), "date": row["date"].date().isoformat(), "modality": str(row["modality"]),
            "durationMin": _clean(row.get("duration_min")) or 0, "distanceKm": _clean(row.get("distance_km")) or 0,
            "ascentM": _clean(row.get("ascent_m")) or 0, "descentM": _clean(row.get("descent_m")) or 0,
        })
    frame = [
        {"date": stamp.date().isoformat(), **{column: _clean(row.get(column)) for column in FRAME_COLUMNS}}
        for stamp, row in wellness.tail(FRAME_DAYS).iterrows()
    ]
    return {"version": 1, "referenceDate": end.date().isoformat(), "activities": rows, "frame": frame}


def frames_from_inputs(inputs: dict[str, Any]) -> tuple[pd.DataFrame, pd.DataFrame]:
    activities = pd.DataFrame([{
        "activity_id": str(item.get("activityId") or ""), "date": item.get("date"), "modality": item.get("modality") or "",
        "duration_min": _num(item.get("durationMin")) or 0.0, "distance_km": _num(item.get("distanceKm")) or 0.0,
        "ascent_m": _num(item.get("ascentM")) or 0.0, "descent_m": _num(item.get("descentM")) or 0.0,
    } for item in inputs.get("activities") or []], columns=ACTIVITY_COLUMNS)
    activities["date"] = pd.to_datetime(activities["date"], errors="coerce").dt.normalize()
    activities = activities.dropna(subset=["date"])
    frame = pd.DataFrame(inputs.get("frame") or [], columns=["date", *FRAME_COLUMNS])
    frame["date"] = pd.to_datetime(frame["date"], errors="coerce").dt.normalize()
    frame = frame.dropna(subset=["date"]).set_index("date").sort_index()
    for column in FRAME_COLUMNS:
        frame[column] = pd.to_numeric(frame[column], errors="coerce")
    frame["hybrid_load"] = frame["hybrid_load"].fillna(0.0)
    return activities, frame


# --- advice --------------------------------------------------------------------------------------------------------

def _point(fact: str, figure: str | None, advice: str = "") -> dict[str, str | None]:
    return {"fact": fact, "advice": advice, "figure": figure}


def _day_label(day: date) -> str:
    return f"{MONTHS[day.month - 1]} {day.day}."


def _days_left_point(profile: dict[str, Any], today: date) -> dict[str, Any] | None:
    event_day = _event_day(profile)
    if not event_day:
        return None
    event_type = str(profile.get("eventType") or "")
    target = RACES.get(event_type, HIKES.get(event_type, ("az eseményig",)))[0]
    days = (event_day - today).days
    if days < 0:
        return _point(f"A célod dátuma {-days} napja elmúlt.", f"{-days} nap", "Állíts be új célt, hogy ahhoz igazíthassuk a tanácsot.")
    weeks = days // 7
    span = f"{days} nap" + (f", vagyis {weeks} hét" if weeks >= 2 else "")
    return _point(f"{span} van hátra {target}.", f"{days} nap")


def _taper_point(profile: dict[str, Any], frame: pd.DataFrame, checkins: dict, feedback: dict, today: date) -> tuple[dict[str, Any] | None, bool]:
    """Easing before the event (≤21 days) or a lighter week on repeated fatigue signals.
    The second value is True when the point already says how many days are left (it replaces the countdown)."""
    goal = analytics_goal(profile)
    recommendation = deload_taper_recommendation(frame, [goal] if goal.get("event_date") else [], checkins, feedback, today)
    event_day = _event_day(profile)
    days = (event_day - today).days if event_day else None
    start, ready = ("indulsz", "pihenten indulj") if goal_kind(profile) == "hike" else ("rajtolsz", "pihenten állj rajthoz")
    if recommendation["type"] == "taper":
        pct, length = recommendation["reduction_pct"], recommendation["duration_days"]
        return _point(
            f"{days} nap múlva {start}. Itt az ideje a visszaterhelésnek, vagyis az indulás előtti könnyítésnek.", f"−{pct}%",
            f"A következő {length} napban kb. {pct}%-kal kevesebbet eddz. Pár rövid, gyors szakaszt megtarthatsz, így friss maradsz.",
        ), True
    if days is not None and 15 <= days <= 21:
        return _point(
            f"{days} nap múlva {start}, a jövő héttől jön a visszaterhelés.", f"{days} nap",
            f"Ezen a héten még tartsd a szokásos terhelést. Utána fokozatosan kevesebbet eddz, hogy {ready}.",
        ), True
    if recommendation["type"] == "deload":
        signals = [SIGNALS[rule] for rule in recommendation["rules"] if rule in SIGNALS]
        pct = recommendation["reduction_pct"]
        return _point(
            f"{len(signals)} fáradtságjel is látszik egyszerre, például {' és '.join(signals[:2])}.", f"−{pct}%",
            f"Tarts könnyebb hetet: {recommendation['duration_days']} napig eddz kb. {pct}%-kal kevesebbet.",
        ), False
    return None, False


def _event_points(profile: dict[str, Any], activities: pd.DataFrame, today: date) -> list[dict[str, Any]]:
    goal = analytics_goal(profile)
    analysis = event_preparation_analysis(goal, activities, today)
    gaps = set(analysis["gaps"])
    days = analysis["days_left"]
    building = days is None or days > 21
    target_km = float(goal.get("distance_km") or 0)
    points = []
    longest = analysis["longest_session_min"]
    long_advice = ""
    if "hiányzik a hosszú állóképességi edzés" in gaps:
        long_advice = "Hetente egyszer menj el egy legalább 90 perces, nyugodt tempójú hosszú futásra." if building else "Most már ne pótold be, a rajt előtt a pihenés fontosabb."
    points.append(_point(f"Az elmúlt 4 hétben a leghosszabb állóképességi edzésed {longest} perc volt.", f"{longest} perc", long_advice))
    distance = analysis["distance_28d_km"]
    distance_advice = ""
    if "kevés eseményspecifikus táv az utóbbi 4 héten" in gaps and building:
        distance_advice = f"A célod alapján 4 hét alatt legalább {_fmt(target_km * 1.5)} km kellene. Hetente legfeljebb 10%-kal növeld a távot."
    points.append(_point(f"4 hét alatt {_fmt(distance, 1)} km-t tettél meg az állóképességi edzéseiden.", f"{_fmt(distance, 1)} km", distance_advice))
    strength = analysis["strength_sessions_28d"]
    strength_advice = "Heti egy rövid erőedzés is sokat segít a lábadnak." if strength < 4 and building else ""
    points.append(_point(f"4 hét alatt {strength} erőedzésed volt.", f"{strength} alkalom", strength_advice))
    return points


MOUNTAIN_ORDER = ["Szintemelkedés", "Táv", "Hosszú nap", "Lejtmeneti kitettség", "Egymást követő hosszú napok", "Erőalap"]


def _mountain_points(profile: dict[str, Any], activities: pd.DataFrame, feedback: dict, today: date) -> list[dict[str, Any]]:
    goal = analytics_goal(profile)
    result = mountain_readiness(activities, feedback, goal, today)
    if result["score"] is None:
        return []
    metrics = result["metrics"]
    target_km, target_gain = float(goal.get("distance_km") or 25), float(goal.get("elevation_m") or 1000)
    points = [_point(f"A hegyi felkészültséged {result['score']} pont a 100-ból az elmúlt 4 hét alapján.", f"{result['score']}/100")]
    texts = {
        "Szintemelkedés": (f"4 hét alatt {_fmt(metrics['ascent_28d_m'])} m szintet másztál.", f"{_fmt(metrics['ascent_28d_m'])} m", f"A célhoz kb. {_fmt(target_gain * 1.5)} m kellene. Keress emelkedős útvonalat."),
        "Táv": (f"4 hét alatt {_fmt(metrics['distance_28d_km'], 1)} km-t tettél meg.", f"{_fmt(metrics['distance_28d_km'], 1)} km", f"A célhoz kb. {_fmt(target_km * 1.5)} km kellene."),
        "Hosszú nap": (f"A leghosszabb napod {metrics['longest_day_min']} perc mozgás volt.", f"{metrics['longest_day_min']} perc", "Iktass be egy legalább 3 órás túrát."),
        "Lejtmeneti kitettség": (f"4 hét alatt {_fmt(metrics['descent_28d_m'])} m-t mentél lefelé.", f"{_fmt(metrics['descent_28d_m'])} m", "A lejtő terheli leginkább a combodat, ezt is gyakorold."),
        "Egymást követő hosszú napok": (f"{metrics['back_to_back_pairs']}-szor volt két egymást követő, legalább egyórás napod.", f"{metrics['back_to_back_pairs']} pár", "Próbálj ki egy hétvégét két hosszabb túrával egymás után."),
        "Erőalap": (f"4 hét alatt {metrics['strength_sessions']} erőedzésed volt.", f"{metrics['strength_sessions']} alkalom", "Heti egy-két erőedzés kell a térdednek és a combodnak."),
    }
    # Pack weight is not recorded in the app's workout feedback, so a missing pack session is not a real gap here.
    gaps = [name for name in MOUNTAIN_ORDER if name in result["gaps"]]
    for name in gaps[:2]:
        points.append(_point(*texts[name]))
    if not gaps:
        points.append(_point(f"4 hét alatt {_fmt(metrics['distance_28d_km'], 1)} km és {_fmt(metrics['ascent_28d_m'])} m szint gyűlt össze.", f"{_fmt(metrics['ascent_28d_m'])} m", "Ez jó alap, tartsd ezt a szintet."))
    return points


def _general_points(profile: dict[str, Any], activities: pd.DataFrame) -> list[dict[str, Any]]:
    weekly_hours = float(_num(profile.get("weeklyHours")) or 8)
    strength_target = float(_num(profile.get("strengthRatio")) or 0)
    total = float(activities["duration_min"].sum()) if not activities.empty else 0.0
    strength_minutes = float(activities.loc[activities["modality"] == STRENGTH, "duration_min"].sum()) if not activities.empty else 0.0
    actual_hours = total / 4 / 60
    share = round(strength_minutes / total * 100) if total else 0
    training_days = int(activities["date"].dt.normalize().nunique()) if not activities.empty else 0
    if actual_hours < weekly_hours * 0.8 and training_days >= BUSY_TRAINING_DAYS:
        # Near-daily training leaves no free day for a new session; a longer one fits better. With much strength
        # work the ratio advice below asks for more cardio, so the longer session is cardio too, and vice versa.
        longer = "egy erőedzésedet" if share < strength_target - 10 else "egy könnyű állóképességi edzésedet" if share > strength_target + 10 else "egy könnyű edzésedet"
        frame_advice = f"28 napból {training_days} napon edzettél, ezért ne tegyél be újat. Inkább {longer} nyújtsd meg hetente 10-15 perccel."
    elif actual_hours < weekly_hours * 0.8:
        frame_advice = "Ha belefér, tegyél be hetente még egy edzést."
    elif actual_hours > weekly_hours * 1.15:
        frame_advice = "Ez több a tervezettnél. Most ne emeld tovább."
    else:
        frame_advice = "Ez illik a keretedhez, így tartsd."
    if share < strength_target - 10:
        ratio_advice = "Hetente egy állóképességi edzést cserélj erőedzésre."
    elif share > strength_target + 10:
        ratio_advice = "Több az erő a tervezettnél. Egy erőedzés helyett menj el egy könnyű futásra."
    else:
        ratio_advice = "Jó az arány, maradhat így."
    points = [
        _point(f"Az elmúlt 4 hétben átlag heti {_fmt(actual_hours, 1)} órát edzettél, a kereted {_fmt(weekly_hours)} óra.", f"{_fmt(actual_hours, 1)} óra/hét", frame_advice),
        _point(f"Az edzésidőd {share}%-a volt erőedzés, a célod {_fmt(strength_target)}%.", f"{share}% erő", ratio_advice),
    ]
    cardio = activities[activities["modality"] == CARDIO] if not activities.empty else activities
    if profile.get("goal") == "Futóteljesítmény" and not cardio.empty:
        longest = round(float(cardio["duration_min"].max()))
        points.append(_point(f"Az elmúlt 4 hétben a leghosszabb állóképességi edzésed {longest} perc volt.", f"{longest} perc"))
    return points


def _freshness(activities: pd.DataFrame, frame: pd.DataFrame, today: date) -> tuple[date | None, int | None]:
    days = [value.date() for value in [activities["date"].max() if not activities.empty else None, frame.index.max() if not frame.empty else None] if value is not None and not pd.isna(value)]
    latest = max(days) if days else None
    return latest, (today - latest).days if latest else None


def _frame_point(profile: dict[str, Any]) -> dict[str, Any]:
    return _point(f"A heti kereted {_fmt(_num(profile.get('weeklyHours')) or 8)} óra, ebből {_fmt(_num(profile.get('strengthRatio')) or 0)}% erőedzés.", f"{_fmt(_num(profile.get('weeklyHours')) or 8)} óra/hét")


def _render(points: list[dict[str, Any]], cautious: bool) -> list[dict[str, str | None]]:
    output = []
    for point in points[:4]:
        text = point["fact"] if cautious or not point["advice"] else f"{point['fact']} {point['advice']}"
        output.append({"text": text, "figure": point["figure"]})
    return output


def build_goal_advice(
    profile: dict[str, Any] | None, activities: pd.DataFrame, frame: pd.DataFrame,
    checkins: dict[str, Any] | None = None, feedback: dict[str, Any] | None = None, today: date | None = None,
) -> dict[str, Any]:
    """Advice for the current goal from the last 28 days of activities and the last 14 daily load rows."""
    profile, checkins, feedback = profile or {}, checkins or {}, feedback or {}
    today = today or budapest_today()
    kind = goal_kind(profile)
    window_start = pd.Timestamp(today) - pd.Timedelta(ACTIVITY_DAYS - 1, unit="D")
    recent = activities[(activities["date"] >= window_start) & (activities["date"] <= pd.Timestamp(today))] if not activities.empty else activities
    latest, age = _freshness(activities, frame, today)
    status = "missing" if latest is None else "stale" if age > STALE_AFTER_DAYS else "sparse" if len(recent) < MIN_ACTIVITIES else "fresh"
    cautious = status != "fresh"

    points: list[dict[str, Any]] = []
    if status == "missing":
        points.append(_point("Az elmúlt 4 hétből nincs edzésadatod.", "0 edzés", "Indíts szinkront a Ma oldalon, és utána igazítjuk a tanácsot a célodhoz."))
    elif status == "stale":
        points.append(_point(f"A legfrissebb adatod {age} napos ({_day_label(latest)}).", f"{age} nap", "Frissítsd a Garmin-adataidat, addig nem adunk biztos tanácsot."))
    elif status == "sparse":
        points.append(_point(f"Az elmúlt 4 hétből csak {len(recent)} edzésed van meg.", f"{len(recent)} edzés", "Ennyiből még nem tudunk biztos tanácsot adni."))
    # The warning keeps its advice; the goal points below then show facts only.
    if cautious:
        points[0] = {**points[0], "fact": f"{points[0]['fact']} {points[0]['advice']}", "advice": ""}

    days_left = _days_left_point(profile, today)
    taper, replaces_countdown = _taper_point(profile, frame, checkins, feedback, today) if not cautious else (None, False)
    if days_left and not replaces_countdown:
        points.append(days_left)
    if taper:
        points.append(taper)
    if status != "missing":
        if kind == "event":
            points += _event_points(profile, recent, today)
        elif kind == "hike":
            points += _mountain_points(profile, recent, feedback, today)
        else:
            points += _general_points(profile, recent)
    if len(points) < 2:
        points.append(_frame_point(profile))
    return {
        "goalKey": goal_key(profile), "kind": kind, "confidence": "cautious" if cautious else "normal",
        "dataStatus": status, "latestDataDay": latest.isoformat() if latest else None, "dataAgeDays": age,
        "today": today.isoformat(), "points": _render(points, cautious),
    }


def missing_inputs_advice(profile: dict[str, Any] | None, today: date | None = None) -> dict[str, Any]:
    """An older snapshot has no goalInputs: ask for a fresh sync instead of guessing."""
    profile, today = profile or {}, today or budapest_today()
    points = [_point("Ehhez a tanácshoz frissíteni kell az adataidat.", None, "Indíts szinkront a Ma oldalon, és utána a célodhoz igazítjuk.")]
    points[0] = {**points[0], "fact": f"{points[0]['fact']} {points[0]['advice']}", "advice": ""}
    points.append(_days_left_point(profile, today) or _frame_point(profile))
    return {
        "goalKey": goal_key(profile), "kind": goal_kind(profile), "confidence": "cautious", "dataStatus": "missing",
        "latestDataDay": None, "dataAgeDays": None, "today": today.isoformat(), "points": _render(points, True),
    }


def advice_from_snapshot(snapshot: dict[str, Any], state: dict[str, Any], today: date | None = None) -> dict[str, Any] | None:
    profile = state.get("profile")
    if not profile:
        return None
    inputs = snapshot.get("goalInputs")
    if not isinstance(inputs, dict):
        return missing_inputs_advice(profile, today)
    activities, frame = frames_from_inputs(inputs)
    return build_goal_advice(profile, activities, frame, state.get("checkins"), state.get("feedback"), today)


def goal_advice_for_user(user_id: str, snapshot: dict[str, Any]) -> dict[str, Any] | None:
    """Read-time advice for the dashboard response. A failure here never breaks the dashboard."""
    try:
        from user_state import load_state

        return advice_from_snapshot(snapshot, load_state(user_id))
    except Exception as exc:  # noqa: BLE001 - the dashboard must still load
        logging.getLogger(__name__).error("goal_advice_failed type=%s", type(exc).__name__)
        return None
