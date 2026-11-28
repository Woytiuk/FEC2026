import { LEVELS } from "./api";

const FACTOR_LABEL = {
  fire_proximity: "fire nearby",
  fire_weather: "fire weather",
  burn_likelihood: "burn likelihood",
  fuel: "fuel",
  exposure: "population",
  evacuation_difficulty: "few road exits",
  medical_access: "far from hospital",
};

function formatPopulation(w) {
  const n = w.population?.toLocaleString() ?? "?";
  return w.population_estimated ? `~${n}` : n;
}

// Sidebar of urgent warnings for the selected day: tier counts, then one card
// per community, most urgent first (the backend sorts by tier, then risk).
function WarningsPanel({
  date,
  counts,
  warnings,
  error,
  loading,
  includeAdvisories,
  onIncludeAdvisoriesChange,
  selectedId,
  onSelect,
}) {
  const levels = includeAdvisories ? LEVELS : LEVELS.filter((l) => l.level !== "advisory");

  return (
    <aside className="warnings">
      <h2>Urgent Warnings</h2>
      {date && <div className="warnings-date">{date} (2024 replay)</div>}

      {counts && (
        <div className="warning-counts">
          {levels.map((l) => (
            <span key={l.level} className={`badge badge-${l.level}`} title={l.label}>
              {counts[l.level]} {l.label}
            </span>
          ))}
        </div>
      )}

      <label className="warnings-toggle">
        <input
          type="checkbox"
          checked={includeAdvisories}
          onChange={(e) => onIncludeAdvisoriesChange(e.target.checked)}
        />
        Show advisories
      </label>

      {error && <p className="warnings-error">Warnings unavailable: {error}</p>}
      {!error && loading && <p className="empty">Loading warnings…</p>}
      {!error && !loading && warnings.length === 0 && (
        <p className="empty">No active warnings</p>
      )}

      <ul className="warning-list">
        {warnings.map((w) => (
          <li key={w.community_id}>
            <button
              type="button"
              className={`warning-card card-${w.warning_level}${
                w.community_id === selectedId ? " selected" : ""
              }`}
              onClick={() => onSelect(w.community_id)}
            >
              <div className="card-head">
                <span className="card-name">{w.community}</span>
                <span className={`badge badge-${w.warning_level}`}>{w.warning_label}</span>
              </div>
              <div className="card-reason">{w.warning_reason}</div>
              <div className="card-meta">
                Risk {w.risk_score.toFixed(0)} · Pop. {formatPopulation(w)} · {w.road_exits}{" "}
                {w.road_exits === 1 ? "road" : "roads"} out
              </div>
              {w.top_factors?.length > 0 && (
                <div className="card-drivers">
                  Drivers: {w.top_factors.map((f) => FACTOR_LABEL[f] ?? f).join(", ")}
                </div>
              )}
            </button>
          </li>
        ))}
      </ul>
    </aside>
  );
}

export default WarningsPanel;
