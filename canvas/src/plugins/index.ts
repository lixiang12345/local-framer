// Plugin registry — auto-registration entry point.
// Built-in plugins are imported and registered here.
// Third-party or dynamic plugins can call registerPlugin at runtime.

import { registerPlugin } from "./types";
import { sessionLogPlugin } from "./session-log";

// Register built-in plugins
registerPlugin(sessionLogPlugin);

export { registerPlugin, getPlugins, getPlugin } from "./types";
export type { ClientPlugin, AgentEvent, CanvasEvent } from "./types";
