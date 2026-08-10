// Viewport culling — determines which nodes are visible in the current viewport.
// Nodes outside the viewport get a lightweight placeholder instead of full DOM rendering.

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
  // Root page is always visible
  if (frame.width >= 1400 && frame.height >= 800) return true;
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
  node: { id: string; frame: NodeFrame; children: Array<{ id: string; frame: NodeFrame; children: any[] }> },
  result: Map<string, NodeFrame> = new Map(),
): Map<string, NodeFrame> {
  if (node.frame.width > 0 && node.frame.height > 0) {
    result.set(node.id, node.frame);
  }
  for (const c of node.children) {
    buildWorldRectCache(c, result);
  }
  return result;
}
