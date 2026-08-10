// App 外壳:协议连接、树状态、选择、拖拽提交、撤销重做、布局面板。
import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ProtocolClient } from "./protocol";
import type { LFNode, ServerEvent, Breakpoint, AnimType } from "./types";
import { findNode, countNodes } from "./nodes";
import { Viewport } from "./Viewport";
import { Layers } from "./Layers";
import { Inspector } from "./Inspector";
import { AgentPanel } from "./AgentPanel";
import { ComponentsPanel } from "./ComponentsPanel";
import { RightPanel } from "./RightPanel";
import { getPlugins } from "./plugins";

const WS_URL = (() => {
  const proto = location.protocol === "https:" ? "wss" : "ws";
  return `${proto}://${location.host}/ws/canvas`;
})();

interface FrameProps { x: number; y: number; width?: number; height?: number; }

export function App() {
  const clientRef = useRef<ProtocolClient | null>(null);
  const [tree, setTree] = useState<LFNode | null>(null);
  const [version, setVersion] = useState(0);
  const [connected, setConnected] = useState(false);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [hoveredId, setHoveredId] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  // M5: 断点 / 右侧面板 Tab
  const [breakpoints, setBreakpoints] = useState<Breakpoint[]>([]);
  const [activeBp, setActiveBp] = useState("desktop");
  const [activeTab, setActiveTab] = useState("chat");
  const [activityNodeIds, setActivityNodeIds] = useState<string[]>([]);

  const treeRef = useRef<LFNode | null>(null);
  const viewRef = useRef({ x: 80, y: 60, scale: 0.7 });
  useEffect(() => { treeRef.current = tree; }, [tree]);

  // 协议客户端 + 事件订阅
  useEffect(() => {
    const client = new ProtocolClient();
    clientRef.current = client;
    client.onOpen = () => setConnected(true);
    client.onClose = () => setConnected(false);

    const unsub = client.on("tree.snapshot", (ev: ServerEvent) => {
      setTree(ev.root as LFNode);
      setVersion(ev.version as number);
      setBreakpoints((ev.breakpoints as Breakpoint[]) || []);
      setActiveBp((ev.activeBreakpoint as string) || "desktop");
      setLoading(false);
      // Forward to plugins
      for (const plugin of getPlugins()) {
        try { plugin.onCanvasEvent?.({ event: "tree.snapshot", version: ev.version, root: ev.root }); } catch {}
      }
    });

    client.connect(WS_URL);
    return () => { unsub(); client.close?.(); };
  }, []);

  // 兜底:WebSocket 不可用时走 REST
  useEffect(() => {
    if (tree) return;
    let cancelled = false;
    fetch("/api/state")
      .then((r) => r.json())
      .then((d) => { if (!cancelled) { setTree(d.root); setVersion(d.version); setBreakpoints(d.breakpoints || []); setActiveBp(d.activeBreakpoint || "desktop"); setLoading(false); } })
      .catch(() => { if (!cancelled) setError("后端未连接:请先启动 uvicorn server.main:app --port 8177"); setLoading(false); });
    return () => { cancelled = true; };
  }, [tree]);

  const selectedNode = useMemo(() => {
    if (!tree || !selectedId) return null;
    return findNode(tree, selectedId) ?? null;
  }, [tree, selectedId]);

  const selectNode = useCallback((node: LFNode) => {
    setSelectedId(node.id);
    clientRef.current?.command("selection.set", { nodeIds: [node.id] }).catch(() => {});
  }, []);

  const updateNode = useCallback((nodeId: string, props: Record<string, unknown>) => {
    setTree((t) => (t ? patchTree(t, nodeId, props) : t));
    clientRef.current?.command("node.update", { nodeId, props }).catch((e) => {
      console.error("[update] failed", e);
    });
  }, []);

  // ---------- 画布拖拽 / 缩放 ----------

  const frameProps = (f: FrameProps): Record<string, unknown> => {
    const p: Record<string, unknown> = { "frame.x": f.x, "frame.y": f.y };
    if (f.width !== undefined) { p["frame.width"] = f.width; p["frame.height"] = f.height; }
    return p;
  };

  const onNodeDragStart = useCallback((node: LFNode) => {
    const rootNode = treeRef.current;
    if (rootNode && node.id === rootNode.id) return false; // 根节点不可移动
    if (selectedId !== node.id) selectNode(node);
    return true;
  }, [selectedId, selectNode]);

  const onNodeDragMove = useCallback((nodeId: string, f: FrameProps) => {
    const props = frameProps(f);
    setTree((t) => (t ? patchTree(t, nodeId, props) : t));
  }, []);

  const onNodeDragCommit = useCallback((nodeId: string, f: FrameProps) => {
    clientRef.current?.command("node.update", { nodeId, props: frameProps(f) }).catch(() => {});
  }, []);

  const onBackgroundClick = useCallback(() => {
    setSelectedId(null);
    clientRef.current?.command("selection.set", { nodeIds: [] }).catch(() => {});
  }, []);

  const nudge = useCallback((dx: number, dy: number) => {
    const t = treeRef.current;
    if (!t || !selectedId) return;
    const n = findNode(t, selectedId);
    if (!n || n.id === t.id) return;
    const props = { "frame.x": n.frame.x + dx, "frame.y": n.frame.y + dy };
    setTree((tr) => (tr ? patchTree(tr, selectedId, props) : tr));
    clientRef.current?.command("node.update", { nodeId: selectedId, props }).catch(() => {});
  }, [selectedId]);

  // --- runtime font injection from layout.fonts ---
  useEffect(() => {
    if (!tree) return;
    const seen = new Set<string>();
    const collect = (n: LFNode) => {
      for (const url of n.layout.fonts || []) { if (url) seen.add(url); }
      for (const c of n.children) collect(c);
    };
    collect(tree);
    seen.forEach((url) => {
      if (!document.querySelector(`link[href="${url}"]`)) {
        const lk = document.createElement("link");
        lk.rel = "stylesheet"; lk.href = url;
        document.head.appendChild(lk);
      }
    });
  }, [tree]);

  const refreshTree = useCallback(async () => {
    const d = await clientRef.current?.getTree();
    if (d) { setTree(d.root); setVersion(d.version); }
  }, []);

  // ---- M5: 变体 ----
  const variantCmd = useCallback(async (method: string, params: Record<string, unknown>) => {
    const r = await clientRef.current?.command(method, params);
    refreshTree();
    return r;
  }, [refreshTree]);

  const handleVariantSet = useCallback((nodeId: string, variantId: string) => {
    variantCmd("variant.set", { nodeId, variantId });
  }, [variantCmd]);

  const handleVariantDefine = useCallback((nodeId: string, id: string, name: string, overrides: Record<string, unknown>) => {
    variantCmd("variant.define", { nodeId, variantId: id, name, overrides });
  }, [variantCmd]);

  // ---- M5: 动画 ----
  const handleAnimate = useCallback((nodeId: string, type: AnimType, duration: number, delay: number, easing: string) => {
    clientRef.current?.command("design.animate", { nodeId, type, duration, delay, easing }).catch(() => {});
    refreshTree();
  }, [refreshTree]);

  const handleAnimateRemove = useCallback((nodeId: string) => {
    // 移除:把 animation 置为 null (走 node.update 的点路径)
    updateNode(nodeId, { "animation": null });
  }, [updateNode]);

  // ---- M5: 断点切换 ----
  const handleActivity = useCallback((nodeIds: string[], active: boolean) => {
    setActivityNodeIds(active ? nodeIds : []);
  }, []);
  const handleBpSwitch = useCallback((bpId: string) => {
    if (bpId === activeBp) return;
    clientRef.current?.command("breakpoint.set", { breakpointId: bpId }).catch(() => {});
    refreshTree();
  }, [activeBp, refreshTree]);

  // ---- M5: 组件列表 ----
  const compCmd = useCallback(async (method: string, params: Record<string, unknown>) => {
    const r = await clientRef.current?.command(method, params);
    refreshTree();
    return r;
  }, [refreshTree]);

  const undo = useCallback(() => { clientRef.current?.undo().then(() => refreshTree()).catch(() => {}); }, [refreshTree]);
  const redo = useCallback(() => { clientRef.current?.redo().then(() => refreshTree()).catch(() => {}); }, [refreshTree]);
  const deleteSelected = useCallback(() => {
    if (!selectedId || selectedId === tree?.id) return;
    clientRef.current?.deleteNode(selectedId).then(() => { setSelectedId(null); refreshTree(); }).catch(() => {});
  }, [selectedId, tree, refreshTree]);

  // 快捷键:撤销/重做/删除/方向键微调
  useEffect(() => {
    const ARROWS: Record<string, [number, number]> = {
      ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1],
    };
    const onKey = (ev: KeyboardEvent) => {
      const tag = (ev.target as HTMLElement)?.tagName;
      const typing = tag === "INPUT" || tag === "TEXTAREA";
      if ((ev.metaKey || ev.ctrlKey) && ev.key.toLowerCase() === "z") {
        ev.preventDefault();
        ev.shiftKey ? redo() : undo();
      } else if ((ev.key === "Delete" || ev.key === "Backspace") && !typing) {
        deleteSelected();
      } else if (ev.key in ARROWS && !typing) {
        ev.preventDefault();
        const [dx, dy] = ARROWS[ev.key];
        nudge(dx * (ev.shiftKey ? 10 : 1), dy * (ev.shiftKey ? 10 : 1));
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [undo, redo, deleteSelected, nudge]);

  return (
    <div className="app">
      <div className="topbar">
        <div className="brand">local<span>·</span>framer</div>
        <span className="badge">v0.1 · 节点 {tree ? countNodes(tree) : "–"} · rev {version}</span>
        {/* M5 断点切换器 */}
        {breakpoints.length > 0 && (
          <span style={{ display: "flex", gap: 2 }}>
            {breakpoints.map((bp) => (
              <button key={bp.id} className="tool-btn"
                style={{ fontSize: 11, padding: "2px 8px", borderColor: activeBp === bp.id ? "var(--accent)" : undefined }}
                onClick={() => handleBpSwitch(bp.id)} disabled={!connected}>
                {bp.name} ({bp.width}{bp.unit})
              </button>
            ))}
          </span>
        )}
        <div className="spacer" />
        <div className="conn">
          <span className={"dot " + (connected ? "on" : "off")} />
          {connected ? "画布已连接" : "仅本地"}
        </div>
        <button className="tool-btn" onClick={undo} disabled={!connected}>撤销</button>
        <button className="tool-btn" onClick={redo} disabled={!connected}>重做</button>
        <button className="tool-btn" onClick={deleteSelected} disabled={!selectedId}>删除</button>
      </div>

      <div className="main">
        {tree && <Layers root={tree} selectedId={selectedId} onSelect={(id) => setSelectedId(id)} />}

        {/* 中央画布 — 占满剩余高度 */}
        <div style={{ flex: 1, display: "flex", minWidth: 0 }}>
          {tree && (
            <Viewport
              root={tree}
              selectedId={selectedId}
              hoveredId={hoveredId}
              activityNodeIds={activityNodeIds}
              viewRef={viewRef}
              onSelect={selectNode}
              onHover={setHoveredId}
              onNodeDragStart={onNodeDragStart}
              onNodeDragMove={onNodeDragMove}
              onNodeDragCommit={onNodeDragCommit}
              onBackgroundClick={onBackgroundClick}
            />
          )}
        </div>

        {/* 右侧面板 — 对话 / 样式 / 组件 可切换 Tab */}
        <RightPanel
          active={activeTab}
          onTabChange={setActiveTab}
          tabs={[
            {
              id: "chat", label: "对话", icon: "💬",
              panel: (
                <AgentPanel fill
                  onRefresh={() => clientRef.current?.getTree().then((d) => { setTree(d.root); setVersion(d.version); })}
                  onActivity={handleActivity}
                />
              ),
            },
            {
              id: "style", label: "样式", icon: "🎨",
              dot: !!selectedNode && activeTab !== "style",
              panel: selectedNode ? (
                <Inspector
                  node={selectedNode}
                  onUpdate={updateNode}
                  onVariantSet={handleVariantSet}
                  onVariantDefine={handleVariantDefine}
                  onAnimate={handleAnimate}
                  onAnimateRemove={handleAnimateRemove}
                />
              ) : (
                <div className="empty-hint">
                  未选中节点。<br />点击画布中的节点即可编辑样式。
                </div>
              ),
            },
            {
              id: "components", label: "组件", icon: "◈",
              panel: (
                <ComponentsPanel fill clientCommand={compCmd} selectedId={selectedId}
                  onRefresh={() => clientRef.current?.getTree().then((d) => { setTree(d.root); setVersion(d.version); })} />
              ),
            },
          ]}
        />
      </div>

      {loading && (
        <div style={{ position: "absolute", inset: 0, display: "grid", placeItems: "center",
                      background: "var(--bg)", zIndex: 10 }}>
          <div style={{ textAlign: "center", color: "var(--text-dim)" }}>
            <div style={{ fontSize: 20, marginBottom: 8 }}>正在加载画布…</div>
            {error && <div style={{ fontSize: 13, maxWidth: 420 }}>{error}</div>}
          </div>
        </div>
      )}
    </div>
  );
}

function patchTree(node: LFNode, targetId: string, props: Record<string, unknown>): LFNode {
  if (node.id === targetId) return applyProps(node, props);
  return { ...node, children: node.children.map((c) => patchTree(c, targetId, props)) };
}

function applyProps(node: LFNode, props: Record<string, unknown>): LFNode {
  // 点路径 {frame.x, layout.gap, style.fill, ...} → 深合并
  const next: Record<string, unknown> = { ...node } as unknown as Record<string, unknown>;
  for (const [key, value] of Object.entries(props)) {
    const parts = key.split(".");
    let obj = next;
    for (let i = 0; i < parts.length - 1; i++) {
      const cur = obj[parts[i]] as Record<string, unknown>;
      obj[parts[i]] = Array.isArray(cur) ? cur : { ...cur };
      obj = obj[parts[i]] as Record<string, unknown>;
    }
    obj[parts[parts.length - 1]] = value;
  }
  return next as unknown as LFNode;
}