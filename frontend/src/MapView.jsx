import { useState } from "react";
import { MapContainer, TileLayer } from "react-leaflet";
import L from "leaflet";
import "leaflet/dist/leaflet.css";
import HospitalMarkers from "./HospitalMarkers";
import RiskOverlay from "./RiskOverlay";

const LAYERS = [
  { key: "hospitals", label: "Hospitals" },
  { key: "risk", label: "Risk colours" },
  { key: "fires", label: "Fires" },
];

function MapView() {
  const [show, setShow] = useState({ hospitals: true, risk: true, fires: true });

  return (
    <MapContainer center={[55.0, -115.0]} zoom={5} className="map">
      <TileLayer
        attribution='&copy; OpenStreetMap contributors'
        url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
      />
      <RiskOverlay showRisk={show.risk} showFires={show.fires} />
      {show.hospitals && <HospitalMarkers />}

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
