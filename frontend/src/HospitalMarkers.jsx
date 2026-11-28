import { useEffect, useState } from "react";
import { Marker, Popup } from "react-leaflet";
import L from "leaflet";
import Papa from "papaparse";

const hospitalIcon = L.divIcon({
  className: "hospital-icon",
  html: "H",
  iconSize: [22, 22],
  iconAnchor: [11, 11],
});

const ALBERTA_ID = "48"; // Statistics Canada province code for Alberta

function HospitalMarkers() {
  const [hospitals, setHospitals] = useState([]);

  useEffect(() => {
    Papa.parse("/data/odhf.csv", {
      download: true,
      encoding: "ISO-8859-1",
      header: true,
      skipEmptyLines: true,
      complete: (results) => {
        const list = results.data
          .filter(
            (row) =>
              String(row.Pruid) === ALBERTA_ID &&
              row.odhf_facility_type === "Hospitals"
          )
          .map((row, i) => ({
            id: i,
            name: row.facility_name,
            lat: parseFloat(row.latitude),
            lon: parseFloat(row.longitude),
          }))
          .filter((h) => !isNaN(h.lat) && !isNaN(h.lon));
        setHospitals(list);
      },
    });
  }, []);

  return (
    <>
      {hospitals.map((h) => (
        <Marker key={h.id} position={[h.lat, h.lon]} icon={hospitalIcon}>
          <Popup>{h.name}</Popup>
        </Marker>
      ))}
    </>
  );
}

export default HospitalMarkers;