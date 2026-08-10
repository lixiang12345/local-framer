// 渲染器:Node 树 → DOM。
// - Stack (layout.direction != none) → flex 容器,交给浏览器 flexbox 布局
// - direction=none → 子节点绝对定位 (left/top = frame.x/y)
// - 变体:调用 resolveVariant 取有效节点再渲染
// - 动画:animation 字段 → CSS keyframes
// - Viewport culling: offscreen nodes render as lightweight placeholders
// 与 Python 端 layout.py 实现同一 flexbox 子集 (同一契约)。

import React, { useEffect, useRef, useState, useCallback } from "react";
import type { CSSProperties } from "react";
import type { LFNode, AnimType, TriggerCondition, CodeOverride } from "./types";
import { resolveVariant, applyComponentOverrides } from "./types";
import { type ViewRect, isVisible } from "./culling";

const ANIM_CLASS: Record<AnimType, string> = {
  fade: "lf-fade-in",
  slide: "lf-slide-in",
  scale: "lf-scale-in",
  rotate: "lf-rotate-in",
};

const LOOP_ANIM_CLASS: Record<AnimType, string> = {
  fade: "lf-fade-in-loop",
  slide: "lf-slide-in-loop",
  scale: "lf-scale-in-loop",
  rotate: "lf-rotate-in-loop",
};

// ---------------------------------------------------------------- Code Override Runtime

/** Evaluate a condition: resolve fieldPath from state, compare against value. */
function evalCondition(state: Record<string, unknown>, cond: TriggerCondition): boolean {
  const val = resolvePath(state, cond.fieldPath);
  switch (cond.compare) {
    case "==": return val === cond.value;
    case "!=": return val !== cond.value;
    case ">": return Number(val) > Number(cond.value);
    case "<": return Number(val) < Number(cond.value);
    case ">=": return Number(val) >= Number(cond.value);
    case "<=": return Number(val) <= Number(cond.value);
    case "includes":
      if (typeof val === "string" && typeof cond.value === "string") return val.includes(cond.value);
      if (Array.isArray(val)) return val.includes(cond.value);
      return false;
    default: return true;
  }
}

/** Resolve dotted path from object, e.g. "node.state.active" → state.active */
function resolvePath(obj: Record<string, unknown>, path: string): unknown {
  if (!path) return obj;
  const parts = path.replace(/^node\.state\./, "").split(".");
  let cur: unknown = obj;
  for (const p of parts) {
    if (cur == null || typeof cur !== "object") return undefined;
    cur = (cur as Record<string, unknown>)[p];
  }
  return cur;
}

/** Apply dotted-path props to a DOM element (style, content, attr). */
function applyDomProps(el: HTMLElement, props: Record<string, unknown>, transition: string): void {
  for (const [key, value] of Object.entries(props)) {
    if (key.startsWith("style.")) {
      const cssProp = key.slice(6).replace(/([A-Z])/g, "-$1").toLowerCase();
      (el.style as any)[cssProp] = value !== null && value !== undefined ? String(value) : "";
    } else if (key === "content") {
      el.textContent = String(value);
    } else if (key.startsWith("attr.")) {
      el.setAttribute(key.slice(5), String(value));
    }
  }
  if (transition) el.style.transition = transition;
}

/**
 * useCodeOverride — the runtime engine for declarative Code Overrides.
 *
 * Reads node.codeOverride.triggers, attaches DOM event listeners
 * (click/hover/hoverEnd/scrollIn/scrollOut), evaluates conditions against
 * React state, and applies targetProps/elseProps to target DOM elements
 * with optional CSS transitions.
 *
 * State fields set via targetProps/elseProps keys like "state.active" are
 * written back to React state so subsequent condition evaluations reflect them.
 */
