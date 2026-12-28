import { setupIonicReact } from "@ionic/react";
import { createRoot } from "react-dom/client";
import "@ionic/react/css/core.css";
import "@ionic/react/css/normalize.css";
import "@ionic/react/css/structure.css";
import "@ionic/react/css/typography.css";
import "@ionic/react/css/palettes/dark.system.css";
import "./look.css";
import { load } from "./data";
import { App } from "./pages";
import "./screen";

setupIonicReact();
load();
createRoot(document.getElementById("root")!).render(<App />);
