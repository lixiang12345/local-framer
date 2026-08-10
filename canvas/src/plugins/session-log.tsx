// Session Log Plugin — tracks agent activity and displays a timeline.
// Proves the ClientPlugin architecture: toolbar button + detail panel + event hooks.
import type React from "react";
import { useState, useEffect, useCallback } from "react";
import type { ClientPlugin, AgentEvent, CanvasEvent } from "./types";

interface LogEntry {
  ts: number;
  kind: "agent" | "canvas" | "tool";
  text: string;
}

let log: LogEntry[] = [];
const MAX = 200;

function append(kind: LogEntry["kind"], text: string) {
  log = [...log.slice(-(MAX - 1)), { ts: Date.now(), kind, text }];
}

export const sessionLogPlugin: ClientPlugin = {
  id: "session-log",
  name: "Session Log",
  description: "Agent + canvas event timeline",

  renderToolbarButton: ({ active, onClick }) => (
    <button
      className="tool-btn"
      style={{ fontSize: 11, padding: "2px 8px", borderColor: active ? "var(--accent)" : undefined }}
      onClick={onClick}
      title="Session Log"
    >
      📋
    </button>
  ),

  renderDetailPanel: ({ onClose }) => {
    // We use a local component with state so it re-renders when log updates
    return <SessionLogPanel onClose={onClose} />;
  },

  onAgentEvent: (ev: AgentEvent) => {
    if (ev.event === "agent.tool") {
      append("tool", `${ev.method}: ${JSON.stringify(ev.params).slice(0, 80)}`);
    } else if (ev.event === "agent.done") {
      append("agent", "Turn complete");
    } else if (ev.event === "agent.error") {
      append("agent", `Error: ${ev.text}`);
    } else if (ev.event === "agent.askUser") {
      append("agent", `Asked: ${ev.question}`);
    }
  },

  onCanvasEvent: (ev: CanvasEvent) => {
    if (ev.event === "tree.snapshot") {
      append("canvas", `Snapshot v${ev.version}`);
    } else if (ev.event === "tree.delta") {
      const changed = Array.isArray(ev.upserts) ? ev.upserts.length : 0;
      const deleted = Array.isArray(ev.deletedIds) ? ev.deletedIds.length : 0;
      append("canvas", `Delta v${ev.version} (${changed} upsert, ${deleted} delete)`);
    }
  },
};

function SessionLogPanel({ onClose }: { onClose: () => void }) {
  const [entries, setEntries] = useState<LogEntry[]>([]);

  // Load initial entries and poll for updates
  useEffect(() => {
    setEntries([...log]);
    const id = setInterval(() => {
      setEntries((prev) => (prev.length !== log.length ? [...log] : prev));
    }, 500);
    return () => clearInterval(id);
  }, []);

  const kindColor: Record<string, string> = { agent: "#93c5fd", canvas: "#86efac", tool: "#c4b5fd" };

  return (
    <div style={{ padding: "8px 12px", borderTop: "1px solid var(--panel-border)", maxHeight: 160, overflowY: "auto" }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 6 }}>
        <span style={{ fontSize: 11, fontWeight: 600, color: "var(--text-dim)", textTransform: "uppercase", letterSpacing: "0.05em" }}>
          Session Log ({entries.length})
        </span>
        <button className="tool-btn" style={{ fontSize: 10, padding: "1px 6px" }} onClick={onClose}>✕</button>
      </div>
      {entries.length === 0 && (
        <div style={{ fontSize: 11, color: "#71717a", fontStyle: "italic" }}>No events yet. Send a prompt to the agent.</div>
      )}
      {entries.slice(-30).map((e, i) => (
        <div key={`${e.ts}-${i}`} style={{ fontSize: 11, lineHeight: 1.5, display: "flex", gap: 6 }}>
          <span style={{ color: "#52525b", flexShrink: 0, width: 58, textAlign: "right" }}>
            {new Date(e.ts).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" })}
          </span>
          <span style={{ color: kindColor[e.kind], flexShrink: 0, width: 42, fontSize: 10 }}>
            {e.kind.toUpperCase()}
          </span>
          <span style={{ color: "var(--text)", wordBreak: "break-all" }}>{e.text}</span>
        </div>
      ))}
    </div>
  );
}
