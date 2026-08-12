"""内置设计系统组件库 — protocol 的 component.insert 数据源。

组件是"带语义的原型节点树",插入画布时复制并挂到指定父节点。
组件定义独立于画布状态,可扩展到从设计文件提取 (design_tokens/components.json)。
"""
from __future__ import annotations

from .models import Fill, Layout, Node, Padding, Rect, Style, text

_FONT = "system-ui"
_RADIUS = 4.0
_ACTION = "#242424"
_INK = "#1C1C1C"
_MUTED = "#5C5C5C"
_PAPER = "#FFFFFF"
_SURFACE = "#F1F1F1"
_BORDER = "#D8D8D8"


def _recipe_text(node_id: str, content: str, style: dict) -> Node:
    """Create recipe copy without inheriting an opinionated product font."""
    return text(node_id, content, {**style, "fontFamily": _FONT})


def _button(primary: bool = True) -> Node:
    fill = _ACTION if primary else _PAPER
    color = _PAPER if primary else _INK
    border = None if primary else _BORDER
    label = _recipe_text("label", "Continue" if primary else "Explore",
                         {"fontSize": 15, "fontWeight": 600, "color": color, "lineHeight": 1.4})
    label.name = "Button/Label"
    label.frame = Rect(width=104, height=22)
    return Node(
        id="btn",
        type="Component", name="Button/Primary" if primary else "Button/Secondary",
        componentId="button/primary" if primary else "button/secondary",
        frame=Rect(width=144, height=44),
        layout=Layout(direction="horizontal", gap=0,
                      padding=Padding(left=20, right=20), align="center", justify="center"),
        style=Style(fills=[Fill(color=fill)], borderRadius=_RADIUS, borderColor=border, borderWidth=1 if not primary else 0),
        children=[label],
    )


def _card() -> Node:
    title = _recipe_text("title", "State one clear capability",
                         {"fontSize": 20, "fontWeight": 650, "color": _INK, "lineHeight": 1.2})
    title.name = "Card/Title"
    title.frame = Rect(width=272, height=28)
    body = _recipe_text("body", "Use one concrete benefit supported by the brief.",
                        {"fontSize": 15, "color": _MUTED, "lineHeight": 1.5})
    body.name = "Card/Body"
    body.frame = Rect(width=272, height=52)
    btn = _recipe_text("cta", "Read more",
                       {"fontSize": 14, "fontWeight": 600, "color": _INK, "lineHeight": 1.4})
    btn.name = "Card/Action"
    btn.frame = Rect(width=96, height=20)
    return Node(
        id="card",
        type="Component", name="Card", componentId="card",
        frame=Rect(width=320, height=216),
        layout=Layout(direction="vertical", gap=16, padding=Padding(top=24, right=24, bottom=24, left=24),
                      align="start"),
        style=Style(fills=[Fill(color=_PAPER)], borderRadius=_RADIUS, borderColor=_BORDER, borderWidth=1),
        children=[title, body, btn],
    )


def _navbar() -> Node:
    logo = _recipe_text("logo", "Brand", {"fontSize": 19, "fontWeight": 700, "color": _INK, "lineHeight": 1.3})
    logo.name = "Brand"
    logo.frame = Rect(width=160, height=26)
    links = []
    for idx, label in enumerate(("Overview", "Details", "Contact")):
        link = _recipe_text(f"nav-link-{idx}", label,
                            {"fontSize": 14, "fontWeight": 500, "color": _MUTED, "lineHeight": 1.4})
        link.name = f"Nav/{label}"
        link.frame = Rect(width=76, height=20)
        links.append(link)
    nav_group = Node(
        id="nav-links", type="Stack", name="Navigation", frame=Rect(width=276, height=24),
        layout=Layout(direction="horizontal", gap=24, align="center", justify="center"),
        children=links,
    )
    cta = _recipe_text("cta", "Continue",
                       {"fontSize": 14, "fontWeight": 600, "color": _PAPER, "lineHeight": 1.4})
    cta.name = "Navbar/Action label"
    cta.frame = Rect(width=96, height=20)
    cta_btn = Node(
        id="cta-btn", type="Frame", name="Navbar/Action", frame=Rect(width=124, height=40),
        layout=Layout(direction="horizontal", align="center", justify="center"),
        style=Style(fills=[Fill(color=_INK)], borderRadius=_RADIUS), children=[cta],
    )
    return Node(
        id="navbar",
        type="Component", name="Navbar", componentId="navbar",
        frame=Rect(width=1200, height=72),
        layout=Layout(direction="horizontal", gap=32, justify="space-between",
                      padding=Padding(left=32, right=32), align="center"),
        style=Style(fills=[Fill(color=_PAPER)], borderColor=_BORDER, borderWidth=1),
        children=[logo, nav_group, cta_btn],
    )


