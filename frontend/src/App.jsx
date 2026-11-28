import "./App.css";
import MapView from "./MapView";

function App() {
  return (
    <div className="app">
      <header className="header">
        <h1>Wildfire Watch</h1>
      </header>

      <div className="main">
        <MapView />
        <aside className="warnings">
          <h2>Urgent Warnings</h2>
          <p className="empty">No active warnings</p>
        </aside>
      </div>
    </div>
  );
}

export default App;