function useCodeOverride(
  codeOverride: CodeOverride | null | undefined,
  domRef: React.RefObject<HTMLDivElement | null>,
): Record<string, unknown> {
  const [state, setState] = useState<Record<string, unknown>>(
    () => codeOverride?.state ?? {},
  );

  // Reset when the CodeOverride definition changes
  useEffect(() => {
    setState(codeOverride?.state ?? {});
  }, [codeOverride]);

  // Attach / detach event listeners
  useEffect(() => {
    const el = domRef.current;
    if (!el || !codeOverride?.triggers?.length) return;

    const cleanupFns: Array<() => void> = [];
    const triggers = codeOverride.triggers;

    // --- click ---
    const clickTriggers = triggers.filter((t) => t.event === "click");
    if (clickTriggers.length > 0) {
      const handler = () => {
        setState((prev) => {
          let next = { ...prev };
          for (const t of clickTriggers) {
            const match = evalCondition(next, t);
            const props = match ? t.targetProps : t.elseProps;
            const targetEl = t.targetId
              ? (document.querySelector(`[data-node-id="${t.targetId}"]`) as HTMLElement)
              : el;
            if (targetEl && props) applyDomProps(targetEl, props, t.transition || "");
            // Fold state.* keys back into React state
            if (props) mergeStateKeys(next, props);
          }
          return next;
        });
      };
      el.addEventListener("click", handler);
      cleanupFns.push(() => el.removeEventListener("click", handler));
    }

    // --- hover / hoverEnd ---
    const hoverTriggers = triggers.filter((t) => t.event === "hover");
    const hoverEndTriggers = triggers.filter((t) => t.event === "hoverEnd");

    if (hoverTriggers.length > 0 || hoverEndTriggers.length > 0) {
      const enterHandler = () => {
        setState((prev) => {
          let next = { ...prev, _hover: true };
          for (const t of hoverTriggers) {
            const match = evalCondition(next, t);
            const props = match ? t.targetProps : t.elseProps;
            const targetEl = t.targetId
              ? (document.querySelector(`[data-node-id="${t.targetId}"]`) as HTMLElement)
              : el;
            if (targetEl && props) applyDomProps(targetEl, props, t.transition || "");
            if (props) mergeStateKeys(next, props);
          }
          return next;
        });
      };
      const leaveHandler = () => {
        setState((prev) => {
          let next = { ...prev, _hover: false };
          for (const t of hoverEndTriggers) {
            const match = evalCondition(next, t);
            const props = match ? t.targetProps : t.elseProps;
            const targetEl = t.targetId
              ? (document.querySelector(`[data-node-id="${t.targetId}"]`) as HTMLElement)
              : el;
            if (targetEl && props) applyDomProps(targetEl, props, t.transition || "");
            if (props) mergeStateKeys(next, props);
          }
          // On leave, reverse hover triggers
          for (const t of hoverTriggers) {
            const reversed = evalCondition(next, t) ? t.elseProps : t.targetProps;
            const targetEl = t.targetId
              ? (document.querySelector(`[data-node-id="${t.targetId}"]`) as HTMLElement)
              : el;
            if (targetEl && reversed) applyDomProps(targetEl, reversed, t.transition || "");
          }
          return next;
        });
      };
      el.addEventListener("mouseenter", enterHandler);
      el.addEventListener("mouseleave", leaveHandler);
      cleanupFns.push(
        () => el.removeEventListener("mouseenter", enterHandler),
        () => el.removeEventListener("mouseleave", leaveHandler),
      );
    }

    // --- scrollIn / scrollOut (IntersectionObserver) ---
    const scrollTriggers = triggers.filter(
      (t) => t.event === "scrollIn" || t.event === "scrollOut",
    );
    if (scrollTriggers.length > 0) {
      const observer = new IntersectionObserver(
        (entries) => {
          for (const entry of entries) {
            const isIn = entry.isIntersecting;
            setState((prev) => {
              let next = { ...prev, _inView: isIn };
              for (const t of scrollTriggers) {
                const relevant = (t.event === "scrollIn" && isIn) || (t.event === "scrollOut" && !isIn);
                if (relevant) {
                  const match = evalCondition(next, t);
                  const props = match ? t.targetProps : t.elseProps;
                  const targetEl = t.targetId
                    ? (document.querySelector(`[data-node-id="${t.targetId}"]`) as HTMLElement)
                    : el;
                  if (targetEl && props) applyDomProps(targetEl, props, t.transition || "");
                  if (props) mergeStateKeys(next, props);
                }
              }
              return next;
            });
          }
        },
        { threshold: 0.05 },
      );
      observer.observe(el);
      cleanupFns.push(() => observer.disconnect());
    }

    return () => cleanupFns.forEach((fn) => fn());
  }, [codeOverride, domRef]);

  return state;
}

