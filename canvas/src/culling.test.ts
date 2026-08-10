import { describe, expect, it } from "vitest";
import { buildWorldRectCache, isVisible } from "./culling";

const constraints = { grow: false, stretch: false };
const padding = { top: 20, right: 20, bottom: 20, left: 20 };

describe("world bounds", () => {
  it("accumulates auto-layout slots and nested local offsets", () => {
    const tree = {
      id: "root",
      frame: { x: 10, y: 12, width: 400, height: 400 },
      layout: { direction: "vertical", gap: 10, padding, align: "start", justify: "start" },
      constraints,
      children: [
        {
          id: "first",
          frame: { x: 0, y: 0, width: 100, height: 50 },
          layout: { direction: "none", gap: 0, padding, align: "start", justify: "start" },
          constraints,
          children: [],
        },
        {
          id: "second",
          frame: { x: 3, y: 5, width: 120, height: 80 },
          layout: { direction: "none", gap: 0, padding, align: "start", justify: "start" },
          constraints,
          children: [
            {
              id: "grandchild",
              frame: { x: 7, y: 11, width: 20, height: 20 },
              layout: { direction: "none", gap: 0, padding, align: "start", justify: "start" },
              constraints,
              children: [],
            },
          ],
        },
      ],
    };

    const frames = buildWorldRectCache(tree);

    expect(frames.get("first")).toEqual({ x: 30, y: 32, width: 100, height: 50 });
    expect(frames.get("second")).toEqual({ x: 33, y: 97, width: 120, height: 80 });
    expect(frames.get("grandchild")).toEqual({ x: 40, y: 108, width: 20, height: 20 });
  });

  it("does not exempt large offscreen frames from culling", () => {
    expect(isVisible({ x: 5000, y: 5000, width: 1440, height: 900 }, { x: 0, y: 0, w: 800, h: 600 })).toBe(false);
  });
});
