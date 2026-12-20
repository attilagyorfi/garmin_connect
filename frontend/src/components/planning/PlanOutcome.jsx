import { useMemo, useState } from "react";
import { CalendarDays, ChevronRight, ClipboardList, Sparkles, Target } from "lucide-react";
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { MetricHelp } from "../Explainability.jsx";
import { budapestToday } from "../../lib/overviewData.js";
import { formatMinutes } from "../../lib/periods.js";
import { buildPlanOutcomeHistory, buildWeeklyClosure } from "../../lib/planOutcomes.js";

export function PlanOutcomeHistory({
  plans = [],
  activities = [],
  feedback = {},
  loading = false,
}) {
  const [weekCount, setWeekCount] = useState(8),
    history = useMemo(
      () =>
        buildPlanOutcomeHistory(
          plans,
          activities,
          feedback,
          budapestToday(),
          weekCount,
        ),
      [plans, activities, feedback, weekCount],
    );
  return (
    <section
      className="plan-outcome-history card"
      aria-labelledby="plan-outcome-title"
    >
      <header className="plan-outcome-head">
        <div>
          <span className="eyebrow">FEJLŐDÉSTÖRTÉNET</span>
          <h2 id="plan-outcome-title">Terv és tény alakulása</h2>
          <p>
            Hetente, mindig ugyanúgy vetjük össze a tervedet, a
            Garmin-edzéseidet és azt, mennyire érezted nehéznek őket.
          </p>
        </div>
        <div className="plan-history-range" aria-label="Vizsgált időszak">
          {[4, 8, 12].map((count) => (
            <button
              key={count}
              className={weekCount === count ? "active" : ""}
              aria-pressed={weekCount === count}
              onClick={() => setWeekCount(count)}
            >
              {count} HÉT
            </button>
          ))}
        </div>
      </header>
      {loading ? (
        <p className="plan-history-empty">Töltjük a heteidet…</p>
      ) : !history.dataWeeks.length ? (
        <p className="plan-history-empty">
          Ebben az időszakban még nincs terv vagy edzés. Az első rögzített
          hét után itt látod az összevetést.
        </p>
      ) : (
        <>
          <div className="plan-history-metrics">
            <article>
              <strong>
                {history.plannedWeekCount
                  ? formatMinutes(history.plannedTotal)
                  : "—"}
              </strong>
              <MetricHelp
                term="Tervezett edzésidő"
                text="A kiválasztott időszakra előre rögzített edzéspercek összege. Ez a vállalásod, nem az elvégzett edzés."
              >
                <b>TERVEZETT IDŐ</b>
              </MetricHelp>
              <small>
                {history.plannedWeekCount
                  ? `${history.plannedWeekCount} tervezett hétre vállaltad.`
                  : "Ebben az időszakban nincs rögzített terv."}
              </small>
            </article>
            <article>
              <strong>{formatMinutes(history.actualTotal)}</strong>
              <MetricHelp
                term="Tényleges edzésidő"
                text="A Garminból érkezett összes edzésed ideje ezekben a hetekben, a nem tervezettekkel együtt."
              >
                <b>TÉNYLEGES IDŐ</b>
              </MetricHelp>
              <small>Minden Garminból érkezett edzéssel.</small>
            </article>
            <article>
              <strong>
                {history.averageAdherence === null
                  ? "—"
                  : `${history.averageAdherence}%`}
              </strong>
              <MetricHelp
                term="Átlagos tervkövetés"
                text="A lezárt, tervezett hetekben teljesített edzések aránya. A mostani hetet és a terv nélküli heteket nem számítjuk bele."
              >
                <b>ÁTLAGOS TERVKÖVETÉS</b>
              </MetricHelp>
              <small>
                {history.comparableWeeks.length
                  ? `${history.comparableWeeks.length} összevethető lezárt hét alapján.`
                  : "Még nincs lezárt, összevethető hét."}
              </small>
            </article>
            <article>
              <strong>
                {history.feedbackCoverage === null
                  ? "—"
                  : `${history.feedbackCoverage}%`}
              </strong>
              <MetricHelp
                term="RPE-lefedettség"
                text="Az edzéseid ekkora részéhez adtál RPE-t, vagyis rögzítetted, mennyire érezted nehéznek. A hiányzó RPE nem nulla terhelés."
              >
                <b>ÉRTÉKELT EDZÉSEK</b>
              </MetricHelp>
              <small>Minél több, annál biztosabb az értékelés.</small>
            </article>
          </div>
          <div
            className="plan-history-chart"
            role="img"
            aria-label="Heti tervezett és tényleges edzésidő oszlopdiagramja percben"
          >
            <ResponsiveContainer width="100%" height={290}>
              <BarChart
                data={history.weeks}
                margin={{ top: 12, right: 18, left: 12, bottom: 28 }}
              >
                <CartesianGrid stroke="#303231" strokeDasharray="3 4" />
                <XAxis
                  dataKey="label"
                  stroke="#8d9490"
                  tick={{ fontSize: 11 }}
                  label={{
                    value: "Hét kezdete",
                    position: "insideBottom",
                    offset: -18,
                    fill: "#9da39f",
                    fontSize: 11,
                  }}
                />
                <YAxis
                  stroke="#8d9490"
                  tick={{ fontSize: 11 }}
                  width={58}
                  label={{
                    value: "Edzésidő (perc)",
                    angle: -90,
                    position: "insideLeft",
                    fill: "#9da39f",
                    fontSize: 11,
                  }}
                />
                <Tooltip
                  cursor={{ fill: "rgba(255,255,255,.035)" }}
                  formatter={(value, name) => [
                    `${Number(value).toLocaleString("hu-HU")} perc`,
                    name,
                  ]}
                  labelFormatter={(label) => `Hét kezdete: ${label}`}
                  contentStyle={{
                    background: "#171918",
                    border: "1px solid #3a3d3b",
                    borderRadius: 8,
                    color: "#f2f4f3",
                  }}
                />
                <Bar
                  dataKey="plannedMinutesChart"
                  name="Tervezett idő"
                  fill="#737977"
                  radius={[4, 4, 0, 0]}
                />
                <Bar
                  dataKey="actualMinutesChart"
                  name="Tényleges idő"
                  fill="var(--accent)"
                  radius={[4, 4, 0, 0]}
                />
              </BarChart>
            </ResponsiveContainer>
            <p>
              <b>X tengely:</b> hét kezdete · <b>Y tengely:</b> edzésidő
              (perc). A szürke oszlop a terv, a színes a Garminból érkezett
              edzés. Ahol nincs oszlop, ott a terv vagy az edzésadat hiányzik,
              nem nulla.
            </p>
          </div>
          <article className="plan-history-insight">
            <Sparkles size={20} aria-hidden="true" />
            <div>
              <h3>Mit tanulhatunk az eddigi hetekből?</h3>
              <p>{history.insight}</p>
            </div>
          </article>
          <div className="plan-history-table-wrap" tabIndex={0} role="region" aria-label="Tervek és teljesítések táblázata (vízszintesen görgethető)">
            <table className="plan-history-table mobile-cards">
              <thead>
                <tr>
                  <th>HÉT</th>
                  <th>TERV / TÉNY IDŐ</th>
                  <th>TERVKÖVETÉS</th>
                  <th>ÁTLAGOS RPE</th>
                  <th>TERVMÓDOSÍTÁS</th>
                  <th>ÉRTÉKELÉS</th>
                </tr>
              </thead>
              <tbody>
                {[...history.dataWeeks].reverse().map((week) => (
                  <tr key={week.from}>
                    <td data-label="HÉT">{week.periodLabel}</td>
                    <td data-label="TERV / TÉNY IDŐ">
                      {week.weekPlans.length
                        ? formatMinutes(week.plannedMinutes)
                        : "Nincs terv"}{" "}
                      /{" "}
                      {week.weekActivities.length
                        ? formatMinutes(week.actualMinutes)
                        : "Nincs edzésadat"}
                    </td>
                    <td data-label="TERVKÖVETÉS">
                      {week.adherence === null ? "Nincs terv" : `${week.adherence}%`}
                    </td>
                    <td data-label="ÁTLAGOS RPE">
                      {week.averageRpe === null
                        ? "Nincs adat"
                        : `${week.averageRpe.toLocaleString("hu-HU", { maximumFractionDigits: 1 })} / 10`}
                    </td>
                    <td data-label="TERVMÓDOSÍTÁS">
                      {week.adjustment === null
                        ? "Nincs rögzített módosítás"
                        : `${week.adjustment > 0 ? "+" : ""}${week.adjustment.toLocaleString("hu-HU", { maximumFractionDigits: 1 })}% edzésidő`}
                    </td>
                    <td data-label="ÉRTÉKELÉS">
                      <span className={`plan-history-status ${week.statusTone}`}>
                        {week.status}
                      </span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="plan-history-note">
            Az összegzés azt mutatja, mi járt együtt a saját előzményeidben,
            de nem bizonyít ok-okozati kapcsolatot, és nem helyettesít szakmai
            vagy orvosi döntést. A hiányzó adatokat nem tekintjük nullának.
          </p>
        </>
      )}
    </section>
  );
}
export function WeeklyClosureCard({
  plans = [],
  activities = [],
  feedback = {},
  loading = false,
  onNavigate,
}) {
  const today = budapestToday(),
    closure = useMemo(
      () => buildWeeklyClosure(plans, activities, feedback, today),
      [plans, activities, feedback, today],
    );
  if (loading) {
    return (
      <section className="weekly-closure card" aria-live="polite">
        <span className="eyebrow">HETI LEZÁRÁS</span>
        <p className="weekly-closure-empty">Töltjük a heti adataidat…</p>
      </section>
    );
  }
  if (!closure) {
    return (
      <section className="weekly-closure card">
        <span className="eyebrow">HETI LEZÁRÁS</span>
        <h2>Még nincs értékelhető hét</h2>
        <p className="weekly-closure-empty">
          Az első edzés vagy heti terv után itt látod, mi teljesült, mennyi
          visszajelzést adtál, és mit tegyél a következő héten.
        </p>
        <button className="weekly-closure-action" onClick={() => onNavigate("Naptár")}>
          ELSŐ HÉT MEGTERVEZÉSE <ChevronRight size={16} />
        </button>
      </section>
    );
  }
  return (
    <section className="weekly-closure card" aria-labelledby="weekly-closure-title">
      <header className="weekly-closure-head">
        <div>
          <span className="eyebrow">
            HETI LEZÁRÁS · {closure.isCurrent ? "MOSTANI HÉT" : "LEZÁRT HÉT"}
          </span>
          <h2 id="weekly-closure-title">{closure.periodLabel}</h2>
          <p>
            A legutóbbi adataidból összefoglaljuk, mi történt, és mi legyen a
            következő, óvatos lépés.
          </p>
        </div>
        <button
          className="weekly-closure-action"
          onClick={() => onNavigate("Cél", { openAdaptive: true })}
        >
          KÖVETKEZŐ HÉT TERVEZÉSE <ChevronRight size={16} />
        </button>
      </header>
      <div className="weekly-closure-metrics" aria-label="A hét fő számai">
        <span>
          <strong>{closure.weekActivities.length}</strong>
          <b>EDZÉS</b>
          <small>Ennyi külön Garmin-edzés került erre a hétre.</small>
        </span>
        <span>
          <strong>{formatMinutes(closure.actualMinutes)}</strong>
          <b>EDZÉSIDŐ</b>
          <small>
            {closure.plannedMinutes
              ? `${formatMinutes(closure.plannedMinutes)} volt betervezve.`
              : "Erre a hétre nem volt előre rögzített időterv."}
          </small>
        </span>
        <span>
          <strong>
            {closure.adherence === null ? "—" : `${closure.adherence}%`}
          </strong>
          <b>TERVKÖVETÉS</b>
          <small>
            {closure.weekPlans.length
              ? `${closure.completed} / ${closure.weekPlans.length} tervhez találtunk edzést.`
              : "Terv nélkül ezt nem tudjuk kiszámolni."}
          </small>
        </span>
        <span>
          <strong>
            {closure.feedbackCount} / {closure.weekActivities.length}
          </strong>
          <b>VISSZAJELZÉS</b>
          <small>
            {closure.averageRpe === null
              ? "Nincs rögzített RPE (edzésérzet). Ez nem nulla terhelés."
              : `Átlagos rögzített RPE: ${closure.averageRpe.toLocaleString("hu-HU", { maximumFractionDigits: 1 })} / 10.`}
          </small>
        </span>
      </div>
      <div className="weekly-closure-insights">
        <article>
          <span>1</span>
          <div>
            <h3>Mi teljesült?</h3>
            <p>{closure.completedText}</p>
          </div>
        </article>
        <article>
          <span>2</span>
          <div>
            <h3>Mit jelez?</h3>
            <p>{closure.signalText}</p>
          </div>
        </article>
        <article className="next-step">
          <span>3</span>
          <div>
            <h3>Következő döntés</h3>
            <p>{closure.nextDecision}</p>
          </div>
        </article>
      </div>
      <p className="weekly-closure-note">
        Ez segítség a döntésedhez, nem orvosi minősítés. A hiányzó tervet
        vagy visszajelzést nem vesszük nullának.
      </p>
    </section>
  );
}
export function PlanningFlow({ active, profile, plans = [], feedback = {}, onNavigate }) {
  const today = budapestToday(),
    nextPlan = [...plans]
      .filter((plan) => plan.date >= today)
      .sort((a, b) => a.date.localeCompare(b.date))[0],
    steps = [
      {
        id: "Cél",
        Icon: Target,
        label: "1. Cél",
        detail: profile.eventName || profile.goal,
      },
      {
        id: "Naptár",
        Icon: CalendarDays,
        label: "2. Terv",
        detail: nextPlan
          ? `Következő: ${new Date(`${nextPlan.date}T12:00:00`).toLocaleDateString("hu-HU", { month: "short", day: "numeric" })}`
          : "Még nincs következő edzés",
        context: nextPlan ? { calendarDate: nextPlan.date } : {},
      },
      {
        id: "Napló",
        Icon: ClipboardList,
        label: "3. Visszajelzés",
        detail: `${Object.keys(feedback || {}).length} értékelt edzés`,
      },
    ];
  return (
    <nav
      className="planning-flow card"
      aria-label="Cél, edzésterv és visszajelzés lépései"
    >
      <div className="planning-flow-intro">
        <span className="eyebrow">A TERVEZÉS LÉPÉSEI</span>
        <p>A célodból heti terv lesz, az edzéseidből pedig a következő döntés.</p>
      </div>
      <div className="planning-flow-steps">
        {steps.map(({ id, Icon, label, detail, context }) => (
          <button
            type="button"
            key={id}
            className={active === id ? "active" : ""}
            aria-current={active === id ? "step" : undefined}
            onClick={() => onNavigate(id, context || {})}
          >
            <Icon size={19} aria-hidden="true" />
            <span>
              <b>{label}</b>
              <small>{detail}</small>
            </span>
            {id !== "Napló" && <ChevronRight size={16} aria-hidden="true" />}
          </button>
        ))}
      </div>
    </nav>
  );
}
