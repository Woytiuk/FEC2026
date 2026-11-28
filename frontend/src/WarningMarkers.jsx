import { useEffect, useRef } from "react";
import { CircleMarker, Popup } from "react-leaflet";
import { LEVEL_COLOR } from "./api";

// Map circles for warned communities, coloured by tier. Clicking one selects it;
// `focus` opens its popup when it is picked (the map move is done in MapView).
function WarningMarkers({ warnings, selectedId, focus, onSelect }) {
  const markers = useRef({});

  useEffect(() => {
    if (focus?.kind === "community") markers.current[focus.id]?.openPopup();
  }, [focus]);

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
            weight: w.community_id === selectedId ? 3 : 1,
            fillColor: LEVEL_COLOR[w.warning_level],
            fillOpacity: 0.9,
          }}
          eventHandlers={{ click: () => onSelect(w) }}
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
