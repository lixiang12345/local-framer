// 视口:画布世界的平移/缩放 + 节点拖拽/缩放 + 吸附辅助线 + DOM 布局测量。
// - 滚轮缩放 (以光标为锚点);空白区左键/空格/右键/中键 拖拽平移
// - 左键拖节点 → 移动 (吸附邻近边缘/中线,显示辅助线)
// - 选中节点四角把手 → 缩放
// - 点击空白处取消选择
// - 拖拽开始时构建世界坐标缓存,避免移动过程中重复遍历节点树

import React, { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import type { CMSCollection, LFNode } from "./types";
import { NodeView } from "./renderer";
import { snapWorld, type WorldRect } from "./snap";
import { findNode } from "./nodes";
import { buildWorldRectCache } from "./culling";

const MIN_SCALE = 0.05;
const MAX_SCALE = 8;
const SNAP_WORLD = 6; // 吸附半径 (世界像素)

/** Whether a pointer-down should begin moving the canvas viewport. */
export function shouldStartPan(button: number, spaceDown: boolean, onBackground: boolean): boolean {
  return spaceDown || button === 1 || button === 2 || (button === 0 && onBackground);
}

export type ResizeKind = "nw" | "ne" | "sw" | "se";

interface ViewState { x: number; y: number; scale: number; }
interface FullFrame { x: number; y: number; width: number; height: number; }
interface EditableFrame { x: number; y: number; width?: number; height?: number; }

interface DragSession {
  mode: "move" | ResizeKind;
  nodeId: string;
  startCX: number;
  startCY: number;
  orig: FullFrame;
  startWorld: WorldRect;
  cands: WorldRect[];
  last: FullFrame;
  moved: boolean;
}

interface Props {
  root: LFNode;
  collections: CMSCollection[];
  selectedId: string | null;
  hoveredId: string | null;
  activityNodeIds: string[];
  viewRef: React.MutableRefObject<ViewState>;
  onSelect: (node: LFNode) => void;
  onHover: (id: string | null) => void;
  onNodeDragStart: (node: LFNode) => boolean; // false = 拒绝 (如根节点)
  onNodeDragMove: (nodeId: string, frame: EditableFrame) => void;
  onNodeDragCommit: (nodeId: string, frame: EditableFrame) => void;
  onBackgroundClick: () => void;
  onLayoutReport: (report: Record<string, unknown>) => void;
}

export function Viewport({
  root, collections, selectedId, hoveredId, activityNodeIds, viewRef, onSelect, onHover,
  onNodeDragStart, onNodeDragMove, onNodeDragCommit, onBackgroundClick, onLayoutReport,
}: Props) {
  const containerRef = useRef<HTMLDivElement>(null);
  const [view, setViewState] = useState<ViewState>(viewRef.current);
  const setView = useCallback((updater: (v: ViewState) => ViewState) => {
    setViewState((prev) => {
      const next = updater(prev);
      viewRef.current = next;
      return next;
    });
  }, [viewRef]);

  const pan = useRef<{ sx: number; sy: number; vx: number; vy: number } | null>(null);
  const session = useRef<DragSession | null>(null);
  const spaceDown = useRef(false);
  const bgDown = useRef<{ x: number; y: number } | null>(null);
  const suppressClick = useRef(false); // 拖拽结束紧接的 click 事件作用于公共祖先,应忽略
  const [snapGuides, setSnapGuides] = useState<{ vx: number | null; vy: number | null }>({ vx: null, vy: null });
  const [selRect, setSelRect] = useState<{ l: number; t: number; w: number; h: number } | null>(null);

  const dragMoveFrame = useRef<number | null>(null);
  const pendingDragPoint = useRef<{ x: number; y: number } | null>(null);
  const panMoveFrame = useRef<number | null>(null);
  const pendingPanPoint = useRef<{ x: number; y: number } | null>(null);
  const scheduleMeasureRef = useRef<(() => void) | null>(null);
  const onLayoutReportRef = useRef(onLayoutReport);
  useEffect(() => { onLayoutReportRef.current = onLayoutReport; }, [onLayoutReport]);

  const measureLayout = useCallback(() => {
    const container = containerRef.current;
    if (!container) return;
    const elements = container.querySelectorAll<HTMLElement>("[data-node-id]");
    let rootElement: HTMLElement | null = null;
    for (let index = 0; index < elements.length; index += 1) {
      if (elements[index].dataset.nodeId === root.id) {
        rootElement = elements[index];
        break;
      }
    }
    if (!rootElement) return;

    const rootRect = rootElement.getBoundingClientRect();
    const scale = Math.max(0.001, viewRef.current.scale);
    const nodes: Record<string, unknown> = {};
    const overflow: Array<Record<string, unknown>> = [];
    const limit = Math.min(elements.length, 1000);
    for (let index = 0; index < limit; index += 1) {
      const element = elements[index];
      const nodeId = element.dataset.nodeId;
      if (!nodeId) continue;
      const rect = element.getBoundingClientRect();
      const overflowX = element.scrollWidth > element.clientWidth + 1;
      const overflowY = element.scrollHeight > element.clientHeight + 1;
      nodes[nodeId] = {
        type: element.dataset.nodeType,
        rect: {
          x: Math.round((rect.left - rootRect.left) / scale * 10) / 10,
          y: Math.round((rect.top - rootRect.top) / scale * 10) / 10,
          width: Math.round(rect.width / scale * 10) / 10,
          height: Math.round(rect.height / scale * 10) / 10,
        },
        clientWidth: element.clientWidth,
        clientHeight: element.clientHeight,
        scrollWidth: element.scrollWidth,
        scrollHeight: element.scrollHeight,
        overflowX,
        overflowY,
      };
      if (overflowX || overflowY) overflow.push({ nodeId, overflowX, overflowY });
    }
    onLayoutReportRef.current({
      nodes,
      overflow,
      measuredAt: Date.now(),
      totalNodes: elements.length,
      measuredNodes: Object.keys(nodes).length,
      truncated: elements.length > limit,
    });
  }, [root.id, viewRef]);

  useEffect(() => {
    const container = containerRef.current;
    if (!container) return;
    let timer: number | null = null;
    let cancelled = false;
    const scheduleMeasure = () => {
      if (timer != null) window.clearTimeout(timer);
      timer = window.setTimeout(() => {
        timer = null;
        if (!cancelled) measureLayout();
      }, 220);
    };
    scheduleMeasureRef.current = scheduleMeasure;

    scheduleMeasure();
    const observer = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(scheduleMeasure);
    const observed = new Set<HTMLElement>();
    const observeNode = (element: HTMLElement) => {
      if (!observer || observed.size >= 1000 || observed.has(element)) return;
      observed.add(element);
      observer.observe(element);
    };
    const forgetNode = (element: HTMLElement) => {
      if (observed.delete(element)) observer?.unobserve(element);
      for (const child of Array.from(element.querySelectorAll<HTMLElement>("[data-node-id]"))) {
        if (observed.delete(child)) observer?.unobserve(child);
      }
    };
    if (observer) {
      const elements = container.querySelectorAll<HTMLElement>("[data-node-id]");
      for (let index = 0; index < elements.length && index < 1000; index += 1) observeNode(elements[index]);
    }
    const mutationObserver = typeof MutationObserver === "undefined" ? null : new MutationObserver((records) => {
      for (const record of records) {
        for (const removed of Array.from(record.removedNodes)) {
          if (removed instanceof HTMLElement) forgetNode(removed);
        }
        for (const added of Array.from(record.addedNodes)) {
          if (!(added instanceof HTMLElement)) continue;
          if (added.matches("[data-node-id]")) observeNode(added);
          for (const element of Array.from(added.querySelectorAll<HTMLElement>("[data-node-id]"))) observeNode(element);
        }
      }
      scheduleMeasure();
    });
    mutationObserver?.observe(container, { childList: true, subtree: true });
    container.addEventListener("load", scheduleMeasure, true);
    container.addEventListener("animationend", scheduleMeasure, true);
    container.addEventListener("transitionend", scheduleMeasure, true);
    window.addEventListener("resize", scheduleMeasure);
    document.fonts?.addEventListener("loadingdone", scheduleMeasure);
    document.fonts?.ready.then(() => { if (!cancelled) scheduleMeasure(); });

    return () => {
      cancelled = true;
      if (timer != null) window.clearTimeout(timer);
      if (scheduleMeasureRef.current === scheduleMeasure) scheduleMeasureRef.current = null;
      observer?.disconnect();
      mutationObserver?.disconnect();
      container.removeEventListener("load", scheduleMeasure, true);
      container.removeEventListener("animationend", scheduleMeasure, true);
      container.removeEventListener("transitionend", scheduleMeasure, true);
      window.removeEventListener("resize", scheduleMeasure);
      document.fonts?.removeEventListener("loadingdone", scheduleMeasure);
    };
  }, [measureLayout]);

  // Prop changes during a drag only reset the trailing debounce. Observer setup stays stable.
  useEffect(() => { scheduleMeasureRef.current?.(); }, [root]);

  const clampScale = (s: number) => Math.min(MAX_SCALE, Math.max(MIN_SCALE, s));

  const zoomAt = useCallback((cx: number, cy: number, factor: number) => {
    setView((v) => {
      const scale = clampScale(v.scale * factor);
      const k = scale / v.scale;
      return { x: cx - (cx - v.x) * k, y: cy - (cy - v.y) * k, scale };
    });
  }, [setView]);

  const onWheel = useCallback((ev: React.WheelEvent) => {
    const rect = containerRef.current!.getBoundingClientRect();
    zoomAt(ev.clientX - rect.left, ev.clientY - rect.top, Math.exp(-ev.deltaY * 0.002));
  }, [zoomAt]);

  // 容器局部屏幕坐标 → 世界坐标
  const toWorld = useCallback((rect: DOMRect): WorldRect => {
    const cr = containerRef.current!.getBoundingClientRect();
    const v = viewRef.current;
    return { x: (rect.left - cr.left - v.x) / v.scale, y: (rect.top - cr.top - v.y) / v.scale, w: rect.width / v.scale, h: rect.height / v.scale };
  }, [viewRef]);

  // ---------- 拖拽会话核心 ----------

  const applyDragMove = useCallback((clientX: number, clientY: number) => {
    const ses = session.current;
    if (!ses) return;
    const scale = viewRef.current.scale;
    const dxW = (clientX - ses.startCX) / scale;
    const dyW = (clientY - ses.startCY) / scale;
    if (Math.abs(clientX - ses.startCX) + Math.abs(clientY - ses.startCY) > 3) ses.moved = true;

    if (ses.mode === "move") {
      const cur = { x: ses.startWorld.x + dxW, y: ses.startWorld.y + dyW, w: ses.startWorld.w, h: ses.startWorld.h };
      const res = snapWorld(cur, ses.cands, SNAP_WORLD / scale);
      const nx = Math.round(ses.orig.x + dxW + res.dx);
      const ny = Math.round(ses.orig.y + dyW + res.dy);
      if (nx !== ses.last.x || ny !== ses.last.y) {
        ses.last = { ...ses.last, x: nx, y: ny };
        onNodeDragMove(ses.nodeId, { x: nx, y: ny });
      }
      const guides = res.vx != null || res.vy != null ? { vx: res.vx, vy: res.vy } : { vx: null, vy: null };
      setSnapGuides((prev) => prev.vx === guides.vx && prev.vy === guides.vy ? prev : guides);
    } else {
      const kind = ses.mode;
      let { x, y } = ses.orig;
      let w = ses.orig.width, h = ses.orig.height;
      if (kind.includes("e")) w += dxW; else { x += dxW; w -= dxW; }
      if (kind.includes("s")) h += dyW; else { y += dyW; h -= dyW; }
      const MIN = 24;
      if (w < MIN) { if (kind.includes("e")) w = MIN; else { x = ses.orig.x + ses.orig.width - MIN; w = MIN; } }
      if (h < MIN) { if (kind.includes("s")) h = MIN; else { y = ses.orig.y + ses.orig.height - MIN; h = MIN; } }
      x = Math.round(x); y = Math.round(y); w = Math.round(w); h = Math.round(h);
      if (x !== ses.last.x || y !== ses.last.y || w !== ses.last.width || h !== ses.last.height) {
        ses.last = { x, y, width: w, height: h };
        onNodeDragMove(ses.nodeId, { x, y, width: w, height: h });
      }
      setSnapGuides((prev) => prev.vx == null && prev.vy == null ? prev : { vx: null, vy: null });
    }
  }, [onNodeDragMove, viewRef]);

  const onGlobalMove = useCallback((e: PointerEvent) => {
    pendingDragPoint.current = { x: e.clientX, y: e.clientY };
    if (dragMoveFrame.current != null) return;
    dragMoveFrame.current = requestAnimationFrame(() => {
      dragMoveFrame.current = null;
      const point = pendingDragPoint.current;
      pendingDragPoint.current = null;
      if (point) applyDragMove(point.x, point.y);
    });
  }, [applyDragMove]);

  const onGlobalUp = useCallback((e: PointerEvent) => {
    if (dragMoveFrame.current != null) {
      cancelAnimationFrame(dragMoveFrame.current);
      dragMoveFrame.current = null;
    }
    pendingDragPoint.current = null;
    applyDragMove(e.clientX, e.clientY);
    const ses = session.current;
    session.current = null;
    setSnapGuides({ vx: null, vy: null });
    window.removeEventListener("pointermove", onGlobalMove);
    window.removeEventListener("pointerup", onGlobalUp);
    window.removeEventListener("pointercancel", onGlobalUp);
    if (ses && ses.moved) {
      onNodeDragCommit(ses.nodeId, ses.last);
      suppressClick.current = true;
      setTimeout(() => { suppressClick.current = false; }, 0);
    }
  }, [applyDragMove, onGlobalMove, onNodeDragCommit]);

  const startSession = useCallback((node: LFNode, mode: DragSession["mode"], ev: { clientX: number; clientY: number }) => {
    const el = containerRef.current!.querySelector(`[data-node-id="${node.id}"]`) as HTMLElement | null;
    const startWorld = el ? toWorld(el.getBoundingClientRect()) : { x: 0, y: 0, w: node.frame.width, h: node.frame.height };
    // Use world rect cache instead of querySelectorAll for snap candidates (avoids O(n) DOM traversal)
    const cands: WorldRect[] = [];
    const worldRectCache = buildWorldRectCache(root);
    worldRectCache.forEach((frame, nid) => {
      if (nid === node.id || frame.width <= 0 || frame.height <= 0) return;
      cands.push({ x: frame.x, y: frame.y, w: frame.width, h: frame.height });
    });
    if (root.frame.width > 0 && root.frame.height > 0) cands.push({ x: 0, y: 0, w: root.frame.width, h: root.frame.height });

    session.current = {
      mode, nodeId: node.id, startCX: ev.clientX, startCY: ev.clientY,
      orig: { x: node.frame.x, y: node.frame.y, width: node.frame.width, height: node.frame.height },
      startWorld, cands, moved: false,
      last: { x: node.frame.x, y: node.frame.y, width: node.frame.width, height: node.frame.height },
    };
    window.addEventListener("pointermove", onGlobalMove);
    window.addEventListener("pointerup", onGlobalUp);
    window.addEventListener("pointercancel", onGlobalUp);
  }, [onGlobalMove, onGlobalUp, root, toWorld]);

  const beginNodeDrag = useCallback((node: LFNode, ev: React.PointerEvent) => {
    if (ev.button !== 0) return false;
    if (!onNodeDragStart(node)) return false; // App 决定是否允许
    ev.preventDefault();
    startSession(node, "move", ev);
    return true;
  }, [onNodeDragStart, startSession]);

  const onHandleDown = useCallback((kind: ResizeKind, ev: React.PointerEvent) => {
    if (!selectedId) return;
    ev.preventDefault();
    ev.stopPropagation();
    const node = findNode(root, selectedId);
    if (!node) return;
    startSession(node, kind, ev);
  }, [root, selectedId, startSession]);

  // 节点点击选择:拖拽结束后的浏览器 click 落在公共祖先上,应吞掉这一次
  const handleNodeClick = useCallback((node: LFNode) => {
    if (suppressClick.current) { suppressClick.current = false; return; }
    onSelect(node);
  }, [onSelect]);

  // ---------- 平移 / 背景 ----------

  const handlePointerDown = useCallback((ev: React.PointerEvent) => {
    const t = ev.target as HTMLElement;
    const nodeTarget = t.closest("[data-node-id]") as HTMLElement | null;
    // The root frame is the artboard surface, not a movable layer. Treat its
    // empty area as canvas background after NodeView declines the root drag.
    const onBackground = !nodeTarget || nodeTarget.dataset.nodeId === root.id;
    if (shouldStartPan(ev.button, spaceDown.current, onBackground)) {
      ev.preventDefault();
      (ev.currentTarget as HTMLElement).setPointerCapture(ev.pointerId);
      pan.current = { sx: ev.clientX, sy: ev.clientY, vx: viewRef.current.x, vy: viewRef.current.y };
      if (ev.button === 0 && onBackground) bgDown.current = { x: ev.clientX, y: ev.clientY };
    }
  }, [root.id, viewRef]);

  const applyPanMove = useCallback((clientX: number, clientY: number) => {
    const current = pan.current;
    if (!current) return;
    const x = current.vx + (clientX - current.sx);
    const y = current.vy + (clientY - current.sy);
    setView((v) => v.x === x && v.y === y ? v : { ...v, x, y });
  }, [setView]);

  const handlePointerMove = useCallback((ev: React.PointerEvent) => {
    if (!pan.current) return;
    pendingPanPoint.current = { x: ev.clientX, y: ev.clientY };
    if (panMoveFrame.current != null) return;
    panMoveFrame.current = requestAnimationFrame(() => {
      panMoveFrame.current = null;
      const point = pendingPanPoint.current;
      pendingPanPoint.current = null;
      if (point) applyPanMove(point.x, point.y);
    });
  }, [applyPanMove]);

  const handlePointerUp = useCallback((ev: React.PointerEvent) => {
    if (pan.current) {
      if (panMoveFrame.current != null) {
        cancelAnimationFrame(panMoveFrame.current);
        panMoveFrame.current = null;
      }
      pendingPanPoint.current = null;
      applyPanMove(ev.clientX, ev.clientY);
      pan.current = null;
    }
    if (bgDown.current) {
      const d = bgDown.current;
      bgDown.current = null;
      if (Math.abs(d.x - ev.clientX) + Math.abs(d.y - ev.clientY) > 3) return;
      const el = document.elementFromPoint(ev.clientX, ev.clientY) as HTMLElement | null;
      const onNode = !!el && (!!el.closest("[data-node-id]") || !!el.closest("[data-handle]"));
      if (!onNode) onBackgroundClick();
    }
  }, [applyPanMove, onBackgroundClick]);

  useEffect(() => () => {
    if (dragMoveFrame.current != null) cancelAnimationFrame(dragMoveFrame.current);
    if (panMoveFrame.current != null) cancelAnimationFrame(panMoveFrame.current);
    window.removeEventListener("pointermove", onGlobalMove);
    window.removeEventListener("pointerup", onGlobalUp);
    window.removeEventListener("pointercancel", onGlobalUp);
  }, [onGlobalMove, onGlobalUp]);

  // 选中矩形 (把手定位)
  useLayoutEffect(() => {
    if (!selectedId) { setSelRect(null); return; }
    const el = containerRef.current?.querySelector(`[data-node-id="${selectedId}"]`);
    if (!el) { setSelRect(null); return; }
    const cr = containerRef.current!.getBoundingClientRect();
    const r = el.getBoundingClientRect();
    setSelRect({ l: r.left - cr.left, t: r.top - cr.top, w: r.width, h: r.height });
  }, [root, selectedId, view, viewRef]);

  const worldStyle: React.CSSProperties = {
    position: "absolute", left: 0, top: 0,
    width: root.frame.width, height: root.frame.height,
    transform: `translate(${view.x}px, ${view.y}px) scale(${view.scale})`,
    transformOrigin: "0 0",
  };

  const guides: React.ReactNode[] = [];
  if (snapGuides.vx != null) guides.push(
    <div key="vx" style={{ position: "absolute", left: snapGuides.vx * view.scale + view.x, top: 0, bottom: 0, width: 1, background: "#e879f9", pointerEvents: "none", zIndex: 5 }} />,
  );
  if (snapGuides.vy != null) guides.push(
    <div key="vy" style={{ position: "absolute", top: snapGuides.vy * view.scale + view.y, left: 0, right: 0, height: 1, background: "#e879f9", pointerEvents: "none", zIndex: 5 }} />,
  );

  const handles = selRect ? (
    <div style={{ position: "absolute", left: selRect.l, top: selRect.t, width: selRect.w, height: selRect.h, pointerEvents: "none" }}>
      {([
        ["nw", -6, -6, "nwse-resize"],
        ["ne", selRect.w - 4, -6, "nesw-resize"],
        ["sw", -6, selRect.h - 4, "nesw-resize"],
        ["se", selRect.w - 4, selRect.h - 4, "nwse-resize"],
      ] as const).map(([k, l, t, cur]) => (
        <div key={k} data-handle={k} onPointerDown={(ev) => onHandleDown(k as ResizeKind, ev)}
          style={{ position: "absolute", left: l, top: t, width: 10, height: 10, background: "#6E56CF", border: "1px solid #fff", borderRadius: 2, boxSizing: "border-box", pointerEvents: "auto", cursor: cur }} />
      ))}
    </div>
  ) : null;

  return (
    <div ref={containerRef} className="viewport"
      onWheel={onWheel}
      onPointerDown={handlePointerDown}
      onPointerMove={handlePointerMove}
      onPointerUp={handlePointerUp}
      onPointerCancel={handlePointerUp}
      onKeyDown={(ev) => { if (ev.code === "Space") { spaceDown.current = true; ev.preventDefault(); } }}
      onKeyUp={(ev) => { if (ev.code === "Space") spaceDown.current = false; }}
      onMouseMove={(ev) => { const el = (ev.target as HTMLElement).closest("[data-node-id]") as HTMLElement | null; onHover(el ? el.dataset.nodeId! : null); }}
      tabIndex={0}
      onContextMenu={(ev) => ev.preventDefault()}
      style={{
        flex: 1, position: "relative", overflow: "hidden", outline: "none",
        backgroundImage: "radial-gradient(#d4d4d8 1px, transparent 1px)",
        backgroundSize: "24px 24px",
        cursor: pan.current ? "grabbing" : spaceDown.current ? "grab" : "default",
      }}
    >
      <div style={worldStyle}>
        <NodeView node={root} collections={collections} onSelect={handleNodeClick} onDragStart={beginNodeDrag} selectedId={selectedId} hoveredId={hoveredId} activityNodeIds={activityNodeIds} />
      </div>

      {handles}
      {guides}

      <div style={{ position: "absolute", right: 12, top: 12, fontSize: 12, color: "#71717A", background: "rgba(255,255,255,0.85)", padding: "2px 8px", borderRadius: 6, pointerEvents: "none" }}>
        {Math.round(view.scale * 100)}%
      </div>
    </div>
  );
}
