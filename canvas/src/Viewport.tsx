// 视口:画布世界的平移/缩放 + 节点拖拽/缩放 + 吸附辅助线 + viewport culling。
// - 滚轮缩放 (以光标为锚点);空格/右键/中键 拖拽平移
// - 左键拖节点 → 移动 (吸附邻近边缘/中线,显示辅助线)
// - 选中节点四角把手 → 缩放
// - 点击空白处取消选择
// - Viewport culling: 计算世界坐标视口矩形传给 NodeView,跳过不可见节点

import React, { useCallback, useLayoutEffect, useRef, useState } from "react";
import type { LFNode } from "./types";
import { NodeView } from "./renderer";
import { snapWorld, type WorldRect } from "./snap";
import { findNode } from "./nodes";
import { computeViewport, buildWorldRectCache, type ViewRect, type NodeFrame } from "./culling";

const MIN_SCALE = 0.05;
const MAX_SCALE = 8;
const SNAP_WORLD = 6; // 吸附半径 (世界像素)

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
}

export function Viewport({
  root, selectedId, hoveredId, activityNodeIds, viewRef, onSelect, onHover,
  onNodeDragStart, onNodeDragMove, onNodeDragCommit, onBackgroundClick,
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

  // Viewport culling state
  const [viewportRect, setViewportRect] = useState<ViewRect | null>(null);
  const worldRectCache = useRef<Map<string, NodeFrame>>(new Map());
  const containerSize = useRef({ width: 0, height: 0 });

  const updateViewport = useCallback(() => {
    if (!containerRef.current) return;
    const cr = containerRef.current.getBoundingClientRect();
    containerSize.current = { width: cr.width, height: cr.height };
    setViewportRect(computeViewport({ width: cr.width, height: cr.height }, viewRef.current));
  }, [viewRef]);

  // Recompute viewport when view changes and on resize
  useLayoutEffect(() => {
    updateViewport();
  }, [view, updateViewport]);

  useLayoutEffect(() => {
    const el = containerRef.current;
    if (!el) return;
    const ro = new ResizeObserver(() => updateViewport());
    ro.observe(el);
    return () => ro.disconnect();
  }, [updateViewport]);

  // Rebuild world rect cache when root changes
  useLayoutEffect(() => {
    worldRectCache.current = buildWorldRectCache(root);
  }, [root]);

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

  const onGlobalMove = useCallback((e: PointerEvent) => {
    const ses = session.current;
    if (!ses) return;
    const scale = viewRef.current.scale;
    const dxW = (e.clientX - ses.startCX) / scale;
    const dyW = (e.clientY - ses.startCY) / scale;
    if (Math.abs(e.clientX - ses.startCX) + Math.abs(e.clientY - ses.startCY) > 3) ses.moved = true;

    if (ses.mode === "move") {
      const cur = { x: ses.startWorld.x + dxW, y: ses.startWorld.y + dyW, w: ses.startWorld.w, h: ses.startWorld.h };
      const res = snapWorld(cur, ses.cands, SNAP_WORLD / scale);
      const nx = Math.round(ses.orig.x + dxW + res.dx);
      const ny = Math.round(ses.orig.y + dyW + res.dy);
      ses.last = { ...ses.last, x: nx, y: ny };
      onNodeDragMove(ses.nodeId, { x: nx, y: ny });
      setSnapGuides(res.vx != null || res.vy != null ? { vx: res.vx, vy: res.vy } : { vx: null, vy: null });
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
      ses.last = { x, y, width: w, height: h };
      onNodeDragMove(ses.nodeId, { x, y, width: w, height: h });
      setSnapGuides({ vx: null, vy: null });
    }
  }, [onNodeDragMove, viewRef]);

  const onGlobalUp = useCallback(() => {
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
  }, [onGlobalMove, onNodeDragCommit]);

  const startSession = useCallback((node: LFNode, mode: DragSession["mode"], ev: { clientX: number; clientY: number }) => {
    const el = containerRef.current!.querySelector(`[data-node-id="${node.id}"]`) as HTMLElement | null;
    const startWorld = el ? toWorld(el.getBoundingClientRect()) : { x: 0, y: 0, w: node.frame.width, h: node.frame.height };
    // Use world rect cache instead of querySelectorAll for snap candidates (avoids O(n) DOM traversal)
    const cands: WorldRect[] = [];
    worldRectCache.current.forEach((frame, nid) => {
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
  }, [onGlobalMove, onGlobalUp, root.frame.height, root.frame.width, toWorld]);

  const beginNodeDrag = useCallback((node: LFNode, ev: React.PointerEvent) => {
    if (ev.button !== 0) return;
    if (!onNodeDragStart(node)) return; // App 决定是否允许
    ev.preventDefault();
    startSession(node, "move", ev);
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
    if (spaceDown.current || ev.button === 1 || ev.button === 2) {
      ev.preventDefault();
      (ev.currentTarget as HTMLElement).setPointerCapture(ev.pointerId);
      pan.current = { sx: ev.clientX, sy: ev.clientY, vx: viewRef.current.x, vy: viewRef.current.y };
    } else if (ev.button === 0) {
      const t = ev.target as HTMLElement;
      if (!t.closest("[data-node-id]") && !t.closest("[data-handle]")) bgDown.current = { x: ev.clientX, y: ev.clientY };
    }
  }, [viewRef]);

  const handlePointerMove = useCallback((ev: React.PointerEvent) => {
    if (pan.current) {
      setView((v) => ({ ...v, x: pan.current!.vx + (ev.clientX - pan.current!.sx), y: pan.current!.vy + (ev.clientY - pan.current!.sy) }));
    }
  }, [setView]);

  const handlePointerUp = useCallback((ev: React.PointerEvent) => {
    if (pan.current) pan.current = null;
    if (bgDown.current) {
      const d = bgDown.current;
      bgDown.current = null;
      if (Math.abs(d.x - ev.clientX) + Math.abs(d.y - ev.clientY) > 3) return;
      const el = document.elementFromPoint(ev.clientX, ev.clientY) as HTMLElement | null;
      const onNode = !!el && (!!el.closest("[data-node-id]") || !!el.closest("[data-handle]"));
      if (!onNode) onBackgroundClick();
    }
  }, [onBackgroundClick]);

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
        <NodeView node={root} viewport={viewportRect} onSelect={handleNodeClick} onDragStart={beginNodeDrag} selectedId={selectedId} hoveredId={hoveredId} activityNodeIds={activityNodeIds} />
      </div>

      {handles}
      {guides}

      <div style={{ position: "absolute", right: 12, top: 12, fontSize: 12, color: "#71717A", background: "rgba(255,255,255,0.85)", padding: "2px 8px", borderRadius: 6, pointerEvents: "none" }}>
        {Math.round(view.scale * 100)}%
      </div>
    </div>
  );
}