import { useEffect, useState } from "react";
import "./App.css";
import MapView from "./MapView";
import WarningsPanel from "./WarningsPanel";
import { getJSON } from "./api";

function App() {
  const [meta, setMeta] = useState(null);
  const [metaError, setMetaError] = useState(null);
  const [dateIndex, setDateIndex] = useState(0);
  // Result for one date: { date, data } or { date, error }.
  const [result, setResult] = useState(null);
  const [includeAdvisories, setIncludeAdvisories] = useState(false);
  const [selectedId, setSelectedId] = useState(null);

  useEffect(() => {
    getJSON("/ab/meta").then(setMeta).catch((err) => setMetaError(err.message));
  }, []);

  const date = meta?.dates[dateIndex];

  // Always fetch every tier; the Advisory toggle only filters what is shown.
  useEffect(() => {
    if (!date) return;
    let cancelled = false;
    getJSON(`/ab/warnings?date=${date}&min_level=advisory`)
      .then((data) => !cancelled && setResult({ date, data }))
      .catch((err) => !cancelled && setResult({ date, error: err.message }));
    return () => {
      cancelled = true;
    };
  }, [date]);

  // Keep showing the previous day's list while the new one loads.
  const warnings = result?.data;
  const warningsError = result && result.date === date ? result.error : null;
  const shown = (warnings?.warnings ?? []).filter(
    (w) => includeAdvisories || w.warning_level !== "advisory"
  );
  const selected = shown.find((w) => w.community_id === selectedId) ?? null;

  return (
    <div className="app">
      <header className="header">
        <h1>Wildfire Watch</h1>
      </header>

      <div className="main">
        <MapView
          meta={meta}
          metaError={metaError}
          dateIndex={dateIndex}
          onDateIndexChange={setDateIndex}
          warnings={shown}
          selected={selected}
          onSelect={setSelectedId}
        />
        <WarningsPanel
          date={date}
          counts={warnings?.counts}
          warnings={shown}
          error={warningsError || metaError}
          loading={!!date && result?.date !== date}
          includeAdvisories={includeAdvisories}
          onIncludeAdvisoriesChange={setIncludeAdvisories}
          selectedId={selectedId}
          onSelect={setSelectedId}
        />
      </div>
    </div>
  );
}

export default App;
