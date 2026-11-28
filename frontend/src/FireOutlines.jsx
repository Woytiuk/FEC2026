import { useEffect, useState } from "react";
import { GeoJSON } from "react-leaflet";
import { API } from "./RiskOverlay";

const fireStyle = {
  color: "#b10026",
  weight: 2,
  fillColor: "#e31a1c",
  fillOpacity: 0.55,
};

// Outlines of the fires burning on `date`, from /ab/fires.
// These are each fire's final 2024 outline, not its size on that day.
function FireOutlines({ date }) {
  const [fires, setFires] = useState(null);

  useEffect(() => {
    let cancelled = false;
    fetch(`${API}/ab/fires?date=${date}`)
      .then((res) => (res.ok ? res.json() : null))
      .then((data) => {
        if (!cancelled) setFires(data);
      })
      .catch(() => {
        if (!cancelled) setFires(null);
      });
    return () => {
      cancelled = true;
    };
  }, [date]);

  if (!fires) return null;

  return (
    <GeoJSON
      key={date}
      data={fires}
      style={fireStyle}
      onEachFeature={(feature, layer) => {
        const p = feature.properties;
        layer.bindPopup(
          `<b>Fire ${p.nfireid}</b><br>` +
            `Started ${p.start}<br>` +
            `Final size ${Math.round(p.final_ha).toLocaleString()} ha<br>` +
            `Cause: ${p.cause}`
        );
      }}
    />
  );
}

export default FireOutlines;
