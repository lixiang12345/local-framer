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
