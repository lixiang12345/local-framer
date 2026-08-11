// P4: Framer 对齐的页面导出 — SSR 静态 HTML + 内联 hydration 运行时。
// 思路: 克隆已渲染的 DOM 子树, 用 getComputedStyle 把关键样式内联到每个元素,
// 产出可离线打开的单个 HTML 文件 (真实渲染保真)。
// 与 Framer 站点产物对齐: 静态 HTML 是首屏 SSR 快照, 内联轻量运行时 (= hydration)
// 让 codeOverride 事件、interaction hover/tap、入场动画 (WAAPI)、overlay 开合
// 在产物中真实可运行, 无需外部 JS 依赖。

import type { LFNode } from "./types";

/** 把 CSS 属性名转为连字符形式: getPropertyValue 只接受该形式。 */
export function kebabCase(p: string): string {
  return p.replace(/[A-Z]/g, (m) => `-${m.toLowerCase()}`);
}

const STYLE_PROPS = [
  "display", "position", "left", "top", "right", "bottom", "inset",
  "width", "height", "minWidth", "minHeight", "maxWidth", "maxHeight",
  "margin", "marginTop", "marginRight", "marginBottom", "marginLeft",
  "padding", "paddingTop", "paddingRight", "paddingBottom", "paddingLeft",
  "flex", "flexDirection", "flexWrap", "justifyContent", "alignItems",
  "alignContent", "alignSelf", "gap", "rowGap", "columnGap",
  "gridTemplateColumns", "gridAutoFlow", "gridAutoRows", "gridColumn",
  "gridRow", "gridColumnStart", "gridColumnEnd", "gridRowStart", "gridRowEnd",
  "overflow", "overflowX", "overflowY", "boxSizing",
  "backgroundColor", "backgroundImage", "backgroundSize", "backgroundPosition",
  "backgroundRepeat", "backgroundClip", "border", "borderTop", "borderRight",
  "borderBottom", "borderLeft", "borderRadius", "boxShadow", "backdropFilter",
  "color", "fontFamily", "fontSize", "fontWeight", "fontStyle", "lineHeight",
  "letterSpacing", "textAlign", "textTransform", "textDecoration",
  "whiteSpace", "wordBreak", "opacity", "transform", "transformOrigin",
  "zIndex", "objectFit", "objectPosition", "mixBlendMode", "filter",
  "cursor",
];

// 注意: visibility 不内联 — overlay 的显隐由 hydration 运行时管理,
// 内联会让 inner 元素固化 hidden 无法随 wrapper 打开。

function inlineStyles(el: HTMLElement): void {
  // 先停掉动画再取 computed: 入场动画以内联 animationName 驱动 (renderer.tsx),
  // probe 挂载后 CSS 动画会重新播放, getComputedStyle 会抓到首帧 (opacity:0 / transform:0.94)
  // 并被内联固化。清掉内联 animation 后取到自然态, 动画交给 hydration 运行时用 WAAPI 播放。
  el.removeAttribute("class");
  el.style.removeProperty("animation-name");
  el.style.removeProperty("animation-duration");
  el.style.removeProperty("animation-delay");
  el.style.removeProperty("animation-timing-function");
  el.style.removeProperty("animation-fill-mode");
  el.style.removeProperty("animation-iteration-count");
  el.style.removeProperty("animation-direction");
  const cs = window.getComputedStyle(el);
  const decl = STYLE_PROPS
    .map((p) => `${kebabCase(p)}:${cs.getPropertyValue(kebabCase(p))}`)
    .filter((d) => d.endsWith(":") === false)
    .join(";");
  el.setAttribute("style", decl);
  // 保留 data-node-id (hydration 运行时定位 targetId 需要), 清掉其余 React/调试痕迹
  for (const attr of Array.from(el.attributes)) {
    if (attr.name === "data-node-id" || attr.name === "data-overlay-backdrop-for") continue;
    if (attr.name.startsWith("data-") || attr.name.startsWith("aria-") || attr.name === "tabindex") {
      el.removeAttribute(attr.name);
    }
  }
  Array.from(el.children).forEach((c) => inlineStyles(c as HTMLElement));
}

function collectFonts(root: HTMLElement): string[] {
  const seen = new Set<string>();
  const walk = (el: HTMLElement) => {
    const fam = window.getComputedStyle(el).fontFamily;
    if (fam && fam !== "system-ui") seen.add(fam);
    Array.from(el.children).forEach((c) => walk(c as HTMLElement));
  };
  walk(root);
  // 常见 Google Fonts: 以 URL 编码家族名生成 css2 链接
  return Array.from(seen).filter((f) => /^\w[\w ]*$/.test(f));
}