def _hero_split() -> Node:
    title = _recipe_text("hero-title", "Put the promise first.",
                         {"fontSize": 56, "fontWeight": 700, "color": _INK, "lineHeight": 1.04})
    title.name = "Hero/Title"
    title.frame = Rect(width=480, height=128)
    body = _recipe_text("hero-body", "Explain the value in one specific sentence drawn from the brief.",
                        {"fontSize": 17, "fontWeight": 400, "color": _MUTED, "lineHeight": 1.55})
    body.name = "Hero/Body"
    body.frame = Rect(width=460, height=84)
    primary = _button(True).model_copy(update={"id": "hero-primary"}, deep=True)
    primary.children[0].id = "hero-primary-label"
    secondary = _button(False).model_copy(update={"id": "hero-secondary"}, deep=True)
    secondary.children[0].id = "hero-secondary-label"
    actions = Node(
        id="hero-actions", type="Stack", name="Hero/Actions", frame=Rect(width=304, height=44),
        layout=Layout(direction="horizontal", gap=12, align="center"),
        children=[primary, secondary],
    )
    copy = Node(
        id="hero-copy", type="Stack", name="Hero/Copy", frame=Rect(width=500, height=420),
        layout=Layout(direction="vertical", gap=20, justify="center"),
        children=[title, body, actions],
    )
    media = Node(
        id="hero-media", type="Frame", name="Hero/Media slot", frame=Rect(width=500, height=480),
        style=Style(fills=[Fill(color=_SURFACE)], borderRadius=_RADIUS, borderColor=_BORDER, borderWidth=1),
    )
    return Node(
        id="hero-split", type="Component", name="Section/Hero Split", componentId="section/hero-split",
        frame=Rect(width=1200, height=640),
        layout=Layout(direction="horizontal", gap=72, align="center", justify="space-between",
                      padding=Padding(top=64, right=64, bottom=64, left=64)),
        style=Style(fills=[Fill(color="#FAFAFA")]),
        children=[copy, media],
    )


def _feature_tile(node_id: str, title_copy: str, body_copy: str, width: float, height: float, inverse: bool = False) -> Node:
    title = _recipe_text(f"{node_id}-title", title_copy,
                         {"fontSize": 24, "fontWeight": 650, "color": _PAPER if inverse else _INK, "lineHeight": 1.2})
    title.name = "Feature/Title"
    title.frame = Rect(width=width - 56, height=58)
    body = _recipe_text(f"{node_id}-body", body_copy,
                        {"fontSize": 15, "fontWeight": 400, "color": _PAPER if inverse else _MUTED, "lineHeight": 1.5})
    body.name = "Feature/Body"
    body.frame = Rect(width=width - 56, height=72)
    return Node(
        id=node_id, type="Frame", name="Feature/Tile", frame=Rect(width=width, height=height),
        layout=Layout(direction="vertical", gap=16, justify="end", padding=Padding(top=28, right=28, bottom=28, left=28)),
        style=Style(fills=[Fill(color=_ACTION if inverse else _SURFACE)], borderRadius=_RADIUS),
        children=[title, body],
    )


def _feature_mosaic() -> Node:
    large = _feature_tile("feature-large", "Lead with the strongest proof", "Use a real image, result, or product detail from the brief.", 620, 420, True)
    small_a = _feature_tile("feature-small-a", "Support the main claim", "Choose a second content type instead of repeating the large tile.", 420, 198)
    small_b = _feature_tile("feature-small-b", "Close with a next step", "Keep the final message short and tied to a real user action.", 420, 198)
    side = Node(
        id="feature-side", type="Stack", name="Feature/Side", frame=Rect(width=420, height=420),
        layout=Layout(direction="vertical", gap=24), children=[small_a, small_b],
    )
    return Node(
        id="feature-mosaic", type="Component", name="Section/Feature Mosaic", componentId="section/feature-mosaic",
        frame=Rect(width=1200, height=548),
        layout=Layout(direction="horizontal", gap=24, padding=Padding(top=64, right=64, bottom=64, left=64)),
        style=Style(fills=[Fill(color=_PAPER)]), children=[large, side],
    )


def _quote() -> Node:
    quote = _recipe_text("quote-body", "Add a short, sourced customer quote here.",
                         {"fontSize": 32, "fontWeight": 520, "color": _INK, "lineHeight": 1.3})
    quote.name = "Quote/Body"
    quote.frame = Rect(width=880, height=96)
    author = _recipe_text("quote-author", "Customer name, role, organization",
                          {"fontSize": 14, "fontWeight": 500, "color": _MUTED, "lineHeight": 1.5})
    author.name = "Quote/Attribution"
    author.frame = Rect(width=280, height=22)
    return Node(
        id="quote-section", type="Component", name="Section/Quote", componentId="section/quote",
        frame=Rect(width=1200, height=360),
        layout=Layout(direction="vertical", gap=28, justify="center", padding=Padding(top=64, right=96, bottom=64, left=96)),
        style=Style(fills=[Fill(color=_SURFACE)]), children=[quote, author],
    )


