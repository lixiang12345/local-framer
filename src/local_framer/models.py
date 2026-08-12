"""节点模型 — 整个系统的核心契约。

对应 Framer 的节点模型:Frame(画布页)/ Stack(自动布局容器)/ Text /
Image / Vector / Component。一个节点树 (NodeTree) 就是画布的完整状态。
"""
from __future__ import annotations

from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator

# ---------------------------------------------------------------- 基础类型

# Framer 的基础图层原语。Frame/Stack/Text/Image 保持旧协议兼容，
# Shape/Video/Embed/Link 提供常用的语义层类型。
NodeType = Literal[
    "Frame", "Stack", "Text", "Image", "Vector", "Component", "Icon",
    "ComponentInstance", "Shape", "Video", "Embed", "Link",
    "RichText", "FormPlainTextInput", "FormTextArea", "FormCheckbox",
    "FormRadio", "FormSelect", "FixedOverlay", "RelativeOverlay",
]
SemanticTag = Literal[
    "div", "section", "header", "footer", "main", "nav", "article", "aside",
    "form", "button", "label", "figure", "figcaption", "span", "p",
    "h1", "h2", "h3", "h4", "h5", "h6", "a",
]
Align = Literal["start", "center", "end", "stretch"]
Direction = Literal["horizontal", "vertical", "grid", "none"]


class Rect(BaseModel):
    """节点在画布坐标系的包围盒。"""

    x: float = 0.0
    y: float = 0.0
    width: float = 1440.0
    height: float = 900.0
    minWidth: Optional[float] = None     # CSS min-width
    maxWidth: Optional[float] = None     # CSS max-width
    minHeight: Optional[float] = None    # CSS min-height
    maxHeight: Optional[float] = None    # CSS max-height
    widthUnit: str = "px"                # px | vw | % | auto | hug | fill
    heightUnit: str = "px"               # px | vh | % | auto | hug | fill

    def as_dict(self) -> dict[str, float]:
        return self.model_dump()


class Padding(BaseModel):
    top: int = 0
    right: int = 0
    bottom: int = 0
    left: int = 0


class Corners(BaseModel):
    """四角独立圆角。值为 0 时跳过渲染。"""

    tl: float = 0.0   # top-left
    tr: float = 0.0   # top-right
    br: float = 0.0   # bottom-right
    bl: float = 0.0   # bottom-left

    @staticmethod
    def from_uniform(r: float) -> Corners:
        return Corners(tl=r, tr=r, br=r, bl=r)


class SideBorders(BaseModel):
    """四条边独立边框 color+width+style。"""

    top: str | None = None
    right: str | None = None
    bottom: str | None = None
    left: str | None = None

    @staticmethod
    def from_uniform(color: str | None) -> SideBorders:
        return SideBorders(top=color, right=color, bottom=color, left=color)


class BorderStyles(BaseModel):
    """四条边独立边框 style (solid/dashed/dotted)。"""

    top: str = "solid"
    right: str = "solid"
    bottom: str = "solid"
    left: str = "solid"


class CSSFilters(BaseModel):
    """CSS filter effects beyond blur. All values in px or %. 0 = disabled."""

    blur: float = 0.0              # px
    brightness: float = 100.0      # %, 100 = normal
    contrast: float = 100.0        # %, 100 = normal
    grayscale: float = 0.0         # %, 0 = normal
    hueRotate: float = 0.0         # deg
    invert: float = 0.0            # %, 0 = normal
    saturate: float = 100.0        # %, 100 = normal
    sepia: float = 0.0             # %, 0 = normal


class Transform3D(BaseModel):
    """CSS 3D transform — rotateX/Y/Z, perspective, translateZ."""

    rotateX: float = 0.0
    rotateY: float = 0.0
    rotateZ: float = 0.0
    perspective: float = 0.0
    translateZ: float = 0.0


class Shadow(BaseModel):
    """单层阴影 — 支持内阴影 (inset)。"""

    offsetX: float = 0
    offsetY: float = 4
    blur: float = 8
    spread: float = 0
    color: str = "rgba(0,0,0,0.12)"
    inset: bool = False