function mergeStateKeys(state: Record<string, unknown>, props: Record<string, unknown>): void {
  for (const [k, v] of Object.entries(props)) {
    if (k.startsWith("state.")) {
      state[k.slice(6)] = v;
    }
  }
}

// ---------------------------------------------------------------- Style Functions

export function nodeStyle(n: LFNode, asFlexItem: boolean): CSSProperties {
  const s: CSSProperties = {
    position: asFlexItem ? "relative" : (n.layout.position as CSSProperties["position"]) || "absolute",
    left: n.frame.x,
    top: n.frame.y,
    width: buildWidth(n),
    height: buildHeight(n),
    minWidth: n.frame.minWidth ?? undefined,
    maxWidth: n.frame.maxWidth ?? undefined,
    minHeight: n.frame.minHeight ?? undefined,
    maxHeight: n.frame.maxHeight ?? undefined,
    opacity: n.style.opacity,
    boxShadow: buildBoxShadow(n),
    backdropFilter: n.style.backdropBlur ? `blur(${n.style.backdropBlur}px)` : undefined,
    WebkitBackdropFilter: n.style.backdropBlur ? `blur(${n.style.backdropBlur}px)` : undefined,
    filter: buildCSSFilter(n),
    mixBlendMode: (n.style.blendMode !== "normal" ? n.style.blendMode : undefined) as CSSProperties["mixBlendMode"],
    zIndex: n.style.zIndex || undefined,
    cursor: n.style.cursor || undefined,
    margin: n.layout.margin
      ? `${n.layout.margin.top}px ${n.layout.margin.right}px ${n.layout.margin.bottom}px ${n.layout.margin.left}px`
      : undefined,
    boxSizing: "border-box" as const,
    overflow: overflowX(n) || overflowY(n) ? undefined : (n.style.overflow as CSSProperties["overflow"]) || "visible",
    overflowX: overflowX(n) as CSSProperties["overflowX"],
    overflowY: overflowY(n) as CSSProperties["overflowY"],
    aspectRatio: n.layout.aspectRatio ? String(n.layout.aspectRatio) : undefined,
    clipPath: n.style.clipPath || undefined,
    transform: build3DTransform(n.style.transform3D),
  };

  // Background: fills array or legacy single fill
  s.background = buildBackground(n);
  if (!s.background) delete s.background;

  // Borders
  const borders = buildBorders(n);
  Object.assign(s, borders);

  // Corners (independent radii)
  const r = buildCorners(n);
  if (r) s.borderRadius = r;

  return s;
}

function buildWidth(n: LFNode): string | number | undefined {
  const w = n.frame.width || 0;
  const unit = (n.frame as any).widthUnit || "px";
  if (unit === "vw") return `${w * 100 / 1440}vw`;
  if (unit === "%") return `${w * 100 / 1440}%`;
  if (unit === "auto") return "auto";
  return w || undefined;
}

function buildHeight(n: LFNode): string | number | undefined {
  const h = n.frame.height || 0;
  const unit = (n.frame as any).heightUnit || "px";
  if (unit === "vh") return `${h * 100 / 900}vh`;
  if (unit === "%") return `${h * 100 / 900}%`;
  if (unit === "auto") return "auto";
  return h || undefined;
}

function overflowX(n: LFNode): string | undefined {
  return (n.style as any).overflowX || undefined;
}

function overflowY(n: LFNode): string | undefined {
  return (n.style as any).overflowY || undefined;
}

function buildCSSFilter(n: LFNode): string | undefined {
  const parts: string[] = [];
  const f = (n.style as any).filters;
  // Style.root.layerBlur always contributes (legacy Gaussian blur)
  if (n.style.layerBlur) parts.push(`blur(${n.style.layerBlur}px)`);
  if (f) {
    // filters.blur is additive on top of layerBlur
    if (f.blur) parts.push(`blur(${f.blur}px)`);
    if (f.brightness !== undefined && f.brightness !== 100) parts.push(`brightness(${f.brightness}%)`);
    if (f.contrast !== undefined && f.contrast !== 100) parts.push(`contrast(${f.contrast}%)`);
    if (f.grayscale) parts.push(`grayscale(${f.grayscale}%)`);
    if (f.hueRotate) parts.push(`hue-rotate(${f.hueRotate}deg)`);
    if (f.invert) parts.push(`invert(${f.invert}%)`);
    if (f.saturate !== undefined && f.saturate !== 100) parts.push(`saturate(${f.saturate}%)`);
    if (f.sepia) parts.push(`sepia(${f.sepia}%)`);
  }
  return parts.length ? parts.join(" ") : undefined;
}

