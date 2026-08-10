// 吸附:拖拽时把节点边缘/中线对齐到邻近节点边缘/中线,并返回命中的辅助线。
// 所有坐标均为世界坐标 (world units),由 Viewport 根据相机变换从 DOM 统一换算。

export interface WorldRect {
  x: number;
  y: number;
  w: number;
  h: number;
}

export interface SnapResult {
  dx: number; // 应应用位移
  dy: number;
  vx: number | null; // 竖向辅助线世界坐标 (选中即对齐于此)
  vy: number | null;
}

export function snapWorld(cur: WorldRect, others: WorldRect[], threshold: number): SnapResult {
  const axis = (
    value: number,
    size: number,
    other: WorldRect[],
    pick: (r: WorldRect) => [number, number, number],
  ): { d: number; line: number | null } => {
    let best: { d: number; line: number } | null = null;
    const edges = [value, value + size / 2, value + size];
    for (const o of other) {
      const [o1, o2, o3] = pick(o);
      for (const cand of [o1, o2, o3]) {
        for (const e of edges) {
          const d = cand - e;
          if (Math.abs(d) <= threshold && (!best || Math.abs(d) < Math.abs(best.d))) best = { d, line: cand };
        }
      }
    }
    return best ? { d: best.d, line: best.line } : { d: 0, line: null };
  };

  const sx = axis(cur.x, cur.w, others, (r) => [r.x, r.x + r.w / 2, r.x + r.w]);
  const sy = axis(cur.y, cur.h, others, (r) => [r.y, r.y + r.h / 2, r.y + r.h]);
  return { dx: sx.d, dy: sy.d, vx: sx.line, vy: sy.line };
}