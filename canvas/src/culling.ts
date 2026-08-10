// World-coordinate geometry helpers. Rendering uses native content-visibility;
// the cache below is built only when a drag starts for snap hit-testing.

export interface ViewRect {
  x: number; // world coords, left edge
  y: number; // world coords, top edge
  w: number; // world coords, width
  h: number; // world coords, height
}

export interface ViewState {
  x: number;   // pan offset X (screen pixels)
  y: number;   // pan offset Y (screen pixels)
  scale: number;
}

export interface NodeFrame {
  x: number;
  y: number;
  width: number;
  height: number;
}

interface LayoutNode {
  id: string;
  frame: NodeFrame;
  layout: {
    direction: string;
    gap: number;
    padding: { top: number; right: number; bottom: number; left: number };
    align: string;
    justify: string;
  };
  constraints: { grow: boolean; stretch: boolean };
  children: LayoutNode[];
}

/**
 * Compute the visible region in world coordinates from the container rect and view state.
 */
export function computeViewport(
  containerRect: { width: number; height: number },
  view: ViewState,
  margin: number = 200,
): ViewRect {
  // Invert the view transform: screen → world
  // screen(x) = world(x) * scale + panX
  // world(x)  = (screen(x) - panX) / scale
  const w = containerRect.width / view.scale + margin * 2 / view.scale;
  const h = containerRect.height / view.scale + margin * 2 / view.scale;
  const x = (-view.x - margin) / view.scale;
  const y = (-view.y - margin) / view.scale;
  return { x, y, w, h };
}

/**
 * Returns true if the node's frame intersects the viewport.
 * Simple AABB overlap test.
 */
export function isVisible(frame: NodeFrame, viewport: ViewRect): boolean {
  return !(
    frame.x + frame.width < viewport.x ||
    frame.x > viewport.x + viewport.w ||
    frame.y + frame.height < viewport.y ||
    frame.y > viewport.y + viewport.h
  );
}

/**
 * Build a flat world-rect cache from a node tree for snap hit-testing (avoids DOM queries).
 */
export function buildWorldRectCache(
  node: LayoutNode,
  result: Map<string, NodeFrame> = new Map(),
): Map<string, NodeFrame> {
  resolveWorldRects(node, 0, 0, node.frame.width, node.frame.height, result);
  return result;
}

function resolveWorldRects(
  node: LayoutNode,
  parentX: number,
  parentY: number,
  resolvedWidth: number,
  resolvedHeight: number,
  result: Map<string, NodeFrame>,
): void {
  const x = parentX + node.frame.x;
  const y = parentY + node.frame.y;
  const width = resolvedWidth;
  const height = resolvedHeight;
  result.set(node.id, { x, y, width, height });

  if (node.layout.direction === "none" || node.children.length === 0) {
    for (const child of node.children) {
      resolveWorldRects(child, x, y, child.frame.width, child.frame.height, result);
    }
    return;
  }

  const vertical = node.layout.direction === "vertical";
  const padding = node.layout.padding;
  const contentX = x + padding.left;
  const contentY = y + padding.top;
  const contentWidth = Math.max(0, width - padding.left - padding.right);
  const contentHeight = Math.max(0, height - padding.top - padding.bottom);
  const mainSize = vertical ? contentHeight : contentWidth;
  const fixedSize = node.children.reduce(
    (sum, child) => sum + (child.constraints.grow ? 0 : vertical ? child.frame.height : child.frame.width),
    0,
  );
  const growCount = node.children.reduce((sum, child) => sum + (child.constraints.grow ? 1 : 0), 0);
  const baseGap = node.layout.gap;
  const gapCount = Math.max(0, node.children.length - 1);
  const remaining = mainSize - fixedSize - baseGap * gapCount;
  const growSize = growCount > 0 ? Math.max(0, remaining / growCount) : 0;

  let gap = baseGap;
  let cursor = 0;
  if (growCount === 0) {
    const free = mainSize - fixedSize - baseGap * gapCount;
    if (node.layout.justify === "center") cursor = free / 2;
    else if (node.layout.justify === "end") cursor = free;
    else if (node.layout.justify === "space-between" && gapCount > 0) gap = (mainSize - fixedSize) / gapCount;
    else if (node.layout.justify === "space-around" && node.children.length > 0) {
      gap = (mainSize - fixedSize) / node.children.length;
      cursor = gap / 2;
    } else if (node.layout.justify === "space-evenly" && node.children.length > 0) {
      gap = (mainSize - fixedSize) / (node.children.length + 1);
      cursor = gap;
    }
  }

  for (const child of node.children) {
    const childWidth = vertical
      ? (node.layout.align === "stretch" || child.constraints.stretch ? contentWidth : child.frame.width)
      : (child.constraints.grow ? growSize : child.frame.width);
    const childHeight = vertical
      ? (child.constraints.grow ? growSize : child.frame.height)
      : (node.layout.align === "stretch" || child.constraints.stretch ? contentHeight : child.frame.height);
    const crossSize = vertical ? childWidth : childHeight;
    const availableCross = vertical ? contentWidth : contentHeight;
    let crossOffset = 0;
    if (node.layout.align === "center") crossOffset = (availableCross - crossSize) / 2;
    else if (node.layout.align === "end") crossOffset = availableCross - crossSize;

    const childParentX = vertical ? contentX + crossOffset : contentX + cursor;
    const childParentY = vertical ? contentY + cursor : contentY + crossOffset;
    resolveWorldRects(child, childParentX, childParentY, childWidth, childHeight, result);
    cursor += (vertical ? childHeight : childWidth) + gap;
  }
}
