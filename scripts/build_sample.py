#!/usr/bin/env python3
"""build_sample.py — 生成示例源文件 (无真实文件时验证管线端到端)。

生成两个等价设计的源文件:
- fixtures/sample.framer.json   (Framer 导出形态)
- fixtures/sample.figma.json    (Figma REST API 形态)
同一棵"SaaS 落地页"设计,提取后应产出一致的节点树。
"""
from __future__ import annotations

import json
from pathlib import Path

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"


def framer_document() -> dict:
    """Framer 形态:节点有 frame/layoutProps/style,children 为数组。"""
    def text(id_: str, name: str, chars: str, size: float, color: str, w: float, h: float,
             x: float = 0, y: float = 0, weight: int = 400, align: str = "left") -> dict:
        return {
            "id": id_, "type": "webText", "name": name,
            "frame": {"x": x, "y": y, "width": w, "height": h},
            "characters": chars,
            "style": {
                "textStyle": {"fontFamily": "Inter", "fontSize": size,
                              "fontWeight": weight, "color": color,
                              "textAlign": align},
            },
        }

    return {
        "metadata": {"app": "Framer", "version": "sample"},
        "design": {
            "pages": [{
                "id": "page1", "type": "page", "name": "Landing",
                "children": [{
                    "id": "root", "type": "webFrame", "name": "Hero",
                    "frame": {"x": 0, "y": 0, "width": 1440, "height": 900},
                    "style": {"backgroundColor": "#0A0A0A"},
                    "children": [
                        {
                            "id": "nav", "type": "webStack", "name": "Navbar",
                            "frame": {"x": 0, "y": 0, "width": 1440, "height": 80},
                            "layoutProps": {"direction": "horizontal", "gap": 16,
                                            "padding": {"left": 48, "right": 48, "top": 0, "bottom": 0},
                                            "alignment": "center"},
                            "children": [
                                text("logo", "Logo", "Acme", 20, "#FFFFFF", 80, 32, weight=700),
                                text("nav-btn", "CTA", "Get Started →", 16, "#FFFFFF", 140, 40,
                                     weight=500),
                            ],
                        },
                        {
                            "id": "hero-stack", "type": "webStack", "name": "HeroContent",
                            "frame": {"x": 0, "y": 80, "width": 1440, "height": 820},
                            "layoutProps": {"direction": "vertical", "gap": 24,
                                            "alignment": "center", "distribution": "center"},
                            "children": [
                                text("h1", "Headline", "Design at the speed of thought",
                                     72, "#FFFFFF", 900, 176, weight=700),
                                text("sub", "Subtitle",
                                     "Ship beautiful product pages with an AI design agent.",
                                     24, "#B0B0B0", 700, 36),
                                {
                                    "id": "btn-row", "type": "webStack", "name": "Buttons",
                                    "frame": {"x": 0, "y": 0, "width": 420, "height": 56},
                                    "layoutProps": {"direction": "horizontal", "gap": 16,
                                                    "alignment": "center"},
                                    "children": [
                                        {
                                            "id": "btn-primary", "type": "webFrame", "name": "Primary",
                                            "frame": {"width": 200, "height": 56},
                                            # 按钮必须自己居中标签。没有 layoutProps 时导入器
                                            # 只能退回 direction:none + align:start, 文字会贴在
                                            # 药丸左上角 — 这是 demo 打开后第一眼就能看到的缺陷。
                                            "layoutProps": {"direction": "horizontal",
                                                            "alignment": "center",
                                                            "distribution": "center"},
                                            "style": {"backgroundColor": "#6E56CF",
                                                      "borderRadius": 12},
                                            "children": [
                                                text("btn-label", "Label", "Try free", 18,
                                                     "#FFFFFF", 100, 24, align="center"),
                                            ],
                                        },
                                    ],
                                },
                            ],
                        },
                    ],
                }],
            }],
        },
    }


