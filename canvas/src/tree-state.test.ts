import { describe, expect, it } from "vitest";
import type { LFNode, TreeDelta } from "./types";
import {
  applyBreakpoint,
  applyVersionedTreeDelta,
  patchBreakpointOverrides,
  patchTree,
} from "./tree-state";

function node(id: string, children: LFNode[] = []): LFNode {
  return {
    id,
    type: "Frame",
    name: id,
    frame: { x: 0, y: 0, width: 100, height: 100, minWidth: null, maxWidth: null, minHeight: null, maxHeight: null, widthUnit: "px", heightUnit: "px" },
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

describe("patchTree", () => {
  it("preserves every reference when the target does not exist", () => {
    const leaf = node("leaf");
    const root = node("root", [node("branch", [leaf])]);

    const next = patchTree(root, "missing", { name: "Noop" });

    expect(next).toBe(root);
    expect(next.children[0]).toBe(root.children[0]);
    expect(next.children[0].children[0]).toBe(leaf);
  });

  it("copies only the path to the changed node", () => {
    const target = node("target");
    const untouched = node("untouched");
    const branch = node("branch", [target]);
    const root = node("root", [branch, untouched]);

    const next = patchTree(root, "target", { "frame.x": 48 });

    expect(next).not.toBe(root);
    expect(next.children[0]).not.toBe(branch);
    expect(next.children[1]).toBe(untouched);
    expect(next.children[0].children[0].frame.x).toBe(48);
    expect(target.frame.x).toBe(0);
  });
});

describe("applyVersionedTreeDelta", () => {
  function delta(overrides: Partial<TreeDelta> = {}): TreeDelta {
    return {
      baseVersion: 7,
      version: 8,
      upserts: [],
      deletedIds: [],
      ...overrides,
    };
  }

  it("replaces one node while preserving its children and untouched siblings", () => {
    const grandchild = node("grandchild");
    const target = node("target", [grandchild]);
    const untouched = node("untouched");
    const root = node("root", [target, untouched]);
    const incoming = { ...target, name: "Updated", children: [node("serialized-child")] };

    const result = applyVersionedTreeDelta(root, 7, delta({
      upserts: [{
        node: incoming,
        parentId: "root",
        index: 0,
        preserveChildren: true,
      }],
    }));

    expect(result.requiresSnapshot).toBe(false);
    expect(result.version).toBe(8);
    expect(result.root.children[0].name).toBe("Updated");
    expect(result.root.children[0].children[0]).toBe(grandchild);
    expect(result.root.children[1]).toBe(untouched);
  });

  it("inserts and deletes nodes without replacing unrelated branches", () => {
    const branch = node("branch", [node("existing")]);
    const untouched = node("untouched");
    const root = node("root", [branch, untouched]);
    const inserted = node("inserted");

    const afterInsert = applyVersionedTreeDelta(root, 7, delta({
      upserts: [{ node: inserted, parentId: "branch", index: 1 }],
    }));
    const afterDelete = applyVersionedTreeDelta(afterInsert.root, 8, delta({
      baseVersion: 8,
      version: 9,
      deletedIds: ["existing"],
    }));

    expect(afterInsert.root.children[0].children.map((child) => child.id)).toEqual(["existing", "inserted"]);
    expect(afterInsert.root.children[1]).toBe(untouched);
    expect(afterDelete.root.children[0].children.map((child) => child.id)).toEqual(["inserted"]);
    expect(afterDelete.root.children[1]).toBe(untouched);
  });

  it("requests a snapshot when a delta was missed or insertion metadata is invalid", () => {
    const root = node("root", [node("child")]);
    const stale = applyVersionedTreeDelta(root, 6, delta());
    const invalid = applyVersionedTreeDelta(root, 7, delta({
      upserts: [{ node: node("new"), parentId: "missing-parent", index: 0 }],
    }));

    expect(stale.requiresSnapshot).toBe(true);
    expect(stale.root).toBe(root);
    expect(invalid.requiresSnapshot).toBe(true);
    expect(invalid.root).toBe(root);
  });
});

describe("applyBreakpoint", () => {
  it("sets the artboard width and applies sparse node overrides", () => {
    const child = node("hero");
    const root = node("root", [child]);
    const next = applyBreakpoint(root, [{
      id: "mobile",
      name: "Mobile",
      width: 390,
      unit: "px",
      overrides: { hero: { "frame.width": 358, "layout.direction": "vertical" } },
    }], "mobile");

    expect(next.frame.width).toBe(390);
    expect(next.children[0].frame.width).toBe(358);
    expect(next.children[0].layout.direction).toBe("vertical");
    expect(root.frame.width).toBe(100);
    expect(child.frame.width).toBe(100);
  });

  it("recomposes nested section content without mutating the desktop tree", () => {
    const image = node("hero-image");
    const copy = node("hero-copy");
    const row = node("hero-row", [copy, image]);
    row.layout.direction = "horizontal";
    const root = node("root", [node("hero", [row])]);

    const next = applyBreakpoint(root, [{
      id: "mobile",
      name: "Mobile",
      width: 390,
      unit: "px",
      overrides: {
        "hero-row": { "layout.direction": "vertical", "layout.gap": 24 },
        "hero-copy": { "frame.width": 358, "frame.widthUnit": "px" },
        "hero-image": { "frame.width": 100, "frame.widthUnit": "fill", "frame.height": 320 },
      },
    }], "mobile");

    const mobileRow = next.children[0].children[0];
    expect(mobileRow.layout.direction).toBe("vertical");
    expect(mobileRow.children[0].frame.width).toBe(358);
    expect(mobileRow.children[1].frame.widthUnit).toBe("fill");
    expect(row.layout.direction).toBe("horizontal");
    expect(image.frame.widthUnit).toBe("px");
  });
});

describe("patchBreakpointOverrides", () => {
  it("updates only the selected breakpoint and node", () => {
    const desktop = { id: "desktop", name: "Desktop", width: 1440, unit: "px", overrides: {} };
    const mobile = { id: "mobile", name: "Mobile", width: 390, unit: "px", overrides: { hero: { "layout.gap": 16 } } };
    const next = patchBreakpointOverrides([desktop, mobile], "mobile", "hero", { "layout.gap": 24 });

    expect(next[0]).toBe(desktop);
    expect(next[1]).not.toBe(mobile);
    expect(next[1].overrides?.hero["layout.gap"]).toBe(24);
  });

  it("removes null overrides so the base value becomes effective", () => {
    const mobile = { id: "mobile", name: "Mobile", width: 390, unit: "px", overrides: { hero: { "layout.gap": 16 } } };
    const next = patchBreakpointOverrides([mobile], "mobile", "hero", { "layout.gap": null });

    expect(next[0].overrides).toEqual({});
  });
});
