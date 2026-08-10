// App 外壳:协议连接、树状态、选择、拖拽提交、撤销重做、布局面板。
import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ProtocolClient } from "./protocol";
import type { CMSCollection, LFNode, ServerEvent, Breakpoint, AnimType, TreeDelta, TreeSnapshot } from "./types";
import { findNode, countNodes } from "./nodes";
import { captureNodeToDataUrl } from "./capture";
import { Viewport } from "./Viewport";
import { Layers } from "./Layers";
import { Inspector } from "./Inspector";
import { AgentPanel } from "./AgentPanel";
import { ComponentsPanel } from "./ComponentsPanel";
import { RightPanel } from "./RightPanel";
import { getPlugins } from "./plugins";
import {
  applyBreakpoint,
  applyVersionedTreeDelta,
  patchBreakpointOverrides,
  patchTree,
} from "./tree-state";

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
  const [collections, setCollections] = useState<CMSCollection[]>([]);
  const [activeBp, setActiveBp] = useState("desktop");
  const [activeTab, setActiveTab] = useState("chat");
  const [activityNodeIds, setActivityNodeIds] = useState<string[]>([]);

  const treeRef = useRef<LFNode | null>(null);
  const versionRef = useRef(0);
  const recoveryInFlightRef = useRef(false);
  const viewRef = useRef({ x: 80, y: 60, scale: 0.7 });
  const screenshotHostRef = useRef<HTMLDivElement | null>(null);
  useEffect(() => { treeRef.current = tree; }, [tree]);

  const applySnapshot = useCallback((snapshot: TreeSnapshot) => {
    treeRef.current = snapshot.root;
    versionRef.current = snapshot.version;
    setTree(snapshot.root);
    setVersion(snapshot.version);
    setBreakpoints(snapshot.breakpoints || []);
    setCollections(snapshot.collections || []);
    setActiveBp(snapshot.activeBreakpoint || "desktop");
    setError(null);
    setLoading(false);
  }, []);

  const trackCommandVersion = useCallback((result: unknown) => {
    const nextVersion = (result as { version?: unknown } | null)?.version;
    if (typeof nextVersion === "number") {
      setVersion((current) => {
        const resolved = Math.max(current, nextVersion);
        versionRef.current = resolved;
        return resolved;
      });
    }
  }, []);

  const refreshTree = useCallback(async () => {
    const snapshot = await clientRef.current?.getTree();
    if (snapshot) applySnapshot(snapshot);
  }, [applySnapshot]);

  const recoverSnapshot = useCallback(() => {
    if (recoveryInFlightRef.current) return;
    recoveryInFlightRef.current = true;
    refreshTree()
      .catch((error) => console.error("[tree.delta] snapshot recovery failed", error))
      .finally(() => { recoveryInFlightRef.current = false; });
  }, [refreshTree]);

  // 协议客户端 + 事件订阅
  useEffect(() => {
    const client = new ProtocolClient();
    clientRef.current = client;
    client.onOpen = () => setConnected(true);
    client.onClose = () => setConnected(false);

    const unsubSnapshot = client.on("tree.snapshot", (ev: ServerEvent) => {
      applySnapshot({
        root: ev.root as LFNode,
        version: ev.version as number,
        breakpoints: (ev.breakpoints as Breakpoint[]) || [],
        activeBreakpoint: (ev.activeBreakpoint as string) || "desktop",
        designBrief: ev.designBrief as Record<string, unknown> | undefined,
        collections: (ev.collections as CMSCollection[]) || [],
      });
      for (const plugin of getPlugins()) {
        try { plugin.onCanvasEvent?.({ event: "tree.snapshot", version: ev.version, root: ev.root }); } catch {}
      }
    });
    const unsubDelta = client.on("tree.delta", (ev: ServerEvent) => {
      const currentTree = treeRef.current;
      if (!currentTree) {
        recoverSnapshot();
        return;
      }
      const delta = ev as unknown as TreeDelta;
      const result = applyVersionedTreeDelta(currentTree, versionRef.current, delta);
      if (result.requiresSnapshot) {
        recoverSnapshot();
        return;
      }

      treeRef.current = result.root;
      versionRef.current = result.version;
      setTree(result.root);
      setVersion(result.version);
      if (Array.isArray(delta.breakpoints)) setBreakpoints(delta.breakpoints);
      if (typeof delta.activeBreakpoint === "string") setActiveBp(delta.activeBreakpoint);
      if (delta.deletedIds.length) {
        setSelectedId((current) => current && delta.deletedIds.includes(current) ? null : current);
      }
      setLoading(false);
      for (const plugin of getPlugins()) {
        try { plugin.onCanvasEvent?.({ event: "tree.delta", ...delta }); } catch {}
      }
    });

    const unsubShot = client.on("canvas.screenshot_request", (ev: ServerEvent) => {
      void handleScreenshotRequest(ev);
    });

    client.connect(WS_URL);
    return () => { unsubSnapshot(); unsubDelta(); unsubShot(); client.close?.(); };
  }, [applySnapshot, recoverSnapshot]);

  // 兜底:WebSocket 不可用时走 REST
  useEffect(() => {
    if (tree) return;
    let cancelled = false;
    const timer = window.setTimeout(() => {
      fetch("/api/state")
        .then((r) => r.json())
        .then((d: TreeSnapshot) => { if (!cancelled) applySnapshot(d); })
        .catch(() => {
          if (!cancelled) {
            setError("后端未连接:请先启动 uvicorn server.main:app --port 8177");
            setLoading(false);
          }
        });
    }, 500);
    return () => { cancelled = true; window.clearTimeout(timer); };
  }, [applySnapshot, tree]);

  const renderedTree = useMemo(
    () => tree ? applyBreakpoint(tree, breakpoints, activeBp) : null,
    [tree, breakpoints, activeBp],
  );

  const selectedNode = useMemo(() => {
    if (!renderedTree || !selectedId) return null;
    return findNode(renderedTree, selectedId) ?? null;
  }, [renderedTree, selectedId]);

  const selectNode = useCallback((node: LFNode) => {
    setSelectedId(node.id);
    clientRef.current?.command("selection.set", { nodeIds: [node.id] }).catch(() => {});
  }, []);

  const updateNode = useCallback((nodeId: string, props: Record<string, unknown>) => {
    if (activeBp === "desktop") {
      setTree((current) => (current ? patchTree(current, nodeId, props) : current));
    } else {
      setBreakpoints((current) => patchBreakpointOverrides(current, activeBp, nodeId, props));
    }
    const method = activeBp === "desktop" ? "node.update" : "breakpoint.override.set";
    const params = activeBp === "desktop" ? { nodeId, props } : { breakpointId: activeBp, nodeId, props };
    clientRef.current?.command(method, params)
      .then(trackCommandVersion)
      .catch((e) => {
        console.error("[update] failed", e);
        refreshTree().catch(() => {});
      });
  }, [activeBp, refreshTree, trackCommandVersion]);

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
    if (activeBp === "desktop") {
      setTree((current) => (current ? patchTree(current, nodeId, props) : current));
    } else {
      setBreakpoints((current) => patchBreakpointOverrides(current, activeBp, nodeId, props));
    }
  }, [activeBp]);

  const onNodeDragCommit = useCallback((nodeId: string, f: FrameProps) => {
    const props = frameProps(f);
    const method = activeBp === "desktop" ? "node.update" : "breakpoint.override.set";
    const params = activeBp === "desktop" ? { nodeId, props } : { breakpointId: activeBp, nodeId, props };
    clientRef.current?.command(method, params)
      .then(trackCommandVersion)
      .catch(() => { refreshTree().catch(() => {}); });
  }, [activeBp, refreshTree, trackCommandVersion]);

  const onBackgroundClick = useCallback(() => {
    setSelectedId(null);
    clientRef.current?.command("selection.set", { nodeIds: [] }).catch(() => {});
  }, []);

  const nudge = useCallback((dx: number, dy: number) => {
    const t = renderedTree;
    if (!t || !selectedId) return;
    const n = findNode(t, selectedId);
    if (!n || n.id === t.id) return;
    const props = { "frame.x": n.frame.x + dx, "frame.y": n.frame.y + dy };
    updateNode(selectedId, props);
  }, [renderedTree, selectedId, updateNode]);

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

  // ---- M5: 变体 ----
  const variantCmd = useCallback(async (method: string, params: Record<string, unknown>) => {
    const r = await clientRef.current?.command(method, params);
    trackCommandVersion(r);
    return r;
  }, [trackCommandVersion]);

  const handleVariantSet = useCallback((nodeId: string, variantId: string) => {
    variantCmd("variant.set", { nodeId, variantId });
  }, [variantCmd]);

  const handleVariantDefine = useCallback((nodeId: string, id: string, name: string, overrides: Record<string, unknown>) => {
    variantCmd("variant.define", { nodeId, variantId: id, name, overrides });
  }, [variantCmd]);

  // ---- M5: 动画 ----
  const handleAnimate = useCallback((nodeId: string, type: AnimType, duration: number, delay: number, easing: string) => {
    clientRef.current?.command("design.animate", { nodeId, type, duration, delay, easing })
      .then(trackCommandVersion)
      .catch(() => {});
  }, [trackCommandVersion]);

  const handleAnimateRemove = useCallback((nodeId: string) => {
    // 移除:把 animation 置为 null (走 node.update 的点路径)
    updateNode(nodeId, { "animation": null });
  }, [updateNode]);

  // ---- M5: 断点切换 ----
  const handleActivity = useCallback((nodeIds: string[], active: boolean) => {
    setActivityNodeIds(active ? nodeIds : []);
  }, []);
  const handleScreenshotRequest = useCallback(async (ev: ServerEvent) => {
    const requestId = ev.id as string | undefined;
    const nodeId = (ev.nodeId as string | null) ?? null;
    const maxWidth = typeof ev.maxWidth === "number" ? ev.maxWidth : 1280;
    const respond = (data: Record<string, unknown>) => {
      clientRef.current?.notify("canvas.screenshot_result", { id: requestId, ...data });
    };
    const host = screenshotHostRef.current;
    if (!host) {
      respond({ error: "no-host", message: "画布尚未挂载。" });
      return;
    }
    try {
      const shot = await captureNodeToDataUrl(host, nodeId, maxWidth);
      respond({ imageDataUrl: shot.dataUrl, width: shot.width, height: shot.height });
    } catch (err) {
      respond({ error: "capture-failed", message: String(err) });
    }
  }, []);

  const handleLayoutReport = useCallback((report: Record<string, unknown>) => {
    if (!connected) return;
    clientRef.current?.notify("canvas.layout_report", {
      version,
      breakpointId: activeBp,
      ...report,
    });
  }, [activeBp, connected, version]);
  const handleBpSwitch = useCallback((bpId: string) => {
    if (bpId === activeBp) return;
    setActiveBp(bpId);
    clientRef.current?.command("breakpoint.set", { breakpointId: bpId })
      .then(trackCommandVersion)
      .catch(() => {});
  }, [activeBp, trackCommandVersion]);

  // ---- M5: 组件列表 ----
  const compCmd = useCallback(async (method: string, params: Record<string, unknown>) => {
    return clientRef.current?.command(method, params);
  }, []);

  const undo = useCallback(() => { clientRef.current?.undo().then(trackCommandVersion).catch(() => {}); }, [trackCommandVersion]);
  const redo = useCallback(() => { clientRef.current?.redo().then(trackCommandVersion).catch(() => {}); }, [trackCommandVersion]);
  const deleteSelected = useCallback(() => {
    if (!selectedId || selectedId === tree?.id) return;
    clientRef.current?.deleteNode(selectedId).then((result) => {
      setSelectedId(null);
      trackCommandVersion(result);
    }).catch(() => {});
  }, [selectedId, tree, trackCommandVersion]);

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
        <div ref={screenshotHostRef} style={{ flex: 1, display: "flex", minWidth: 0 }}>
          {renderedTree && (
            <Viewport
              root={renderedTree}
              collections={collections}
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
              onLayoutReport={handleLayoutReport}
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
                <ComponentsPanel fill clientCommand={compCmd} selectedId={selectedId} />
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
