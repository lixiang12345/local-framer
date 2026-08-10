import type { Breakpoint, LFNode, TreeDelta, TreeDeltaUpsert } from "./types";

export function patchTree(node: LFNode, targetId: string, props: Record<string, unknown>): LFNode {
  if (node.id === targetId) return applyProps(node, props);
  for (let index = 0; index < node.children.length; index++) {
    const child = node.children[index];
    const patched = patchTree(child, targetId, props);
    if (patched !== child) {
      const children = node.children.slice();
      children[index] = patched;
      return { ...node, children };
    }
  }
  return node;
}

export function applyBreakpoint(
  root: LFNode,
  breakpoints: Breakpoint[],
  activeId: string,
): LFNode {
  const breakpoint = breakpoints.find((candidate) => candidate.id === activeId);
  if (!breakpoint) return root;

  let next = patchTree(root, root.id, {
    "frame.width": breakpoint.width,
    "frame.widthUnit": breakpoint.unit,
  });
  if (activeId === "desktop") return next;
  return applyOverrides(next, breakpoint.overrides || {});
}

function applyOverrides(node: LFNode, overrides: Record<string, Record<string, unknown>>): LFNode {
  const own = overrides[node.id];
  const effective = own ? applyProps(node, own) : node;
  let children = effective.children;
  let changed = false;
  for (let index = 0; index < effective.children.length; index++) {
    const child = effective.children[index];
    const nextChild = applyOverrides(child, overrides);
    if (nextChild !== child) {
      if (!changed) children = effective.children.slice();
      children[index] = nextChild;
      changed = true;
    }
  }
  return changed ? { ...effective, children } : effective;
}

export function patchBreakpointOverrides(
  breakpoints: Breakpoint[],
  breakpointId: string,
  nodeId: string,
  props: Record<string, unknown>,
): Breakpoint[] {
  const index = breakpoints.findIndex((breakpoint) => breakpoint.id === breakpointId);
  if (index < 0) return breakpoints;
  const breakpoint = breakpoints[index];
  const nodeOverrides = { ...(breakpoint.overrides?.[nodeId] || {}) };
  for (const [key, value] of Object.entries(props)) {
    if (value === null) delete nodeOverrides[key];
    else nodeOverrides[key] = value;
  }
  const next = breakpoints.slice();
  const overrides = { ...(breakpoint.overrides || {}) };
  if (Object.keys(nodeOverrides).length) overrides[nodeId] = nodeOverrides;
  else delete overrides[nodeId];
  next[index] = { ...breakpoint, overrides };
  return next;
}

interface TreeMutationResult {
  root: LFNode;
  applied: boolean;
}

export interface VersionedDeltaResult extends TreeMutationResult {
  version: number;
  requiresSnapshot: boolean;
}

function containsNode(root: LFNode, targetId: string): boolean {
  if (root.id === targetId) return true;
  return root.children.some((child) => containsNode(child, targetId));
}

function removeNode(root: LFNode, targetId: string): TreeMutationResult {
  if (root.id === targetId) return { root, applied: false };
  for (let index = 0; index < root.children.length; index++) {
    const child = root.children[index];
    if (child.id === targetId) {
      const children = root.children.slice();
      children.splice(index, 1);
      return { root: { ...root, children }, applied: true };
    }
    const nested = removeNode(child, targetId);
    if (nested.applied) {
      const children = root.children.slice();
      children[index] = nested.root;
      return { root: { ...root, children }, applied: true };
    }
  }
  return { root, applied: false };
}

function replaceNode(root: LFNode, upsert: TreeDeltaUpsert): TreeMutationResult {
  if (root.id === upsert.node.id) {
    if (upsert.parentId !== null) return { root, applied: false };
    const replacement = upsert.preserveChildren
      ? { ...upsert.node, children: root.children }
      : upsert.node;
    return { root: replacement, applied: true };
  }
  for (let index = 0; index < root.children.length; index++) {
    const child = root.children[index];
    if (child.id === upsert.node.id) {
      if (upsert.parentId !== root.id || upsert.index !== index) {
        return { root, applied: false };
      }
      const replacement = upsert.preserveChildren
        ? { ...upsert.node, children: child.children }
        : upsert.node;
      const children = root.children.slice();
      children[index] = replacement;
      return { root: { ...root, children }, applied: true };
    }
    const nested = replaceNode(child, upsert);
    if (nested.applied) {
      const children = root.children.slice();
      children[index] = nested.root;
      return { root: { ...root, children }, applied: true };
    }
  }
  return { root, applied: false };
}

function insertNode(root: LFNode, upsert: TreeDeltaUpsert): TreeMutationResult {
  if (upsert.parentId === null) return { root, applied: false };
  if (root.id === upsert.parentId) {
    if (!Number.isInteger(upsert.index) || upsert.index < 0 || upsert.index > root.children.length) {
      return { root, applied: false };
    }
    const children = root.children.slice();
    children.splice(upsert.index, 0, upsert.node);
    return { root: { ...root, children }, applied: true };
  }
  for (let index = 0; index < root.children.length; index++) {
    const child = root.children[index];
    const nested = insertNode(child, upsert);
    if (nested.applied) {
      const children = root.children.slice();
      children[index] = nested.root;
      return { root: { ...root, children }, applied: true };
    }
  }
  return { root, applied: false };
}

export function applyTreeDelta(root: LFNode, delta: TreeDelta): TreeMutationResult {
  let next = root;
  for (const nodeId of delta.deletedIds) {
    const removal = removeNode(next, nodeId);
    if (!removal.applied) return { root, applied: false };
    next = removal.root;
  }
  for (const upsert of delta.upserts) {
    if (containsNode(next, upsert.node.id)) {
      const replacement = replaceNode(next, upsert);
      if (!replacement.applied) return { root, applied: false };
      next = replacement.root;
    } else {
      const insertion = insertNode(next, upsert);
      if (!insertion.applied) return { root, applied: false };
      next = insertion.root;
    }
  }
  return { root: next, applied: true };
}

export function applyVersionedTreeDelta(
  root: LFNode,
  currentVersion: number,
  delta: TreeDelta,
): VersionedDeltaResult {
  if (
    !Number.isInteger(delta.baseVersion)
    || !Number.isInteger(delta.version)
    || delta.baseVersion !== currentVersion
    || delta.version <= delta.baseVersion
    || !Array.isArray(delta.upserts)
    || !Array.isArray(delta.deletedIds)
  ) {
    return { root, version: currentVersion, applied: false, requiresSnapshot: true };
  }
  const result = applyTreeDelta(root, delta);
  if (!result.applied) {
    return { root, version: currentVersion, applied: false, requiresSnapshot: true };
  }
  return {
    root: result.root,
    version: delta.version,
    applied: true,
    requiresSnapshot: false,
  };
}

function applyProps(node: LFNode, props: Record<string, unknown>): LFNode {
  const next: Record<string, unknown> = { ...node } as unknown as Record<string, unknown>;
  for (const [key, value] of Object.entries(props)) {
    const parts = key.split(".");
    let obj = next;
    for (let index = 0; index < parts.length - 1; index++) {
      const cur = obj[parts[index]] as Record<string, unknown> | unknown[] | null | undefined;
      obj[parts[index]] = Array.isArray(cur) ? [...cur] : { ...(cur || {}) };
      obj = obj[parts[index]] as Record<string, unknown>;
    }
    obj[parts[parts.length - 1]] = value;
  }
  return next as unknown as LFNode;
}
