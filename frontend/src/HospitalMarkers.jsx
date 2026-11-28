import { useEffect, useState } from "react";
import { Marker, Popup } from "react-leaflet";
import L from "leaflet";
import { getJSON } from "./api";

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

// Alberta hospitals from the backend. A hospital is "closed" when an active fire is
// within 5 km on `date` (the red Evacuation Order zone on the risk map).
function HospitalMarkers({ date }) {
  const [hospitals, setHospitals] = useState([]);

  useEffect(() => {
    if (!date) return;
    let cancelled = false;
    getJSON(`/ab/hospitals?date=${date}`)
      .then((data) => {
        if (cancelled) return;
        setHospitals(
          data.features.map((f, i) => ({
            id: i,
            name: f.properties.name,
            closed: f.properties.status === "closed",
            fireKm: f.properties.nearest_fire_km,
            lat: f.geometry.coordinates[1],
            lon: f.geometry.coordinates[0],
          }))
        );
      })
      .catch(() => !cancelled && setHospitals([]));
    return () => {
      cancelled = true;
    };
  }, [date]);

  return (
    <>
      {hospitals.map((h) => (
        <Marker
          key={h.id}
          position={[h.lat, h.lon]}
          icon={h.closed ? closedIcon : openIcon}
          zIndexOffset={h.closed ? 1000 : 0}
        >
          <Popup>
            <b>{h.name}</b>
            <br />
            {h.closed ? (
              <span className="hospital-closed-text">
                Closed: active fire {h.fireKm === 0 ? "at the hospital" : `${h.fireKm} km away`}
              </span>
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
