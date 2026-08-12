#!/usr/bin/env python3
"""extract_figma.py — Figma 文档 → 本地规范化节点树。

支持两种输入:
1. REST API 返回的 document JSON (https://www.figma.com/developers/api)
2. 本地 .fig 文件 (zip 容器,内含 document.json)

用法:
    python3 scripts/extract_figma.py design.json [--out canvas/state.json]
    python3 scripts/extract_figma.py design.fig  [--out canvas/state.json]
"""
from __future__ import annotations

import argparse
import json
import sys
import zipfile
from pathlib import Path
from typing import Any, Optional

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.local_framer.models import (  # noqa: E402
    Layout, Node, NodeTree, Padding, Rect, Style, TextStyle,
)

# Figma node.type → 本地类型
TYPE_MAP = {
    "FRAME": "Frame", "CANVAS": "Frame", "SECTION": "Frame",
    "GROUP": "Stack",
    "RECTANGLE": "Frame",
    "TEXT": "Text",
    "ELLIPSE": "Vector", "VECTOR": "Vector", "LINE": "Vector",
    "COMPONENT": "Component", "COMPONENT_SET": "Component",
    "INSTANCE": "Component",
}

# 自动布局相关的 Figma 字段
LAYOUT_MODES = {"HORIZONTAL": "horizontal", "VERTICAL": "vertical"}
ALIGN_MAP = {"MIN": "start", "CENTER": "center", "MAX": "end", "STRETCH": "stretch"}


# ---------------------------------------------------------------- 输入加载

def load_document(path: Path) -> dict:
    """.fig(zip) → document dict;.json → 直接读。"""
    if path.suffix.lower() == ".fig":
        with zipfile.ZipFile(path) as zf:
            names = zf.namelist()
            if "document.json" in names:
                return json.loads(zf.read("document.json"))
            # payload.json 在新版 .fig 中可能是 protobuf 序列化
            if "payload.json" in names:
                data = json.loads(zf.read("payload.json"))
                if isinstance(data, dict) and "document" in data:
                    return data["document"]
                raise ValueError(
                    "该 .fig 的 payload.json 是 protobuf 序列化,"
                    "请改用 Figma REST API 导出 JSON (documents/rest API)"
                )
            raise ValueError(f".fig 中未找到 document.json,内容: {names}")
    return json.loads(path.read_text(encoding="utf-8"))


# ---------------------------------------------------------------- 字段映射

def num(v: Any, default: float = 0.0) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def color_to_css(color: Optional[dict], opacity: Optional[float] = None) -> Optional[str]:
    if not color:
        return None
    a = num(color.get("a", 1.0), 1.0)
    if opacity is not None:
        a *= opacity
    r, g, b = (int(round(num(color.get(k, 0)) * 255)) for k in ("r", "g", "b"))
    if a >= 1.0:
        return f"#{r:02X}{g:02X}{b:02X}"
    return f"rgba({r},{g},{b},{a})"


def rect_of(d: dict) -> Rect:
    b = d.get("absoluteBoundingBox") or {}
    return Rect(
        x=num(b.get("x")), y=num(b.get("y")),
        width=max(num(b.get("width"), 1440), 1.0),
        height=max(num(b.get("height"), 900), 1.0),
    )


def layout_of(d: dict) -> Layout:
    mode = LAYOUT_MODES.get(d.get("layoutMode", "NONE"), "none")
    pad_l = int(num(d.get("paddingLeft", 0)))
    pad_r = int(num(d.get("paddingRight", 0)))
    pad_t = int(num(d.get("paddingTop", 0)))
    pad_b = int(num(d.get("paddingBottom", 0)))
    if d.get("paddingLeft") is None and d.get("paddingTop") is None:
        pad = d.get("padding") or {}
        if isinstance(pad, dict):
            pad_l = pad_r = int(num(pad.get("left", 0)))
            pad_t = pad_b = int(num(pad.get("top", 0)))
    return Layout(
        direction=mode,
        gap=int(num(d.get("itemSpacing", 0))),
        padding=Padding(top=pad_t, right=pad_r, bottom=pad_b, left=pad_l),
        align=ALIGN_MAP.get(d.get("counterAxisAlignItems", "MIN"), "start"),
        justify=_justify_of(d.get("primaryAxisAlignItems", "MIN")),
        wrap=d.get("layoutWrap") == "WRAP",
    )


def _justify_of(v: str) -> str:
    if v == "SPACE_BETWEEN":
        return "space-between"
    if v == "CENTER":
        return "center"
    if v == "MAX":
        return "end"
    return "start"


def _text_align_of(v: Any) -> str:
    """Figma 还有 JUSTIFIED,而模型只收 left|center|right — 不收敛会直接抛验证错。"""
    s = str(v or "").lower()
    if s == "center":
        return "center"
    if s == "right":
        return "right"
    return "left"


