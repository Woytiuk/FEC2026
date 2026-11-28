import { useEffect, useState } from "react";
import { MapContainer, TileLayer, useMap } from "react-leaflet";
import L from "leaflet";
import "leaflet/dist/leaflet.css";
import HospitalMarkers from "./HospitalMarkers";
import RiskOverlay from "./RiskOverlay";
import WarningMarkers from "./WarningMarkers";

const LAYERS = [
  { key: "hospitals", label: "Hospitals" },
  { key: "risk", label: "Risk colours" },
  { key: "fires", label: "Fires" },
];

// Moves the map when the user picks something in the sidebar or on the map. `focus` is
// set only by a click, so changing the date never moves the map.
function FlyToFocus({ focus }) {
  const map = useMap();
  useEffect(() => {
    if (focus) map.flyTo([focus.lat, focus.lon], Math.max(map.getZoom(), 10), { duration: 1 });
  }, [focus, map]);
  return null;
}

function MapView({
  meta,
  metaError,
  dateIndex,
  onDateIndexChange,
  warnings,
  hospitals,
  selectedId,
  focus,
  onSelect,
}) {
  const [show, setShow] = useState({ hospitals: true, risk: true, fires: true });

  return (
    <MapContainer center={[55.0, -115.0]} zoom={5} className="map">
      <TileLayer
        attribution='&copy; OpenStreetMap contributors'
        url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
      />
      <RiskOverlay
        meta={meta}
        error={metaError}
        dateIndex={dateIndex}
        onDateIndexChange={onDateIndexChange}
        showRisk={show.risk}
        showFires={show.fires}
      />
      {show.hospitals && <HospitalMarkers hospitals={hospitals} focus={focus} />}
      <WarningMarkers warnings={warnings} selectedId={selectedId} focus={focus} onSelect={onSelect} />
      <FlyToFocus focus={focus} />

      <div
        className="map-panel layer-panel"
        ref={(el) => {
          // keep clicks on the checkboxes from moving the map
          if (el) L.DomEvent.disableClickPropagation(el);
        }}
      >
        <div className="layer-title">Show on map</div>
        {LAYERS.map(({ key, label }) => (
          <label key={key} className="layer-option">
            <input
              type="checkbox"
              checked={show[key]}
              onChange={(e) => setShow({ ...show, [key]: e.target.checked })}
            />
            {label}
          </label>
        ))}
      </div>
    </MapContainer>
  );
}

export default MapView;
