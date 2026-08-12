// App 外壳:协议连接、树状态、选择、拖拽提交、撤销重做、布局面板。
import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ProtocolClient } from "./protocol";
import type { CMSCollection, LFNode, ServerEvent, Breakpoint, AnimType, PageInfo, TreeDelta, TreeSnapshot } from "./types";
import { findNode, countNodes } from "./nodes";
import { captureNodeToDataUrl } from "./capture";
import { Viewport } from "./Viewport";
import { Layers } from "./Layers";
import { Inspector } from "./Inspector";
import { AgentPanel } from "./AgentPanel";
import { ComponentsPanel } from "./ComponentsPanel";
import { RightPanel } from "./RightPanel";
import { IconChat, IconComponent, IconCopy, IconExport, IconGrid, IconMoon, IconPalette, IconPlus, IconRedo, IconSun, IconTrash, IconUndo } from "./Icons";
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

/** 后端断点列表尚未到达时的占位,只为让顶栏不出现空的分段控件。 */
const FALLBACK_BREAKPOINTS: Breakpoint[] = [
  { id: "desktop", name: "Desktop", width: 1440, unit: "px" },
];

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
  const [pages, setPages] = useState<PageInfo[]>([]);
  const [activePageId, setActivePageId] = useState<string | null>(null);
  const [activeBp, setActiveBp] = useState("desktop");
  const [activeTab, setActiveTab] = useState("chat");
  const [activityNodeIds, setActivityNodeIds] = useState<string[]>([]);
  // 导出模式: 渲染全部 overlay (隐藏) 供产物运行时开合
  const [exportOverlays, setExportOverlays] = useState(false);
  // P1: 多选 + 画布内文本编辑
  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const [editingId, setEditingId] = useState<string | null>(null);

  // 主题自适应控制: dark | light
  const [theme, setTheme] = useState<"dark" | "light">("dark");
  const toggleTheme = useCallback(() => {
    setTheme((prev) => {
      const next = prev === "dark" ? "light" : "dark";
      document.documentElement.setAttribute("data-theme", next);
      return next;
    });
  }, []);

  // AI Agent 模型切换控制
  const [selectedModel, setSelectedModel] = useState<string>(() => {
    const saved = localStorage.getItem("lf_model");
    const valid = ["auto", "claude-opus-5", "claude-opus-4-8", "gpt-5.6-sol"];
    if (saved && valid.includes(saved)) return saved;
    localStorage.setItem("lf_model", "auto");
    return "auto";
  });
  const handleModelChange = useCallback((newModel: string) => {
    setSelectedModel(newModel);
    localStorage.setItem("lf_model", newModel);
  }, []);


  const treeRef = useRef<LFNode | null>(null);
  const versionRef = useRef(0);
  const recoveryInFlightRef = useRef(false);
  const viewRef = useRef({ x: 80, y: 60, scale: 0.7 });
  const screenshotHostRef = useRef<HTMLDivElement | null>(null);
  const selectedIdsRef = useRef<string[]>([]);
  useEffect(() => { treeRef.current = tree; }, [tree]);
  useEffect(() => { selectedIdsRef.current = selectedIds; }, [selectedIds]);

  // ⑯ CMS 真实运行时: 挂载时拉取 /cms/collections, 把树内没有的集合 (外部客户端
  // 经 HTTP API 新建的) 合并进来, 同 id 以树内为准 (画布绑定树内数据)。
  useEffect(() => {
    let cancelled = false;
    void fetch("/cms/collections")
      .then((res) => (res.ok ? res.json() : null))
      .then((payload: { collections?: CMSCollection[] } | null) => {
        if (cancelled) return;
        const external = (payload?.collections ?? []).filter(
          (c) => c && typeof c.id === "string",
        );
        if (!external.length) return;
        setCollections((prev) => {
          const known = new Set(prev.map((c) => c.id));
          const fresh = external.filter((c) => !known.has(c.id));
          return fresh.length ? [...prev, ...fresh] : prev;
        });
      })
      .catch(() => {/* dev 模式下后端未就绪时忽略 */});
    return () => { cancelled = true; };
  }, []);

  const applySnapshot = useCallback((snapshot: TreeSnapshot) => {
    treeRef.current = snapshot.root;
    versionRef.current = snapshot.version;
    setTree(snapshot.root);
    setVersion(snapshot.version);
    setBreakpoints(snapshot.breakpoints || []);
    setCollections(snapshot.collections || []);
    setPages(snapshot.pages || [{
      id: snapshot.root.id,
      name: snapshot.root.name || "Page",
      rootNodeId: snapshot.root.id,
    }]);
    setActivePageId(snapshot.activePageId || snapshot.root.id);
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
        pages: (ev.pages as PageInfo[]) || [],
        activePageId: (ev.activePageId as string) || undefined,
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
    const unsubActivity = client.on("agent.activity", (ev: ServerEvent) => {
      const ids = Array.isArray(ev.nodeIds) ? (ev.nodeIds as string[]) : [];
      setActivityNodeIds(ids);
    });
    const unsubFocus = client.on("agent.focus", (ev: ServerEvent) => {
      const ids = Array.isArray(ev.nodeIds) ? (ev.nodeIds as string[]) : [];
      setActivityNodeIds(ids);
    });

    client.connect(WS_URL);
    return () => { unsubSnapshot(); unsubDelta(); unsubShot(); unsubActivity(); unsubFocus(); client.close?.(); };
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
    setSelectedIds([node.id]);
    setSelectedId(node.id);
    setEditingId(null);
    clientRef.current?.command("selection.set", { nodeIds: [node.id] }).catch(() => {});
  }, []);

  // Shift+点击: 加入/移出多选 (最后一个操作的对象为 primary)
  const toggleSelect = useCallback((node: LFNode) => {
    const current = selectedIdsRef.current;
    const has = current.includes(node.id);
    const next = has ? current.filter((id) => id !== node.id) : [...current, node.id];
    setSelectedIds(next);
    setSelectedId(next.length ? next[next.length - 1] : null);
    clientRef.current?.command("selection.set", { nodeIds: next }).catch(() => {});
  }, []);

  // 框选: 选中交叉命中的最浅层节点
  const selectMany = useCallback((ids: string[]) => {
    setSelectedIds(ids);
    setSelectedId(ids.length ? ids[ids.length - 1] : null);
    clientRef.current?.command("selection.set", { nodeIds: ids }).catch(() => {});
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

  // Inspector 批量应用: 多选时把属性应用到全部选中节点 (排除根)
  const handleInspectorUpdate = useCallback((nodeId: string, props: Record<string, unknown>) => {
    const ids = selectedIdsRef.current;
    if (ids.length > 1 && ids.includes(nodeId)) {
      const targets = ids.filter((id) => id !== tree?.id);
      if (targets.length <= 1) { updateNode(nodeId, props); return; }
      if (activeBp === "desktop") {
        const ops = targets.map((id) => ({ method: "node.update", params: { nodeId: id, props } }));
        setTree((current) => {
          if (!current) return current;
          let next = current;
          for (const id of targets) next = patchTree(next, id, props);
          return next;
        });
        clientRef.current?.applyOps(ops).then(trackCommandVersion).catch(() => { refreshTree().catch(() => {}); });
      } else {
        targets.forEach((id) => updateNode(id, props));
      }
    } else {
      updateNode(nodeId, props);
    }
  }, [activeBp, refreshTree, trackCommandVersion, tree, updateNode]);

  // ---------- 画布拖拽 / 缩放 ----------

  const frameProps = (f: FrameProps): Record<string, unknown> => {
    const p: Record<string, unknown> = { "frame.x": f.x, "frame.y": f.y };
    if (f.width !== undefined) { p["frame.width"] = f.width; p["frame.height"] = f.height; }
    return p;
  };

  const onNodeDragStart = useCallback((node: LFNode) => {
    const rootNode = treeRef.current;
    if (rootNode && node.id === rootNode.id) return false; // 根节点不可移动
    if (editingId) return false; // 编辑文本时不触发拖拽
    if (!selectedIdsRef.current.includes(node.id)) selectNode(node);
    return true;
  }, [editingId, selectNode]);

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
    setSelectedIds([]);
    setSelectedId(null);
    setEditingId(null);
    clientRef.current?.command("selection.set", { nodeIds: [] }).catch(() => {});
  }, []);

  // Viewport 点击: shift → 多选切换, 否则单选
  const handleCanvasSelect = useCallback((node: LFNode, ev: React.MouseEvent) => {
    if (ev.shiftKey) toggleSelect(node); else selectNode(node);
  }, [selectNode, toggleSelect]);

  const nudge = useCallback((dx: number, dy: number) => {
    const t = renderedTree;
    const ids = selectedIdsRef.current.filter((id) => id !== t?.id);
    if (!t || !ids.length) return;
    if (activeBp === "desktop") {
      const ops: Array<{ method: string; params: Record<string, unknown> }> = [];
      for (const id of ids) {
        const n = findNode(t, id);
        if (!n || n.id === t.id) continue;
        ops.push({
          method: "node.update",
          params: { nodeId: id, props: { "frame.x": n.frame.x + dx, "frame.y": n.frame.y + dy } },
        });
      }
      if (!ops.length) return;
      if (ops.length === 1) {
        updateNode(ops[0].params.nodeId as string, ops[0].params.props as Record<string, unknown>);
      } else {
        setTree((current) => {
          if (!current) return current;
          let next = current;
          for (const op of ops) {
            const p = op.params.props as Record<string, unknown>;
            next = patchTree(next, op.params.nodeId as string, p);
          }
          return next;
        });
        clientRef.current?.applyOps(ops).then(trackCommandVersion).catch(() => {});
      }
    } else {
      for (const id of ids) {
        const n = findNode(t, id);
        if (!n || n.id === t.id) continue;
        updateNode(id, { "frame.x": n.frame.x + dx, "frame.y": n.frame.y + dy });
      }
    }
  }, [activeBp, renderedTree, trackCommandVersion, updateNode]);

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

  // ---- P2: 自动组件化 — 前端编排: create 提升首个, 其余兄弟替换为实例(倒序保序)
  const applyComponentSuggestion = useCallback(async (proposal: {
    nodeIds: string[]; parentId: string; indices: number[]; suggestedName: string;
  }) => {
    const client = clientRef.current;
    if (!client) return;
    const ids = proposal.nodeIds;
    const cid = proposal.suggestedName || "converted";
    await client.command("component.create", { nodeId: ids[0], componentId: cid });
    for (let i = ids.length - 1; i >= 1; i -= 1) {
      const inserted = await client.command("component.insert", {
        componentId: cid, parentId: proposal.parentId,
      }) as { nodeId?: string };
      if (inserted.nodeId) {
        await client.reorderNode(inserted.nodeId, { index: proposal.indices[i] });
      }
      await client.deleteNode(ids[i]);
    }
    refreshTree().catch(() => undefined);
  }, [refreshTree]);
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

  const handleBpCreate = useCallback(async () => {
    const input = window.prompt("新建响应式断点 — 格式: 断点id, 宽度px (如 tablet, 834)", "tablet, 834");
    if (!input) return;
    const [id, w] = input.split(",").map((s) => s.trim()).filter(Boolean);
    if (!id) return;
    const res = await clientRef.current?.command("breakpoint.create", {
      breakpointId: id,
      width: w ? Number(w) : undefined,
    });
    if (res) trackCommandVersion(res);
  }, [trackCommandVersion]);

  // ---- M5: 组件列表 ----
  const compCmd = useCallback(async (method: string, params: Record<string, unknown>) => {
    return clientRef.current?.command(method, params);
  }, []);

  const undo = useCallback(() => { clientRef.current?.undo().then(trackCommandVersion).catch(() => {}); }, [trackCommandVersion]);
  const redo = useCallback(() => { clientRef.current?.redo().then(trackCommandVersion).catch(() => {}); }, [trackCommandVersion]);
  const deleteSelected = useCallback(() => {
    const ids = selectedIdsRef.current.filter((id) => id !== tree?.id);
    if (!ids.length) return;
    const ops = ids.map((id) => ({ method: "node.delete", params: { nodeId: id } }));
    clientRef.current?.applyOps(ops).then((result) => {
      setSelectedIds([]);
      setSelectedId(null);
      trackCommandVersion(result);
    }).catch(() => {});
  }, [tree, trackCommandVersion]);

  const duplicateSelected = useCallback(() => {
    const ids = selectedIdsRef.current.filter((id) => id !== tree?.id);
    if (!ids.length) return;
    ids.forEach((id) => {
      clientRef.current?.cloneNode(id).then(trackCommandVersion).catch(() => {});
    });
  }, [tree, trackCommandVersion]);

  const reorderSelected = useCallback((action: "front" | "back") => {
    const ids = selectedIdsRef.current.filter((id) => id !== tree?.id);
    if (!ids.length) return;
    ids.forEach((id) => {
      clientRef.current?.reorderNode(id, { action }).then(trackCommandVersion).catch(() => {});
    });
  }, [tree, trackCommandVersion]);

  // ---- P1: 画布内直接编辑文本 ----
  const startTextEdit = useCallback((node: LFNode) => {
    if (node.type !== "Text" && node.type !== "RichText") return;
    setSelectedIds([node.id]);
    setSelectedId(node.id);
    setEditingId(node.id);
  }, []);

  const commitTextEdit = useCallback((nodeId: string, content: string) => {
    setEditingId(null);
    const current = renderedTree ? findNode(renderedTree, nodeId) : null;
    if (!current) return;
    const oldContent = typeof current.content === "string" ? current.content : "";
    if (content !== oldContent) updateNode(nodeId, { content });
  }, [renderedTree, updateNode]);

  const cancelTextEdit = useCallback(() => setEditingId(null), []);

  // ---- P1: 网格参考线 ----
  const activeGrid = useMemo(
    () => breakpoints.find((b) => b.id === activeBp)?.grid ?? null,
    [breakpoints, activeBp],
  );
  const toggleGrid = useCallback(() => {
    if (activeGrid?.visible) {
      clientRef.current?.gridClear(activeBp).then(trackCommandVersion).catch(() => {});
    } else {
      const isDesktop = activeBp === "desktop";
      clientRef.current?.gridSet(activeBp, {
        type: "columns", columns: isDesktop ? 12 : 6, gap: 24, margin: isDesktop ? 80 : 16, visible: true,
      }).then(trackCommandVersion).catch(() => {});
    }
  }, [activeGrid, activeBp, trackCommandVersion]);


  // 快捷键:撤销/重做/删除/方向键微调/复制/层叠顺序/全选/取消
  useEffect(() => {
    const ARROWS: Record<string, [number, number]> = {
      ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1],
    };
    const onKey = (ev: KeyboardEvent) => {
      const tag = (ev.target as HTMLElement)?.tagName;
      const typing = tag === "INPUT" || tag === "TEXTAREA";
      const mod = ev.metaKey || ev.ctrlKey;
      const key = ev.key.toLowerCase();
      if (mod && key === "z") {
        ev.preventDefault();
        ev.shiftKey ? redo() : undo();
      } else if (mod && key === "d") {
        ev.preventDefault();
        duplicateSelected();
      } else if (mod && key === "[") {
        ev.preventDefault();
        reorderSelected("back");
      } else if (mod && key === "]") {
        ev.preventDefault();
        reorderSelected("front");
      } else if (mod && key === "a" && !typing) {
        ev.preventDefault();
        const t = renderedTree;
        if (t) {
          const topLevel = t.children.map((c) => c.id);
          if (topLevel.length) selectMany(topLevel);
        }
      } else if ((ev.key === "Delete" || ev.key === "Backspace") && !typing) {
        deleteSelected();
      } else if (ev.key === "Escape") {
        if (editingId) cancelTextEdit();
        else { setSelectedIds([]); setSelectedId(null); clientRef.current?.command("selection.set", { nodeIds: [] }).catch(() => {}); }
      } else if (ev.key in ARROWS && !typing) {
        ev.preventDefault();
        const [dx, dy] = ARROWS[ev.key];
        nudge(dx * (ev.shiftKey ? 10 : 1), dy * (ev.shiftKey ? 10 : 1));
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [cancelTextEdit, deleteSelected, duplicateSelected, editingId, nudge, redo, reorderSelected, renderedTree, selectMany, undo]);

  const selectId = useCallback((id: string | null) => {
    setSelectedIds(id ? [id] : []);
    setSelectedId(id);
    setEditingId(null);
  }, []);

  // ---- P3: 多页面路由 + 静态导出 ----
  const activePage = useMemo(
    () => pages.find((page) => page.id === activePageId) ?? pages[0] ?? null,
    [activePageId, pages],
  );
  const viewRoot = useMemo(
    () => renderedTree && activePage
      ? findNode(renderedTree, activePage.rootNodeId) ?? null
      : renderedTree,
    [activePage, renderedTree],
  );

  const handlePageSwitch = useCallback(async (pageId: string) => {
    const client = clientRef.current;
    if (!client || pageId === activePageId) return;
    await client.command("page.set_active", { pageId });
    setActivePageId(pageId);
    setSelectedId(null);
    setSelectedIds([]);
    await refreshTree();
  }, [activePageId, refreshTree]);

  const handlePageCreate = useCallback(async () => {
    const client = clientRef.current;
    if (!client) return;
    const n = pages.length + 1;
    const res = await client.command("page.create", { name: `页面 ${n}` }) as { page?: { id?: string } };
    if (res.page?.id) setActivePageId(res.page.id);
    refreshTree().catch(() => undefined);
  }, [pages.length, refreshTree]);

  const handlePageRemove = useCallback(async () => {
    const client = clientRef.current;
    if (!client || !activePage || pages.length <= 1) return;
    await client.command("page.remove", { pageId: activePage.id });
    refreshTree().catch(() => undefined);
  }, [activePage, pages.length, refreshTree]);

  const handleExport = useCallback(() => {
    const host = screenshotHostRef.current;
    if (!host) return;
    // 导出模式: 先让所有 overlay 渲染进 DOM (隐藏), 再捕获快照, 完成后复位。
    setExportOverlays(true);
    requestAnimationFrame(() => {
      requestAnimationFrame(() => {
        import("./exportHtml").then(({ exportPageHtml }) => {
          exportPageHtml(host, activePage?.name ?? (renderedTree?.name || "page"), viewRoot ?? renderedTree ?? null);
          setExportOverlays(false);
        });
      });
    });
  }, [activePage, renderedTree, viewRoot]);

  return (
    <div className="app">
      <div className="topbar">
        <div className="brand" style={{ display: "flex", flexDirection: "column", gap: 0, lineHeight: 1.1 }}>
          <div style={{ display: "flex", alignItems: "center" }}>local<span>·</span>framer</div>
          <span style={{ fontSize: 9.5, color: "var(--text-faint)", fontWeight: 400, letterSpacing: "0.02em" }}>AI Design Agent</span>
        </div>
        <span className="badge">{tree ? countNodes(tree) : "–"} 节点 · rev {version}</span>

        <div className="tb-divider" />

        {/* 断点切换 — 同一维度选一个, 用分段控件而不是并排的独立按钮。
            服务端断点列表已含主断点 desktop, 只在列表为空时兜底显示。 */}
        <div className="seg">
          {(breakpoints.length ? breakpoints : FALLBACK_BREAKPOINTS).map((bp) => (
            <button key={bp.id}
              className={"seg-btn" + (activeBp === bp.id ? " on" : "")}
              onClick={() => handleBpSwitch(bp.id)} disabled={!connected}
              title={`切换到 ${bp.name} (${bp.width}${bp.unit})`}>
              {bp.name}
              <span className="seg-w">{bp.width}</span>
            </button>
          ))}
        </div>
        <button className="icon-btn" onClick={handleBpCreate} disabled={!connected}
          title="新建响应式断点"><IconPlus /></button>

        <div className="spacer" />

        {/* 页面路由 */}
        {pages.length > 0 && (
          <div className="tb-group">
            <select className="lf-select" value={activePage?.id ?? ""}
              onChange={(ev) => void handlePageSwitch(ev.target.value)} title="当前页面">
              {pages.map((p) => <option key={p.id} value={p.id}>{p.name || p.id}</option>)}
            </select>
            <button className="icon-btn" onClick={handlePageCreate} disabled={!connected}
              title="新建页面"><IconPlus /></button>
            <button className="icon-btn danger" onClick={handlePageRemove}
              disabled={!connected || pages.length <= 1}
              title="删除当前页面"><IconTrash /></button>
          </div>
        )}

        <div className="tb-divider" />

        {/* 编辑操作 — 高频动作收成图标, 悬浮出快捷键 */}
        <div className="tb-group">
          <button className={"icon-btn" + (activeGrid?.visible ? " active" : "")}
            onClick={toggleGrid} disabled={!connected} title="参考线网格"><IconGrid /></button>
          <button className="icon-btn" onClick={undo} disabled={!connected} title="撤销 (⌘Z)"><IconUndo /></button>
          <button className="icon-btn" onClick={redo} disabled={!connected} title="重做 (⇧⌘Z)"><IconRedo /></button>
          <button className="icon-btn" onClick={duplicateSelected} disabled={!selectedIds.length} title="复制 (⌘D)"><IconCopy /></button>
          <button className="icon-btn danger" onClick={deleteSelected} disabled={!selectedIds.length} title="删除 (⌫)"><IconTrash /></button>
        </div>

        <select
          className="lf-select"
          value={selectedModel}
          onChange={(ev) => handleModelChange(ev.target.value)}
          title="切换 AI 设计 Agent 驱动模型"
          style={{ fontSize: 11.5, padding: "3px 8px" }}
        >
          <option value="auto">Auto 智能路由 (带图 Opus 5 / 无图 Opus 4.8)</option>
          <option value="claude-opus-5">Claude Opus 5.0 (旗舰大模型)</option>
          <option value="claude-opus-4-8">Claude Opus 4.8 (精准推演)</option>
          <option value="gpt-5.6-sol">GPT-5.6 Sol (高阶模型)</option>
        </select>

        <div className="conn" title={connected ? "已连到后端画布" : "后端未连接,仅本地渲染"}>
          <span className={"dot " + (connected ? "on" : "off")} />
          {connected ? "已连接" : "仅本地"}
        </div>
        <div className="seg" title="切换 UI 主题">
          <button className={"seg-btn" + (theme === "light" ? " on" : "")} onClick={() => theme !== "light" && toggleTheme()} style={{ fontSize: 10, padding: "2px 6px" }}>LIGHT</button>
          <button className={"seg-btn" + (theme === "dark" ? " on" : "")} onClick={() => theme !== "dark" && toggleTheme()} style={{ fontSize: 10, padding: "2px 6px" }}>DARK</button>
        </div>
        <button className="tool-btn primary" onClick={handleExport} title="导出当前页面为静态 HTML">
          <IconExport size={13} /> 导出
        </button>
      </div>

      <div className="main">
        {viewRoot && <Layers root={viewRoot} selectedId={selectedId} onSelect={(id) => selectId(id)} />}

        {/* 中央画布 — 占满剩余高度 */}
        <div ref={screenshotHostRef} style={{ flex: 1, display: "flex", minWidth: 0 }}>
          {renderedTree && (
            <Viewport
              root={renderedTree}
              viewRoot={viewRoot}
              collections={collections}
              selectedId={selectedId}
              selectedIds={selectedIds}
              hoveredId={hoveredId}
              activityNodeIds={activityNodeIds}
              viewRef={viewRef}
              editingId={editingId}
              activeGrid={activeGrid}
              onSelect={handleCanvasSelect}
              onToggleSelect={toggleSelect}
              onSelectMany={selectMany}
              onHover={setHoveredId}
              onNodeDragStart={onNodeDragStart}
              onNodeDragMove={onNodeDragMove}
              onNodeDragCommit={onNodeDragCommit}
              onBackgroundClick={onBackgroundClick}
              onLayoutReport={handleLayoutReport}
              onStartTextEdit={startTextEdit}
              onCommitTextEdit={commitTextEdit}
              onCancelTextEdit={cancelTextEdit}
              exportOverlays={exportOverlays}
            />
          )}
        </div>

        {/* 右侧面板 — 对话 / 样式 / 组件 可切换 Tab */}
        <RightPanel
          active={activeTab}
          onTabChange={setActiveTab}
          tabs={[
            {
              id: "chat", label: "对话", icon: <IconChat />,
              panel: (
                <AgentPanel fill
                  onActivity={handleActivity}
                  onApplySuggestion={applyComponentSuggestion}
                  selectedModel={selectedModel}
                  onModelChange={handleModelChange}
                />
              ),
            },
            {
              id: "style", label: "样式", icon: <IconPalette />,
              dot: !!selectedNode && activeTab !== "style",
              panel: selectedNode ? (
                <Inspector
                  node={selectedNode}
                  onUpdate={handleInspectorUpdate}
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
              id: "components", label: "组件", icon: <IconComponent />,
              panel: (
                <ComponentsPanel fill clientCommand={compCmd} selectedId={selectedId} />
              ),
            },
          ]}
        />
      </div>

      {loading && (
        <div className="boot">
          <div className="msg">
            <div className="big">正在加载画布…</div>
            {error && <div className="err">{error}</div>}
            {!error && <div className="bar" />}
          </div>
        </div>
      )}
    </div>
  );
}