def figma_document() -> dict:
    """Figma REST 形态:节点有 type(大写)/absoluteBoundingBox/fills 等。"""
    def rect(id_: str, name: str, x: float, y: float, w: float, h: float,
             **extra) -> dict:
        return {"id": id_, "name": name, "type": "RECTANGLE",
                "absoluteBoundingBox": {"x": x, "y": y, "width": w, "height": h}, **extra}

    def text(id_: str, name: str, chars: str, size: float, color: list, w: float, h: float,
             x: float = 0, y: float = 0, weight: int = 400, align: str = "left") -> dict:
        return {
            "id": id_, "name": name, "type": "TEXT", "characters": chars,
            "absoluteBoundingBox": {"x": x, "y": y, "width": w, "height": h},
            "textAlignHorizontal": align.upper(),
            "style": {"fontFamily": "Inter", "fontSize": size, "fontWeight": weight},
            "fills": [{"type": "SOLID", "color": {"r": color[0]/255, "g": color[1]/255,
                                                  "b": color[2]/255, "a": 1}}],
        }

    return {
        "document": {
            "type": "CANVAS", "id": "page1", "name": "Landing",
            "children": [{
                "id": "root", "name": "Hero", "type": "FRAME",
                "absoluteBoundingBox": {"x": 0, "y": 0, "width": 1440, "height": 900},
                "backgroundColor": {"r": 0.04, "g": 0.04, "b": 0.04, "a": 1},
                "fills": [{"type": "SOLID",
                           "color": {"r": 0.04, "g": 0.04, "b": 0.04, "a": 1}}],
                "children": [
                    {
                        "id": "nav", "name": "Navbar", "type": "FRAME",
                        "absoluteBoundingBox": {"x": 0, "y": 0, "width": 1440, "height": 80},
                        "layoutMode": "HORIZONTAL", "itemSpacing": 16,
                        "paddingLeft": 48, "paddingRight": 48,
                        "counterAxisAlignItems": "CENTER",
                        "children": [
                            text("logo", "Logo", "Acme", 20, [255, 255, 255], 80, 32, weight=700),
                            text("nav-btn", "CTA", "Get Started →", 16, [255, 255, 255], 140, 40,
                                 weight=500),
                        ],
                    },
                    {
                        "id": "hero-stack", "name": "HeroContent", "type": "FRAME",
                        "absoluteBoundingBox": {"x": 0, "y": 80, "width": 1440, "height": 820},
                        "layoutMode": "VERTICAL", "itemSpacing": 24,
                        "counterAxisAlignItems": "CENTER",
                        "primaryAxisAlignItems": "CENTER",
                        "children": [
                            text("h1", "Headline", "Design at the speed of thought", 72,
                                 [255, 255, 255], 900, 176, weight=700),
                            text("sub", "Subtitle",
                                 "Ship beautiful product pages with an AI design agent.",
                                 24, [176, 176, 176], 700, 36),
                            {
                                "id": "btn-row", "name": "Buttons", "type": "FRAME",
                                "absoluteBoundingBox": {"x": 0, "y": 0, "width": 420, "height": 56},
                                "layoutMode": "HORIZONTAL", "itemSpacing": 16,
                                "counterAxisAlignItems": "CENTER",
                                "children": [
                                    {
                                        "id": "btn-primary", "name": "Primary", "type": "FRAME",
                                        "absoluteBoundingBox": {"x": 0, "y": 0, "width": 200, "height": 56},
                                        # 与 Framer 侧等价: 两个源必须提取出同样的
                                        # direction/align/justify (test_two_sources_extract_identically)。
                                        "layoutMode": "HORIZONTAL",
                                        "counterAxisAlignItems": "CENTER",
                                        "primaryAxisAlignItems": "CENTER",
                                        "cornerRadius": 12,
                                        "fills": [{"type": "SOLID",
                                                   "color": {"r": 110/255, "g": 86/255, "b": 207/255, "a": 1}}],
                                        "children": [
                                            text("btn-label", "Label", "Try free", 18,
                                                 [255, 255, 255], 100, 24, align="center"),
                                        ],
                                    },
                                ],
                            },
                        ],
                    },
                ],
            }],
        },
    }


def main() -> None:
    FIXTURES.mkdir(parents=True, exist_ok=True)
    for name, obj in (("sample.framer.json", framer_document()),
                      ("sample.figma.json", figma_document())):
        (FIXTURES / name).write_text(
            json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(f"✓ {FIXTURES / name}")


if __name__ == "__main__":
    main()
