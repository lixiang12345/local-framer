#!/usr/bin/env python3
"""extract_tokens.py — 从节点树提取设计 tokens (色板/字号/间距)。

用法:
    python3 scripts/extract_tokens.py canvas/state.json [--out design_tokens/tokens.json]
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.local_framer.models import Node  # noqa: E402


def walk(node: Node):
    yield node
    for c in node.children:
        yield from walk(c)


def extract(root: Node) -> dict:
    colors: Counter = Counter()
    fonts: Counter = Counter()
    sizes: Counter = Counter()
    radii: Counter = Counter()
    gaps: Counter = Counter()

    for n in walk(root):
        s = n.style
        if s.fill and (s.fill.startswith("#") or s.fill.startswith("rgba")):
            colors[s.fill] += 1
        if s.text:
            colors[s.text.color] += 1
            fonts[f"{s.text.fontFamily}:{s.text.fontWeight}"] += 1
            sizes[round(s.text.fontSize)] += 1
        if s.borderRadius:
            radii[round(s.borderRadius)] += 1
        if n.layout.direction != "none" and n.layout.gap:
            gaps[n.layout.gap] += 1

    def top(c: Counter) -> list:
        return [k for k, _ in c.most_common()]

    return {
        "colors": top(colors),
        "typography": {
            "fontFamilies": sorted({f.split(":")[0] for f in fonts}),
            "fontWeights": sorted({f.split(":")[1] for f in fonts}),
            "fontSizes": sorted(sizes),
        },
        "radius": sorted(radii),
        "spacing": sorted(gaps),
        "stats": {"nodes": root.count()},
    }


def main() -> None:
    ap = argparse.ArgumentParser(description="从节点树提取设计 tokens")
    ap.add_argument("state", type=Path, help="canvas/state.json")
    ap.add_argument("--out", type=Path, default=Path("design_tokens/tokens.json"))
    args = ap.parse_args()

    data = json.loads(args.state.read_text(encoding="utf-8"))
    root = Node.model_validate(data["root"])
    tokens = extract(root)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(
        json.dumps(tokens, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"✓ tokens → {args.out}  ({len(tokens['colors'])} 色 / {len(tokens['typography']['fontSizes'])} 字号)")


if __name__ == "__main__":
    main()
