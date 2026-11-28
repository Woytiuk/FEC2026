import { TileLayer } from "react-leaflet";
import L from "leaflet";
import { API } from "./api";
import FireOutlines from "./FireOutlines";

// Area-risk colour overlay from the backend (/ab/tiles/risk/...), with a
// date slider and a legend built from the colour stops in /ab/meta.
// The date lives in App so the warnings sidebar follows the same slider.
function RiskOverlay({ meta, error, dateIndex, onDateIndexChange, showRisk = true, showFires = true }) {
  if (error) {
    return <div className="map-panel risk-panel risk-error">Risk overlay unavailable: {error}</div>;
  }
  if (!meta) return null;
  if (!showRisk && !showFires) return null;

  const date = meta.dates[dateIndex];
  const legend = meta.layers.find((l) => l.layer === "risk");
  const stops = legend.stops;
  const max = stops[stops.length - 1].value;
  const gradient = stops.map((s) => `${s.color} ${(s.value / max) * 100}%`).join(", ");

  return (
    <>
      {showRisk && (
        <TileLayer
          key={date}
          url={`${API}/ab/tiles/risk/${date}/{z}/{x}/{y}.png`}
          opacity={0.6}
          zIndex={10}
        />
      )}
      {showFires && <FireOutlines date={date} />}
      <div
        className="map-panel risk-panel"
        ref={(el) => {
          // keep slider drags/clicks from panning or zooming the map
          if (el) {
            L.DomEvent.disableClickPropagation(el);
            L.DomEvent.disableScrollPropagation(el);
          }
        }}
      >
        <div className="risk-date">{date}</div>
        <input
          type="range"
          min={0}
          max={meta.dates.length - 1}
          value={dateIndex}
          onChange={(e) => onDateIndexChange(Number(e.target.value))}
        />
        {showRisk && (
          <>
            <div className="risk-title">{legend.title}</div>
            <div className="risk-gradient" style={{ background: `linear-gradient(to right, ${gradient})` }} />
            <div className="risk-scale">
              <span>{stops[0].value}</span>
              <span>{legend.units}</span>
              <span>{max}+</span>
            </div>
          </>
        )}
        {showFires && (
          <div className="fire-key">
            <span className="fire-swatch" /> Active fire (final 2024 outline)
          </div>
        )}
      </div>
    </>
  );
}

export default RiskOverlay;
