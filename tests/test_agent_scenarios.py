"""Deterministic Design Agent scenario matrix.

These tests intentionally exercise the real protocol and quality layers with a
fake provider boundary. They are cheap enough for every change and cover the
workflow classes that matter when aligning with a Framer-style design agent.
"""
from __future__ import annotations

import asyncio
import copy
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from server import main
from src.local_framer.models import Breakpoint, DesignBrief, Fill, Layout, Node, NodeTree, Rect, Style, TextStyle
from src.local_framer.protocol import execute
from src.local_framer.quality import audit_tree
from src.local_framer.store import Store


def _text(node_id: str, content: str, width: float = 360) -> Node:
    return Node(
        id=node_id,
        type="Text",
        name=node_id,
        content=content,
        frame=Rect(width=width, height=48),
        style=Style(text=TextStyle(color="#191919", fontSize=24, lineHeight=1.3)),
    )


def _scenario_tree(kind: str) -> NodeTree:
    if kind == "landing":
        root = Node(
            id="landing",
            type="Frame",
            name="Landing",
            frame=Rect(width=1440, height=1200),
            layout=Layout(direction="vertical", gap=32),
            style=Style(fills=[Fill(color="#FFFFFF")]),
            children=[
                Node(id="hero", type="Stack", name="Hero", layout=Layout(direction="horizontal"), children=[
                    _text("hero-title", "Move through the city"),
                    Node(id="hero-image", type="Image", name="City bike", src="https://images.example/bike.jpg"),
                    _text("hero-cta", "Book a test ride", width=180),
                ]),
                Node(id="story", type="Stack", name="Product story", children=[_text("story-copy", "Designed for daily movement")]),
                Node(id="footer", type="Stack", name="Footer", children=[_text("footer-copy", "VELA Urban Mobility")]),
            ],
        )
        tree = NodeTree(root=root)
        tree.designBrief = DesignBrief(pageType="Product landing page", objective="Launch VELA", audience="City riders", brand="VELA")
        return tree
    if kind == "dashboard":
        return NodeTree(root=Node(
            id="dashboard", type="Frame", name="Dashboard", frame=Rect(width=1440, height=1000),
            layout=Layout(direction="vertical"), children=[
                Node(id="nav", type="Stack", name="Navigation"),
                Node(id="stats", type="Stack", name="Stats", children=[_text("stat-title", "Revenue")]),
                Node(id="chart", type="Frame", name="Chart"),
            ],
        ))
    if kind == "mobile":
        tree = NodeTree(root=Node(
            id="mobile", type="Frame", name="Mobile screen", frame=Rect(width=390, height=844),
            layout=Layout(direction="vertical"), children=[_text("mobile-title", "Your day, in focus")],
        ))
        tree.breakpoints = [
            Breakpoint(id="desktop", name="Desktop", width=1440),
            Breakpoint(id="tablet", name="Tablet", width=768),
            Breakpoint(id="mobile", name="Mobile", width=390),
        ]
        return tree
    if kind == "multi-page":
        root = Node(id="project", type="Frame", name="Project", children=[
            Node(id="home", type="Frame", name="Home"),
            Node(id="about", type="Frame", name="About"),
            Node(id="navigation", type="Stack", name="Navigation"),
        ])
        return NodeTree.model_validate({
            "root": root.model_dump(),
            "pages": [
                {"id": "home", "name": "Home", "rootNodeId": "home"},
                {"id": "about", "name": "About", "rootNodeId": "about"},
            ],
            "activePageId": "home",
        })
    raise AssertionError(kind)


@pytest.mark.parametrize("kind", ["landing", "dashboard", "mobile"])
def test_scenario_quality_reports_are_deterministic(kind: str) -> None:
    first = audit_tree(_scenario_tree(kind))
    second = audit_tree(_scenario_tree(kind))
    assert first == second
    assert first["status"] in {"complete", "needs-fixes", "incomplete"}
    assert "summary" in first and "issues" in first


def test_mobile_scenario_has_explicit_responsive_target() -> None:
    tree = _scenario_tree("mobile")
    tree.breakpoints[1].overrides["mobile-title"] = {"style.text.fontSize": 20}
    tree.breakpoints[2].overrides["mobile-title"] = {"style.text.fontSize": 18}
    report = audit_tree(tree)
    assert "missing-responsive-breakpoints" not in {issue["code"] for issue in report["issues"]}


def test_multi_page_scenario_keeps_navigation_out_of_page_directory() -> None:
    tree = _scenario_tree("multi-page")
    store = Store(tree)
    listed = execute(store, "page.list", {})
    assert [page["id"] for page in listed["pages"]] == ["home", "about"]
    assert listed["activePageId"] == "home"
    execute(store, "page.set_active", {"pageId": "about"})
    execute(store, "node.create", {"type": "Text", "nodeId": "about-copy", "props": {"content": "About us"}})
    assert store.get("about").get("about-copy") is not None
    assert store.get("home").get("about-copy") is None


def test_reference_redesign_preserves_bounded_multimodal_payload(monkeypatch) -> None:
    images = ["data:image/jpeg;base64," + "a" * 100]
    assert main._sanitize_ref_images(images) == images
    assert main._sanitize_ref_images(["javascript:alert(1)", *images]) == images
    assert main._sanitize_ref_images(["data:text/html;base64," + "a" * 10]) == []


def test_failed_scenario_rolls_back_and_exposes_retryable_terminal_turn(monkeypatch) -> None:
    store = Store(_scenario_tree("dashboard"))
    baseline = copy.deepcopy(store.snapshot())

    async def fail_after_write(current_store, _ws, _text, _images=None):
        current_store.apply(lambda tree: tree.root.children.append(Node(id="partial", type="Frame")))
        raise RuntimeError("provider unavailable")

    monkeypatch.setattr(main, "_run_agent_turn_inner", fail_after_write)
    ws = type("WS", (), {"sent": [], "send_text": _send_json})()
    asyncio.run(main.run_agent_turn(store, ws, "redo dashboard"))

    assert store.snapshot()["root"] == baseline["root"]
    turn = main._turn_coordinator(store).last_journal
    assert turn and turn["state"] == "rolled_back"
    assert any(event["event"] == "agent.error" for event in ws.sent)


async def _send_json(self, value: str) -> None:
    self.sent.append(json.loads(value))
