// capture.ts — 把画布 DOM 序列化为 JPEG data URL (给 Agent 的多模态反馈)。
//
// 原理: 把目标节点子树克隆 → 内嵌到 SVG <foreignObject> → 用 <img> 栅格化到
// canvas → 输出 JPEG。renderer.tsx 用内联样式渲染,所以 outerHTML 自带全部样式,
// 无需收集 CSS。字体通过内联 @font-face (base64) 保证 fidelity。
//
// 已知限制: 外部图片需 CORS 才能渲染;<iframe> (Embed 节点) 在 SVG 中不渲染,
// 会被替换为占位块;交互/动效在截图里静态化 (animation/transition 关闭)。

/** 收集所有 @font-face 规则,把 url() 资源内联为 base64 (Google Fonts 允许跨域)。 */
async function collectFontFaces(): Promise<string> {
  const seen = new Set<string>();
  const rules: CSSFontFaceRule[] = [];
  for (const sheet of Array.from(document.styleSheets)) {
    try {
      for (const rule of Array.from(sheet.cssRules)) {
        if (rule instanceof CSSFontFaceRule) {
          const css = rule.cssText;
          if (/url\(/.test(css) && !seen.has(css)) {
            seen.add(css);
            rules.push(rule);
          }
        }
      }
    } catch {
      /* 跨域样式表:跳过 */
    }
  }
  const parts: string[] = [];
  for (const rule of rules) {
    let css = rule.cssText;
    const urls = [...css.matchAll(/url\((["']?)([^"')]+)\1\)/g)];
    for (const match of urls) {
      const url = match[2];
      if (/^data:/.test(url)) continue;
      try {
        const res = await fetch(url);
        if (!res.ok) continue;
        const buffer = await res.arrayBuffer();
        const b64 = await arrayBufferToBase64(buffer);
        const mime = res.headers.get("content-type") || "font/woff2";
        css = css.replace(match[0], `url(data:${mime};base64,${b64})`);
      } catch {
        /* 保留原始 url */
      }
    }
    if (css.length < 200_000) parts.push(css);
  }
  return parts.join("\n");
}

function arrayBufferToBase64(buffer: ArrayBuffer): Promise<string> {
  return new Promise((resolve, reject) => {
    const bytes = new Uint8Array(buffer);
    const chunks: string[] = [];
    const chunkSize = 0x8000;
    for (let i = 0; i < bytes.length; i += chunkSize) {
      chunks.push(String.fromCharCode(...bytes.subarray(i, i + chunkSize)));
    }
    resolve(btoa(chunks.join("")));
  });
}

/** 清理克隆子树里不适合 SVG foreignObject 渲染的部分。 */
function stripCaptureUnsafe(root: HTMLElement): void {
  const walk = (el: HTMLElement) => {
    const style = el.style;
    if (style.getPropertyValue("content-visibility")) {
      style.removeProperty("content-visibility");
      style.removeProperty("contain-intrinsic-size");
    }
    if (el.tagName === "IFRAME") {
      const placeholder = document.createElement("div");
      placeholder.style.width = "100%";
      placeholder.style.height = "100%";
      placeholder.style.background = "#e5e7eb";
      placeholder.style.display = "block";
      el.replaceWith(placeholder);
      return;
    }
    if (el.hasAttribute("loading")) el.removeAttribute("loading");
    for (const child of Array.from(el.children)) {
      if (child instanceof HTMLElement) walk(child);
    }
  };
  walk(root);
}

function loadImage(url: string): Promise<HTMLImageElement> {
  return new Promise((resolve, reject) => {
    const img = new Image();
    img.onload = () => resolve(img);
    img.onerror = () => reject(new Error("image decode failed"));
    img.src = url;
  });
}

/**
 * 截取容器内指定节点 (或整个根) 的渲染,输出 JPEG data URL。
 * @returns { dataUrl, width, height } — 保持宽高比缩放到 maxWidth 以内。
 */
export async function captureNodeToDataUrl(
  container: HTMLElement,
  nodeId: string | null,
  maxWidth = 1280,
): Promise<{ dataUrl: string; width: number; height: number }> {
  await document.fonts.ready;
  const escaped = nodeId ? CSS.escape(nodeId) : "";
  const el = escaped
    ? container.querySelector<HTMLElement>(`[data-node-id="${escaped}"]`)
    : container.querySelector<HTMLElement>("[data-node-id]");
  const target = el ?? container;
  const width = Math.max(1, target.offsetWidth);
  const height = Math.max(1, target.offsetHeight);

  const clone = target.cloneNode(true) as HTMLElement;
  stripCaptureUnsafe(clone);
  const html = clone.outerHTML;
  const fontCss = await collectFontFaces();

  const svg =
    `<svg xmlns="http://www.w3.org/2000/svg" width="${width}" height="${height}">` +
    `<style>${fontCss}*{animation:none!important;transition:none!important;}` +
    `html,body{margin:0;padding:0;}</style>` +
    `<foreignObject width="100%" height="100%">` +
    `<div xmlns="http://www.w3.org/1999/xhtml" style="width:${width}px;height:${height}px">${html}</div>` +
    `</foreignObject></svg>`;

  const blob = new Blob([svg], { type: "image/svg+xml;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  try {
    const img = await loadImage(url);
    const scale = Math.min(1, maxWidth / Math.max(1, img.naturalWidth));
    const outWidth = Math.max(1, Math.round(img.naturalWidth * scale));
    const outHeight = Math.max(1, Math.round(img.naturalHeight * scale));
    const canvas = document.createElement("canvas");
    canvas.width = outWidth;
    canvas.height = outHeight;
    const ctx = canvas.getContext("2d");
    if (!ctx) throw new Error("canvas 2d context unavailable");
    ctx.fillStyle = "#ffffff";
    ctx.fillRect(0, 0, outWidth, outHeight);
    ctx.drawImage(img, 0, 0, outWidth, outHeight);
    return { dataUrl: canvas.toDataURL("image/jpeg", 0.82), width: outWidth, height: outHeight };
  } finally {
    URL.revokeObjectURL(url);
  }
}
