import ReactDOM from "react-dom/client";
import App from "./App.jsx";
import "./index.css";

// StrictMode is intentionally omitted: its dev-only double-mount finalizes and
// re-creates the MapLibre map + deck.gl overlay, which logs spurious caught
// errors (no production impact). Single-mount keeps the map lifecycle clean.
ReactDOM.createRoot(document.getElementById("root")).render(<App />);