function download(filename: string, content: string, mime: string): void {
  const blob = new Blob([content], { type: mime });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 4000);
}

/** 收集产物内 hydration 数据: 每节点的动画/交互/代码覆盖/点按行为。 */
export function collectHydrationData(root: LFNode): Record<string, HydrationNode> {
  const out: Record<string, HydrationNode> = {};
  const walk = (n: LFNode) => {
    const rec: HydrationNode = {};
    // overlay 节点即使无交互也要记录 type (运行时需初始隐藏)
    if (n.type === "FixedOverlay" || n.type === "RelativeOverlay") {
      rec.type = n.type;
      out[n.id] = rec;
    }
    if (n.animation) rec.animation = n.animation;
    if (n.interaction) rec.interaction = n.interaction;
    if (n.codeOverride?.triggers?.length) rec.codeOverride = n.codeOverride;
    if (n.onTap?.length) rec.onTap = n.onTap;
    if (Object.keys(rec).length) out[n.id] = rec;
    n.children.forEach(walk);
  };
  walk(root);
  return out;
}

/** 动画所需的 keyframes — 与 renderer.tsx ANIM_CLASS/LOOP_ANIM_CLASS 同源。 */
export const ANIM_KEYFRAMES_CSS = `
@keyframes lf-fade-in  { from { opacity: 0; } to { opacity: 1; } }
@keyframes lf-slide-in { from { opacity: 0; transform: translateY(24px); } to { opacity: 1; transform: translateY(0); } }
@keyframes lf-scale-in { from { opacity: 0; transform: scale(0.94); } to { opacity: 1; transform: scale(1); } }
@keyframes lf-rotate-in { from { opacity: 0; transform: rotate(-3deg) scale(0.96); } to { opacity: 1; transform: rotate(0) scale(1); } }
@keyframes lf-fade-in-loop  { from { opacity: 0; } to { opacity: 1; } }
@keyframes lf-slide-in-loop { from { opacity: 0.3; transform: translateY(24px); } to { opacity: 1; transform: translateY(0); } }
@keyframes lf-scale-in-loop { from { opacity: 0.3; transform: scale(0.94); } to { opacity: 1; transform: scale(1); } }
@keyframes lf-rotate-in-loop { from { opacity: 0.3; transform: rotate(-3deg) scale(0.96); } to { opacity: 1; transform: rotate(0) scale(1); } }
`;