class Fill(BaseModel):
    """单层 fill — 支持纯色/渐变/gradient 对象。"""

    color: Optional[str] = None                    # hex, rgba(), 渐变字符串（legacy）
    opacity: float = 1.0
    gradient: Optional[Gradient] = None             # 结构化渐变（优先于 color）

    @staticmethod
    def solid(color: str, opacity: float = 1.0) -> Fill:
        return Fill(color=color, opacity=opacity)

    @staticmethod
    def linear(stops: list[dict], angle: float = 90, opacity: float = 1.0) -> Fill:
        return Fill(opacity=opacity, gradient=Gradient(type="linear", angle=angle,
            stops=[GradientStop(**s) for s in stops]))

    @staticmethod
    def radial(stops: list[dict], shape: str = "ellipse", opacity: float = 1.0) -> Fill:
        return Fill(opacity=opacity, gradient=Gradient(type="radial", shape=shape,
            stops=[GradientStop(**s) for s in stops]))


class GradientStop(BaseModel):
    """单个渐变 stop — 颜色 + 位置（0-100%）。"""
    color: str = "transparent"
    position: float = 0.0   # 0–100


class Gradient(BaseModel):
    """结构化渐变定义 — 替代裸字符串。"""
    type: Literal["linear", "radial", "conic"] = "linear"
    stops: list[GradientStop] = Field(default_factory=list)   # [{color, position}, ...]
    angle: float = 90.0              # deg（linear 方向，0=↑，90=→）
    shape: str = "ellipse"           # circle | ellipse (radial only)
    position: str = "center"         # radial/conic 中心位置，如 "center" | "top left"
    scale: float = 100.0             # radial 缩放百分比


class Layout(BaseModel):
    """自动布局,对应 Framer 的 auto-layout / Flexbox + Grid 子集。

    direction=none 时节点绝对定位;否则子节点沿主轴排布,
    由渲染器递归计算布局。
    position 控制 CSS position 属性 (absolute / fixed / sticky)。
    """

    direction: Direction = "none"
    gap: int = 0
    padding: Padding = Field(default_factory=Padding)
    margin: Padding = Field(default_factory=Padding)   # 外间距 (CSS margin)
    align: Align = "start"          # 交叉轴对齐
    justify: Literal["start", "center", "end", "space-between", "space-around", "space-evenly"] = "start"  # 主轴分布
    wrap: bool = False
    position: str = "relative"       # relative | absolute | fixed | sticky
    aspectRatio: Optional[float] = None  # width/height 锁定宽高比 (e.g. 16/9), None = free
    scrollBehavior: str = "none"     # none | parallax | reveal — scroll-trigger effects
    fonts: list[str] = Field(default_factory=list)  # Google Fonts CSS URLs to inject
    # Grid: 当 direction="grid" 时生效
    gridColumns: int = 0            # repeat(N, 1fr) — 0 表示不使用 Grid
    gridRowGap: int = 0             # grid 行间距
    gridColumnGap: int = 0          # grid 列间距
    gridItemSpan: int = 1           # grid 子项占几列


class TextStyle(BaseModel):
    fontFamily: str = "system-ui"
    fontSize: float = 16.0
    fontWeight: int | str = 400
    lineHeight: Optional[float] = None
    letterSpacing: float = 0.0
    color: str = "#111111"
    textAlign: Literal["left", "center", "right"] = "left"
    textStroke: Optional[str] = None                # text-stroke color
    textStrokeWidth: float = 0.0                     # text-stroke width in px
    textDecoration: str = "none"                     # none | underline | line-through | overline | underline overline
    textDecorationColor: Optional[str] = None         # decoration line color
    textDecorationStyle: str = "solid"               # solid | double | dotted | dashed | wavy
    textDecorationThickness: Optional[float] = None   # px
    textTransform: str = "none"                       # none | uppercase | lowercase | capitalize


