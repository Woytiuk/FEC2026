import { MapContainer, TileLayer } from "react-leaflet";
import "leaflet/dist/leaflet.css";
import HospitalMarkers from "./HospitalMarkers";
import RiskOverlay from "./RiskOverlay";

function MapView() {
  return (
    <MapContainer center={[55.0, -115.0]} zoom={5} className="map">
      <TileLayer
        attribution='&copy; OpenStreetMap contributors'
        url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
      />
      <RiskOverlay />
      <HospitalMarkers />
    </MapContainer>
  );
}

export default MapView;
