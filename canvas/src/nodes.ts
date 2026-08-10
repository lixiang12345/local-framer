// 树工具:查找节点 / 统计节点数。
import type { LFNode } from "./types";

export function findNode(root: LFNode, id: string): LFNode | null {
  if (root.id === id) return root;
  for (const c of root.children) {
    const hit = findNode(c, id);
    if (hit) return hit;
  }
  return null;
}

export function countNodes(node: LFNode): number {
  return 1 + node.children.reduce((a, c) => a + countNodes(c), 0);
}