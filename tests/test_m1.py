"""M1 提取管线测试:双源一致 + 布局正确。"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.local_framer.models import NodeTree  # noqa: E402
from src.local_framer.layout import resolve_layout  # noqa: E402


@pytest.fixture(scope="module")
def state() -> dict:
    subprocess.run([sys.executable, "scripts/build_sample.py"], cwd=ROOT, check=True)
    subprocess.run([sys.executable, "scripts/extract_framer.py", "fixtures/sample.framer.json"],
                   cwd=ROOT, check=True, capture_output=True)
    subprocess.run([sys.executable, "scripts/extract_figma.py", "fixtures/sample.figma.json",
                    "--out", "canvas/state.figma.json"],
                   cwd=ROOT, check=True, capture_output=True)
    return json.loads((ROOT / "canvas" / "state.json").read_text(encoding="utf-8"))


def test_two_sources_extract_identically(state):
    figma = json.loads((ROOT / "canvas" / "state.figma.json").read_text(encoding="utf-8"))

    def flat(n, p=""):
        yield (p + "/" + n["name"], n["type"], n["style"].get("fill"),
               n["layout"]["direction"], n["layout"]["align"], n["layout"]["justify"])
        for c in n["children"]:
            yield from flat(c, p + "/" + n["name"])

    assert sorted(flat(state["root"])) == sorted(flat(figma["root"]))


def test_layout_centers_children(state):
    tree = NodeTree.model_validate(state)
    layout = resolve_layout(tree.root)
    h1 = layout["h1"]
    sub = layout["sub"]
    btns = layout["btn-row"]
    # 垂直栈 justify=center:整体居中
    assert h1.x == pytest.approx(270.0)
    assert sub.x == pytest.approx(370.0)
    assert btns.x == pytest.approx(510.0)
    # 相邻间距 = gap 24
    assert sub.y - (h1.y + h1.height) == pytest.approx(24.0)


def test_navbar_vertical_center(state):
    tree = NodeTree.model_validate(state)
    layout = resolve_layout(tree.root)
    logo = layout["logo"]
    cta = layout["nav-btn"]
    # 80px 高的 navbar,内容垂直居中
    assert logo.y == pytest.approx(24.0)
    assert cta.y == pytest.approx(20.0)