class Style(BaseModel):
    fills: list[Fill] = Field(default_factory=list)        # 多层 fill 叠加 (支持渐变)
    fillOpacity: float = 1.0                               # 整体 fill 不透明度
    borderColor: Optional[str] = None                      # uniform border — kept for backward compat
    borderWidth: int = 0                                   # uniform border width
    borderSides: SideBorders = Field(default_factory=SideBorders)   # 四边独立 border color
    borderWidths: Corners = Field(default_factory=Corners)          # 四边独立 border width (uses tl=top, tr=right, br=bottom, bl=left)
    borderRadius: float = 0.0                              # uniform border radius — kept for backward compat
    corners: Corners = Field(default_factory=Corners)       # 四角独立半径 (覆盖 borderRadius 当非零时)
    opacity: float = 1.0
    shadow: Optional[dict[str, Any]] = None                 # {offsetX, offsetY, blur, spread, color, inset} — deprecated, prefer shadows
    shadows: list[dict[str, Any]] = Field(default_factory=list)  # 多重阴影 [{offsetX, offsetY, blur, spread, color, inset}]
    textShadow: Optional[dict[str, Any]] = None
    backdropBlur: float = 0.0            # backdrop-filter: blur(Npx)
    layerBlur: float = 0.0               # filter: blur(Npx) — 元素自身模糊
    blendMode: str = "normal"            # CSS mix-blend-mode
    zIndex: int = 0                      # CSS z-index — stacking order; higher = on top
    clipPath: Optional[str] = None       # CSS clip-path value, e.g. "circle(50%)", "polygon(0 0, 100% 0, 50% 100%)"
    cursor: Optional[str] = None          # CSS cursor: pointer | grab | not-allowed | crosshair | etc.
    text: Optional[TextStyle] = None     # Text 节点专用
    overflow: str = "visible"            # visible | hidden | clip | scroll
    overflowX: Optional[str] = None     # per-axis overflow override
    overflowY: Optional[str] = None     # per-axis overflow override
    filters: CSSFilters = Field(default_factory=CSSFilters)          # CSS filter chain
    borderStyles: BorderStyles = Field(default_factory=BorderStyles) # 四边独立 border-style
    transform3D: Transform3D = Field(default_factory=Transform3D)  # 3D transform

    @model_validator(mode="before")
    @classmethod
    def _coerce_legacy_fill(cls, data: Any) -> Any:
        """Convert legacy `fill: str` → `fills: [{color, opacity: 1}]`."""
        if not isinstance(data, dict):
            return data
        if "fill" in data and isinstance(data["fill"], str):
            fill_val = data.pop("fill")
            if fill_val and not data.get("fills"):
                data["fills"] = [{"color": fill_val, "opacity": 1.0}]
        elif "fill" in data:
            data.pop("fill")  # None or other → discard
        return data

    @property
    def fill(self) -> Optional[str]:
        """Backward-compat: returns first fills[0].color."""
        return self.fills[0].color if self.fills else None

    @fill.setter
    def fill(self, value: Optional[str]):
        if self.fills:
            self.fills[0].color = value
        elif value is not None:
            self.fills = [Fill(color=value)]


class Constraints(BaseModel):
    """节点在其父布局中的伸缩规则 (对应 Figma layoutGrow/layoutAlign)。"""

    grow: bool = False         # 主轴方向占满剩余空间
    stretch: bool = False      # 交叉轴方向拉伸


class Animation(BaseModel):
    """入场动画 — 对应 Framer 的 animate 基础能力。

    type: fade | slide | scale | rotate
    easing: CSS ease/spring/cubic-bezier
    loop: true = infinite loop (ping-pong by default)
    spring 模式: easing="spring", springTension/springFriction/springMass 控制效果
    """

    type: Literal["fade", "slide", "scale", "rotate"] = "fade"
    duration: float = 0.3
    delay: float = 0.0
    easing: str = "ease"                       # ease | ease-in | ease-out | ease-in-out | linear | spring | cubic-bezier(n,n,n,n)
    springTension: float = 170.0               # spring stiffness (仅 easing="spring")
    springFriction: float = 26.0               # spring damping (仅 easing="spring")
    springMass: float = 1.0                    # spring mass (仅 easing="spring")
    loop: bool = False                          # infinite loop, ping-pong direction
    scrollTrigger: bool = False                 # true = 入场动画由滚动触发 (进入视口时播放)
    scrollOffset: float = 0.0                   # 滚动触发偏移 (px, 如 100 = 提前 100px 触发)


