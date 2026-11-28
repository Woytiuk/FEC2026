import { useEffect, useRef } from "react";
import { Marker, Popup } from "react-leaflet";
import L from "leaflet";
import { closedReason } from "./api";

const openIcon = L.divIcon({
  className: "hospital-icon",
  html: "H",
  iconSize: [22, 22],
  iconAnchor: [11, 11],
});

const closedIcon = L.divIcon({
  className: "hospital-icon hospital-closed",
  html: "H",
  iconSize: [24, 24],
  iconAnchor: [12, 12],
});

// Hospital markers. Closed ones (active fire within 5 km, the red Evacuation Order zone)
// are red and crossed out. `focus` opens a hospital's popup when picked in the sidebar.
function HospitalMarkers({ hospitals, focus }) {
  const markers = useRef({});

  useEffect(() => {
    if (focus?.kind === "hospital") markers.current[focus.id]?.openPopup();
  }, [focus]);

  return (
    <>
      {hospitals.map((h) => (
        <Marker
          key={h.id}
          ref={(m) => {
            if (m) markers.current[h.id] = m;
          }}
          position={[h.lat, h.lon]}
          icon={h.closed ? closedIcon : openIcon}
          zIndexOffset={h.closed ? 1000 : 0}
        >
          <Popup>
            <b>{h.name}</b>
            <br />
            {h.closed ? (
              <span className="hospital-closed-text">Closed: {closedReason(h)}</span>
            ) : (
              "Open"
            )}
          </Popup>
        </Marker>
      ))}
    </>
  );
}

export default HospitalMarkers;
