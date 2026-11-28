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
  // What the user last picked (a click, never a date change): moves the map and opens a popup.
  const [focus, setFocus] = useState(null);
  const [hospitals, setHospitals] = useState([]);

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

  // Hospitals with an open/closed status for the day (closed = active fire within 5 km).
  useEffect(() => {
    if (!date) return;
    let cancelled = false;
    getJSON(`/ab/hospitals?date=${date}`)
      .then((data) => !cancelled && setHospitals(toHospitals(data)))
      .catch(() => !cancelled && setHospitals([]));
    return () => {
      cancelled = true;
    };
  }, [date]);

  const closures = uniqueByLocation(hospitals.filter((h) => h.closed));

  const selectCommunity = (w) =>
    setFocus({ kind: "community", id: w.community_id, lat: w.lat, lon: w.lon });
  const selectHospital = (h) => setFocus({ kind: "hospital", id: h.id, lat: h.lat, lon: h.lon });
  const selectedId = focus?.kind === "community" ? focus.id : null;
  const selectedHospitalId = focus?.kind === "hospital" ? focus.id : null;

  // Keep showing the previous day's list while the new one loads.
  const warnings = result?.data;
  const warningsError = result && result.date === date ? result.error : null;
  const shown = (warnings?.warnings ?? []).filter(
    (w) => includeAdvisories || w.warning_level !== "advisory"
  );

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
          hospitals={hospitals}
          selectedId={selectedId}
          focus={focus}
          onSelect={selectCommunity}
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
          onSelect={selectCommunity}
          closures={closures}
          selectedHospitalId={selectedHospitalId}
          onSelectHospital={selectHospital}
        />
      </div>
    </div>
  );
}

function toHospitals(geojson) {
  return geojson.features.map((f, i) => ({
    id: i,
    name: f.properties.name,
    closed: f.properties.status === "closed",
    fireKm: f.properties.nearest_fire_km,
    lat: f.geometry.coordinates[1],
    lon: f.geometry.coordinates[0],
  }));
}

// The hospital list has a few facilities twice under slightly different names (e.g. Jasper,
// ~12 m apart). Count those as one closure: keep the first one within ~100 m.
function uniqueByLocation(list) {
  const seen = new Set();
  return list.filter((h) => {
    const key = `${h.lat.toFixed(3)},${h.lon.toFixed(3)}`;
    if (seen.has(key)) return false;
    seen.add(key);
    return true;
  });
}

export default App;