class Interaction(BaseModel):
    """交互行为 — hover/tap 效果,渲染器自动绑定 CSS 伪类或事件。

    type: shift — 位移; scale — 缩放; opacity — 透明度变化; glow — 发光
    easing: CSS ease/spring/cubic-bezier
    """
    type: Literal["shift", "scale", "opacity", "glow"] = "scale"
    value: float = 1.02    # 强度 (scale=1.02, opacity=0.8, shift=2px, glow=+8px blur)
    duration: float = 0.2  # 过渡时长 (秒)
    delay: float = 0.0     # 过渡延迟 (秒)
    easing: str = "ease"               # ease | ease-in | ease-out | ease-in-out | linear | spring | cubic-bezier(n,n,n,n)
    springTension: float = 170.0
    springFriction: float = 26.0
    springMass: float = 1.0


class Variant(BaseModel):
    """节点变体:一组局部属性覆盖,可切换生效 (对应 Framer variants)。

    overrides 使用与 node.update 相同的点路径语义,
    如 {"style.fill": "#FFFFFF", "frame.width": 180, "layout.gap": 16}。
    保持空覆盖的变体 = 状态开关 (如 hover/active 切换)。
    """

    id: str = "default"
    name: str = "Default"
    overrides: dict[str, Any] = Field(default_factory=dict)


class GridConfig(BaseModel):
    """参考线网格 (Framer 风格布局网格) — 渲染在画布背景,辅助对齐。"""

    type: Literal["columns", "rows", "custom"] = "columns"
    columns: int = 12
    gap: float = 24
    margin: float = 80
    visible: bool = True


class Breakpoint(BaseModel):
    """Responsive target with sparse per-node dot-path overrides."""

    id: str
    name: str
    width: float
    unit: str = "px"
    overrides: dict[str, dict[str, Any]] = Field(default_factory=dict)
    # Framer-style inheritance metadata. Existing projects without these fields
    # remain valid; desktop is still the canonical breakpoint in NodeTree.
    isPrimary: bool = False
    isReplica: bool = False
    originalId: Optional[str] = None
    #: 布局参考线网格 (默认无,由画布 UI 或 agent 开启)
    grid: Optional[GridConfig] = None


class TriggerCondition(BaseModel):
    """条件触发 — 对应 Framer Code Override 的事件+状态逻辑。"""

    event: Literal["click", "hover", "hoverEnd", "scrollIn", "scrollOut"] = "click"
    # 条件检查: compare fieldPath to value
    fieldPath: str = ""                                     # 检查哪个字段, 如 "node.state.active"
    compare: str = "=="                                      # == | != | > | < | >= | <= | includes
    value: Any = True                                        # 期望值
    # 动作: 符合条件时更新目标节点属性
    targetId: str = ""                                      # 目标节点 id, 空=self
    targetProps: dict[str, Any] = Field(default_factory=dict)  # 目标节点点路径更新
    # 不符合条件时的反向动作 (可选,用于 toggle)
    elseProps: dict[str, Any] = Field(default_factory=dict)     # 不等时回退
    # Transition override
    transition: str = ""                                     # 覆盖此动作的 CSS transition (e.g. "0.3s ease")


class CodeOverride(BaseModel):
    """节点上的代码覆盖集合 — 事件绑定点。

    每个节点可有多组 trigger,事件发生时顺序求值。
    state 是节点内存状态,可通过 trigger 修改。
    """

    state: dict[str, Any] = Field(default_factory=dict)       # 初始状态,如 {"active": false, "step": 0}
    triggers: list[TriggerCondition] = Field(default_factory=list)


class OverlayBackdrop(BaseModel):
    fill: str = "rgba(0,0,0,0.6)"
    dismissible: bool = True
    blockScroll: bool = True
    enter: str = ""
    exit: str = ""


class TapActionControls(BaseModel):
    overlay: Optional[str] = None


class TapAction(BaseModel):
    action: Literal["SHOW_OVERLAY", "DISMISS_OVERLAY"]
    controls: TapActionControls = Field(default_factory=TapActionControls)


