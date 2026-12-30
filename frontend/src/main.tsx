import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "./App";
import "./index.css";
import { startA11y } from "./a11y";
import { Confirmations } from "./confirm";
import { Said } from "./say";
import { startTheme } from "./theme";

startTheme();
startA11y();

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
    <Confirmations />
    <Said />
  </StrictMode>,
);