def _footer() -> Node:
    brand = _recipe_text("footer-brand", "Brand", {"fontSize": 18, "fontWeight": 700, "color": _INK, "lineHeight": 1.4})
    brand.name = "Footer/Brand"
    brand.frame = Rect(width=180, height=26)
    links = []
    for idx, label in enumerate(("Overview", "Details", "Contact")):
        link = _recipe_text(f"footer-link-{idx}", label,
                            {"fontSize": 14, "fontWeight": 500, "color": _MUTED, "lineHeight": 1.5})
        link.name = f"Footer/Link/{label}"
        link.frame = Rect(width=72, height=22)
        links.append(link)
    link_group = Node(
        id="footer-links", type="Stack", name="Footer/Links", frame=Rect(width=264, height=22),
        layout=Layout(direction="horizontal", gap=24, align="center"), children=links,
    )
    legal = _recipe_text("footer-legal", "Legal notice",
                         {"fontSize": 13, "fontWeight": 400, "color": _MUTED, "lineHeight": 1.5})
    legal.name = "Footer/Legal"
    legal.frame = Rect(width=220, height=20)
    return Node(
        id="footer-minimal", type="Component", name="Footer/Minimal", componentId="footer/minimal",
        frame=Rect(width=1200, height=168),
        layout=Layout(direction="horizontal", gap=32, justify="space-between", align="center",
                      padding=Padding(top=48, right=48, bottom=48, left=48)),
        style=Style(fills=[Fill(color=_PAPER)], borderColor=_BORDER, borderWidth=1), children=[brand, link_group, legal],
    )


COMPONENTS: dict[str, dict] = {
    "button/primary": {"node": _button(True), "description": "高对比主按钮骨架"},
    "button/secondary": {"node": _button(False), "description": "中性描边次按钮骨架"},
    "card": {"node": _card(), "description": "卡片:标题 + 正文 + 链接"},
    "navbar": {"node": _navbar(), "description": "导航栏:Logo + 链接 + CTA"},
    "section/hero-split": {"node": _hero_split(), "description": "非对称 Hero:文案、双 CTA 与视觉区域"},
    "section/feature-mosaic": {"node": _feature_mosaic(), "description": "1+2 非对称功能拼贴,避免三等分卡片"},
    "section/quote": {"node": _quote(), "description": "引用区块骨架,发布前必须替换为真实来源", "requiresSource": True},
    "footer/minimal": {"node": _footer(), "description": "紧凑页脚:品牌、导航与版权"},
}


def list_components() -> list[dict]:
    def slots(node: Node) -> list[dict]:
        result = [{"id": child.id, "name": child.name, "type": child.type} for child in node.children]
        for child in node.children:
            result.extend(slots(child))
        return result

    return [
        {
            "id": cid,
            "name": component["node"].name,
            "description": component["description"],
            "requiresSource": bool(component.get("requiresSource")),
            "slots": slots(component["node"]),
        }
        for cid, component in sorted(COMPONENTS.items())
    ]


# ---------------------------------------------------------------- 画布→组件库

def register_component(component_id: str, node: Node, meta: dict | None = None) -> None:
    """把画布上任意子树提升为可复用组件 (component.create 的数据源)。

    组件插入 (component.insert) 时会重建子树 id 并打上 Component 类型。
    组件定义跟随协议模块生命周期 (重启后回退为内置组件库)。
    """
    COMPONENTS[component_id] = {
        "node": node.model_copy(deep=True),
        "description": (meta or {}).get("description", f"自定义组件:{node.name}"),
    }


def create_section_recipe(recipe_id: str, props: dict | None = None) -> Node:
    """Create a high-aesthetic Section Node from built-in recipes with custom titles/copy.

    Supported recipe_id: 'hero_split', 'feature_mosaic', 'bento_grid', 'navbar', 'quote', 'footer'
    """
    props = props or {}
    comp_key = recipe_id if recipe_id in COMPONENTS else f"section/{recipe_id}"
    if comp_key not in COMPONENTS:
        comp_key = "section/hero-split"

    base_node = COMPONENTS[comp_key]["node"].model_copy(deep=True)
    
    # Customize text fields if props are supplied
    title_text = props.get("title")
    subtitle_text = props.get("subtitle") or props.get("body")
    cta_text = props.get("ctaText")

    for child, _, _ in _walk_nodes(base_node):
        if title_text and child.name and "title" in child.name.lower() and child.content:
            child.content = title_text
        elif subtitle_text and child.name and "body" in child.name.lower() and child.content:
            child.content = subtitle_text
        elif cta_text and child.name and "action" in child.name.lower() and child.content:
            child.content = cta_text

    return base_node


def _walk_nodes(root: Node):
    """Utility to walk a node tree yielding (node, depth, parent)."""
    stack = [(root, 0, None)]
    while stack:
        curr, depth, parent = stack.pop()
        yield curr, depth, parent
        for c in reversed(curr.children):
            stack.append((c, depth + 1, curr))