function buildBackground(n: LFNode): string | undefined {
  const { fills, fill, fillOpacity } = n.style as any;
  if (fills && fills.length > 0) {
    const layers = fills.map((f: any) => {
      // 结构化 Gradient 对象优先
      if (f.gradient && f.gradient.stops && f.gradient.stops.length > 0) {
        return buildGradientCss(f.gradient, f.opacity ?? 1);
      }
      const c = f.color || "transparent";
      const o = f.opacity ?? 1;
      if (o < 1 && !c.startsWith("linear-gradient") && !c.startsWith("radial-gradient") && !c.startsWith("conic-gradient")) {
        return colorWithAlpha(c, o);
      }
      return c;
    });
    if (fillOpacity < 1 && layers.length === 1 && !layers[0].startsWith("linear-gradient") && !layers[0].startsWith("radial-gradient") && !layers[0].startsWith("conic-gradient")) {
      return colorWithAlpha(layers[0], fillOpacity);
    }
    return layers.join(", ");
  }
  // legacy single fill
  if (fill && fillOpacity < 1) return colorWithAlpha(fill, fillOpacity);
  return fill;
}

function buildGradientCss(g: any, opacity: number): string {
  const stops = (g.stops || []).map((s: any) => `${s.color} ${s.position}%`).join(", ");
  if (g.type === "radial") {
    const shape = g.shape || "ellipse";
    const pos = g.position || "center";
    const size = g.scale && g.scale !== 100 ? `${g.scale}%` : "closest-side";
    return `radial-gradient(${shape} ${size} at ${pos}, ${stops})`;
  }
  if (g.type === "conic") {
    const pos = g.position || "center";
    return `conic-gradient(from ${g.angle || 0}deg at ${pos}, ${stops})`;
  }
  // linear
  return `linear-gradient(${g.angle ?? 90}deg, ${stops})`;
}

function colorWithAlpha(hex: string, alpha: number): string {
  if (!hex || hex === "transparent") return hex;
  if (hex.startsWith("rgba")) {
    return hex.replace(/[\d.]+\)$/, `${alpha})`);
  }
  if (hex.startsWith("rgb")) {
    return hex.replace("rgb", "rgba").replace(")", `, ${alpha})`);
  }
  // hex → rgba
  const clean = hex.replace("#", "");
  const r = parseInt(clean.slice(0, 2), 16);
  const g = parseInt(clean.slice(2, 4), 16);
  const b = parseInt(clean.slice(4, 6), 16);
  return `rgba(${r},${g},${b},${alpha})`;
}

function buildBoxShadow(n: LFNode): string | undefined {
  const { shadow, shadows } = n.style as any;
  const all: Array<{ offsetX: number; offsetY: number; blur: number; spread: number; color: string; inset?: boolean }> = [];
  if (shadow) all.push(shadow);
  if (shadows && shadows.length > 0) all.push(...shadows);
  if (all.length === 0) return undefined;
  return all.map(s =>
    `${s.inset ? "inset " : ""}${s.offsetX}px ${s.offsetY}px ${s.blur}px ${s.spread ?? 0}px ${s.color}`
  ).join(", ");
}

function buildBorders(n: LFNode): Partial<CSSProperties> {
  const { borderSides, borderWidths, borderStyles, borderColor, borderWidth } = n.style as any;
  const result: Partial<CSSProperties> = {};

  // Side-specific or uniform
  if (borderSides && (borderSides.top || borderSides.right || borderSides.bottom || borderSides.left)) {
    const tw = borderWidths?.tl ?? borderWidth ?? 1;
    const rw = borderWidths?.tr ?? borderWidth ?? 1;
    const bw = borderWidths?.br ?? borderWidth ?? 1;
    const lw = borderWidths?.bl ?? borderWidth ?? 1;
    const ts = borderStyles?.top ?? "solid";
    const rs = borderStyles?.right ?? "solid";
    const bs = borderStyles?.bottom ?? "solid";
    const ls = borderStyles?.left ?? "solid";
    if (borderSides.top) { result.borderTop = `${tw}px ${ts} ${borderSides.top}`; }
    if (borderSides.right) { result.borderRight = `${rw}px ${rs} ${borderSides.right}`; }
    if (borderSides.bottom) { result.borderBottom = `${bw}px ${bs} ${borderSides.bottom}`; }
    if (borderSides.left) { result.borderLeft = `${lw}px ${ls} ${borderSides.left}`; }
  } else if (borderColor && borderWidth) {
    result.border = `${borderWidth}px solid ${borderColor}`;
  }
  return result;
}