class Node(BaseModel):
    """画布节点。一个节点 = 一个设计原语。"""

    id: str
    type: NodeType
    name: str = "Frame"
    # Semantic HTML is a capability of a visual node, not a new node type.
    # Stack/Text/Link remain accepted as legacy aliases in the protocol.
    htmlTag: Optional[SemanticTag] = None
    semanticRole: Optional[str] = None
    ariaLabel: Optional[str] = None
    frame: Rect = Field(default_factory=Rect)
    layout: Layout = Field(default_factory=Layout)
    style: Style = Field(default_factory=Style)
    constraints: Constraints = Field(default_factory=Constraints)
    # Text 内容
    content: str = ""
    # Responsive presentation controls. Breakpoint overrides can change these.
    visible: bool = True
    # Variable font axes: e.g. {"wght": 700, "wdth": 80, "slnt": -5}
    fontVariationSettings: dict[str, float] = Field(default_factory=dict)
    # Image/Vector 资源 (dataUrl 或 path)
    src: Optional[str] = None
    altText: Optional[str] = None
    objectFit: Literal["cover", "contain", "fill", "none", "scale-down"] = "cover"
    objectPosition: str = "50% 50%"
    fillImagePositionX: Optional[str] = None
    fillImagePositionY: Optional[str] = None
    # Shape / Link / Video / Embed 专用资源与行为字段。字段放在 Node 上
    # 是为了让 breakpoint/variant 的点路径覆盖保持统一。
    shape: Literal["rectangle", "ellipse", "triangle", "line"] = "rectangle"
    href: Optional[str] = None
    target: Literal["_self", "_blank", "_parent", "_top"] = "_self"
    poster: Optional[str] = None
    controls: bool = False
    autoplay: bool = False
    loop: bool = False
    muted: bool = True
    playsInline: bool = True
    # Form controls use native HTML behavior in the renderer. The containing
    # Frame carries htmlTag="form" and points at its submit instance by id.
    formInputName: Optional[str] = None
    formTextInputType: Literal[
        "text", "email", "password", "tel", "url", "number", "search",
    ] = "text"
    formInputRequired: bool = False
    formInputPlaceholder: Optional[str] = None
    formInputValue: Optional[str] = None
    formInputOptions: list[str] = Field(default_factory=list)
    formSubmitButtonId: Optional[str] = None
    # Overlay behavior mirrors Framer's public Fixed/Relative overlay fields.
    backdrop: Optional[OverlayBackdrop] = None
    floatingPlacement: Literal["top", "right", "bottom", "left"] = "bottom"
    floatingAlignment: Literal["start", "center", "end"] = "start"
    floatingOffsetX: float = 0.0
    floatingOffsetY: float = 0.0
    floatingCollisionDetection: bool = True
    floatingCollisionPadding: float = 16.0
    onTap: list[TapAction] = Field(default_factory=list)
    # Optional behavior/data traits. A trait does not change the layout primitive.
    collectionList: Optional[dict[str, Any]] = None
    dataBinding: Optional[dict[str, Any]] = None
    # Compound descendants / scope metadata used by responsive and component views.
    scopeId: Optional[str] = None
    groundNodeId: Optional[str] = None
    originalId: Optional[str] = None
    isReplica: bool = False
    # Component 引用
    componentId: Optional[str] = None
    # Component instance overrides — per-nodeId property overrides on component children
    componentOverrides: dict[str, dict[str, Any]] = Field(default_factory=dict)
    # 变体
    variant: str = "default"
    variants: list[Variant] = Field(default_factory=list)
    # 入场动画
    animation: Optional[Animation] = None
    # 交互行为 (hover/tap)
    interaction: Optional[Interaction] = None
    # Code Override (Framer 风格:声明式事件+状态+条件)
    codeOverride: Optional[CodeOverride] = None
    children: list[Node] = Field(default_factory=list)

    @model_validator(mode="after")
    def _overlay_defaults(self) -> Node:
        if self.type == "FixedOverlay" and self.backdrop is None:
            self.backdrop = OverlayBackdrop()
        return self

    def get(self, node_id: str) -> Optional[Node]:
        if self.id == node_id:
            return self
        for c in self.children:
            hit = c.get(node_id)
            if hit:
                return hit
        return None

    def count(self) -> int:
        return 1 + sum(c.count() for c in self.children)


