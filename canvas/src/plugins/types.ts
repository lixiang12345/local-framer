// Client plugin system — extensible UI modules for the design canvas.
// Each plugin provides toolbar buttons, detail panels, and lifecycle hooks.

import type React from "react";

export interface AgentEvent {
  event: string;
  [key: string]: unknown;
}

export interface CanvasEvent {
  event: string;
  [key: string]: unknown;
}

export interface ClientPlugin {
  id: string;
  name: string;
  description: string;
  /** Toolbar button rendered in the AgentPanel header area */
  renderToolbarButton?: (props: { active: boolean; onClick: () => void }) => React.ReactNode;
  /** Detail panel rendered below the agent panel when this plugin is active */
  renderDetailPanel?: (props: { onClose: () => void }) => React.ReactNode;
  /** Called on every agent event (agent.text, agent.tool, agent.done, etc.) */
  onAgentEvent?: (event: AgentEvent) => void;
  /** Called on every canvas event (tree.snapshot, tree.delta, etc.) */
  onCanvasEvent?: (event: CanvasEvent) => void;
}

const registry: ClientPlugin[] = [];

export function registerPlugin(plugin: ClientPlugin): void {
  if (registry.find((p) => p.id === plugin.id)) {
    console.warn(`Plugin "${plugin.id}" already registered, skipping.`);
    return;
  }
  registry.push(plugin);
}

export function getPlugins(): ReadonlyArray<ClientPlugin> {
  return registry;
}

export function getPlugin(id: string): ClientPlugin | undefined {
  return registry.find((p) => p.id === id);
}
