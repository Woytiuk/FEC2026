export const API = "http://localhost:8000";

// Fetch JSON from the backend; throws with the backend's `detail` message on error.
export async function getJSON(path) {
  const res = await fetch(`${API}${path}`);
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    throw new Error(body.detail || `Backend returned ${res.status}`);
  }
  return res.json();
}

// Warning tiers, most urgent first. Colours match frontend/BACKEND_CONTEXT.md.
export const LEVELS = [
  { level: "order", label: "Evacuation Order", color: "#d73027" },
  { level: "alert", label: "Evacuation Alert", color: "#fc8d59" },
  { level: "advisory", label: "Advisory", color: "#fee08b" },
];

export const LEVEL_COLOR = Object.fromEntries(LEVELS.map((l) => [l.level, l.color]));

// Why a hospital is closed, e.g. "active fire 3 km away".
export function closedReason(h) {
  return h.fireKm === 0 ? "active fire at the hospital" : `active fire ${h.fireKm} km away`;
}
