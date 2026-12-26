import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import "./styles/brutal.css";
import App from "./App";
import ErrorBoundary from "./components/ErrorBoundary";
import { initLogger } from "./logger";

initLogger();

createRoot(document.getElementById("root")).render(
  <StrictMode>
    <ErrorBoundary name="Root Application">
      <App />
    </ErrorBoundary>
  </StrictMode>
);