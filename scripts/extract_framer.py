#!/usr/bin/env python3
"""extract_framer.py — Framer 项目导出 JSON → 本地规范化节点树。

用法:
    python3 scripts/extract_framer.py <输入.json> [--out canvas/state.json]

Framer 没有公开稳定的导出 schema,因此解析器是防御式的:
自动定位节点树根,按类型名 + 字段形态映射到本地 Node 模型。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Optional

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.local_framer.models import (  # noqa: E402
    Layout, Node, NodeTree, Padding, Rect, Style, TextStyle,
)

# Framer 内部类型名 → 本地类型。查表前统一转小写,故 key 全小写。
TYPE_MAP = {
    "frame": "Frame", "webframe": "Frame", "page": "Frame",
    "stack": "Stack", "webstack": "Stack",
    "text": "Text", "webtext": "Text",
    "image": "Image", "webimage": "Image",
    "vector": "Vector", "svg": "Vector",
    "component": "Component", "webcomponent": "Component",
}
TYPE_HINTS = {
    "children": ["Frame", "Stack"],        # 有子节点默认容器
    "characters": ["Text"],                # 有文本内容
    "svg": ["Vector"],
}


# ---------------------------------------------------------------- 定位节点树

def find_root(obj: Any, depth: int = 0) -> Optional[dict]:
    """在任意深度递归找一个"最像根节点"的 dict:有 children 且类型可映射。"""
    if depth > 12:
        return None
    if isinstance(obj, dict):
        if looks_like_node(obj):
            return obj
        for v in obj.values():
            hit = find_root(v, depth + 1)
            if hit:
                return hit
    elif isinstance(obj, list):
        for v in obj:
            hit = find_root(v, depth + 1)
            if hit:
                return hit
    return None


def looks_like_node(d: dict) -> bool:
    if not isinstance(d.get("children"), list):
        return False
    t = str(d.get("type", "")).lower()
    if t in TYPE_MAP:
        return True
    return any(d.get(k) is not None for k in ("characters", "svg", "webFrame"))


def collect_children(d: dict) -> list[dict]:
    kids = d.get("children") or []
    if isinstance(kids, dict):  # Framer 有时 children 是 {id: node}
        return list(kids.values())
    return [k for k in kids if isinstance(k, dict)]


# ---------------------------------------------------------------- 字段映射

def num(v: Any, default: float = 0.0) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def rect_of(d: dict) -> Rect:
    frame = d.get("frame") or d.get("bounds") or {}
    x = num(frame.get("x", d.get("x", 0)))
    y = num(frame.get("y", d.get("y", 0)))
    w = num(frame.get("width", d.get("width", 1440)), 1440)
    h = num(frame.get("height", d.get("height", 900)), 900)
    return Rect(x=x, y=y, width=max(w, 1.0), height=max(h, 1.0))


def layout_of(d: dict) -> Layout:
    props = d.get("layoutProps") or d.get("layout") or {}
    direction_raw = str(props.get("direction", d.get("layoutDirection", ""))).lower()
    if "vertical" in direction_raw:
        direction = "vertical"
    elif "horizontal" in direction_raw:
        direction = "horizontal"
    else:
        direction = "none"

    pad = props.get("padding") or {}
    if isinstance(pad, (int, float)):
        padding = Padding(top=int(pad), right=int(pad), bottom=int(pad), left=int(pad))
    else:
        padding = Padding(
            top=int(num(pad.get("top", pad.get("t", 0)))),
            right=int(num(pad.get("right", pad.get("r", 0)))),
            bottom=int(num(pad.get("bottom", pad.get("b", 0)))),
            left=int(num(pad.get("left", pad.get("l", 0)))),
        )
    return Layout(
        direction=direction,
        gap=int(num(props.get("gap", 0))),
        padding=padding,
        align=_align_of(props.get("alignment", props.get("align", "start"))),
        justify=_justify_of(props.get("distribution", "start")),
    )


def _align_of(v: Any) -> str:
    s = str(v).lower()
    if "center" in s:
        return "center"
    if "end" in s or "right" in s or "bottom" in s:
        return "end"
    if "stretch" in s:
        return "stretch"
    return "start"


def _justify_of(v: Any) -> str:
    s = str(v).lower()
    if "space-between" in s:
        return "space-between"
    if "center" in s:
        return "center"
    if "end" in s:
        return "end"
    return "start"


def style_of(d: dict) -> Style:
    style = d.get("style") or d.get("props") or {}
    fill = (
        style.get("backgroundColor") or style.get("background") or style.get("fill")
        or d.get("backgroundColor")
    )
    border_color = style.get("borderColor") or d.get("borderColor")
    radius = style.get("borderRadius", d.get("borderRadius", 0))
    opacity = style.get("opacity", d.get("opacity", 1.0))

    shadow = None
    if isinstance(style.get("boxShadow"), str) and style["boxShadow"]:
        shadow = {"raw": style["boxShadow"]}
    elif isinstance(style.get("boxShadow"), dict):
        shadow = style["boxShadow"]

    text_style = None
    ts = style.get("textStyle") or {}
    if ts:
        text_style = TextStyle(
            fontFamily=ts.get("fontFamily", "Inter"),
            fontSize=num(ts.get("fontSize", 16), 16),
            fontWeight=ts.get("fontWeight", 400),
            color=ts.get("color", "#111111"),
            textAlign=_text_align_of(ts.get("textAlign", style.get("textAlign"))),
        )
    return Style(
        fill=_css_color(fill) if fill else None,
        borderColor=_css_color(border_color) if border_color else None,
        borderWidth=int(num(style.get("borderWidth", 0))),
        borderRadius=num(radius),
        opacity=num(opacity, 1.0),
        shadow=shadow,
        text=text_style,
    )


def _text_align_of(v: Any) -> str:
    """Framer 的对齐词表比模型宽 (justify/start/end),收敛到 left|center|right。"""
    s = str(v or "").lower()
    if "center" in s or "middle" in s:
        return "center"
    if "right" in s or s == "end":
        return "right"
    return "left"


def _css_color(v: Any) -> str:
    """统一为规范化颜色:alpha=1 时输出 hex,否则 rgba()。"""
    if isinstance(v, str):
        return v
    if isinstance(v, dict):  # {r,g,b,a} 0-1 → hex / rgba()
        r = int(round(num(v.get("r", 0)) * 255))
        g = int(round(num(v.get("g", 0)) * 255))
        b = int(round(num(v.get("b", 0)) * 255))
        a = num(v.get("a", 1), 1)
        if a >= 1.0:
            return f"#{r:02X}{g:02X}{b:02X}"
        return f"rgba({r},{g},{b},{a})"
    return str(v)


def content_of(d: dict) -> str:
    return d.get("characters") or d.get("content") or ""


# ---------------------------------------------------------------- 转换

def convert(d: dict) -> Node:
    type_raw = str(d.get("type", "")).lower()
    node_type = TYPE_MAP.get(type_raw, _infer_type(d))

    layout = layout_of(d)
    # Frame + 自动布局 → Stack, 与 Figma 侧同一规则 (extract_figma.convert)。
    # 两个导入器必须对同一语义给出同一类型, 否则双源提取结果会漂移。
    if node_type == "Frame" and layout.direction != "none":
        node_type = "Stack"

    style = style_of(d)
    if node_type == "Text" and not style.text:
        style = style.model_copy(update={"text": TextStyle(color=style.fill or "#111111")})

    src = d.get("src") or d.get("image") or (
        d.get("assets", {}).get("url") if isinstance(d.get("assets"), dict) else None
    )
    return Node(
        id=str(d.get("id") or f"n_{id(d)}"),
        type=node_type,
        name=d.get("name") or d.get("id") or "Frame",
        frame=rect_of(d),
        layout=layout,
        style=style,
        content=content_of(d),
        src=str(src) if src else None,
        children=[convert(c) for c in collect_children(d)],
    )


def _infer_type(d: dict) -> str:
    if d.get("characters") is not None:
        return "Text"
    if d.get("svg"):
        return "Vector"
    if d.get("src") or d.get("image"):
        return "Image"
    if isinstance(d.get("children"), (list, dict)) and d.get("children"):
        return "Stack"
    return "Frame"


# ---------------------------------------------------------------- main

def extract(path: Path) -> NodeTree:
    raw = json.loads(path.read_text(encoding="utf-8"))
    root = find_root(raw)
    if root is None:
        raise ValueError("未能在文件中定位到 Framer 节点树")
    node = convert(root)
    return NodeTree(root=node, version=1)


def main() -> None:
    ap = argparse.ArgumentParser(description="Framer 导出 → 本地节点树")
    ap.add_argument("input", type=Path, help="Framer 项目导出 .json")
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
