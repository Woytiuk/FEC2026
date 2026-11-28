import { useEffect, useRef } from "react";
import { CircleMarker, Popup, useMap } from "react-leaflet";
import { LEVEL_COLOR } from "./api";

// Map circles for warned communities, coloured by tier. Selecting a warning
// (from the sidebar or a circle) flies the map there and opens its popup.
function WarningMarkers({ warnings, selected, onSelect }) {
  const map = useMap();
  const markers = useRef({});

  useEffect(() => {
    if (!selected) return;
    map.flyTo([selected.lat, selected.lon], Math.max(map.getZoom(), 10), { duration: 1 });
    markers.current[selected.community_id]?.openPopup();
  }, [selected, map]);

  // Draw least urgent first so Orders sit on top.
  const ordered = [...warnings].reverse();

  return (
    <>
      {ordered.map((w) => (
        <CircleMarker
          key={`${w.community_id}-${w.warning_level}`}
          ref={(m) => {
            if (m) markers.current[w.community_id] = m;
          }}
          center={[w.lat, w.lon]}
          radius={6 + w.risk_score / 10}
          pathOptions={{
            color: "#333",
            weight: w.community_id === selected?.community_id ? 3 : 1,
            fillColor: LEVEL_COLOR[w.warning_level],
            fillOpacity: 0.9,
          }}
          eventHandlers={{ click: () => onSelect(w.community_id) }}
        >
          <Popup>
            <strong>{w.community}</strong>
            <br />
            {w.warning_label}: {w.warning_reason}
            <br />
            Risk score {w.risk_score.toFixed(0)}
          </Popup>
        </CircleMarker>
      ))}
    </>
  );
}

export default WarningMarkers;