function buildCorners(n: LFNode): string | undefined {
  const { corners, borderRadius } = n.style as any;
  if (corners && (corners.tl || corners.tr || corners.br || corners.bl)) {
    return `${corners.tl}px ${corners.tr}px ${corners.br}px ${corners.bl}px`;
  }
  if (borderRadius) return `${borderRadius}px`;
  return undefined;
}

function build3DTransform(t3d: any): string | undefined {
  if (!t3d) return undefined;
  const parts: string[] = [];
  if (t3d.perspective) parts.push(`perspective(${t3d.perspective}px)`);
  if (t3d.rotateX) parts.push(`rotateX(${t3d.rotateX}deg)`);
  if (t3d.rotateY) parts.push(`rotateY(${t3d.rotateY}deg)`);
  if (t3d.rotateZ) parts.push(`rotateZ(${t3d.rotateZ}deg)`);
  if (t3d.translateZ) parts.push(`translateZ(${t3d.translateZ}px)`);
  return parts.length > 0 ? parts.join(" ") : undefined;
}

export function flexStyle(n: LFNode): CSSProperties {
  const l = n.layout;
  if (l.direction === "none") return {};
  if (l.direction === "grid" && l.gridColumns > 0) {
    return {
      display: "grid",
      gridTemplateColumns: `repeat(${l.gridColumns}, 1fr)`,
      gap: l.gridRowGap || l.gridColumnGap
        ? `${l.gridRowGap || l.gap}px ${l.gridColumnGap || l.gap}px`
        : l.gap,
      padding: `${l.padding.top}px ${l.padding.right}px ${l.padding.bottom}px ${l.padding.left}px`,
      alignItems: l.align,
      justifyContent: l.justify,
    };
  }
  return {
    display: "flex",
    flexDirection: l.direction === "vertical" ? "column" : "row",
    gap: l.gap,
    padding: `${l.padding.top}px ${l.padding.right}px ${l.padding.bottom}px ${l.padding.left}px`,
    alignItems: l.align,
    justifyContent: l.justify,
    flexWrap: l.wrap ? "wrap" : "nowrap",
  };
}

export function flexItemStyle(n: LFNode): CSSProperties {
  const item: CSSProperties = {};
  if (n.constraints.grow) item.flex = "1 1 0%";
  if (n.constraints.stretch) item.alignSelf = "stretch";
  if (n.layout.gridItemSpan > 1) item.gridColumn = `span ${n.layout.gridItemSpan}`;
  return item;
}

function textStyle(n: LFNode): CSSProperties {
  const t = n.style.text;
  const base: CSSProperties = { color: "#111", fontSize: 16, whiteSpace: "pre-wrap", wordBreak: "break-word" };
  if (!t) return base;
  const ts = n.style.textShadow;
  const fvs = n.fontVariationSettings;
  // Build font-variation-settings string from object {wght: 700, wdth: 80, ...}
  const fvsStr = fvs && Object.keys(fvs).length > 0
    ? Object.entries(fvs).map(([axis, val]) => `"${axis}" ${val}`).join(", ")
    : undefined;
  return {
    fontFamily: t.fontFamily,
    fontSize: t.fontSize,
    fontWeight: t.fontWeight,
    lineHeight: t.lineHeight ?? undefined,
    letterSpacing: t.letterSpacing,
    color: t.color,
    textAlign: t.textAlign,
    whiteSpace: "pre-wrap",
    wordBreak: "break-word",
    textShadow: ts ? `${ts.offsetX}px ${ts.offsetY}px ${ts.blur}px ${ts.color}` : undefined,
    WebkitTextStroke: t.textStroke ? `${t.textStrokeWidth || 1}px ${t.textStroke}` : undefined,
    textDecoration: (t as any).textDecoration !== "none" ? (t as any).textDecoration : undefined,
    textDecorationColor: (t as any).textDecorationColor || undefined,
    textDecorationStyle: (t as any).textDecoration !== "none" ? (t as any).textDecorationStyle : undefined,
    textDecorationThickness: (t as any).textDecorationThickness ?? undefined,
    textTransform: ((t as any).textTransform !== "none" ? (t as any).textTransform : undefined) as any,
    fontVariationSettings: fvsStr,
  };
}

