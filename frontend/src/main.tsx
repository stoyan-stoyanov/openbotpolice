import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "@/app";
import { startUpdateChecks } from "@/lib/app-update";
import { has, readLinuxPackage } from "@/lib/platform";
import "./index.css";

// The macOS window draws its own title bar area, under the traffic lights.
if (has.windowChrome()) document.documentElement.classList.add("window-chrome");
if (has.nativeMaterial()) document.documentElement.classList.add("native-material");

void readLinuxPackage().then(() => {
  startUpdateChecks();
  createRoot(document.getElementById("root")!).render(
    <StrictMode>
      <App />
    </StrictMode>,
  );
});
