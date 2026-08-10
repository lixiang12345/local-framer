// 组件库面板:M5 — 列出 + 插入组件 + 从选区提升。
import React, { useCallback, useEffect, useState } from "react";

interface CompInfo { id: string; name: string; description: string; }

interface Props {
  clientCommand: (method: string, params: Record<string, unknown>) => Promise<unknown>;
  selectedId: string | null;
  onRefresh: () => void;
  /** 填满父容器(用于右侧面板 Tab);默认底部横条 */
  fill?: boolean;
}

export function ComponentsPanel({ clientCommand, selectedId, onRefresh, fill }: Props) {
  const [comps, setComps] = useState<CompInfo[]>([]);
  const [name, setName] = useState("");
  const [desc, setDesc] = useState("");

  const refresh = useCallback(async () => {
    const r = await clientCommand("component.list", {}) as { components: CompInfo[] };
    setComps(r.components ?? []);
  }, [clientCommand]);

  useEffect(() => { refresh(); }, [refresh]);

  const insert = async (cid: string) => {
    await clientCommand("component.insert", { componentId: cid });
    onRefresh();
  };

  const promote = async () => {
    if (!selectedId) return;
    const n = name.trim() || "custom";
    await clientCommand("component.create", {
      nodeId: selectedId,
      componentId: n.toLowerCase().replace(/\s+/g, "/"),
      meta: { description: desc.trim() || `自定义组件: ${n}` },
    });
    setName(""); setDesc("");
    refresh();
  };

  return (
    <div style={{
      borderTop: fill ? "none" : "1px solid var(--panel-border)",
      padding: "0 12px 8px",
      ...(fill ? { flex: 1, minHeight: 0, overflowY: "auto" } : { minHeight: 140 }),
    }}>
      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", padding: "6px 0" }}>
        <span style={{ fontSize: 11, fontWeight: 600, color: "var(--text-dim)", textTransform: "uppercase" }}>组件</span>
        <button className="tool-btn" style={{ fontSize: 10, padding: "1px 8px" }}
          onClick={promote} disabled={!selectedId} title="把当前选区提升为组件">
          + 提升
        </button>
      </div>

      {comps.map((c) => (
        <div key={c.id}
          style={{ display: "flex", alignItems: "center", gap: 8, padding: "4px 0", fontSize: 12, cursor: "pointer" }}
          onClick={() => insert(c.id)}
          title={c.description}
        >
          <span style={{ color: "var(--accent)", fontWeight: 600, minWidth: 16 }}>◈</span>
          <span style={{ flex: 1 }}>{c.name}</span>
          <span style={{ fontSize: 10, color: "var(--text-dim)", opacity: 0.7 }}>{c.description?.slice(0, 20)}</span>
        </div>
      ))}

      {comps.length === 0 && (
        <div style={{ fontSize: 11, color: "var(--text-dim)", padding: "6px 0", textAlign: "center" }}>
          暂无组件 — 选中节点后点"+ 提升"
        </div>
      )}
    </div>
  );
}