/** 轻量 hydration 运行时 — 事件委托 + 条件求值 + WAAPI 动画 + overlay 开关。 */
export const HYDRATION_RUNTIME_JS = `(function () {
  "use strict";
  var dataEl = document.getElementById("lf-hydration-data");
  if (!dataEl) return;
  var nodes;
  try { nodes = JSON.parse(dataEl.textContent || "{}"); } catch (e) { return; }
  var ids = Object.keys(nodes);
  if (!ids.length) return;

  function el(id) {
    if (!id) return null;
    return document.querySelector('[data-node-id="' + id + '"]');
  }
  function resolvePath(state, path) {
    if (!path) return state;
    var parts = path.replace(/^node\\.state\\./, "").split(".");
    var cur = state;
    for (var i = 0; i < parts.length; i++) {
      if (cur == null || typeof cur !== "object") return undefined;
      cur = cur[parts[i]];
    }
    return cur;
  }
  function evalCondition(state, cond) {
    var val = resolvePath(state, cond.fieldPath || "");
    switch (cond.compare) {
      case "!=": return val !== cond.value;
      case ">": return Number(val) > Number(cond.value);
      case "<": return Number(val) < Number(cond.value);
      case ">=": return Number(val) >= Number(cond.value);
      case "<=": return Number(val) <= Number(cond.value);
      case "includes":
        if (typeof val === "string" && typeof cond.value === "string") return val.indexOf(cond.value) !== -1;
        if (Array.isArray(val)) return val.indexOf(cond.value) !== -1;
        return false;
      default: return val === cond.value;
    }
  }
  function applyDomProps(elm, props, transition) {
    if (!elm || !props) return;
    for (var key in props) {
      if (!Object.prototype.hasOwnProperty.call(props, key)) continue;
      var value = props[key];
      if (key.indexOf("style.") === 0) {
        var cssProp = key.slice(6).replace(/([A-Z])/g, "-$1").toLowerCase();
        try { elm.style[cssProp] = value != null ? String(value) : ""; } catch (e) {}
      } else if (key === "content") {
        elm.textContent = String(value);
      } else if (key.indexOf("attr.") === 0) {
        elm.setAttribute(key.slice(5), String(value));
      }
    }
    if (transition) elm.style.transition = transition;
  }
  function mergeState(state, props) {
    for (var key in props) {
      if (key.indexOf("state.") === 0) state[key.slice(6)] = props[key];
    }
  }
  function springEasing(a) {
    if (!a || a.easing !== "spring") return a ? (a.easing || "ease") : "ease";
    var t = a.springTension || 170, f = a.springFriction || 26;
    var stiffness = Math.min(1, Math.max(0, 0.3 + (t - 170) / 600));
    var damping = Math.min(1, Math.max(0, 0.6 - f / 200));
    return "cubic-bezier(" + (0.1 + stiffness * 0.3) + ", " + (0.3 + stiffness * 0.5) + ", " + (0.4 - damping * 0.3) + ", " + (1 - damping * 0.15) + ")";
  }
  function framesFor(a) {
    var t = a.type || "fade";
    if (t === "slide") return [{ opacity: 0, transform: "translateY(24px)" }, { opacity: 1, transform: "translateY(0)" }];
    if (t === "scale") return [{ opacity: 0, transform: "scale(0.94)" }, { opacity: 1, transform: "scale(1)" }];
    if (t === "rotate") return [{ opacity: 0, transform: "rotate(-3deg) scale(0.96)" }, { opacity: 1, transform: "rotate(0) scale(1)" }];
    return [{ opacity: 0 }, { opacity: 1 }];
  }
  function playEntry(elm, a) {
    if (elm.animate) {
      var opts = {
        duration: (a.duration || 0.3) * 1000,
        delay: (a.delay || 0) * 1000,
        easing: springEasing(a),
        fill: "backwards",
      };
      try { elm.animate(framesFor(a), opts); return; } catch (e) {}
    }
    var name = "lf-" + (a.type || "fade") + (a.loop ? "-loop" : "-in");
    elm.style.animationName = name;
    elm.style.animationDuration = (a.duration || 0.3) + "s";
    elm.style.animationDelay = (a.delay || 0) + "s";
    elm.style.animationFillMode = "backwards";
  }

  // ---- 节点内存状态 ----
  var state = {};
  ids.forEach(function (id) {
    var rec = nodes[id];
    state[id] = rec.codeOverride && rec.codeOverride.state ? JSON.parse(JSON.stringify(rec.codeOverride.state)) : {};
  });

  // ---- 1) 入场动画: 非 scrollTrigger 立即播放, scrollTrigger 由 IO 触发 ----
  var scrollAnims = [];
  ids.forEach(function (id) {
    var a = nodes[id].animation;
    if (!a) return;
    if (a.scrollTrigger) scrollAnims.push({ id: id, anim: a });
    else { var t = el(id); if (t) playEntry(t, a); }
  });
  if (scrollAnims.length && "IntersectionObserver" in window) {
    var rootMargin = "0px 0px " + (scrollAnims[0].anim.scrollOffset || 0) + "px 0px";
    var io = new IntersectionObserver(function (entries) {
      entries.forEach(function (entry) {
        if (!entry.isIntersecting) return;
        var id = entry.target.getAttribute("data-node-id");
        var a = id && nodes[id] && nodes[id].animation;
        if (!a) return;
        playEntry(entry.target, a);
        io.unobserve(entry.target);
      });
    }, { threshold: 0.05, rootMargin: rootMargin });
    scrollAnims.forEach(function (s) { var t = el(s.id); if (t) io.observe(t); });
  }

  // ---- 2) interaction hover/tap ----
  ids.forEach(function (id) {
    var ix = nodes[id].interaction;
    if (!ix) return;
    var target = el(id);
    if (!target) return;
    function apply(hovered) {
      var easing = springEasing({ easing: ix.easing, springTension: ix.springTension, springFriction: ix.springFriction, springMass: ix.springMass });
      target.style.transition = "all " + (ix.duration || 0.2) + "s " + easing;
      target.style.transitionDelay = (ix.delay || 0) + "s";
      if (!hovered) { target.style.transform = ""; target.style.opacity = ""; target.style.boxShadow = ""; return; }
      if (ix.type === "scale") target.style.transform = "scale(" + ix.value + ")";
      else if (ix.type === "opacity") target.style.opacity = String(ix.value);
      else if (ix.type === "shift") target.style.transform = "translateY(" + (-ix.value) + "px)";
      else if (ix.type === "glow") target.style.boxShadow = "0 0 " + (ix.value * 8) + "px rgba(255,255,255,0.25)";
    }
    target.addEventListener("mouseenter", function () { apply(true); });
    target.addEventListener("mouseleave", function () { apply(false); });
  });

  // ---- 3) overlay 初始隐藏 + 开关 (visibility 控制, 内联 display 布局不变) ----
  function overlayRoot(id) {
    var t = el(id);
    if (!t) return null;
    var parent = t.parentNode;
    if (parent && parent.getAttribute && parent.getAttribute("data-overlay-backdrop-for") === id) return parent;
    return t;
  }
  ids.forEach(function (id) {
    var rec = nodes[id];
    if (rec.type !== "FixedOverlay" && rec.type !== "RelativeOverlay") return;
    var r = overlayRoot(id);
    if (r) r.style.visibility = "hidden";
  });

  // ---- 4) codeOverride 触发器 (click/hover/hoverEnd) ----
  function fireTriggers(nodeId, event) {
    var rec = nodes[nodeId];
    if (!rec || !rec.codeOverride) return;
    var st = state[nodeId] || (state[nodeId] = {});
    var triggers = rec.codeOverride.triggers || [];
    for (var i = 0; i < triggers.length; i++) {
      var t = triggers[i];
      if (t.event === event) {
        var match = evalCondition(st, t);
        var props = match ? t.targetProps : t.elseProps;
        var targetEl = t.targetId ? el(t.targetId) : el(nodeId);
        if (targetEl && props) applyDomProps(targetEl, props, t.transition || "");
        if (props) mergeState(st, props);
      }
    }
    // hoverEnd: 反转 hover 触发器
    if (event === "hoverEnd") {
      for (var j = 0; j < triggers.length; j++) {
        var h = triggers[j];
        if (h.event !== "hover") continue;
        var matched = evalCondition(st, h);
        var reverse = matched ? h.elseProps : h.targetProps;
        var revEl = h.targetId ? el(h.targetId) : el(nodeId);
        if (revEl && reverse) applyDomProps(revEl, reverse, h.transition || "");
      }
    }
  }
  function clickAction(nodeId) {
    var rec = nodes[nodeId];
    if (!rec || !rec.onTap || !rec.onTap.length) return;
    var action = rec.onTap[0];
    if (action.action === "SHOW_OVERLAY" && action.controls && action.controls.overlay) {
      var ov = overlayRoot(action.controls.overlay);
      if (ov) { ov.style.visibility = "visible"; }
    } else if (action.action === "DISMISS_OVERLAY") {
      var ov2 = overlayRoot(nodeId);
      if (ov2) ov2.style.visibility = "hidden";
    }
  }

  // 事件委托: 点击/悬停沿 data-node-id 链向上
  function closestNodeId(target) {
    var n = target;
    while (n && n.getAttribute) {
      var id = n.getAttribute("data-node-id");
      if (id && nodes[id]) return id;
      n = n.parentNode;
    }
    return null;
  }
  document.addEventListener("click", function (ev) {
    var id = closestNodeId(ev.target);
    if (!id) return;
    fireTriggers(id, "click");
    clickAction(id);
  });
  document.addEventListener("mouseover", function (ev) {
    var id = closestNodeId(ev.target);
    if (id) fireTriggers(id, "hover");
  });
  document.addEventListener("mouseout", function (ev) {
    var id = closestNodeId(ev.target);
    if (id) fireTriggers(id, "hoverEnd");
  });

  // ---- 5) scrollIn/scrollOut (IntersectionObserver) ----
  var scrollNodes = ids.filter(function (id) {
    var rec = nodes[id];
    if (!rec || !rec.codeOverride) return false;
    return (rec.codeOverride.triggers || []).some(function (t) {
      return t.event === "scrollIn" || t.event === "scrollOut";
    });
  });
  if (scrollNodes.length && "IntersectionObserver" in window) {
    var io2 = new IntersectionObserver(function (entries) {
      entries.forEach(function (entry) {
        var id = entry.target.getAttribute("data-node-id");
        if (!id || !nodes[id]) return;
        var ev = entry.isIntersecting ? "scrollIn" : "scrollOut";
        var st = state[id] || (state[id] = {});
        st._inView = entry.isIntersecting;
        var rec = nodes[id];
        if (!rec.codeOverride) return;
        var triggers = rec.codeOverride.triggers || [];
        for (var i = 0; i < triggers.length; i++) {
          var t = triggers[i];
          if (t.event !== ev) continue;
          var match = evalCondition(st, t);
          var props = match ? t.targetProps : t.elseProps;
          var targetEl = t.targetId ? el(t.targetId) : el(id);
          if (targetEl && props) applyDomProps(targetEl, props, t.transition || "");
          if (props) mergeState(st, props);
        }
      });
    }, { threshold: 0.05 });
    scrollNodes.forEach(function (id) { var t = el(id); if (t) io2.observe(t); });
  }
})();`;

