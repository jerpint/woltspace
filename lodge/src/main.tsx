import { createRoot } from "react-dom/client";
import "./install"; // catches the browser's install prompt at load, before anything shows
import { App } from "./App";
import { EmbedChat } from "./EmbedChat";
import "./index.css";
import "./themes.css";
import { restWhenQuiet, stillWhileHidden } from "./still";

stillWhileHidden();
restWhenQuiet();

// `room.py serve --dev` lets the address pick who you are: ?as=EMAIL (only ever on your own computer)
const as = new URLSearchParams(location.search).get("as");
if (as) document.cookie = "as=" + encodeURIComponent(as) + "; path=/; SameSite=Strict";

const embed = location.pathname === "/lodge-embed" || location.pathname === "/lodge-embed/";
const rootEl = document.getElementById("root");
if (rootEl) createRoot(rootEl).render(embed ? <EmbedChat /> : <App />);