def fill_of(d: dict) -> Optional[str]:
    fills = d.get("fills") or []
    solid = next((f for f in fills if f.get("type") == "SOLID" and f.get("visible", True)), None)
    if solid:
        return color_to_css(solid.get("color"), solid.get("opacity"))
    grad = next((f for f in fills if f.get("type", "").startswith("GRADIENT")), None)
    if grad:
        stops = grad.get("gradientStops") or []
        c = [
            f"{color_to_css(s.get('color'), s.get('opacity'))} {int(num(s.get('position', 0), 0) * 100)}%"
            for s in stops
        ]
        kind = grad["type"].replace("GRADIENT_", "").title()
        return f"linear-gradient({', '.join(c)})" if kind == "Linear" else (
            f"radial-gradient({', '.join(c)})"
        )
    return None


def style_of(d: dict) -> Style:
    # 阴影
    shadow = None
    for fx in d.get("effects") or []:
        if fx.get("type") == "DROP_SHADOW" and fx.get("visible", True):
            c = color_to_css(fx.get("color"), fx.get("opacity"))
            shadow = {
                "offsetX": num(fx.get("offset", {}).get("x", 0)),
                "offsetY": num(fx.get("offset", {}).get("y", 0)),
                "blur": num(fx.get("radius", 0)),
                "color": c or "#000000",
            }
            break

    radius = num(d.get("cornerRadius", 0))
    if radius == 0 and isinstance(d.get("rectangleCornerRadii"), list):
        radii = d["rectangleCornerRadii"]
        radius = num(radii[0], 0)

    # 文本
    text_style = None
    if d.get("type") == "TEXT":
        s = d.get("style") or {}
        text_style = TextStyle(
            fontFamily=s.get("fontFamily", "Inter"),
            fontSize=num(s.get("fontSize", 16), 16),
            fontWeight=s.get("fontWeight", 400),
            lineHeight=num(s.get("lineHeightPx")) or None,
            letterSpacing=num(s.get("letterSpacing", 0)),
            color=color_to_css((d.get("fills") or [{}])[0].get("color"),
                               (d.get("fills") or [{}])[0].get("opacity")) or "#111111",
            textAlign=_text_align_of(d.get("textAlignHorizontal")),
        )

    border = next((f for f in d.get("strokes") or [] if f.get("type") == "SOLID"), None)
    fill = None if d.get("type") == "TEXT" else fill_of(d)  # Text 颜色在 style.text 里
    return Style(
        fill=fill,
        borderColor=color_to_css(border.get("color"), border.get("opacity")) if border else None,
        borderWidth=int(num(d.get("strokeWeight", 0))),
        borderRadius=radius,
        shadow=shadow,
        text=text_style,
    )


def constraints_of(d: dict):
    from src.local_framer.models import Constraints
    return Constraints(
        grow=d.get("layoutGrow") == 1,
        stretch=d.get("layoutAlign") == "STRETCH",
    )


# ---------------------------------------------------------------- 转换

def convert(d: dict) -> Node:
    # FRAME + auto-layout → Stack (自动布局容器);否则按类型映射
    if d.get("type") == "FRAME" and d.get("layoutMode", "NONE") != "NONE":
        node_type = "Stack"
    else:
        node_type = TYPE_MAP.get(d.get("type", ""), "Frame")
    # 资源:填充图 / 图片节点
    src = None
    fills = d.get("fills") or []
    img = next((f for f in fills if f.get("type") == "IMAGE" and f.get("visible", True)), None)
    if img:
        ref = img.get("imageRef") or img.get("imageHash")
        if ref:
            src = f"figma://{ref}"

    return Node(
        id=d.get("id", ""),
        type=node_type,
        name=d.get("name", "Frame"),
        frame=rect_of(d),
        layout=layout_of(d),
        style=style_of(d),
        constraints=constraints_of(d),
        content=d.get("characters", ""),
        src=src,
        children=[convert(c) for c in d.get("children") or []],
    )


# ---------------------------------------------------------------- main

def extract(path: Path) -> NodeTree:
    doc = load_document(path)
    tree = doc.get("document") if "document" in doc and isinstance(doc.get("document"), dict) else doc
    node = convert(tree)
    return NodeTree(root=node, version=1)


def main() -> None:
    ap = argparse.ArgumentParser(description="Figma → 本地节点树")
    ap.add_argument("input", type=Path, help=".fig 文件或 REST API document.json")
    ap.add_argument("--out", type=Path, default=Path("canvas/state.json"))
    args = ap.parse_args()

    tree = extract(args.input)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(
        json.dumps(tree.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"✓ {args.input.name} → {args.out}  ({tree.count()} 节点)")


if __name__ == "__main__":
    main()
