import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { Inspector } from "./Inspector";
import { Layers } from "./Layers";
import { NodeView, nodeStyle } from "./renderer";
import type { CMSCollection, LFNode, NodeType } from "./types";

function node(id: string, type: NodeType = "Frame", children: LFNode[] = []): LFNode {
  return {
    id,
    type,
    name: id,
    frame: { x: 0, y: 0, width: 320, height: 180, minWidth: null, maxWidth: null, minHeight: null, maxHeight: null, widthUnit: "px", heightUnit: "px" },
    layout: { direction: "none", gap: 0, padding: { top: 0, right: 0, bottom: 0, left: 0 }, margin: { top: 0, right: 0, bottom: 0, left: 0 }, align: "start", justify: "start", wrap: false, position: "relative", aspectRatio: null, scrollBehavior: "none", fonts: [], gridColumns: 0, gridRowGap: 0, gridColumnGap: 0, gridItemSpan: 1 },
    style: { fills: [], fillOpacity: 1, borderColor: null, borderWidth: 0, borderSides: { top: null, right: null, bottom: null, left: null }, borderWidths: { tl: 0, tr: 0, br: 0, bl: 0 }, borderRadius: 0, corners: { tl: 0, tr: 0, br: 0, bl: 0 }, opacity: 1, shadow: null, shadows: [], textShadow: null, backdropBlur: 0, layerBlur: 0, blendMode: "normal", zIndex: 0, clipPath: null, cursor: null, text: null, overflow: "visible", overflowX: null, overflowY: null, filters: { blur: 0, brightness: 100, contrast: 100, grayscale: 0, hueRotate: 0, invert: 0, saturate: 100, sepia: 0 }, borderStyles: { top: "solid", right: "solid", bottom: "solid", left: "solid" }, transform3D: { rotateX: 0, rotateY: 0, rotateZ: 0, perspective: 0, translateZ: 0 } },
    constraints: { grow: false, stretch: false },
    content: "",
    visible: true,
    src: null,
    objectFit: "cover",
    objectPosition: "50% 50%",
    componentId: null,
    componentOverrides: {},
    variant: "default",
    variants: [],
    animation: null,
    interaction: null,
    codeOverride: null,
    fontVariationSettings: {},
    children,
  };
}

function textNode(id: string, content: string): LFNode {
  const result = node(id, "Text");
  result.content = content;
  result.style.text = {
    fontFamily: "system-ui",
    fontSize: 16,
    fontWeight: 400,
    lineHeight: 1.4,
    letterSpacing: 0,
    color: "#171918",
    textAlign: "left",
    textStroke: null,
    textStrokeWidth: 0,
    textDecoration: "none",
    textDecorationColor: null,
    textDecorationStyle: "solid",
    textDecorationThickness: null,
    textTransform: "none",
  };
  return result;
}

