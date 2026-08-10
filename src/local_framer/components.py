"""内置设计系统组件库 — protocol 的 component.insert 数据源。

组件是"带语义的原型节点树",插入画布时复制并挂到指定父节点。
组件定义独立于画布状态,可扩展到从设计文件提取 (design_tokens/components.json)。
"""
from __future__ import annotations

from .models import Fill, Layout, Node, Padding, Rect, Style, TextStyle, text

_RADIUS = 12.0
_BRAND = "#6E56CF"


def _button(primary: bool = True) -> Node:
    fill = _BRAND if primary else "#FFFFFF"
    color = "#FFFFFF" if primary else "#111111"
    border = None if primary else "#E4E4E7"
    label = text("label", "Button", {"fontSize": 16, "fontWeight": 600, "color": color})
    label.frame = Rect(width=80, height=24)
    return Node(
        id="btn",
        type="Component", name="Button/Primary" if primary else "Button/Secondary",
        componentId="button/primary" if primary else "button/secondary",
        frame=Rect(width=140, height=48),
        layout=Layout(direction="horizontal", gap=0,
                      padding=Padding(left=20, right=20), align="center"),
        style=Style(fills=[Fill(color=fill)], borderRadius=_RADIUS, borderColor=border, borderWidth=1 if not primary else 0),
        children=[label],
    )


def _card() -> Node:
    title = text("title", "Card title", {"fontSize": 18, "fontWeight": 600})
    title.frame = Rect(width=240, height=24)
    body = text("body", "Supporting text that describes the card content.",
                {"fontSize": 14, "color": "#71717A"})
    body.frame = Rect(width=240, height=40)
    btn = text("cta", "Learn more →", {"fontSize": 14, "fontWeight": 600, "color": _BRAND})
    btn.frame = Rect(width=100, height=20)
    return Node(
        id="card",
        type="Component", name="Card", componentId="card",
        frame=Rect(width=280, height=200),
        layout=Layout(direction="vertical", gap=12, padding=Padding(top=16, right=16, bottom=16, left=16),
                      align="start"),
        style=Style(fills=[Fill(color="#FFFFFF")], borderRadius=16,
                    shadow={"offsetX": 0, "offsetY": 8, "blur": 24, "color": "rgba(0,0,0,0.08)"}),
        children=[title, body, btn],
    )


def _navbar() -> Node:
    logo = text("logo", "Acme", {"fontSize": 20, "fontWeight": 700})
    logo.frame = Rect(width=80, height=28)
    links = text("links", "Features  Pricing  Docs", {"fontSize": 15, "color": "#52525B"})
    links.frame = Rect(width=200, height=22)
    cta = text("cta", "Get Started", {"fontSize": 15, "fontWeight": 600, "color": "#FFFFFF"})
    cta.frame = Rect(width=90, height=22)
    cta_btn = Node(
        id="cta-btn", type="Frame", name="CTA", frame=Rect(width=120, height=40),
        layout=Layout(direction="horizontal", align="center"),
        style=Style(fills=[Fill(color=_BRAND)], borderRadius=8), children=[cta],
    )
    return Node(
        id="navbar",
        type="Component", name="Navbar", componentId="navbar",
        frame=Rect(width=1200, height=64),
        layout=Layout(direction="horizontal", gap=32,
                      padding=Padding(left=48, right=48), align="center"),
        style=Style(fills=[Fill(color="#0A0A0A")]),
        children=[logo, links, cta_btn],
    )


COMPONENTS: dict[str, dict] = {
    "button/primary": {"node": _button(True), "description": "主按钮,品牌色背景"},
    "button/secondary": {"node": _button(False), "description": "次按钮,白底描边"},
    "card": {"node": _card(), "description": "卡片:标题 + 正文 + 链接"},
    "navbar": {"node": _navbar(), "description": "导航栏:Logo + 链接 + CTA"},
}


def list_components() -> list[dict]:
    return [{"id": cid, "name": c["node"].name, "description": c["description"]}
            for cid, c in sorted(COMPONENTS.items())]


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
