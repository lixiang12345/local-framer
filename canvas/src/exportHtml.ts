// P3: 静态 HTML 导出 — 把画布当前渲染的 DOM 捕获为自包含的静态 HTML 文件。
// 思路: 克隆已渲染的 DOM 子树, 用 getComputedStyle 把关键样式内联到每个元素,
// 产出无 JS 依赖、可离线打开的单个 HTML 文件 (真实渲染保真)。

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
  "visibility", "cursor",
];

function inlineStyles(el: HTMLElement): void {
  const cs = window.getComputedStyle(el);
  const decl = STYLE_PROPS
    .map((p) => `${kebabCase(p)}:${cs.getPropertyValue(kebabCase(p))}`)
    .filter((d) => d.endsWith(":") === false)
    .join(";");
  el.setAttribute("style", decl);
  // 清掉 React/调试痕迹
  el.removeAttribute("class");
  for (const attr of Array.from(el.attributes)) {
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

/** 把 host 内当前渲染的页面子树导出为静态 HTML 并下载。 */
export function exportPageHtml(host: HTMLElement, pageName: string): void {
  const source = host.firstElementChild as HTMLElement | null;
  if (!source) return;
  const clone = source.cloneNode(true) as HTMLElement;

  // 视口平移/缩放 (translate+scale) 是编辑器叠加态, 不能进入导出产物。
  // 画布 content 容器是导出的直接子元素, 清掉它的 transform 即回到原点 + 1:1。
  const contentRoot = clone.firstElementChild as HTMLElement | null;
  const contentTransform = contentRoot ? contentRoot.style.transform || "" : "";
  if (contentTransform.includes("translate") && contentTransform.includes("scale")) {
    contentRoot!.style.transform = "none";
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
</style>
</head>
<body>
<div class="lf-export-frame">${clone.outerHTML}</div>
</body>
</html>`;
  download(`${safeName}.html`, html, "text/html;charset=utf-8");
}

function escapeHtml(s: string): string {
  return s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
}