/** 把导出 HTML 需要的 keyframes 和 hydration 运行时内联进产物。 */
export function hydrationSnippet(data: Record<string, HydrationNode>): string {
  const json = JSON.stringify(data)
    .replace(/</g, "\\u003c")
    .replace(/-->/g, "--\\u003e");
  return `<script type="application/json" id="lf-hydration-data">${json}</script>
<script>${HYDRATION_RUNTIME_JS.replace(/<\//g, "<\\/")}</script>`;
}

/** 把 host 内当前渲染的页面子树导出为 Framer 对齐的静态 HTML + hydration 运行时。 */
export function exportPageHtml(host: HTMLElement, pageName: string, tree: LFNode | null = null): void {
  // 优先按 tree.id 定位真实页面节点 (其自身有明确 width/height);
  // Viewport 容器依赖 flex 父级撑高, 克隆到探针后塌缩为 0x0。
  let source: HTMLElement | null = null;
  if (tree?.id) {
    source = host.querySelector(`[data-node-id="${CSS.escape(tree.id)}"]`) as HTMLElement | null;
  }
  source = source || (host.firstElementChild as HTMLElement | null);
  if (!source) return;
  const clone = source.cloneNode(true) as HTMLElement;

  // 视口平移/缩放 (translate+scale) 是编辑器叠加态, 不能进入导出产物。
  // 若根节点本身带编辑器 transform, 清掉即回到原点 + 1:1。
  const rootTransform = clone.style.transform || "";
  if (rootTransform.includes("translate") && rootTransform.includes("scale")) {
    clone.style.transform = "none";
  }

  // getComputedStyle 对未挂载元素返回空值 → 先把克隆挂进屏幕外探针容器,
  // 计算完样式 (递归内联) 再摘下。aria-hidden 避免干扰可访问性。
  const probe = document.createElement("div");
  probe.setAttribute("aria-hidden", "true");
  probe.style.cssText = "position:fixed;left:-100000px;top:0;pointer-events:none;";
  probe.appendChild(clone);
  document.body.appendChild(probe);
  try {
    inlineStyles(clone);
  } finally {
    probe.remove();
  }
  const fonts = collectFonts(clone);
  const fontLinks = fonts.length
    ? `<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?${fonts.map((f) => `family=${encodeURIComponent(f)}`).join("&")}&display=swap" rel="stylesheet">`
    : "";
  const safeName = pageName.replace(/[^\w\u4e00-\u9fa5-]+/g, "-") || "page";
  const hydration = tree ? hydrationSnippet(collectHydrationData(tree)) : "";
  const html = `<!doctype html>
<html lang="zh">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>${escapeHtml(pageName)}</title>
${fontLinks}
<style>
  html, body { margin: 0; padding: 0; background: #fafafa; }
  .lf-export-frame { background: #ffffff; box-shadow: 0 1px 4px rgba(0,0,0,.08); margin: 0 auto; overflow: hidden; }
  /* Framer 对齐: FixedOverlay 覆盖整个视口 (导出时内联了编辑器视口尺寸, 这里纠正) */
  [data-overlay-backdrop-for] { position: fixed !important; inset: 0 !important; width: 100vw !important; height: 100vh !important; }
  ${ANIM_KEYFRAMES_CSS}
</style>
</head>
<body>
<div class="lf-export-frame">${clone.outerHTML}</div>
${hydration}
</body>
</html>`;
  download(`${safeName}.html`, html, "text/html;charset=utf-8");
}

function escapeHtml(s: string): string {
  return s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
}

// 与 types.ts LFNode/CodeOverride 对齐的类型 (避免循环 import)
type HydrationAnimation = {
  type?: string; duration?: number; delay?: number; easing?: string;
  loop?: boolean; scrollTrigger?: boolean; scrollOffset?: number;
  springTension?: number; springFriction?: number; springMass?: number;
};
type HydrationInteraction = {
  type?: string; value?: number; duration?: number; delay?: number; easing?: string;
  springTension?: number; springFriction?: number; springMass?: number;
};
type HydrationTrigger = {
  event?: string; fieldPath?: string; compare?: string; value?: unknown;
  targetId?: string; targetProps?: Record<string, unknown>;
  elseProps?: Record<string, unknown>; transition?: string;
};
type HydrationNode = {
  type?: string;
  animation?: HydrationAnimation;
  interaction?: HydrationInteraction;
  codeOverride?: { state?: Record<string, unknown>; triggers?: HydrationTrigger[] };
  onTap?: Array<{ action?: string; controls?: { overlay?: string | null } }>;
};
