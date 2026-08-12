// 渲染器:Node 树 → DOM。
// - Stack (layout.direction != none) → flex 容器,交给浏览器 flexbox 布局
// - direction=none → 子节点绝对定位 (left/top = frame.x/y)
// - 变体:调用 resolveVariant 取有效节点再渲染
// - 动画:animation 字段 → CSS keyframes
// - 非选中节点使用浏览器原生 content-visibility,减少屏外渲染成本
// 与 Python 端 layout.py 实现同一 flexbox 子集 (同一契约)。

import React, { useEffect, useRef, useState, useCallback } from "react";
import type { CSSProperties } from "react";
import type { CMSCollection, CollectionItem, LFNode, AnimType, TriggerCondition, CodeOverride } from "./types";
import { resolveVariant, applyComponentOverrides } from "./types";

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
  domRef: React.RefObject<HTMLElement | null>,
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
  const requestedPosition = n.layout.position as CSSProperties["position"];
  const positionedOutOfFlow = requestedPosition === "absolute" || requestedPosition === "fixed" || requestedPosition === "sticky";
  const s: CSSProperties = {
    // A direction=none parent is a free-layout canvas: its children must use
    // frame coordinates instead of participating in normal document flow.
    // Flex/grid children stay in flow unless an out-of-flow mode is explicit.
    position: positionedOutOfFlow ? requestedPosition : (asFlexItem ? "relative" : "absolute"),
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
    clipPath: n.style.clipPath || shapeClipPath(n),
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

/** CSS primitive geometry for the semantic Shape node. Custom style.clipPath wins. */
function shapeClipPath(n: LFNode): string | undefined {
  if (n.type !== "Shape") return undefined;
  if (n.shape === "ellipse") return "ellipse(50% 50% at 50% 50%)";
  if (n.shape === "triangle") return "polygon(50% 0%, 100% 100%, 0% 100%)";
  if (n.shape === "line") return "polygon(0% 45%, 100% 45%, 100% 55%, 0% 55%)";
  return undefined;
}

function buildWidth(n: LFNode): string | number | undefined {
  const w = n.frame.width || 0;
  const unit = (n.frame as any).widthUnit || "px";
  if (unit === "vw" || unit === "%") return `${w}${unit}`;
  if (unit === "auto" || unit === "hug") return "fit-content";
  if (unit === "fill") return "100%";
  return w || undefined;
}

function buildHeight(n: LFNode): string | number | undefined {
  const h = n.frame.height || 0;
  const unit = (n.frame as any).heightUnit || "px";
  if (unit === "vh" || unit === "%") return `${h}${unit}`;
  if (unit === "auto" || unit === "hug") return "fit-content";
  if (unit === "fill") return "100%";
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
    // Fractional tracking is em; larger legacy values remain pixel-compatible.
    letterSpacing: Math.abs(t.letterSpacing) <= 1 ? `${t.letterSpacing}em` : `${t.letterSpacing}px`,
    color: t.color,
    textAlign: t.textAlign,
    whiteSpace: "pre-wrap",
    wordBreak: "break-word",
    textShadow: ts ? `${ts.offsetX}px ${ts.offsetY}px ${ts.blur}px ${ts.color}` : undefined,
    WebkitTextStroke: t.textStroke ? `${t.textStrokeWidth || 1}px ${t.textStroke}` : undefined,
    // NOTE: never emit explicit undefined for these keys — in the rootProps
    // style merge a later `key: undefined` would override an earlier
    // formReset value (e.g. textDecoration: "none" for <a>/<button> tags).
    ...((t as any).textDecoration !== "none" ? {
      textDecoration: (t as any).textDecoration,
      ...((t as any).textDecorationStyle ? { textDecorationStyle: (t as any).textDecorationStyle } : {}),
    } : {}),
    textDecorationColor: (t as any).textDecorationColor || undefined,
    textDecorationThickness: (t as any).textDecorationThickness ?? undefined,
    ...((t as any).textTransform !== "none" ? { textTransform: (t as any).textTransform } : {}),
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

function interactionStyle(n: LFNode, hovered: boolean): CSSProperties {
  const ix = n.interaction;
  if (!ix) return {};
  const easing = buildEasing(ix.easing, { tension: ix.springTension, friction: ix.springFriction, mass: ix.springMass });
  const base: CSSProperties = {
    transition: `all ${ix.duration}s ${easing}`,
    transitionDelay: `${ix.delay ?? 0}s`,
  };
  if (!hovered) return base;
  if (ix.type === "scale") return { ...base, transform: `scale(${ix.value})` };
  if (ix.type === "opacity") return { ...base, opacity: ix.value };
  if (ix.type === "shift") return { ...base, transform: `translateY(${-ix.value}px)` };
  if (ix.type === "glow") return { ...base, boxShadow: `0 0 ${ix.value * 8}px rgba(255,255,255,0.25)` };
  return base;
}

function joinTransforms(...values: Array<CSSProperties["transform"]>): CSSProperties["transform"] {
  const combined = values.filter((value): value is string => typeof value === "string" && value.length > 0);
  return combined.length > 0 ? combined.join(" ") : undefined;
}

function isInlineSvg(src: string): boolean {
  const value = src.trimStart();
  return value.startsWith("<svg") || value.startsWith("<?xml");
}

function vectorSource(src: string): string {
  return isInlineSvg(src) ? `data:image/svg+xml;charset=utf-8,${encodeURIComponent(src)}` : src;
}

/** Media fallback: a missing or broken asset keeps a composed brand surface
 *  instead of collapsing the section into an empty grey box. */
function MediaPlaceholder({ node, reason }: { node: LFNode; reason: "missing" | "failed" }) {
  const tint = node.style.fills.find((fill) => !fill.gradient && fill.color)?.color;
  const label = (node.altText || node.name || "Image").trim();
  return (
    <div
      data-media-placeholder={reason}
      style={{
        width: "100%",
        height: "100%",
        display: "flex",
        alignItems: "flex-end",
        background: tint
          ? `linear-gradient(135deg, ${tint} 0%, rgba(0,0,0,0.28) 100%)`
          : "linear-gradient(135deg, #33363D 0%, #191B1F 100%)",
        overflow: "hidden",
      }}
    >
      <span
        style={{
          padding: "12px 14px",
          font: "500 11px/1.35 'Space Grotesk', Inter, system-ui, sans-serif",
          letterSpacing: "0.08em",
          textTransform: "uppercase",
          color: "rgba(255,255,255,0.72)",
          maxWidth: "100%",
          overflow: "hidden",
          textOverflow: "ellipsis",
          whiteSpace: "nowrap",
        }}
      >
        {label}
      </span>
    </div>
  );
}

const SEMANTIC_TAGS = new Set<string>([
  "div", "section", "header", "footer", "main", "nav", "article", "aside",
  "form", "button", "label", "figure", "figcaption", "span", "p",
  "h1", "h2", "h3", "h4", "h5", "h6", "a",
]);

function renderTag(n: LFNode, forceSubmit = false): React.ElementType {
  if (forceSubmit) return "button";
  if (n.type === "FormPlainTextInput" || n.type === "FormCheckbox" || n.type === "FormRadio") return "input";
  if (n.type === "FormTextArea") return "textarea";
  if (n.type === "FormSelect") return "select";
  // Link is retained as a legacy node type; href is the real capability and
  // works on Frame/Text/Component nodes too. An explicit htmlTag (e.g.
  // "button") wins over the implicit anchor so href-bearing buttons render
  // as buttons instead of blue underlined links.
  if (n.type === "Link") return "a";
  if (n.href) return n.htmlTag && SEMANTIC_TAGS.has(n.htmlTag) ? n.htmlTag : "a";
  return n.htmlTag && SEMANTIC_TAGS.has(n.htmlTag) ? n.htmlTag : "div";
}

function isTextTag(tag: React.ElementType): boolean {
  return typeof tag === "string" && /^(a|h[1-6]|p|span)$/.test(tag);
}

interface Props {
  node: LFNode;
  collections?: CMSCollection[];
  asFlexItem?: boolean;
  depth?: number;
  onSelect?: (node: LFNode, ev: React.MouseEvent) => void;
  onDragStart?: (node: LFNode, ev: React.PointerEvent) => boolean | void;
  selectedId?: string | null;
  hoveredId?: string | null;
  activityNodeIds?: string[];
  forceSubmit?: boolean;
  onDismissOverlay?: () => void;
  /** 导出模式: 渲染全部 overlay 但隐藏 (data-lf-overlay), 供产物运行时开合。 */
  exportOverlays?: boolean;
}

export const NodeView = React.memo(function NodeView({
  node,
  collections = [],
  asFlexItem = false,
  depth = 0,
  onSelect,
  onDragStart,
  selectedId,
  hoveredId,
  activityNodeIds,
  forceSubmit = false,
  onDismissOverlay,
  exportOverlays = false,
}: Props) {
  // 变体覆盖:当前 variant 不为 default 时,合并 overrides 到节点
  let effective = resolveVariant(node);
  // 组件实例覆盖: componentOverrides 应用到子节点
  if (node.componentOverrides && Object.keys(node.componentOverrides).length > 0) {
    effective = applyComponentOverrides(effective, node.componentOverrides);
  }

  // Code Override runtime: event listeners + state management
  const domRef = useRef<HTMLElement | null>(null);
  const codeState = useCodeOverride(effective.codeOverride, domRef);
  const [interactionHovered, setInteractionHovered] = useState(false);
  const [openOverlayId, setOpenOverlayId] = useState<string | null>(null);
  const [imageFailed, setImageFailed] = useState(false);

  const isSelected = node.id === selectedId;
  const isHovered = node.id === hoveredId;
  const isActivity = activityNodeIds?.includes(node.id) ?? false;
  const isText = effective.type === "Text" || effective.type === "RichText";
  const isImage = effective.type === "Image";
  const isVector = effective.type === "Vector";
  const isIcon = effective.type === "Icon";
  const isVideo = effective.type === "Video";
  const isEmbed = effective.type === "Embed";
  const isFixedOverlay = effective.type === "FixedOverlay";
  const isRelativeOverlay = effective.type === "RelativeOverlay";
  const isFormControl = [
    "FormPlainTextInput", "FormTextArea", "FormCheckbox", "FormRadio", "FormSelect",
  ].includes(effective.type);
  // Keep below-the-fold media lazy, but let a named hero/banner paint with the
  // first viewport instead of making the canvas look empty while it loads.
  const isPriorityMedia = depth <= 2 && /hero|masthead|banner|cover|above[- ]fold/i.test(
    `${effective.id} ${effective.name}`,
  );
  const isFlex = effective.layout.direction !== "none" && effective.layout.direction !== "grid";
  const isGrid = effective.layout.direction === "grid" && effective.layout.gridColumns > 0;

  // A repaired src must be retried, otherwise the placeholder sticks forever.
  useEffect(() => { setImageFailed(false); }, [effective.src]);

  useEffect(() => {
    if (!isFixedOverlay || effective.backdrop?.blockScroll !== true) return;
    const previous = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => { document.body.style.overflow = previous; };
  }, [effective.backdrop?.blockScroll, isFixedOverlay]);

  // ⑭ 变体切换动画: variant 变化时短暂开启过渡, 让尺寸/位置/颜色平滑迁移
  const variantRef = useRef<string | undefined>(undefined);
  const [variantAnimating, setVariantAnimating] = useState(false);
  const currentVariantId = effective.variant;
  useEffect(() => {
    const current = currentVariantId;
    const previous = variantRef.current;
    variantRef.current = current;
    if (previous && current && previous !== current) {
      setVariantAnimating(true);
      const timer = setTimeout(() => setVariantAnimating(false), 380);
      return () => clearTimeout(timer);
    }
  }, [currentVariantId]);

  if (!effective.visible) return null;

  const base = overlayNodeStyle(effective, nodeStyle(effective, asFlexItem));
  const flex = isFlex ? flexStyle(effective) : {};
  const grid = isGrid ? flexStyle(effective) : {};
  const item = (asFlexItem || isGrid) ? flexItemStyle(effective) : {};
  const outline = isSelected || isHovered || isActivity
    ? {
        outline: `2px solid ${isSelected ? "#0066FF" : isActivity ? "#60a5fa" : "rgba(0, 102, 255, 0.6)"}`,
        outlineOffset: -1,
        ...(isActivity ? { boxShadow: "0 0 12px rgba(96,165,250,0.4)", transition: "outline 0.15s, box-shadow 0.15s" } : {}),
      }
    : undefined;

  const rootTag = renderTag(effective, forceSubmit);
  const semanticTextRoot = isText && isTextTag(rootTag);
  let inner: React.ReactNode = null;
  if (isText) {
    inner = semanticTextRoot
      ? effective.content
      : <div style={{
          ...textStyle(effective),
          width: "100%",
          height: ["auto", "hug"].includes(effective.frame.heightUnit || "px") ? "auto" : "100%",
        }}>{effective.content}</div>;
  } else if (isImage && effective.src) {
    inner = imageFailed ? (
      <MediaPlaceholder node={effective} reason="failed" />
    ) : (
      <img
        src={effective.src}
        alt={effective.altText || effective.name}
        loading={isPriorityMedia ? "eager" : "lazy"}
        {...({ fetchpriority: isPriorityMedia ? "high" : "auto" } as Record<string, string>)}
        decoding="async"
        onError={() => setImageFailed(true)}
        style={{
          width: "100%",
          height: "100%",
          objectFit: effective.objectFit,
          objectPosition: imagePosition(effective),
          display: "block",
        }}
        draggable={false}
      />
    );
  } else if (isImage) {
    inner = <MediaPlaceholder node={effective} reason="missing" />;
  } else if (isVector && effective.src) {
    inner = (
      <img
        src={vectorSource(effective.src)}
        alt={effective.altText || effective.name}
        loading={isPriorityMedia ? "eager" : "lazy"}
        {...({ fetchpriority: isPriorityMedia ? "high" : "auto" } as Record<string, string>)}
        decoding="async"
        style={{ width: "100%", height: "100%", objectFit: "contain", display: "block" }}
        draggable={false}
      />
    );
  } else if (isIcon && effective.src) {
    inner = (
      <img
        src={vectorSource(effective.src)}
        alt={effective.altText || effective.name}
        decoding="async"
        draggable={false}
        style={{ width: "100%", height: "100%", objectFit: "contain", display: "block" }}
      />
    );
  } else if (isVideo && effective.src) {
    inner = (
      <video
        src={effective.src}
        poster={effective.poster ?? undefined}
        controls={effective.controls}
        autoPlay={effective.autoplay}
        loop={effective.loop}
        muted={effective.muted}
        playsInline={effective.playsInline}
        preload={effective.autoplay ? "auto" : "metadata"}
        draggable={false}
        style={{
          width: "100%",
          height: "100%",
          objectFit: effective.objectFit,
          objectPosition: imagePosition(effective),
          display: "block",
        }}
      />
    );
  } else if (isEmbed && effective.src) {
    inner = (
      <iframe
        src={effective.src}
        title={effective.name}
        loading={isPriorityMedia ? "eager" : "lazy"}
        allow="fullscreen; autoplay; clipboard-write"
        sandbox="allow-scripts allow-same-origin allow-forms allow-popups allow-presentation"
        referrerPolicy="no-referrer"
        style={{ width: "100%", height: "100%", border: 0, display: "block", pointerEvents: "none" }}
      />
    );
  }

  // 入场动画
  const anim = effective.animation;
  const animClass = anim
    ? (anim.loop ? LOOP_ANIM_CLASS[anim.type] : ANIM_CLASS[anim.type]) || ""
    : "";
  const animEasing = anim ? buildEasing(anim.easing, { tension: anim.springTension, friction: anim.springFriction, mass: anim.springMass }) : "ease";
  // scrollTrigger 入场动画: 初始 paused, 元素进入视口时由 IO 触发播放 (与导出运行时一致)
  const isScrollAnim = Boolean(anim?.scrollTrigger);
  const [scrollTriggered, setScrollTriggered] = useState(false);
  useEffect(() => {
    if (!isScrollAnim) return;
    const el = domRef.current;
    if (!el || !("IntersectionObserver" in window)) { setScrollTriggered(true); return; }
    const io = new IntersectionObserver(
      (entries) => {
        if (entries.some((e) => e.isIntersecting)) {
          setScrollTriggered(true);
          io.disconnect();
        }
      },
      { threshold: 0.05, rootMargin: `0px 0px ${anim?.scrollOffset ?? 0}px 0px` },
    );
    io.observe(el);
    return () => io.disconnect();
  }, [isScrollAnim, anim?.scrollOffset]);
  const animStyle = anim
    ? {
        animationName: animClass, animationDuration: `${anim.duration}s`, animationDelay: `${anim.delay}s`,
        animationTimingFunction: animEasing, animationFillMode: "backwards" as const,
        animationPlayState: isScrollAnim && !scrollTriggered ? ("paused" as const) : undefined,
        animationIterationCount: anim.loop ? "infinite" : undefined,
        animationDirection: anim.loop ? "alternate" : undefined,
      }
    : {};
  // 交互 (hover/tap)
  const ixStyle = interactionStyle(effective, interactionHovered);

  const transform = joinTransforms(base.transform, ixStyle.transform);
  const deferredRendering: CSSProperties = depth > 0 && !isSelected
    ? { contentVisibility: "auto", containIntrinsicSize: `${Math.max(1, effective.frame.width)}px ${Math.max(1, effective.frame.height)}px` }
    : {};

  // Browser default styles for form controls / links would otherwise leak
  // in (blue underlined link text, button borders/padding/font): neutralize
  // them first; model-authored inline styles win because they spread later.
  const formReset = /^(button|input|select|textarea|a)$/.test(String(rootTag))
    ? {
        appearance: "none",
        WebkitAppearance: "none",
        border: 0,
        margin: 0,
        padding: 0,
        font: "inherit",
        background: "transparent",
        textDecoration: "none",
        color: "inherit",
      }
    : {};
  const rootProps = {
    "data-node-id": node.id,
    "data-node-type": effective.type,
    "data-name": effective.name,
    "data-depth": depth,
    "data-scroll-behavior": effective.layout.scrollBehavior !== "none" ? effective.layout.scrollBehavior : undefined,
    "data-code-state": codeState && Object.keys(codeState).length > 0 ? JSON.stringify(codeState) : undefined,
    style: {
      ...formReset,
      ...base,
      ...flex,
      ...grid,
      ...item,
      ...(semanticTextRoot ? textStyle(effective) : {}),
      ...outline,
      ...animStyle,
      ...ixStyle,
      ...deferredRendering,
      transform,
      ...(variantAnimating ? {
        transition: [
          "left 320ms cubic-bezier(0.4,0,0.2,1)", "top 320ms cubic-bezier(0.4,0,0.2,1)",
          "width 320ms cubic-bezier(0.4,0,0.2,1)", "height 320ms cubic-bezier(0.4,0,0.2,1)",
          "background-color 320ms ease", "color 320ms ease", "opacity 320ms ease", "transform 320ms cubic-bezier(0.4,0,0.2,1)",
        ].join(", "),
      } : {}),
      cursor: effective.style.cursor || (effective.href ? "pointer" : "default"),
      // 导出模式: RelativeOverlay 隐藏 (FixedOverlay 的 wrapper 已处理)
      ...(exportOverlays && effective.type === "RelativeOverlay" ? { visibility: "hidden" } : {}),
    },
    role: effective.semanticRole || undefined,
    "aria-label": effective.ariaLabel || undefined,
    // 导出模式: RelativeOverlay 根节点标记
    ...(exportOverlays && effective.type === "RelativeOverlay" ? { "data-lf-overlay": "flex" } : {}),
    onMouseEnter: effective.interaction ? () => setInteractionHovered(true) : undefined,
    onMouseLeave: effective.interaction ? () => setInteractionHovered(false) : undefined,
    onClick: (ev: React.MouseEvent<HTMLElement>) => {
      ev.stopPropagation();
      const action = effective.onTap?.[0];
      if (action?.action === "SHOW_OVERLAY" && action.controls?.overlay) {
        setOpenOverlayId(action.controls.overlay);
      } else if (action?.action === "DISMISS_OVERLAY") {
        onDismissOverlay?.();
      }
      onSelect?.(node, ev);
    },
    onPointerDown: (ev: React.PointerEvent<HTMLElement>) => {
        // Stop the event only when a node drag actually started. If the root
        // artboard rejects the drag, let the viewport receive the event so a
        // primary-button drag over empty artboard space can pan the canvas.
        const started = onDragStart?.(node, ev);
        if (started !== false) ev.stopPropagation();
      },
  };
  const overlayChildren = effective.children.filter(
    (child) => child.type === "FixedOverlay" || child.type === "RelativeOverlay",
  );
  const regularChildren = effective.children.filter(
    (child) => child.type !== "FixedOverlay" && child.type !== "RelativeOverlay",
  );
  const collectionList = effective.collectionList;
  const collectionRef = typeof collectionList?.collection === "string"
    ? collectionList.collection
    : null;
  const repeatedDescendantId = typeof collectionList?.repeatedDescendantId === "string"
    ? collectionList.repeatedDescendantId
    : null;
  const collection = collectionRef
    ? collections.find((candidate) => candidate.id === collectionRef || candidate.name === collectionRef)
    : undefined;
  const template = repeatedDescendantId
    ? regularChildren.find((child) => child.id === repeatedDescendantId)
    : undefined;
  const limit = typeof collectionList?.limit === "number"
    ? Math.max(0, Math.floor(collectionList.limit))
    : collection?.items.length;
  const renderedRegularChildren = collection && template
    ? [
        ...regularChildren.filter((child) => child.id !== template.id),
        ...collection.items.slice(0, limit).map((item) => bindCollectionItem(template, item)),
      ]
    : regularChildren;
  const children = (
    <>
      {inner}
      {renderedRegularChildren.map((c) => (
        <NodeView
          key={c.id}
          node={c}
          collections={collections}
          asFlexItem={isFlex || isGrid}
          depth={depth + 1}
          onSelect={onSelect}
          onDragStart={onDragStart}
          selectedId={selectedId}
          hoveredId={hoveredId}
          activityNodeIds={activityNodeIds}
          forceSubmit={effective.formSubmitButtonId === c.id}
          onDismissOverlay={onDismissOverlay}
          exportOverlays={exportOverlays}
        />
      ))}
      {(exportOverlays ? overlayChildren : overlayChildren.filter((child) => child.id === openOverlayId)).map((c) => (
        <NodeView
          key={c.id}
          node={c}
          collections={collections}
          depth={depth + 1}
          onSelect={onSelect}
          onDragStart={onDragStart}
          selectedId={selectedId}
          hoveredId={hoveredId}
          activityNodeIds={activityNodeIds}
          onDismissOverlay={() => setOpenOverlayId(null)}
          exportOverlays={exportOverlays}
        />
      ))}
    </>
  );

  const anchorProps = rootTag === "a"
    ? {
        href: effective.href ?? undefined,
        target: effective.target,
        rel: effective.target === "_blank" ? "noopener noreferrer" : undefined,
        draggable: false,
        onClickCapture: (ev: React.MouseEvent<HTMLElement>) => {
          if (onSelect || onDragStart) ev.preventDefault();
        },
      }
    : {};
  const nativeProps = {
    ...(rootTag === "form" ? {
      onSubmit: (ev: React.FormEvent<HTMLFormElement>) => ev.preventDefault(),
    } : {}),
    ...(forceSubmit ? { type: "submit" } : {}),
    ...(isFormControl ? {
      name: effective.formInputName ?? undefined,
      required: effective.formInputRequired || undefined,
      placeholder: effective.formInputPlaceholder ?? undefined,
      "aria-label": effective.ariaLabel || effective.formInputName || effective.name,
    } : {}),
  };
  const elementProps = {
    ...rootProps,
    ...anchorProps,
    ...nativeProps,
    ref: (element: HTMLElement | null) => { domRef.current = element; },
  };

  if (rootTag === "input") {
    const inputType = effective.type === "FormCheckbox"
      ? "checkbox"
      : effective.type === "FormRadio"
        ? "radio"
        : effective.formTextInputType || "text";
    return React.createElement("input", {
      ...elementProps,
      type: inputType,
      defaultValue: inputType === "checkbox" || inputType === "radio" ? undefined : effective.formInputValue ?? undefined,
      defaultChecked: inputType === "checkbox" || inputType === "radio"
        ? effective.formInputValue === "true"
        : undefined,
      value: inputType === "radio" ? effective.formInputValue ?? undefined : undefined,
    });
  }
  if (rootTag === "textarea") {
    return React.createElement("textarea", {
      ...elementProps,
      defaultValue: effective.formInputValue ?? undefined,
    });
  }
  if (rootTag === "select") {
    return React.createElement(
      "select",
      { ...elementProps, defaultValue: effective.formInputValue ?? undefined },
      (effective.formInputOptions || []).map((option) => React.createElement(
        "option", { key: option, value: option }, option,
      )),
    );
  }

  const element = React.createElement(
    rootTag,
    elementProps,
    children,
  );

  if (isFixedOverlay) {
    return (
      <div
        data-overlay-backdrop-for={effective.id}
        {...(exportOverlays ? { "data-lf-overlay": "grid" } : {})}
        style={{
          position: "fixed",
          inset: 0,
          zIndex: Math.max(10000, effective.style.zIndex || 0),
          display: "grid",
          placeItems: "center",
          padding: effective.floatingCollisionPadding ?? 16,
          background: effective.backdrop?.fill || "rgba(0,0,0,0.6)",
          boxSizing: "border-box",
          ...(exportOverlays ? { visibility: "hidden" } : {}),
        }}
        onPointerDown={(ev) => ev.stopPropagation()}
        onClick={(ev) => {
          ev.stopPropagation();
          if (effective.backdrop?.dismissible !== false && ev.currentTarget === ev.target) {
            onDismissOverlay?.();
          }
        }}
      >
        {element}
      </div>
    );
  }
  return element;
});

function imagePosition(node: LFNode): string {
  if (!node.fillImagePositionX && !node.fillImagePositionY) return node.objectPosition;
  const [fallbackX = "50%", fallbackY = "50%"] = node.objectPosition.split(/\s+/, 2);
  return `${node.fillImagePositionX || fallbackX} ${node.fillImagePositionY || fallbackY}`;
}

function bindCollectionItem(template: LFNode, item: CollectionItem): LFNode {
  const bind = (source: LFNode): LFNode => {
    const content = bindVariableString(source.content, item.values);
    const src = source.src ? bindVariableString(source.src, item.values) : source.src;
    const href = source.href ? bindVariableString(source.href, item.values) : source.href;
    const altText = source.altText ? bindVariableString(source.altText, item.values) : source.altText;
    return {
      ...source,
      id: `${item.id}${source.id}`,
      originalId: source.id,
      groundNodeId: item.id,
      isReplica: true,
      content,
      src,
      href,
      altText,
      children: source.children.map(bind),
    };
  };
  return bind(template);
}

function bindVariableString(value: string, values: Record<string, unknown>): string {
  return value.replace(/var\(--variable-([^)]+)\)/g, (match, variableId: string) => {
    if (!(variableId in values)) return match;
    return collectionValueText(values[variableId]);
  });
}

function collectionValueText(value: unknown): string {
  if (value == null) return "";
  if (typeof value === "string" || typeof value === "number" || typeof value === "boolean") {
    return String(value);
  }
  if (Array.isArray(value)) return value.map(collectionValueText).join("\n");
  if (typeof value === "object") {
    const record = value as Record<string, unknown>;
    if (typeof record.text === "string") return record.text;
    if (Array.isArray(record.children)) return record.children.map(collectionValueText).join("");
  }
  return "";
}

function overlayNodeStyle(node: LFNode, base: CSSProperties): CSSProperties {
  if (node.type === "FixedOverlay") {
    return { ...base, position: "relative", left: undefined, top: undefined };
  }
  if (node.type !== "RelativeOverlay") return base;

  const offsetX = node.floatingOffsetX ?? 0;
  const offsetY = node.floatingOffsetY ?? 0;
  const style: CSSProperties = {
    ...base,
    position: "absolute",
    zIndex: Math.max(1000, node.style.zIndex || 0),
    maxWidth: node.floatingCollisionDetection === false
      ? base.maxWidth
      : `calc(100vw - ${(node.floatingCollisionPadding ?? 16) * 2}px)`,
  };
  if (node.floatingPlacement === "top") {
    style.top = undefined;
    style.bottom = `calc(100% + ${offsetY}px)`;
  } else if (node.floatingPlacement === "left") {
    style.left = undefined;
    style.right = `calc(100% + ${offsetX}px)`;
    style.top = offsetY;
  } else if (node.floatingPlacement === "right") {
    style.left = `calc(100% + ${offsetX}px)`;
    style.top = offsetY;
  } else {
    style.top = `calc(100% + ${offsetY}px)`;
  }
  if (node.floatingPlacement === "top" || node.floatingPlacement === "bottom" || !node.floatingPlacement) {
    if (node.floatingAlignment === "center") {
      style.left = "50%";
      style.transform = joinTransforms(style.transform, "translateX(-50%)");
    } else if (node.floatingAlignment === "end") {
      style.left = undefined;
      style.right = -offsetX;
    } else {
      style.left = offsetX;
    }
  }
  return style;
}
