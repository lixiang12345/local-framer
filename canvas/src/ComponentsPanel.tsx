// 组件库面板:M5 — 列出 + 插入组件 + 从选区提升。
import React, { useCallback, useEffect, useState } from "react";
import { IconComponent, IconPlus } from "./Icons";

interface CompInfo { id: string; name: string; description: string; }

interface Props {
  clientCommand: (method: string, params: Record<string, unknown>) => Promise<unknown>;
  selectedId: string | null;
  /** 填满父容器(用于右侧面板 Tab);默认底部横条 */
  fill?: boolean;
}

export function ComponentsPanel({ clientCommand, selectedId, fill }: Props) {
  const [comps, setComps] = useState<CompInfo[]>([]);
  const [name, setName] = useState("");
  const [desc, setDesc] = useState("");
  const [open, setOpen] = useState(false);

  const refresh = useCallback(async () => {
    try {
      const r = await clientCommand("component.list", {}) as { components?: CompInfo[] } | undefined;
      setComps(Array.isArray(r?.components) ? r.components : []);
    } catch {
      // The panel can mount before the canvas socket is ready. Retry on the
      // next tree update instead of throwing during React's effect phase.
      setComps([]);
    }
  }, [clientCommand]);

  useEffect(() => { refresh(); }, [refresh]);

  const insert = async (cid: string) => {
    try { await clientCommand("component.insert", { componentId: cid }); } catch { /* socket may be reconnecting */ }
  };

  const promote = async () => {
    if (!selectedId) return;
    const n = name.trim() || "custom";
    try {
      await clientCommand("component.create", {
        nodeId: selectedId,
        componentId: n.toLowerCase().replace(/\s+/g, "/"),
        meta: { description: desc.trim() || `自定义组件: ${n}` },
      });
      setName(""); setDesc("");
      setOpen(false);
      await refresh();
    } catch { /* keep the form open so the user can retry */ }
  };

  return (
    <div className={"panel right in-tab" + (fill ? "" : " short")}>
      <div className="panel-head">
        <span className="title">组件</span>
        <button className="tool-btn mini" disabled={!selectedId}
          onClick={() => setOpen((v) => !v)}
          title={selectedId ? "把当前选区提升为组件" : "先在画布上选中一个节点"}>
          <IconPlus size={11} /> 提升
        </button>
      </div>

      {/* 提升表单:原来 name/desc 两个 state 没有任何输入框, 提升出来的组件永远叫 custom */}
      {open && selectedId && (
        <div className="promote-form">
          <input type="text" value={name} placeholder="组件名,如 Pricing Card"
            onChange={(e) => setName(e.target.value)} autoFocus />
          <input type="text" value={desc} placeholder="说明(可选)"
            onChange={(e) => setDesc(e.target.value)} />
          <div className="actions">
            <button className="tool-btn primary" onClick={promote}>提升为组件</button>
            <button className="tool-btn" onClick={() => setOpen(false)}>取消</button>
          </div>
        </div>
      )}

      <div className="comp-list">
        {comps.map((c) => (
          <button key={c.id} className="comp-row" onClick={() => insert(c.id)} title={c.description}>
            <span className="ic"><IconComponent size={13} /></span>
            <span className="nm">{c.name}</span>
            <span className="ds">{c.description}</span>
          </button>
        ))}
      </div>

      {comps.length === 0 && (
        <div className="empty-hint">
          还没有组件。
          <br />在画布上选中一个节点,点右上角「提升」把它变成可复用组件。
        </div>
      )}
    </div>
  );
}
