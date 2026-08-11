// Session Log Plugin — tracks agent activity and displays a timeline.
// Proves the ClientPlugin architecture: toolbar button + detail panel + event hooks.
import type React from "react";
import { useState, useEffect, useCallback } from "react";
import type { ClientPlugin, AgentEvent, CanvasEvent } from "./types";
import { IconClose, IconLog } from "../Icons";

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
      className={"icon-btn" + (active ? " active" : "")}
      style={{ width: 24, height: 24 }}
      onClick={onClick}
      title="Session Log — Agent/画布事件时间线"
    >
      <IconLog />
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

  const kindColor: Record<string, string> = {
    agent: "var(--info)", canvas: "var(--ok)", tool: "var(--accent-text)",
  };

  return (
    <div className="log-panel">
      <div className="log-head">
        <span className="title">Session Log ({entries.length})</span>
        <button className="icon-btn" style={{ width: 22, height: 22 }} onClick={onClose} title="收起">
          <IconClose />
        </button>
      </div>
      {entries.length === 0 && (
        <div className="log-empty">还没有事件 — 给 agent 发一条指令就会记录在这里。</div>
      )}
      {entries.slice(-30).map((e, i) => (
        <div key={`${e.ts}-${i}`} className="log-row">
          <span className="ts">
            {new Date(e.ts).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" })}
          </span>
          <span className="kind" style={{ color: kindColor[e.kind] }}>{e.kind.toUpperCase()}</span>
          <span className="txt">{e.text}</span>
        </div>
      ))}
    </div>
  );
}
