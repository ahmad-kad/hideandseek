import React from "react";
import { createRoot } from "react-dom/client";
import "@fontsource/outfit/700.css";
import "@fontsource/outfit/800.css";
import "@fontsource/barlow/400.css";
import "@fontsource/barlow/500.css";
import "@fontsource/barlow/600.css";
import "@fontsource/barlow/700.css";
import "@fontsource/barlow-condensed/600.css";
import "@fontsource/barlow-condensed/700.css";
import "@fontsource/barlow-condensed/800.css";
// eager and before styles.css: the app's rules override MapLibre's at equal specificity, so
// MapLibre's sheet must never arrive later (a lazy copy collapsed the map to zero height)
import "maplibre-gl/dist/maplibre-gl.css";
import "./styles.css";
import App from "./App";

createRoot(document.getElementById("root")!).render(<React.StrictMode><App /></React.StrictMode>);

if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => { /* push stays off */ });
