// 与 src/local_framer/models.py 一一对应的类型契约。
// schema/protocol.json 与 schema/nodes.json 是权威,本文件是其 TS 镜像。

export type NodeType = "Frame" | "Stack" | "Text" | "Image" | "Vector" | "Component" | "Icon";
export type Direction = "horizontal" | "vertical" | "grid" | "none";
export type Align = "start" | "center" | "end" | "stretch";
export type Justify = "start" | "center" | "end" | "space-between" | "space-around" | "space-evenly";
export type AnimType = "fade" | "slide" | "scale" | "rotate";

export interface Rect {
  x: number;
  y: number;
  width: number;
  height: number;
  minWidth?: number | null;
  maxWidth?: number | null;
  minHeight?: number | null;
  maxHeight?: number | null;
  widthUnit?: string;
  heightUnit?: string;
}

export interface Padding {
  top: number;
  right: number;
  bottom: number;
  left: number;
}

export interface Corners {
  tl: number;  // top-left
  tr: number;  // top-right
  br: number;  // bottom-right
  bl: number;  // bottom-left
}

export interface SideBorders {
  top: string | null;
  right: string | null;
  bottom: string | null;
  left: string | null;
}

export interface BorderStyles {
  top: string;
  right: string;
  bottom: string;
  left: string;
}

export interface CSSFilters {
  blur: number;
  brightness: number;
  contrast: number;
  grayscale: number;
  hueRotate: number;
  invert: number;
  saturate: number;
  sepia: number;
}

export interface GradientStop {
  color: string;
  position: number;
}

export interface Gradient {
  type: "linear" | "radial" | "conic";
  stops: GradientStop[];
  angle?: number;
  shape?: string;
  position?: string;
  scale?: number;
}

export interface Fill {
  color: string | null;
  opacity: number;
  gradient?: Gradient | null;
}

export interface Transform3D {
  rotateX: number;
  rotateY: number;
  rotateZ: number;
  perspective: number;
  translateZ: number;
}

export interface Layout {
  direction: Direction;
  gap: number;
  padding: Padding;
  margin: Padding;
  align: Align;
  justify: Justify;
  wrap: boolean;
  position: string;
  aspectRatio: number | null;
  scrollBehavior: string;
  fonts: string[];
  // Grid
  gridColumns: number;
  gridRowGap: number;
  gridColumnGap: number;
  gridItemSpan: number;
}

export interface TextStyle {
  fontFamily: string;
  fontSize: number;
  fontWeight: number | string;
  lineHeight: number | null;
  letterSpacing: number;
  color: string;
  textAlign: "left" | "center" | "right";
  textStroke: string | null;
  textStrokeWidth: number;
  textDecoration: string;
  textDecorationColor: string | null;
  textDecorationStyle: string;
  textDecorationThickness: number | null;
  textTransform: string;
}

export interface Style {
  fills: Fill[];
  fillOpacity: number;
  borderColor: string | null;
  borderWidth: number;
  borderSides: SideBorders;
  borderStyles: BorderStyles;
  borderWidths: Corners;
  borderRadius: number;
  corners: Corners;
  opacity: number;
  shadow: { offsetX: number; offsetY: number; blur: number; spread: number; color: string; inset?: boolean } | null;
  shadows: Array<{ offsetX: number; offsetY: number; blur: number; spread: number; color: string; inset?: boolean }>;
  textShadow: { offsetX: number; offsetY: number; blur: number; color: string } | null;
  backdropBlur: number;
  layerBlur: number;
  blendMode: string;
  zIndex: number;
  clipPath: string | null;
  cursor: string | null;
  text: TextStyle | null;
  overflow: string;
  overflowX: string | null;
  overflowY: string | null;
  filters: CSSFilters;
  transform3D: Transform3D;
}

export interface Constraints {
  grow: boolean;
  stretch: boolean;
}

export interface Animation {
  type: AnimType;
  duration: number;
  delay: number;
  easing: string;
  springTension?: number;
  springFriction?: number;
  springMass?: number;
  loop?: boolean;
  scrollTrigger?: boolean;
  scrollOffset?: number;
}

export interface Interaction {
  type: "shift" | "scale" | "opacity" | "glow";
  value: number;
  duration: number;
  delay: number;
  easing: string;
  springTension?: number;
  springFriction?: number;
  springMass?: number;
}

export interface Variant {
  id: string;
  name: string;
  overrides: Record<string, unknown>;
}

export interface Breakpoint {
  id: string;
  name: string;
  width: number;
  unit: string;
}

export interface TriggerCondition {
  event: "click" | "hover" | "hoverEnd" | "scrollIn" | "scrollOut";
  fieldPath: string;
  compare: string;
  value: unknown;
  targetId: string;
  targetProps: Record<string, unknown>;
  elseProps: Record<string, unknown>;
  transition: string;
}

export interface CodeOverride {
  state: Record<string, unknown>;
  triggers: TriggerCondition[];
}

export interface LFNode {
  id: string;
  type: NodeType;
  name: string;
  frame: Rect;
  layout: Layout;
  style: Style;
  constraints: Constraints;
  content: string;
  fontVariationSettings: Record<string, number>;
  src: string | null;
  componentId: string | null;
  componentOverrides: Record<string, Record<string, unknown>>;
  variant: string;
  variants: Variant[];
  animation: Animation | null;
  interaction: Interaction | null;
  codeOverride: CodeOverride | null;
  children: LFNode[];
}

export interface TreeSnapshot {
  root: LFNode;
  version: number;
  breakpoints: Breakpoint[];
  activeBreakpoint: string;
}

export interface RpcResponse {
  jsonrpc?: "2.0";
  id?: number;
  result?: unknown;
  error?: { code: number; message: string };
}

export interface ServerEvent {
  event: string;
  [key: string]: unknown;
}

// ---------------------------------------------------------------- 变体/组件覆盖有效节点

/** 将变体覆盖合并到节点,返回"当前变体生效时的视图节点"。 */
export function resolveVariant(node: LFNode): LFNode {
  if (node.variant === 'default' || !node.variants.length) return node;
  const v = node.variants.find((v) => v.id === node.variant);
  if (!v || !Object.keys(v.overrides).length) return node;
  const merged = applyProps(structuredClone(node), v.overrides);
  return merged;
}

/** 对组件实例的子节点应用 componentOverrides，返回合并后的子节点列表。 */
export function applyComponentOverrides(node: LFNode, overrides: Record<string, Record<string, unknown>>): LFNode {
  if (!overrides || !Object.keys(overrides).length) return node;
  const next = structuredClone(node);
  next.children = next.children.map((child) => {
    const childOverrides = overrides[child.id];
    if (childOverrides && Object.keys(childOverrides).length) {
      return applyProps(child, childOverrides);
    }
    return child;
  });
  return next;
}

/** 与 App.applyProps 相同的点路径深合并。 */
function applyProps(node: LFNode, props: Record<string, unknown>): LFNode {
  const next: Record<string, unknown> = { ...node } as unknown as Record<string, unknown>;
  for (const [key, value] of Object.entries(props)) {
    const parts = key.split('.');
    let obj = next;
    for (let i = 0; i < parts.length - 1; i++) {
      const cur = obj[parts[i]] as Record<string, unknown>;
      obj[parts[i]] = Array.isArray(cur) ? cur : { ...(cur || {}) };
      obj = obj[parts[i]] as Record<string, unknown>;
    }
    obj[parts[parts.length - 1]] = value;
  }
  return next as unknown as LFNode;
}
