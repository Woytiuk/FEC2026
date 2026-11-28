import { MapContainer, TileLayer } from "react-leaflet";
import "leaflet/dist/leaflet.css";
import HospitalMarkers from "./HospitalMarkers";
import RiskOverlay from "./RiskOverlay";
import WarningMarkers from "./WarningMarkers";

function MapView({ meta, metaError, dateIndex, onDateIndexChange, warnings, selected, onSelect }) {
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
      />
      <HospitalMarkers />
      <WarningMarkers warnings={warnings} selected={selected} onSelect={onSelect} />
    </MapContainer>
  );
}

export default MapView;
