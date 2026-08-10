import { describe, expect, it } from "vitest";
import { shouldStartPan } from "./Viewport";

describe("shouldStartPan", () => {
  it("starts a pan from a blank canvas with the primary button", () => {
    expect(shouldStartPan(0, false, true)).toBe(true);
  });

  it("does not steal a primary-button drag from a node or resize handle", () => {
    expect(shouldStartPan(0, false, false)).toBe(false);
  });

  it("treats the root artboard surface as pannable background", () => {
    expect(shouldStartPan(0, false, true)).toBe(true);
  });

  it("keeps space, middle-button, and right-button panning available", () => {
    expect(shouldStartPan(0, true, false)).toBe(true);
    expect(shouldStartPan(1, false, false)).toBe(true);
    expect(shouldStartPan(2, false, false)).toBe(true);
  });
});
