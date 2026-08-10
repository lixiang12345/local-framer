"""P0 batch transactions and persistent project design context."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.local_framer.models import NodeTree  # noqa: E402
from src.local_framer.protocol import CommandError, execute  # noqa: E402
from src.local_framer.store import Store  # noqa: E402
from src.local_framer.tools import API_TO_METHOD, PARAM_SCHEMAS  # noqa: E402


@pytest.fixture()
def store() -> Store:
    data = json.loads((ROOT / "canvas" / "state.empty.json").read_text(encoding="utf-8"))
    return Store(NodeTree.model_validate(data))


def test_apply_ops_commits_once_and_is_one_history_entry(store: Store):
    initial_version = store.version

    result = execute(store, "canvas.apply_ops", {
        "ops": [
            {
                "method": "node.create",
                "params": {
                    "nodeId": "hero",
                    "type": "Stack",
                    "props": {"name": "Hero", "layout": {"direction": "vertical"}},
                },
            },
            {
                "method": "node.create",
                "params": {
                    "nodeId": "headline",
                    "type": "Text",
                    "parentId": "hero",
                    "props": {"content": "Built atomically"},
                },
            },
            {
                "method": "node.update",
                "params": {"nodeId": "hero", "props": {"layout.gap": 24}},
            },
        ],
    })

    assert result["version"] == initial_version + 1
    assert result["applied"] == 3
    assert [item["version"] for item in result["results"]] == [result["version"]] * 3
    assert store.get("hero").layout.gap == 24
    assert store.get("headline").content == "Built atomically"

    undo = execute(store, "history.undo", {})
    assert undo["version"] > result["version"]
    assert store.get("hero") is None
    assert store.get("headline") is None


def test_apply_ops_rolls_back_all_changes_when_any_op_fails(store: Store):
    before = store.snapshot()
    before_version = store.version

    with pytest.raises(CommandError, match="节点不存在"):
        execute(store, "canvas.apply_ops", {
            "ops": [
                {
                    "method": "node.create",
                    "params": {"nodeId": "must-not-exist", "type": "Frame"},
                },
                {
                    "method": "node.update",
                    "params": {"nodeId": "missing", "props": {"name": "Nope"}},
                },
            ],
        })

    assert store.version == before_version
    assert store.snapshot() == before
    assert store.get("must-not-exist") is None
    assert execute(store, "history.undo", {})["version"] is None


def test_apply_ops_clones_the_tree_only_once(store: Store, monkeypatch):
    import src.local_framer.store as store_module

    real_deepcopy = store_module.copy.deepcopy
    clone_count = 0

    def counting_deepcopy(value):
        nonlocal clone_count
        clone_count += 1
        return real_deepcopy(value)

    monkeypatch.setattr(store_module.copy, "deepcopy", counting_deepcopy)
    execute(store, "canvas.apply_ops", {
        "ops": [
            {"method": "node.create", "params": {"nodeId": "one", "type": "Frame"}},
            {"method": "node.create", "params": {"nodeId": "two", "type": "Frame"}},
            {"method": "node.update", "params": {"nodeId": "two", "props": {"name": "Two"}}},
        ],
    })

    assert clone_count == 1
    assert store.get("one") is not None
    assert store.get("two").name == "Two"


def test_apply_ops_rejects_non_transactional_commands(store: Store):
    with pytest.raises(CommandError, match="批量操作不支持"):
        execute(store, "canvas.apply_ops", {
            "ops": [{"method": "history.undo", "params": {}}],
        })


def test_design_brief_is_part_of_project_snapshot_and_history(store: Store):
    result = execute(store, "design.brief.set", {
        "brief": {
            "objective": "Launch a credible developer product",
            "audience": "Staff engineers and technical founders",
            "brand": "Precise, quiet, evidence-led",
            "pageType": "product landing page",
            "visualDirection": "editorial product UI",
            "density": "balanced",
            "motionLevel": "subtle",
            "references": ["https://www.framer.com/"],
            "constraints": ["mobile-first", "WCAG AA"],
        },
    })

    brief = execute(store, "design.brief.get", {})["brief"]
    assert brief["audience"] == "Staff engineers and technical founders"
    assert brief["references"] == ["https://www.framer.com/"]
    assert store.snapshot()["designBrief"] == brief

    restored = Store(NodeTree.model_validate(store.snapshot()))
    assert restored.tree.designBrief.brand == "Precise, quiet, evidence-led"

    execute(store, "history.undo", {})
    assert store.tree.designBrief.audience == ""
    assert store.version > result["version"]


def test_batch_and_design_brief_are_exposed_to_agents():
    assert "canvas.audit" in PARAM_SCHEMAS
    assert "canvas.apply_ops" in PARAM_SCHEMAS
    assert "design.brief.get" in PARAM_SCHEMAS
    assert "design.brief.set" in PARAM_SCHEMAS
    assert API_TO_METHOD["canvas_apply_ops"] == "canvas.apply_ops"


def test_canvas_audit_returns_quality_report_without_mutating(store: Store):
    from src.local_framer.quality import audit_tree

    before_version = store.version
    expected = audit_tree(store.tree)
    report = execute(store, "canvas.audit", {})

    assert report == expected
    assert set(report) == {"status", "score", "summary", "issues"}
    assert store.version == before_version


def test_design_brief_is_injected_into_agent_context(store: Store):
    from server.main import _build_system_prompt

    execute(store, "design.brief.set", {
        "brief": {"audience": "Independent design engineers", "brand": "Human and tactile"},
    })
    prompt = _build_system_prompt(store, {"root": {"id": store.tree.root.id}})

    assert "PROJECT DESIGN BRIEF" in prompt
    assert "Independent design engineers" in prompt
    assert "Human and tactile" in prompt


def test_explicit_brief_is_final_authority_and_omits_generic_repo_tokens(store: Store):
    from server.main import _build_system_prompt

    execute(store, "design.brief.set", {
        "brief": {
            "brand": "VELA",
            "visualDirection": "Cold industrial editorial",
            "metadata": {
                "fontFamily": "Space Grotesk",
                "palette": {"accent": "#E56555"},
                "radius": 4,
            },
        },
    })
    prompt = _build_system_prompt(store, {"root": {"id": store.tree.root.id}})

    assert "PROJECT DESIGN BRIEF - FINAL AUTHORITY" in prompt
    assert "Space Grotesk" in prompt and "#E56555" in prompt
    assert "These are the project's design tokens" not in prompt
    assert prompt.rfind("PROJECT DESIGN BRIEF - FINAL AUTHORITY") > prompt.rfind("CURRENT CANVAS")


def test_trimmed_tree_tool_result_remains_valid_json(store: Store):
    from server.main import _trim_tool_result

    result = store.snapshot()
    result["root"]["children"] = [
        {**result["root"], "id": f"section-{index}", "children": []}
        for index in range(30)
    ]
    encoded = _trim_tool_result("canvas.get_tree", result)
    compact = json.loads(encoded)

    assert compact["root"]["id"] == store.tree.root.id
    assert isinstance(compact["root"]["children"], list)