class DesignBrief(BaseModel):
    """Persistent product and visual direction for design-agent decisions.

    The explicit fields cover the stable context used by the agent. Extra fields
    are retained so project files remain forward-compatible as the brief evolves.
    """

    model_config = ConfigDict(extra="allow")

    objective: str = ""
    audience: str = ""
    brand: str = ""
    pageType: str = ""
    visualDirection: str = ""
    density: str = "balanced"
    motionLevel: str = "subtle"
    contentTone: str = ""
    references: list[Any] = Field(default_factory=list)
    referenceImages: list[Any] = Field(default_factory=list)
    goals: list[str] = Field(default_factory=list)
    constraints: list[str] = Field(default_factory=list)
    notes: str = ""
    metadata: dict[str, Any] = Field(default_factory=dict)


class CollectionVariable(BaseModel):
    id: str
    name: str
    type: Literal["string", "number", "boolean", "image", "richtext", "link"] = "string"


class CollectionItem(BaseModel):
    id: str
    slug: str = ""
    values: dict[str, Any] = Field(default_factory=dict)


class CMSCollection(BaseModel):
    id: str
    name: str
    variables: list[CollectionVariable] = Field(default_factory=list)
    items: list[CollectionItem] = Field(default_factory=list)


class Page(BaseModel):
    """Project page identity, separate from arbitrary canvas sections."""

    id: str
    name: str
    rootNodeId: str


class NodeTree(BaseModel):
    """画布完整状态:项目节点树 + 显式页面目录。"""

    root: Node
    version: int = 0
    breakpoints: list[Breakpoint] = Field(default_factory=list)
    activeBreakpoint: str = "desktop"
    designBrief: DesignBrief = Field(default_factory=DesignBrief)
    collections: list[CMSCollection] = Field(default_factory=list)
    pages: list[Page] = Field(default_factory=list)
    activePageId: Optional[str] = None

    @model_validator(mode="after")
    def _normalize_breakpoint_roles(self) -> NodeTree:
        """Migrate legacy breakpoint lists to an explicit Primary/Replica model."""
        if not self.breakpoints:
            return self
        primary = next((bp for bp in self.breakpoints if bp.isPrimary), None)
        if primary is None:
            primary = next((bp for bp in self.breakpoints if bp.id == "desktop"), self.breakpoints[0])
            primary.isPrimary = True
        for breakpoint in self.breakpoints:
            if breakpoint is primary:
                breakpoint.isPrimary = True
                breakpoint.isReplica = False
                breakpoint.originalId = None
                continue
            breakpoint.isPrimary = False
            breakpoint.isReplica = True
            breakpoint.originalId = breakpoint.originalId or primary.id
        return self

    @model_validator(mode="after")
    def _normalize_pages(self) -> NodeTree:
        """Migrate legacy projects without guessing which child sections are pages."""
        if not self.pages:
            self.pages = [Page(
                id=self.root.id,
                name=self.root.name or "Page",
                rootNodeId=self.root.id,
            )]
        valid_pages = [page for page in self.pages if self.root.get(page.rootNodeId)]
        if not valid_pages:
            valid_pages = [Page(
                id=self.root.id,
                name=self.root.name or "Page",
                rootNodeId=self.root.id,
            )]
        self.pages = valid_pages
        if not any(page.id == self.activePageId for page in self.pages):
            self.activePageId = self.pages[0].id
        return self

    def get(self, node_id: str) -> Optional[Node]:
        return self.root.get(node_id)

    def count(self) -> int:
        return self.root.count()

    def active_page(self) -> Node:
        page = next(
            (page for page in self.pages if page.id == self.activePageId),
            self.pages[0],
        )
        return self.get(page.rootNodeId) or self.root

    def to_dict(self) -> dict[str, Any]:
        return self.model_dump()

    @staticmethod
    def from_dict(data: dict[str, Any]) -> NodeTree:
        return NodeTree.model_validate(data)


# ---------------------------------------------------------------- 便捷构造

def stack(
    node_id: str,
    direction: Direction = "vertical",
    gap: int = 0,
    children: Optional[list[Node]] = None,
    **kwargs: Any,
) -> Node:
    return Node(
        id=node_id,
        type="Stack",
        layout=Layout(direction=direction, gap=gap),
        children=children or [],
        **kwargs,
    )


def text(node_id: str, content: str, style: Optional[dict[str, Any]] = None,
         **kwargs: Any) -> Node:
    base = TextStyle()
    if style:
        base = base.model_copy(update=style)
    return Node(
        id=node_id, type="Text", content=content,
        style=Style(text=base), **kwargs,
    )