function buildEasing(easing: string, spring?: { tension?: number; friction?: number; mass?: number }): string {
  if (easing === "spring" && spring) {
    const t = spring.tension ?? 170;
    const f = spring.friction ?? 26;
    const m = spring.mass ?? 1;
    // Spring → cubic-bezier approximation for CSS transition (no JS physics)
    // Higher tension = stiffer, higher friction = more damping
    const stiffness = Math.min(1, Math.max(0, 0.3 + (t - 170) / 600));
    const damping = Math.min(1, Math.max(0, 0.6 - f / 200));
    return `cubic-bezier(${0.1 + stiffness * 0.3}, ${0.3 + stiffness * 0.5}, ${0.4 - damping * 0.3}, ${1 - damping * 0.15})`;
  }
  if (easing.startsWith("cubic-bezier")) return easing;
  return easing || "ease";
}

function interactionStyle(n: LFNode): CSSProperties {
  const ix = n.interaction;
  if (!ix) return {};
  const easing = buildEasing(ix.easing, { tension: ix.springTension, friction: ix.springFriction, mass: ix.springMass });
  const base: CSSProperties = {
    transition: `all ${ix.duration}s ${easing}`,
    transitionDelay: `${ix.delay ?? 0}s`,
  };
  const baseSel: Record<string, CSSProperties> = {};
  if (ix.type === "scale") { baseSel[":hover"] = { transform: `scale(${ix.value})` }; }
  else if (ix.type === "opacity") { baseSel[":hover"] = { opacity: ix.value }; }
  else if (ix.type === "shift") { baseSel[":hover"] = { transform: `translateY(${-ix.value}px)` }; }
  else if (ix.type === "glow") { baseSel[":hover"] = { boxShadow: `0 0 ${ix.value * 8}px rgba(255,255,255,0.25)` }; }
  return { ...base, ...baseSel };
}

interface Props {
  node: LFNode;
  asFlexItem?: boolean;
  depth?: number;
  viewport?: ViewRect | null;
  onSelect?: (node: LFNode, ev: React.MouseEvent) => void;
  onDragStart?: (node: LFNode, ev: React.PointerEvent) => void;
  selectedId?: string | null;
  hoveredId?: string | null;
  activityNodeIds?: string[];
}

