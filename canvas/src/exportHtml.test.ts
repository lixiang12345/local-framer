import { describe, expect, it } from "vitest";
import { kebabCase } from "./exportHtml";

// 回归: getPropertyValue 只接受连字符形式, 驼峰属性名直传会静默失效,
// 导致导出的 HTML 丢失 flex-direction/justify-content/z-index 等关键样式。
describe("kebabCase", () => {
  it("converts camelCase to kebab-case", () => {
    expect(kebabCase("justifyContent")).toBe("justify-content");
    expect(kebabCase("flexDirection")).toBe("flex-direction");
    expect(kebabCase("alignItems")).toBe("align-items");
    expect(kebabCase("backgroundColor")).toBe("background-color");
    expect(kebabCase("zIndex")).toBe("z-index");
    expect(kebabCase("whiteSpace")).toBe("white-space");
    expect(kebabCase("borderTopLeftRadius")).toBe("border-top-left-radius");
    expect(kebabCase("mixBlendMode")).toBe("mix-blend-mode");
    expect(kebabCase("gridTemplateColumns")).toBe("grid-template-columns");
  });

  it("leaves already-kebab names unchanged", () => {
    expect(kebabCase("display")).toBe("display");
    expect(kebabCase("font-size")).toBe("font-size");
    expect(kebabCase("background-color")).toBe("background-color");
  });

  it("covers every camelCase prop that browsers only accept in kebab form", () => {
    const camelCased = [
      "flexDirection", "flexWrap", "justifyContent", "alignItems", "alignContent",
      "alignSelf", "rowGap", "columnGap", "gridTemplateColumns", "gridAutoFlow",
      "gridAutoRows", "boxSizing", "backgroundImage", "backgroundSize",
      "backgroundPosition", "backgroundRepeat", "backgroundClip", "backdropFilter",
      "whiteSpace", "wordBreak", "transformOrigin", "mixBlendMode", "zIndex",
    ];
    for (const prop of camelCased) {
      expect(kebabCase(prop)).not.toBe(prop);
      expect(kebabCase(prop)).toMatch(/^[a-z][a-z-]*$/);
    }
  });
});

// P4: Framer 对齐产物 — hydration 数据收集 + 运行时注入
import { collectHydrationData, hydrationSnippet, ANIM_KEYFRAMES_CSS } from "./exportHtml";

function fakeNode(id: string, over: Record<string, unknown> = {}, children: any[] = []): any {
  return {
    id, type: "Frame", name: id,
    animation: null, interaction: null, codeOverride: null, onTap: null,
    ...over, children,
  };
}

describe("collectHydrationData", () => {
  it("收集动画/交互/codeOverride/onTap 语义", () => {
    const root = fakeNode("root", {}, [
      fakeNode("a", { animation: { type: "fade", duration: 0.4 } }),
      fakeNode("b", { interaction: { type: "scale", value: 1.1 } }),
      fakeNode("c", { codeOverride: { state: { active: false }, triggers: [{ event: "click", targetProps: { "style.fill": "#fff" } }] } }),
      fakeNode("d", { onTap: [{ action: "SHOW_OVERLAY", controls: { overlay: "ov1" } }] }),
    ]);
    const data = collectHydrationData(root);
    expect(data.a.animation?.type).toBe("fade");
    expect(data.b.interaction?.type).toBe("scale");
    expect(data.c.codeOverride?.triggers?.[0].event).toBe("click");
    expect(data.d.onTap?.[0].action).toBe("SHOW_OVERLAY");
  });

  it("无交互字段的普通节点不进数据", () => {
    const root = fakeNode("root", {}, [fakeNode("plain")]);
    const data = collectHydrationData(root);
    expect(data.root).toBeUndefined();
    expect(data.plain).toBeUndefined();
  });

  it("overlay 节点即使无交互也记录 type (运行时需初始隐藏)", () => {
    const root = fakeNode("root", {}, [
      fakeNode("ov1", { type: "FixedOverlay" }),
      fakeNode("ov2", { type: "RelativeOverlay" }),
    ]);
    const data = collectHydrationData(root);
    expect(data.ov1.type).toBe("FixedOverlay");
    expect(data.ov2.type).toBe("RelativeOverlay");
  });
});

describe("hydrationSnippet", () => {
  it("注入 JSON 数据 + 运行时脚本, 且不破坏 HTML 解析", () => {
    const data = { a: { animation: { type: "fade" } } };
    const snippet = hydrationSnippet(data);
    expect(snippet).toContain("lf-hydration-data");
    expect(snippet).toContain("</script>");
    expect(snippet).not.toContain("</script></script>");
    // JSON 中的 < 被转义, 不出现裸 </script>
    expect(snippet).not.toContain('"</script>');
  });

  it("运行时包含事件委托与 WAAPI 动画能力", () => {
    const snippet = hydrationSnippet({});
    expect(snippet).toContain("addEventListener(\"click\"");
    expect(snippet).toContain("IntersectionObserver");
    expect(snippet).toContain(".animate(");
    expect(snippet).toContain("closestNodeId");
  });
});

describe("ANIM_KEYFRAMES_CSS", () => {
  it("内联全部入场/循环 keyframes", () => {
    for (const name of ["lf-fade-in", "lf-slide-in", "lf-scale-in", "lf-rotate-in",
      "lf-fade-in-loop", "lf-slide-in-loop", "lf-scale-in-loop", "lf-rotate-in-loop"]) {
      expect(ANIM_KEYFRAMES_CSS).toContain(`@keyframes ${name}`);
    }
  });
});