describe("NodeView tree rendering", () => {
  it("uses absolute positioning for free-layout nodes with the default relative position", () => {
    const child = node("free-child");
    child.frame.x = 120;
    child.frame.y = 80;

    const style = nodeStyle(child, false);

    expect(style.position).toBe("absolute");
    expect(style.left).toBe(120);
    expect(style.top).toBe(80);
  });

  it("preserves explicit positioned modes while keeping flex items in flow by default", () => {
    const flexChild = node("flex-child");
    expect(nodeStyle(flexChild, true).position).toBe("relative");

    for (const position of ["absolute", "fixed", "sticky"] as const) {
      flexChild.layout.position = position;
      expect(nodeStyle(flexChild, true).position).toBe(position);
      expect(nodeStyle(flexChild, false).position).toBe(position);
    }
  });

  it("renders nested descendants and image sources", () => {
    const image = node("story-image", "Image");
    image.src = "https://images.example.com/city-bike.jpg";
    const root = node("page", "Frame", [
      node("story", "Stack", [textNode("story-title", "Built for the city."), image]),
    ]);

    const markup = renderToStaticMarkup(<NodeView node={root} />);

    expect(markup).toContain('data-node-id="story-title"');
    expect(markup).toContain("Built for the city.");
    expect(markup).toContain('src="https://images.example.com/city-bike.jpg"');
  });

  it("prioritizes named hero media while keeping supporting images lazy", () => {
    const hero = node("hero", "Stack", [node("hero-image", "Image")]);
    hero.children[0].src = "https://images.example.com/hero.jpg";
    const supporting = node("detail", "Stack", [node("detail-image", "Image")]);
    supporting.children[0].src = "https://images.example.com/detail.jpg";
    const markup = renderToStaticMarkup(<NodeView node={node("page", "Frame", [hero, supporting])} />);

    expect(markup).toContain('data-node-id="hero-image"');
    expect(markup).toContain('loading="eager"');
    expect(markup).toContain('fetchpriority="high"');
    expect(markup).toContain('data-node-id="detail-image"');
    expect(markup).toContain('loading="lazy"');
  });

  it("renders component child overrides from the effective tree", () => {
    const label = textNode("label", "Original label");
    const component = node("button", "Component", [label]);
    component.componentOverrides = { label: { content: "Configured label" } };

    const markup = renderToStaticMarkup(<NodeView node={component} />);

    expect(markup).toContain("Configured label");
    expect(markup).not.toContain("Original label");
  });

  it("renders component overrides for nested descendants", () => {
    const label = textNode("nested-label", "Original nested label");
    const component = node("card", "Component", [node("card-body", "Stack", [label])]);
    component.componentOverrides = { "nested-label": { content: "Configured nested label" } };

    const markup = renderToStaticMarkup(<NodeView node={component} />);

    expect(markup).toContain("Configured nested label");
    expect(markup).not.toContain("Original nested label");
  });

  it("renders shape, video, embed, and link primitives", () => {
    const shape = node("accent", "Shape");
    shape.shape = "ellipse";
    shape.style.fills = [{ color: "#ff0055", opacity: 1 }];

    const video = node("reel", "Video");
    video.src = "https://cdn.example.com/reel.mp4";
    video.poster = "https://cdn.example.com/poster.jpg";
    video.controls = true;
    video.autoplay = true;
    video.loop = true;
    video.muted = true;
    video.playsInline = true;

    const embed = node("map", "Embed");
    embed.src = "https://example.com/map";

    const link = node("cta", "Link", [textNode("cta-label", "View work")]);
    link.href = "/work";
    link.target = "_blank";

    const markup = renderToStaticMarkup(<NodeView node={node("page", "Frame", [shape, video, embed, link])} />);

    expect(markup).toContain('data-node-type="Shape"');
    expect(markup).toContain("clip-path:ellipse(50% 50% at 50% 50%)");
    expect(markup).toContain('<video src="https://cdn.example.com/reel.mp4"');
    expect(markup).toContain('poster="https://cdn.example.com/poster.jpg"');
    expect(markup).toContain('controls=""');
    expect(markup).toContain('autoplay=""');
    expect(markup).toContain('loop=""');
    expect(markup).toContain('muted=""');
    expect(markup).toContain('playsinline=""');
    expect(markup).toContain('preload="auto"');
    expect(markup).toContain('draggable="false"');
    expect(markup).toContain('<iframe src="https://example.com/map"');
    expect(markup).toContain('sandbox="allow-scripts allow-same-origin allow-forms allow-popups allow-presentation"');
    expect(markup).toContain('referrerPolicy="no-referrer"');
    expect(markup).toContain('pointer-events:none');
    expect(markup).toContain('<a data-node-id="cta"');
    expect(markup).toContain('href="/work"');
    expect(markup).toContain('target="_blank"');
    expect(markup).toContain('rel="noopener noreferrer"');
    expect(markup).toContain('draggable="false"');
  });

  it("renders every shape geometry and lets an explicit clip path win", () => {
    const rectangle = node("rectangle", "Shape");
    rectangle.shape = "rectangle";
    const triangle = node("triangle", "Shape");
    triangle.shape = "triangle";
    const line = node("line", "Shape");
    line.shape = "line";
    const custom = node("custom", "Shape");
    custom.shape = "ellipse";
    custom.style.clipPath = "circle(42% at 50% 50%)";

    const markup = renderToStaticMarkup(
      <NodeView node={node("page", "Frame", [rectangle, triangle, line, custom])} />,
    );

    expect(markup.match(/data-node-id="rectangle"[^>]+clip-path/g)).toBeNull();
    expect(markup).toContain("clip-path:polygon(50% 0%, 100% 100%, 0% 100%)");
    expect(markup).toContain("clip-path:polygon(0% 45%, 100% 45%, 100% 55%, 0% 55%)");
    expect(markup).toContain("clip-path:circle(42% at 50% 50%)");
  });

  it("exposes the four semantic node types in Layers and Inspector", () => {
    const shape = node("shape", "Shape");
    const video = node("video", "Video");
    const embed = node("embed", "Embed");
    const link = node("link", "Link");
    const layers = renderToStaticMarkup(
      <Layers
        root={node("page", "Frame", [shape, video, embed, link])}
        selectedId={null}
        onSelect={() => undefined}
      />,
    );

    expect(layers).toContain("shape");
    expect(layers).toContain("video");
    expect(layers).toContain("embed");
    expect(layers).toContain("link");

    const inspector = (selected: LFNode) => renderToStaticMarkup(
      <Inspector node={selected} onUpdate={() => undefined} />,
    );
    expect(inspector(video)).toContain("行内播放");
    expect(inspector(video)).toContain("封面地址");
    expect(inspector(embed)).toContain("嵌入地址");
    expect(inspector(link)).toContain("父窗口");
    expect(inspector(shape)).toContain("三角形");
  });

  it("renders inline icon SVG as an encoded image instead of injected HTML", () => {
    const icon = node("safe-icon", "Icon");
    icon.src = '<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script><path d="M0 0h8v8z"/></svg>';

    const markup = renderToStaticMarkup(<NodeView node={icon} />);

    expect(markup).toContain("data:image/svg+xml;charset=utf-8,");
    expect(markup).toContain("%3Cscript%3Ealert(1)%3C%2Fscript%3E");
    expect(markup).not.toContain("<script>");
    expect(markup).toContain('draggable="false"');
  });

  it("renders semantic htmlTag and link traits on ordinary visual nodes", () => {
    const section = node("pricing-section", "Frame", [textNode("heading", "Plans")]);
    section.htmlTag = "section";
    section.semanticRole = "region";
    section.ariaLabel = "Pricing plans";

    const text = textNode("semantic-heading", "Move with intent");
    text.htmlTag = "h1";

    const linkFrame = node("pricing-link", "Frame", [textNode("link-label", "See pricing")]);
    linkFrame.href = "/pricing";
    linkFrame.target = "_blank";

    const markup = renderToStaticMarkup(<NodeView node={node("page", "Frame", [section, text, linkFrame])} />);

    expect(markup).toContain('<section data-node-id="pricing-section"');
    expect(markup).toContain('role="region"');
    expect(markup).toContain('aria-label="Pricing plans"');
    expect(markup).toContain('<h1 data-node-id="semantic-heading"');
    expect(markup).toContain('<a data-node-id="pricing-link"');
    expect(markup).toContain('href="/pricing"');
    expect(markup).toContain('rel="noopener noreferrer"');
  });

  it("renders native form controls and wires the declared submit instance", () => {
    const email = node("email", "FormPlainTextInput");
    email.formInputName = "email";
    email.formTextInputType = "email";
    email.formInputRequired = true;
    email.formInputPlaceholder = "you@example.com";
    const message = node("message", "FormTextArea");
    message.formInputName = "message";
    const select = node("topic", "FormSelect");
    select.formInputName = "topic";
    select.formInputOptions = ["Sales", "Support"];
    const submit = node("submit", "ComponentInstance", [textNode("submit-label", "Send")]);
    const form = node("contact", "Frame", [email, message, select, submit]);
    form.htmlTag = "form";
    form.formSubmitButtonId = "submit";

    const markup = renderToStaticMarkup(<NodeView node={form} />);

    expect(markup).toContain('<form data-node-id="contact"');
    expect(markup).toContain('type="email"');
    expect(markup).toContain('name="email"');
    expect(markup).toContain('required=""');
    expect(markup).toContain('placeholder="you@example.com"');
    expect(markup).toContain('<textarea data-node-id="message"');
    expect(markup).toContain('<select data-node-id="topic"');
    expect(markup).toContain('<option value="Sales">Sales</option>');
    expect(markup).toContain('<button data-node-id="submit"');
    expect(markup).toContain('type="submit"');
  });

  it("renders fixed overlay backdrops and Framer-style image focus fields", () => {
    const image = node("product", "Image");
    image.src = "https://images.example.com/product.jpg";
    image.fillImagePositionX = "right";
    image.fillImagePositionY = "35%";
    const overlay = node("modal", "FixedOverlay", [image]);
    overlay.backdrop = {
      fill: "rgba(0,0,0,0.72)",
      dismissible: true,
      blockScroll: false,
      enter: "",
      exit: "",
    };

    const markup = renderToStaticMarkup(<NodeView node={overlay} />);

    expect(markup).toContain('data-overlay-backdrop-for="modal"');
    expect(markup).toContain("background:rgba(0,0,0,0.72)");
    expect(markup).toContain("object-position:right 35%");
  });

  it("renders a branded media placeholder instead of an empty box when an Image has no source", () => {
    const image = node("city-lane", "Image");
    image.name = "Cycle lane at dusk";
    image.style.fills = [{ color: "#E56555", opacity: 1, gradient: null }];

    const markup = renderToStaticMarkup(<NodeView node={image} />);

    expect(markup).toContain('data-media-placeholder="missing"');
    expect(markup).toContain("Cycle lane at dusk");
    expect(markup).toContain("#E56555");
    expect(markup).not.toContain("<img");
  });

  it("prefers alt text and a neutral surface for an unfilled placeholder", () => {
    const image = node("hero-shot", "Image");
    image.name = "hero-shot";
    image.altText = "Rider crossing a bridge at sunrise";

    const markup = renderToStaticMarkup(<NodeView node={image} />);

    expect(markup).toContain("Rider crossing a bridge at sunrise");
    expect(markup).toContain("#191B1F");
  });

  it("repeats a CMS template and resolves bound rich text and image variables", () => {
    const title = textNode("card-title", "var(--variable-title)");
    title.type = "RichText";
    const image = node("card-image", "Image");
    image.src = "var(--variable-cover)";
    const template = node("card-template", "Frame", [title, image]);
    const list = node("articles", "Frame", [template]);
    list.collectionList = {
      collection: "Articles",
      repeatedDescendantId: "card-template",
      limit: 2,
    };
    const collections: CMSCollection[] = [{
      id: "articles-collection",
      name: "Articles",
      variables: [
        { id: "title", name: "Title", type: "richtext" },
        { id: "cover", name: "Cover", type: "image" },
      ],
      items: [
        { id: "item-a", slug: "a", values: { title: [{ text: "First story" }], cover: "https://images.example.com/a.jpg" } },
        { id: "item-b", slug: "b", values: { title: "Second story", cover: "https://images.example.com/b.jpg" } },
      ],
    }];

    const markup = renderToStaticMarkup(<NodeView node={list} collections={collections} />);

    expect(markup).toContain("First story");
    expect(markup).toContain("Second story");
    expect(markup).toContain('src="https://images.example.com/a.jpg"');
    expect(markup).toContain('src="https://images.example.com/b.jpg"');
    expect(markup).not.toContain("var(--variable-");
    expect(markup).toContain('data-node-id="item-acard-template"');
  });

  it("renders href-bearing buttons as <button> without browser link styles", () => {
    // 回归: 模型给按钮设 href 时, 渲染器曾强制转成 <a> → 蓝色 + 下划线
    const btn = node("cta", "Frame");
    btn.href = "#start";
    btn.htmlTag = "button";
    btn.layout.direction = "none";
    btn.style.fills = [{ color: "#5B3FD1", opacity: 1 }];

    const markup = renderToStaticMarkup(<NodeView node={btn} />);

    expect(markup).toMatch(/<button\b/);
    expect(markup).not.toContain('<a ');
    // formReset: 无下划线/默认边框/padding/字体污染
    expect(markup).toContain("text-decoration:none");
    expect(markup).toContain("border:0");
    expect(markup).toContain("appearance:none");
  });

  it("renders plain href Text as <a> with the link target", () => {
    const link = textNode("nav-link", "产品能力");
    link.href = "#product";

    const markup = renderToStaticMarkup(<NodeView node={link} />);

    expect(markup).toMatch(/<a\s[^>]*href="#product"/);
    // textDecoration none 的数据不得把 formReset 的下划线清除逻辑冲掉
    expect(markup).toContain("text-decoration:none");
  });

  it("keeps an explicit text-decoration: underline when the model asks for it", () => {
    const link = textNode("deco-link", "文档");
    link.href = "#docs";
    link.style.text!.textDecoration = "underline";

    const markup = renderToStaticMarkup(<NodeView node={link} />);

    expect(markup).toContain("text-decoration:underline");
  });
});

describe("animation scrollTrigger", () => {
  it("renders scrollTrigger animations initially paused (等待 IO 进入视口)", () => {
    const n = node("reveal");
    n.animation = {
      type: "fade", duration: 0.8, delay: 0, easing: "ease",
      springTension: 170, springFriction: 26, springMass: 1,
      loop: false, scrollTrigger: true, scrollOffset: 100,
    };
    const markup = renderToStaticMarkup(<NodeView node={n} />);
    expect(markup).toContain("animation-play-state:paused");
    expect(markup).toContain("animation-name:lf-fade-in");
  });

  it("renders non-scrollTrigger animations running (默认立即播放)", () => {
    const n = node("instant");
    n.animation = {
      type: "slide", duration: 0.6, delay: 0, easing: "spring",
      springTension: 170, springFriction: 26, springMass: 1,
      loop: false, scrollTrigger: false, scrollOffset: 0,
    };
    const markup = renderToStaticMarkup(<NodeView node={n} />);
    expect(markup).toContain("animation-name:lf-slide-in");
    expect(markup).not.toContain("animation-play-state:paused");
  });
});