export const NodeView = React.memo(function NodeView({
  node,
  asFlexItem = false,
  depth = 0,
  viewport,
  onSelect,
  onDragStart,
  selectedId,
  hoveredId,
  activityNodeIds,
}: Props) {
  // 变体覆盖:当前 variant 不为 default 时,合并 overrides 到节点
  let effective = resolveVariant(node);
  // 组件实例覆盖: componentOverrides 应用到子节点
  if (node.componentOverrides && Object.keys(node.componentOverrides).length > 0) {
    effective = applyComponentOverrides(effective, node.componentOverrides);
  }

  // Code Override runtime: event listeners + state management
  const domRef = useRef<HTMLDivElement>(null);
  const codeState = useCodeOverride(effective.codeOverride, domRef);

  // Viewport culling: skip rendering invisible children (depth > 0 only; root always visible)
  if (depth > 0 && viewport) {
    const frame = { x: effective.frame.x, y: effective.frame.y, width: effective.frame.width, height: effective.frame.height };
    if (!isVisible(frame, viewport)) {
      // Lightweight placeholder — preserves layout box without inner content
      return (
        <div
          data-node-id={node.id}
          data-node-type={effective.type}
          data-depth={depth}
          style={{
            position: asFlexItem ? "relative" : "absolute",
            left: effective.frame.x,
            top: effective.frame.y,
            width: effective.frame.width || 0,
            height: effective.frame.height || 0,
            boxSizing: "border-box",
            pointerEvents: "none",
          }}
        />
      );
    }
  }
  const isSelected = node.id === selectedId;
  const isHovered = node.id === hoveredId;
  const isActivity = activityNodeIds?.includes(node.id) ?? false;
  const isText = effective.type === "Text";
  const isImage = effective.type === "Image";
  const isIcon = effective.type === "Icon";
  const isFlex = effective.layout.direction !== "none" && effective.layout.direction !== "grid";
  const isGrid = effective.layout.direction === "grid" && effective.layout.gridColumns > 0;

  const base = nodeStyle(effective, asFlexItem);
  const flex = isFlex ? flexStyle(effective) : {};
  const grid = isGrid ? flexStyle(effective) : {};
  const item = (asFlexItem || isGrid) ? flexItemStyle(effective) : {};
  const outline = isSelected || isHovered || isActivity
    ? {
        outline: `2px solid ${isSelected ? "#6E56CF" : isActivity ? "#60a5fa" : "#38BDF8"}`,
        outlineOffset: -1,
        ...(isActivity ? { boxShadow: "0 0 12px rgba(96,165,250,0.4)", transition: "outline 0.15s, box-shadow 0.15s" } : {}),
      }
    : undefined;

  let inner: React.ReactNode = null;
  if (isText) {
    inner = <div style={{ ...textStyle(effective), width: "100%", height: "100%" }}>{effective.content}</div>;
  } else if (isImage && effective.src) {
    inner = (
      <img
        src={effective.src}
        alt={effective.name}
        style={{ width: "100%", height: "100%", objectFit: "cover", display: "block" }}
        draggable={false}
      />
    );
  } else if (isIcon && effective.src) {
    // Render SVG icon inline using dangerouslySetInnerHTML with the SVG string stored in src
    inner = (
      <div
        style={{ width: "100%", height: "100%", display: "flex", alignItems: "center", justifyContent: "center" }}
        dangerouslySetInnerHTML={{ __html: effective.src }}
      />
    );
  }

  // 入场动画
  const anim = effective.animation;
  const animClass = anim
    ? (anim.loop ? LOOP_ANIM_CLASS[anim.type] : ANIM_CLASS[anim.type]) || ""
    : "";
  const animEasing = anim ? buildEasing(anim.easing, { tension: anim.springTension, friction: anim.springFriction, mass: anim.springMass }) : "ease";
  const animStyle = anim
    ? {
        animationName: animClass, animationDuration: `${anim.duration}s`, animationDelay: `${anim.delay}s`,
        animationTimingFunction: animEasing, animationFillMode: "backwards" as const,
        animationIterationCount: anim.loop ? "infinite" : undefined,
        animationDirection: anim.loop ? "alternate" : undefined,
      }
    : {};
  // 交互 (hover/tap)
  const ixStyle = interactionStyle(effective);

  // Scroll-trigger: parallax or reveal
  const scrollEffect = effective.layout.scrollBehavior === "parallax"
    ? { transform: `translateY(calc(var(--scroll-pt, 0) * 0.5px))`, transition: "none" }
    : effective.layout.scrollBehavior === "reveal"
    ? { opacity: "clamp(0, var(--scroll-pt, 0) / 200, 1)", transform: `translateY(calc(clamp(0, 200 - var(--scroll-pt, 0), 200) * 0.05px))` }
    : {};

  return (
    <div
      ref={domRef}
      data-node-id={node.id}
      data-node-type={effective.type}
      data-name={effective.name}
      data-depth={depth}
      data-code-state={codeState && Object.keys(codeState).length > 0 ? JSON.stringify(codeState) : undefined}
      style={{ ...base, ...flex, ...grid, ...item, ...outline, ...animStyle, ...ixStyle, ...scrollEffect, cursor: effective.style.cursor || "default" }}
      onClick={(ev) => { ev.stopPropagation(); onSelect?.(node, ev); }}
      onPointerDown={(ev) => {
        ev.stopPropagation();
        onDragStart?.(node, ev);
      }}
    >
      {inner}
      {node.children.map((c) => (
        <NodeView
          key={c.id}
          node={c}
          asFlexItem={isFlex || isGrid}
          depth={depth + 1}
          viewport={viewport}
          onSelect={onSelect}
          onDragStart={onDragStart}
          selectedId={selectedId}
          hoveredId={hoveredId}
          activityNodeIds={activityNodeIds}
        />
      ))}
    </div>
  );
});
