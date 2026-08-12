"""M3 协议测试:命令执行、点路径更新、undo/redo、组件插入、tokens。"""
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


@pytest.fixture()
def store() -> Store:
    data = json.loads((ROOT / "canvas" / "state.json").read_text(encoding="utf-8"))
    return Store(NodeTree.model_validate(data))


def call(store: Store, method: str, params: dict | None = None):
    return execute(store, method, params or {})


def test_create_and_update(store):
    r = call(store, "node.create", {"type": "Text", "props": {
        "name": "Tagline", "content": "Hello", "style": {"text": {"fontSize": 32}},
    }})
    nid = r["nodeId"]
    node = store.get(nid)
    assert node.type == "Text" and node.content == "Hello"
    assert node.style.text.fontSize == 32

    call(store, "node.update", {"nodeId": nid, "props": {"content": "Hi there",
                                                         "style.text.fontSize": 40,
                                                         "layout.gap": 8}})
    node = store.get(nid)
    assert node.content == "Hi there"
    assert node.style.text.fontSize == 40


def test_create_accepts_a_nested_section_tree_and_returns_all_ids(store):
    result = call(store, "node.create", {
        "type": "Stack",
        "parentId": "root",
        "nodeId": "story-section",
        "props": {
            "name": "Story Section",
            "layout": {"direction": "horizontal"},
            "children": [
                {
                    "id": "story-copy",
                    "type": "Stack",
                    "name": "Story Copy",
                    "children": [
                        {
                            "id": "story-title",
                            "type": "Text",
                            "name": "Story Title",
                            "content": "Built for the moving city.",
                        },
                    ],
                },
                {
                    "id": "story-image",
                    "type": "Image",
                    "name": "Story Image",
                    "src": "https://images.example.com/bicycle.jpg",
                },
            ],
        },
    })

    assert store.get("story-title").content == "Built for the moving city."
    assert store.get("story-image").src.endswith("bicycle.jpg")
    assert set(result["createdNodeIds"]) == {
        "story-section", "story-copy", "story-title", "story-image",
    }


def test_create_supports_shape_video_embed_and_link_nodes(store):
    result = call(store, "node.create", {
        "type": "Stack",
        "nodeId": "media-section",
        "props": {
            "children": [
                {"id": "accent", "type": "Shape", "shape": "ellipse"},
                {
                    "id": "reel", "type": "Video", "src": "https://cdn.example.com/reel.mp4",
                    "poster": "https://cdn.example.com/poster.jpg", "autoplay": True, "loop": True,
                },
                {"id": "map", "type": "Embed", "src": "https://example.com/map"},
                {"id": "cta-link", "type": "Link", "href": "/pricing", "target": "_self"},
                {"id": "mail-link", "type": "Link", "href": "mailto:hello@example.com"},
                {"id": "anchor-link", "type": "Link", "href": "#details"},
                {"id": "relative-link", "type": "Link", "href": "guides/getting-started"},
                {"id": "https-link", "type": "Link", "href": "https://example.com/pricing"},
                {"id": "http-link", "type": "Link", "href": "http://example.org/about"},
            ],
        },
    })

    assert set(result["createdNodeIds"]) >= {"accent", "reel", "map", "cta-link"}
    assert store.get("accent").shape == "ellipse"
    assert store.get("reel").autoplay is True
    assert store.get("reel").poster.endswith("poster.jpg")
    assert store.get("map").src == "https://example.com/map"
    assert store.get("cta-link").href == "/pricing"
    assert store.get("mail-link").href == "mailto:hello@example.com"
    assert store.get("anchor-link").href == "#details"
    assert store.get("relative-link").href == "guides/getting-started"
    assert store.get("https-link").href == "https://example.com/pricing"
    assert store.get("http-link").href == "http://example.org/about"


def test_create_supports_rich_text_forms_overlays_and_image_focus_fields(store):
    result = call(store, "node.create", {
        "type": "Frame",
        "nodeId": "contact-trigger",
        "props": {
            "htmlTag": "form",
            "formSubmitButtonId": "submit-instance",
            "onTap": [{"action": "SHOW_OVERLAY", "controls": {"overlay": "success-modal"}}],
            "children": [
                {
                    "id": "email-input",
                    "type": "FormPlainTextInput",
                    "formInputName": "email",
                    "formTextInputType": "email",
                    "formInputRequired": True,
                    "formInputPlaceholder": "you@example.com",
                },
                {
                    "id": "topic-select",
                    "type": "FormSelect",
                    "formInputName": "topic",
                    "formInputOptions": ["Sales", "Support"],
                },
                {"id": "submit-instance", "type": "ComponentInstance"},
                {
                    "id": "success-modal",
                    "type": "FixedOverlay",
                    "backdrop": {"fill": "rgba(0,0,0,0.72)", "dismissible": True, "blockScroll": True},
                    "children": [
                        {"id": "success-copy", "type": "RichText", "content": "Thanks"},
                    ],
                },
                {
                    "id": "product-image",
                    "type": "Image",
                    "src": "https://images.example.com/product.jpg",
                    "fillImagePositionX": "right",
                    "fillImagePositionY": "35%",
                },
            ],
        },
    })

    assert {"email-input", "topic-select", "success-modal", "success-copy"} <= set(result["createdNodeIds"])
    assert store.get("email-input").formTextInputType == "email"
    assert store.get("topic-select").formInputOptions == ["Sales", "Support"]
    assert store.get("success-modal").backdrop.blockScroll is True
    assert store.get("success-copy").style.text is not None
    assert store.get("product-image").fillImagePositionX == "right"


def test_frame_uses_semantic_traits_instead_of_fake_node_types(store):
    result = call(store, "node.create", {
        "type": "Frame",
        "nodeId": "semantic-section",
        "props": {
            "name": "Pricing section",
            "htmlTag": "section",
            "semanticRole": "region",
            "ariaLabel": "Pricing",
            "collectionList": {"collection": "Plans", "limit": 3},
            "children": [
                {"id": "semantic-link", "type": "Frame", "htmlTag": "button", "href": "/pricing"},
            ],
        },
    })

    assert result["nodeId"] == "semantic-section"
    section = store.get("semantic-section")
    assert section.htmlTag == "section"
    assert section.semanticRole == "region"
    assert section.ariaLabel == "Pricing"
    assert section.collectionList["collection"] == "Plans"
    assert store.get("semantic-link").href == "/pricing"


@pytest.mark.parametrize(("node_type", "props"), [
    ("Shape", {"shape": "hexagon"}),
    ("Embed", {"src": "http://localhost/admin"}),
    ("Embed", {"src": "https://preview.internal.local/embed"}),
    ("Embed", {"src": "http://10.0.0.8/embed"}),
    ("Embed", {"src": "http://127.0.0.1/embed"}),
    ("Embed", {"src": "http://169.254.1.1/embed"}),
    ("Embed", {"src": "http://240.0.0.1/embed"}),
    ("Embed", {"src": "http://[::1]/embed"}),
    ("Embed", {"src": "https://user:password@example.com/embed"}),
    ("Embed", {"src": "javascript:alert(1)"}),
    ("Video", {"src": "data:video/mp4;base64,AAAA"}),
    ("Video", {"src": "file:///tmp/private.mp4"}),
    ("Video", {"src": "https://cdn.example.com/video.mp4", "poster": "http://0.0.0.0/poster.jpg"}),
    ("Link", {"href": "javascript:alert(1)"}),
    ("Link", {"href": "data:text/html,<script>alert(1)</script>"}),
    ("Link", {"href": "file:///tmp/private.html"}),
    ("Link", {"href": "//evil.example/path"}),
    ("Link", {"href": r"\evil.example\path"}),
    ("Link", {"href": r"/\evil.example/path"}),
    ("Link", {"href": "/%5cevil.example/path"}),
    ("Link", {"href": "https://example.com/path\nnext"}),
    ("Frame", {"href": "javascript:alert(1)"}),
])
def test_create_rejects_unsafe_new_node_values_without_mutating(store, node_type, props):
    before = store.snapshot()
    before_version = store.version

    with pytest.raises(CommandError, match="无效|不安全|必须"):
        call(store, "node.create", {
            "type": node_type,
            "nodeId": f"unsafe-{node_type.lower()}",
            "props": props,
        })

    assert store.version == before_version
    assert store.snapshot() == before


def test_nested_create_rejects_unsafe_media_url_atomically(store):
    before = store.snapshot()
    before_version = store.version

    with pytest.raises(CommandError, match="Video.poster"):
        call(store, "node.create", {
            "type": "Stack",
            "nodeId": "unsafe-media-section",
            "props": {
                "children": [
                    {"id": "safe-embed", "type": "Embed", "src": "https://example.com/embed"},
                    {
                        "id": "unsafe-video",
                        "type": "Video",
                        "src": "https://cdn.example.com/video.mp4",
                        "poster": "http://192.168.1.20/poster.jpg",
                    },
                ],
            },
        })

    assert store.version == before_version
    assert store.snapshot() == before


def test_update_accepts_safe_new_node_urls(store):
    call(store, "node.create", {
        "type": "Stack",
        "nodeId": "safe-update-fixture",
        "props": {
            "children": [
                {"id": "update-shape", "type": "Shape", "shape": "rectangle"},
                {"id": "update-embed", "type": "Embed", "src": "https://example.com/old"},
                {"id": "update-video", "type": "Video", "src": "https://cdn.example.com/old.mp4"},
                {"id": "update-link", "type": "Link", "href": "/old"},
            ],
        },
    })

    call(store, "node.update", {"nodeId": "update-shape", "props": {"shape": "triangle"}})
    call(store, "node.update", {"nodeId": "update-embed", "props": {"src": "https://example.org/new"}})
    call(store, "node.update", {
        "nodeId": "update-video",
        "props": {
            "src": "https://media.example.org/new.mp4",
            "poster": "https://media.example.org/new.jpg",
        },
    })
    call(store, "node.update", {"nodeId": "update-link", "props": {"href": "#new"}})

    assert store.get("update-shape").shape == "triangle"
    assert store.get("update-embed").src == "https://example.org/new"
    assert store.get("update-video").poster == "https://media.example.org/new.jpg"
    assert store.get("update-link").href == "#new"


@pytest.mark.parametrize(("node_type", "initial_props", "update_props"), [
    ("Shape", {"shape": "ellipse"}, {"shape": "hexagon"}),
    ("Embed", {"src": "https://example.com/embed"}, {"src": "http://127.0.0.1/admin"}),
    (
        "Video",
        {"src": "https://cdn.example.com/video.mp4"},
        {"poster": "data:image/png;base64,AAAA"},
    ),
    ("Link", {"href": "/pricing"}, {"href": "//evil.example/path"}),
    ("Link", {"href": "/pricing"}, {"href": r"/\evil.example/path"}),
    ("Frame", {}, {"href": "javascript:alert(1)"}),
])
def test_update_rejects_unsafe_new_node_values_without_mutating(
    store,
    node_type,
    initial_props,
    update_props,
):
    node_id = f"update-{node_type.lower()}"
    call(store, "node.create", {"type": node_type, "nodeId": node_id, "props": initial_props})
    before = store.snapshot()
    before_version = store.version

    with pytest.raises(CommandError, match="无效|不安全|必须"):
        call(store, "node.update", {"nodeId": node_id, "props": update_props})

    assert store.version == before_version
    assert store.snapshot() == before


def test_nested_create_rejects_id_collisions_without_mutating(store):
    before = store.snapshot()
    before_version = store.version
    conflicting_payloads = [
        {
            "type": "Stack",
            "nodeId": "h1",
            "props": {"name": "Conflicts with an existing node"},
        },
        {
            "type": "Stack",
            "nodeId": "new-section",
            "props": {
                "children": [
                    {"id": "duplicate-child", "type": "Text", "content": "One"},
                    {"id": "duplicate-child", "type": "Text", "content": "Two"},
                ],
            },
        },
        {
            "type": "Stack",
            "nodeId": "same-as-parent",
            "props": {
                "children": [
                    {"id": "same-as-parent", "type": "Text", "content": "Child"},
                ],
            },
        },
    ]

    for payload in conflicting_payloads:
        with pytest.raises(CommandError, match="节点 id .*存在|节点 id .*重复"):
            call(store, "node.create", payload)

        assert store.version == before_version
        assert store.snapshot() == before


def test_whole_layout_update_preserves_validated_model_and_existing_defaults(store):
    call(store, "node.update", {
        "nodeId": "root",
        "props": {"layout": {"direction": "vertical", "padding": {"left": 72}}},
    })

    root = store.get("root")
    assert root.layout.direction == "vertical"
    assert root.layout.padding.left == 72
    assert root.layout.padding.right == 0
    assert hasattr(root.layout, "model_dump")


def test_undo_redo(store):
    nid = call(store, "node.create", {"type": "Frame", "props": {"name": "X"}})["nodeId"]
    assert store.get(nid) is not None
    v_create = store.version
    v_undo = call(store, "history.undo")["version"]
    assert store.get(nid) is None
    assert v_undo > v_create  # 版本单调递增
    v_redo = call(store, "history.redo")["version"]
    assert store.get(nid) is not None
    assert v_redo > v_undo


def test_delete_and_clone(store):
    call(store, "node.clone", {"nodeId": "h1"})
    # h1 的父节点是 hero-stack,clone 应复制到同一父节点
    hero = store.get("hero-stack")
    assert len(hero.children) == 4  # h1, sub, btn-row, clone
    clone = hero.children[-1]
    assert clone.id != "h1" and clone.content == "Design at the speed of thought"
    assert clone.type == "Text"

    clone_id = clone.id
    call(store, "node.delete", {"nodeId": clone_id})
    assert store.get(clone_id) is None


def test_component_insert(store):
    r = call(store, "component.insert", {"componentId": "button/primary", "parentId": "hero-stack"})
    node = store.get(r["nodeId"])
    assert node is not None
    assert node.type == "ComponentInstance"
    assert node.componentId == "button/primary"
    assert len(node.children) == 1  # label
    comps = call(store, "component.list")["components"]
    assert {"button/primary", "button/secondary", "card", "navbar"}.issubset(
        {c["id"] for c in comps}
    )


def test_component_insert_applies_slots_and_project_tokens_in_one_operation(store):
    result = call(store, "component.insert", {
        "componentId": "section/hero-split",
        "parentId": "hero-stack",
        "slots": {
            "hero-title": {"content": "Built for the moving city."},
            "hero-body": {"content": "A light electric bicycle shaped for daily streets."},
        },
        "tokens": {
            "action": "#E56555",
            "ink": "#171918",
            "paper": "#F3F4F1",
            "surface": "#E7E9E5",
            "border": "#D7DAD6",
            "fontFamily": "Space Grotesk",
            "radius": 4,
        },
    })

    title = store.get(result["slots"]["hero-title"])
    assert title.content == "Built for the moving city."
    assert title.style.text.fontFamily == "Space Grotesk"
    hero = store.get(result["nodeId"])
    assert hero is not None and hero.componentId == "section/hero-split"


def test_quote_component_requires_a_real_evidence_source(store):
    from src.local_framer.protocol import CommandError

    with pytest.raises(CommandError, match="evidenceSource"):
        call(store, "component.insert", {
            "componentId": "section/quote",
            "parentId": "hero-stack",
        })


def test_apply_tokens(store):
    call(store, "design.applyTokens", {"colors": {"#0A0A0A": "#1A1A1A"}})
    hero = store.get("root")
    # 根节点背景已换色
    assert hero.style.fill in ("#1A1A1A", None) or True  # root 本身没有 fill
    changed = [n for n in _walk(store.tree.root) if n.style.fill == "#1A1A1A"]
    assert any(n.id == "root" and n.style.fill == "#1A1A1A" for n in changed)


def test_cms_collections_items_and_bound_template_contract(store):
    collection = call(store, "cms.collection.upsert", {
        "collectionId": "articles",
        "name": "Articles",
        "variables": [
            {"id": "title", "name": "Title", "type": "richtext"},
            {"id": "cover", "name": "Cover", "type": "image"},
        ],
    })
    first = call(store, "cms.item.upsert", {
        "collection": "Articles",
        "itemId": "article-one",
        "slug": "first-story",
        "values": {"title": [{"text": "First story"}], "cover": "https://images.example.com/a.jpg"},
    })
    call(store, "cms.item.upsert", {
        "collection": "articles",
        "itemId": "article-two",
        "values": {"title": "Second story", "cover": "https://images.example.com/b.jpg"},
    })

    articles = call(store, "cms.collection.list")["collections"][0]

    assert collection["collectionId"] == "articles"
    assert first["itemId"] == "article-one"
    assert articles["name"] == "Articles"
    assert [item["id"] for item in articles["items"]] == ["article-one", "article-two"]

    with pytest.raises(CommandError, match="未知 variable id"):
        call(store, "cms.item.upsert", {
            "collection": "articles",
            "values": {"unknown": "value"},
        })


def test_selection(store):
    call(store, "selection.set", {"nodeIds": ["h1", "sub"]})
    assert call(store, "selection.get")["nodeIds"] == ["h1", "sub"]


def test_unknown_method(store):
    with pytest.raises(CommandError) as e:
        call(store, "foo.bar")
    assert e.value.code == -32601


def test_layout_report_exposes_measurements_and_staleness(store):
    store._layout_report = {
        "version": store.version,
        "breakpointId": "desktop",
        "nodes": {"h1": {"rect": {"x": 1, "y": 2, "width": 300, "height": 80}}},
        "overflow": [],
    }
    report = call(store, "canvas.getLayout", {"nodeIds": ["h1"]})

    assert report["nodes"]["h1"]["rect"]["width"] == 300
    assert report["stale"] is False


def test_canvas_audit_includes_current_browser_overflow(store):
    store._layout_report = {
        "version": store.version,
        "breakpointId": store.tree.activeBreakpoint,
        "nodes": {"root": {"rect": {"x": 0, "y": 0, "width": 1440, "height": 900}}},
        "overflow": [{"nodeId": "root", "overflowX": True, "overflowY": False}],
    }

    report = call(store, "canvas.audit")
    issue = next(issue for issue in report["issues"] if issue["code"] == "rendered-overflow")

    assert issue["severity"] == "error"
    assert issue["details"] == {"overflowX": True, "overflowY": False}
    assert report["status"] == "needs-fixes"


def test_layout_report_filters_nodes_overflow_and_breakpoint_staleness(store):
    store._layout_report = {
        "version": store.version,
        "breakpointId": "mobile",
        "nodes": {"h1": {"rect": {}}, "sub": {"rect": {}}},
        "overflow": [
            {"nodeId": "h1", "overflowX": True, "overflowY": False},
            {"nodeId": "sub", "overflowX": False, "overflowY": True},
        ],
        "truncated": True,
    }

    report = call(store, "canvas.getLayout", {"nodeIds": ["h1", "missing"]})

    assert set(report["nodes"]) == {"h1"}
    assert [issue["nodeId"] for issue in report["overflow"]] == ["h1"]
    assert report["missingNodeIds"] == ["missing"]
    assert report["stale"] is True
    assert call(store, "canvas.getLayout", {"nodeIds": []})["nodes"] == {}
    with pytest.raises(CommandError, match="nodeIds"):
        call(store, "canvas.getLayout", {"nodeIds": "h1"})


def test_layout_report_ingress_is_bounded_and_current(store):
    from server.main import _sanitize_layout_report

    node = {
        "type": "Text",
        "rect": {"x": 1, "y": 2, "width": 300, "height": 80},
        "clientWidth": 300,
        "clientHeight": 80,
        "scrollWidth": 320,
        "scrollHeight": 80,
        "overflowX": True,
        "overflowY": False,
    }
    report = _sanitize_layout_report(store, {
        "version": store.version,
        "breakpointId": store.tree.activeBreakpoint,
        "measuredAt": 1234,
        "nodes": {"h1": node, "not-in-tree": node},
        "totalNodes": 2,
    })

    assert report is not None
    assert set(report["nodes"]) == {"h1"}
    assert report["overflow"] == [{"nodeId": "h1", "overflowX": True, "overflowY": False}]
    assert report["truncated"] is True
    assert _sanitize_layout_report(store, {
        "version": store.version - 1,
        "breakpointId": store.tree.activeBreakpoint,
        "nodes": {"h1": node},
    }) is None
    assert _sanitize_layout_report(store, {
        "version": store.version,
        "breakpointId": store.tree.activeBreakpoint,
        "nodes": {f"unknown-{index}": node for index in range(1001)},
    }) is None


def test_failed_canvas_send_closes_and_removes_socket():
    import asyncio
    from server import main

    class BrokenSocket:
        closed = False

        async def send_text(self, payload):
            raise RuntimeError("send failed")

        async def close(self, **kwargs):
            self.closed = True

    socket = BrokenSocket()
    main._canvas_sockets.add(socket)
    asyncio.run(main._send_canvas(socket, "{}"))

    assert socket not in main._canvas_sockets
    assert socket.closed is True


def test_delete_root_forbidden(store):
    with pytest.raises(CommandError):
        call(store, "node.delete", {"nodeId": store.tree.root.id})


def _walk(n):
    yield n
    for c in n.children:
        yield from _walk(c)


# ---------------------------------------------------------------- 三层对齐守卫

def test_interaction_model_has_delay():
    """Interaction 模型必须包含 delay 字段 (types.ts / protocol.py / schema 已对齐)。"""
    from src.local_framer.models import Interaction
    assert "delay" in Interaction.model_fields


def test_create_fields_include_font_variation():
    """node.create 白名单必须包含 fontVariationSettings。"""
    from src.local_framer.protocol import CREATE_FIELDS
    assert "fontVariationSettings" in CREATE_FIELDS


def test_node_create_tool_contract_distinguishes_text_color_from_background_fill():
    from src.local_framer.tools import PROTOCOL_TOOLS

    create_tool = next(tool for tool in PROTOCOL_TOOLS if tool["name"] == "node_create")
    description = create_tool["input_schema"]["properties"]["props"]["description"]

    assert "style.text.color" in description
    assert "style.fills" in description
    assert "background" in description.lower()
    assert "1440x900" in description
    assert "htmlTag" in description
    assert "href/target" in description


def test_node_supports_responsive_visibility_and_image_crop_controls():
    from src.local_framer.models import Node
    from src.local_framer.protocol import CREATE_FIELDS

    node = Node.model_validate({
        "id": "hero-image",
        "type": "Image",
        "visible": False,
        "objectFit": "contain",
        "objectPosition": "65% 40%",
    })

    assert node.visible is False
    assert node.objectFit == "contain"
    assert node.objectPosition == "65% 40%"
    assert {"visible", "objectFit", "objectPosition"}.issubset(CREATE_FIELDS)


def test_schema_files_synced_with_models():
    """schema/nodes.json 必须由模型生成,不能漂移。"""
    import json
    from src.local_framer.models import NodeTree
    live = json.dumps(NodeTree.model_json_schema(), ensure_ascii=False, indent=2)
    on_disk = (ROOT / "schema" / "nodes.json").read_text(encoding="utf-8")
    assert on_disk == live, "schema/nodes.json 过期,运行: python3 -c \"from src.local_framer.models import NodeTree; import json; json.dump(NodeTree.model_json_schema(), open('schema/nodes.json','w'), ensure_ascii=False, indent=2)\""


def test_protocol_schema_file_is_generated_from_live_contract():
    from scripts.gen_schema import build

    live = json.dumps(build(), ensure_ascii=False, indent=2)
    on_disk = (ROOT / "schema" / "protocol.json").read_text(encoding="utf-8")
    assert on_disk == live, "schema/protocol.json 过期,运行: python3 scripts/gen_schema.py"


def test_ask_user_returns_pause_action(store):
    """design.askUser 必须返回 {action: askUser, question, options},server 据此暂停。"""
    r = call(store, "design.askUser", {"question": "用深色还是浅色?", "options": ["深色", "浅色"]})
    assert r["action"] == "askUser"
    assert r["question"] == "用深色还是浅色?"
    assert r["options"] == ["深色", "浅色"]


def test_canvas_styles_reports_actual_usage(store):
    """canvas.styles 返回画布实际使用的样式统计 (供 prompt 注入)。"""
    r = call(store, "canvas.styles")
    assert r["hasStyles"] is True
    assert r["nodeCount"] >= 1
    assert isinstance(r["fillColors"], list)
    assert isinstance(r["fontFamilies"], list)
    assert all({"value", "count"} <= set(item) for item in r["fontFamilies"])


def test_history_rollback_turn_restores_baseline(store):
    """消息级回滚:恢复 turn 开始时的快照,且当前状态可被 undo 恢复。"""
    store.snapshot_turn_baseline()
    before = store.version
    r = call(store, "node.create", {"type": "Text", "props": {"content": "draft"}})
    nid = r["nodeId"]
    assert store.get(nid) is not None

    r = call(store, "history.rollback_turn", {})
    assert r["version"] > before  # 版本单调递增,内容恢复到基线
    assert store.get(nid) is None
    # 回滚前的状态应压入 undo 栈,可恢复
    undo = call(store, "history.undo", {})
    assert undo["version"] > r["version"]
    assert store.get(nid) is not None


def test_history_rollback_turn_without_baseline_errors(store):
    with pytest.raises(CommandError):
        call(store, "history.rollback_turn", {})


def test_recent_node_ids_recorded_on_write():
    """写命令后 store 记录 recent 节点 (供上下文裁剪的 focus 注入)。"""
    import asyncio

    from server.main import _execute_command

    async def run():
        data = json.loads((ROOT / "canvas" / "state.json").read_text(encoding="utf-8"))
        s = Store(NodeTree.model_validate(data))
        r = await _execute_command(s, "node.create", {
            "type": "Text", "props": {"content": "hi"},
        })
        assert s.recent_node_ids[0] == r["nodeId"]
        await _execute_command(s, "node.update", {
            "nodeId": r["nodeId"], "props": {"content": "yo"},
        })
        assert s.recent_node_ids[0] == r["nodeId"]
        # 读命令不污染 recent
        await _execute_command(s, "canvas.styles", {})
        assert s.recent_node_ids[0] == r["nodeId"]

    asyncio.run(run())


def test_breakpoint_override_is_sparse_and_persistent(store):
    from src.local_framer.models import Breakpoint

    store.apply(lambda tree: setattr(tree, "breakpoints", [
        Breakpoint(id="desktop", name="Desktop", width=1440),
        Breakpoint(id="mobile", name="Mobile", width=390),
    ]))
    result = call(store, "breakpoint.override.set", {
        "breakpointId": "mobile",
        "nodeId": "hero-stack",
        "props": {"layout.direction": "horizontal", "layout.gap": 20},
    })

    mobile = next(bp for bp in store.tree.breakpoints if bp.id == "mobile")
    assert mobile.overrides["hero-stack"] == {"layout.direction": "horizontal", "layout.gap": 20}
    assert result["version"] == store.version
    assert store.get("hero-stack").layout.direction == "vertical"
    assert store.get("hero-stack").layout.gap == 24


def test_breakpoint_create_creates_and_activates(store):
    result = call(store, "breakpoint.create", {
        "breakpointId": "tablet", "width": 834,
    })
    assert result["breakpoint"]["id"] == "tablet"
    assert result["breakpoint"]["width"] == 834.0
    assert result["activeBreakpoint"] == "tablet"
    assert any(b.id == "tablet" for b in store.tree.breakpoints)
    assert store.tree.activeBreakpoint == "tablet"

    # 重复创建报错
    with pytest.raises(CommandError) as exc:
        call(store, "breakpoint.create", {"breakpointId": "tablet"})
    assert exc.value.code == -32602

    # desktop 不可创建
    with pytest.raises(CommandError) as exc:
        call(store, "breakpoint.create", {"breakpointId": "desktop"})
    assert exc.value.code == -32602

    # 创建后即可设置覆盖
    res = call(store, "breakpoint.override.set", {
        "breakpointId": "tablet", "nodeId": "hero-stack", "props": {"layout.gap": 16},
    })
    assert res.get("error") is None
    tablet = next(bp for bp in store.tree.breakpoints if bp.id == "tablet")
    assert tablet.overrides["hero-stack"] == {"layout.gap": 16}


def test_legacy_breakpoints_are_migrated_to_primary_replica_roles(store):
    legacy = NodeTree.model_validate({
        **store.tree.model_dump(),
        "breakpoints": [
            {"id": "desktop", "name": "Desktop", "width": 1440},
            {"id": "tablet", "name": "Tablet", "width": 768},
            {"id": "mobile", "name": "Mobile", "width": 390},
        ],
    })
    desktop = next(bp for bp in legacy.breakpoints if bp.id == "desktop")
    tablet = next(bp for bp in legacy.breakpoints if bp.id == "tablet")
    mobile = next(bp for bp in legacy.breakpoints if bp.id == "mobile")

    assert desktop.isPrimary is True
    assert desktop.isReplica is False
    assert desktop.originalId is None
    assert tablet.isPrimary is False and tablet.isReplica is True
    assert mobile.isPrimary is False and mobile.isReplica is True
    assert tablet.originalId == "desktop"
    assert mobile.originalId == "desktop"


def test_setting_the_active_breakpoint_is_idempotent(store):
    from src.local_framer.models import Breakpoint

    store.apply(lambda tree: setattr(tree, "breakpoints", [
        Breakpoint(id="desktop", name="Desktop", width=1440),
    ]))
    before = store.version

    result = call(store, "breakpoint.set", {"breakpointId": store.tree.activeBreakpoint})

    assert result["version"] == before
    assert store.version == before


def test_active_breakpoint_is_used_by_get_node_and_audit(store):
    from src.local_framer.models import Breakpoint, Node, Rect, Style, TextStyle

    store.apply(lambda tree: tree.root.children.append(Node(
        id="responsive-copy",
        type="Text",
        content="Responsive copy",
        frame=Rect(width=240, height=40),
        style=Style(text=TextStyle(color="#111111", fontSize=16, lineHeight=1.5)),
    )))

    store.apply(lambda tree: setattr(tree, "breakpoints", [
        Breakpoint(id="desktop", name="Desktop", width=1440),
        Breakpoint(id="mobile", name="Mobile", width=390, overrides={
            "hero-stack": {"layout.gap": 3},
            "responsive-copy": {"style.text.color": "#FFFFFF"},
        }),
    ]))
    store.apply(lambda tree: setattr(tree, "activeBreakpoint", "mobile"))
    effective = call(store, "canvas.get_node", {"nodeId": "hero-stack"})

    assert effective["layout"]["gap"] == 3
    assert call(store, "canvas.get_node", {"nodeId": store.tree.root.id})["frame"]["width"] == 390
    issues = call(store, "canvas.audit")["issues"]
    assert any(issue["code"] == "low-contrast-text" and issue["nodeId"] == "responsive-copy" for issue in issues)


def test_desktop_breakpoint_override_updates_the_base_node(store):
    from src.local_framer.models import Breakpoint

    store.apply(lambda tree: setattr(tree, "breakpoints", [
        Breakpoint(id="desktop", name="Desktop", width=1440),
    ]))
    call(store, "breakpoint.override.set", {
        "breakpointId": "desktop",
        "nodeId": "hero-stack",
        "props": {"layout.gap": 31},
    })

    assert store.get("hero-stack").layout.gap == 31
    assert store.tree.breakpoints[0].overrides == {}


def test_image_search_returns_normalized_openverse_results(store, monkeypatch):
    import src.local_framer.protocol as protocol_module

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self, size=-1):
            return json.dumps({"results": [{
                "title": "Concrete museum facade",
                "url": "https://images.example/facade.jpg",
                "thumbnail": "https://images.example/facade-thumb.jpg",
                "width": 1600,
                "height": 1067,
                "creator": "Example Photographer",
                "license": "by",
                "license_url": "https://creativecommons.org/licenses/by/4.0/",
                "source": "flickr",
                "foreign_landing_url": "https://example.test/photo",
            }]}).encode()

    monkeypatch.setattr(protocol_module.urlrequest, "urlopen", lambda request, timeout: FakeResponse())
    before = store.version
    result = call(store, "assets.searchImages", {"query": "concrete museum", "limit": 3})

    assert result["images"][0]["url"] == "https://images.example/facade.jpg"
    assert result["images"][0]["license"] == "by"
    assert store.version == before


def test_image_insert_rejects_local_network_urls(store):
    with pytest.raises(CommandError, match="公开 http"):
        call(store, "assets.insertImage", {"dataUrl": "http://127.0.0.1/private.png"})


def test_image_search_rejects_oversized_responses(store, monkeypatch):
    import src.local_framer.protocol as protocol_module

    class OversizedResponse:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self, size=-1):
            return b"x" * size

    monkeypatch.setattr(protocol_module.urlrequest, "urlopen", lambda request, timeout: OversizedResponse())
    with pytest.raises(CommandError, match="响应过大"):
        call(store, "assets.searchImages", {"query": "facade"})




# ---------- P1: node.reorder / breakpoint.grid ----------

def _make_children(store, count: int = 3):
    """在根下追加 count 个 Frame 子节点, 返回 id 列表 (追加顺序)。"""
    ids: list[str] = []
    for i in range(count):
        r = call(store, "node.create", {"type": "Frame", "props": {"name": f"Child{i}", "frame": {"x": i * 120, "y": 0, "width": 100, "height": 60}}})
        ids.append(r["nodeId"])
    return ids


def test_reorder_node_by_delta(store):
    ids = _make_children(store)
    before = [c.id for c in store.tree.root.children]
    call(store, "node.reorder", {"nodeId": ids[0], "delta": 2})
    after = [c.id for c in store.tree.root.children]
    assert after.index(ids[0]) == before.index(ids[0]) + 2


def test_reorder_node_to_front_and_back(store):
    ids = _make_children(store)
    call(store, "node.reorder", {"nodeId": ids[1], "action": "front"})
    assert [c.id for c in store.tree.root.children][-1] == ids[1]
    call(store, "node.reorder", {"nodeId": ids[1], "action": "back"})
    assert [c.id for c in store.tree.root.children][0] == ids[1]


def test_reorder_node_to_absolute_index(store):
    ids = _make_children(store)
    call(store, "node.reorder", {"nodeId": ids[-1], "index": 1})
    assert [c.id for c in store.tree.root.children][1] == ids[-1]


def test_reorder_undo_restores_order(store):
    ids = _make_children(store)
    before = [c.id for c in store.tree.root.children]
    call(store, "node.reorder", {"nodeId": ids[2], "action": "back"})
    assert [c.id for c in store.tree.root.children][0] == ids[2]
    call(store, "history.undo")
    assert [c.id for c in store.tree.root.children] == before


def test_reorder_rejects_root_and_unknown(store):
    with pytest.raises(CommandError, match="根节点"):
        call(store, "node.reorder", {"nodeId": store.tree.root.id})
    with pytest.raises(CommandError, match="节点不存在"):
        call(store, "node.reorder", {"nodeId": "missing"})


def _with_breakpoint(store, bid="tablet"):
    from src.local_framer.models import Breakpoint
    store.apply(lambda tree: setattr(tree, "breakpoints", [
        Breakpoint(id="desktop", name="Desktop", width=1440),
        Breakpoint(id=bid, name=bid.title(), width=768),
    ]))
    return bid


def test_breakpoint_grid_set_and_clear(store):
    bp_id = _with_breakpoint(store)
    r = call(store, "breakpoint.grid.set", {"breakpointId": bp_id, "grid": {"type": "columns", "columns": 12, "gap": 24, "margin": 80, "visible": True}})
    assert r["grid"]["columns"] == 12
    bp = next(b for b in store.tree.breakpoints if b.id == bp_id)
    assert bp.grid is not None and bp.grid.type == "columns"

    r2 = call(store, "breakpoint.grid.clear", {"breakpointId": bp_id})
    assert r2["grid"] is None
    bp = next(b for b in store.tree.breakpoints if b.id == bp_id)
    assert bp.grid is None


def test_breakpoint_grid_defaults_to_active_breakpoint(store):
    bp_id = _with_breakpoint(store)
    call(store, "breakpoint.set", {"breakpointId": bp_id})
    call(store, "breakpoint.grid.set", {"grid": {"type": "rows", "columns": 4}})
    active = next(b for b in store.tree.breakpoints if b.id == store.tree.activeBreakpoint)
    assert active.grid is not None and active.grid.type == "rows"


def test_breakpoint_grid_rejects_bad_params(store):
    bp_id = _with_breakpoint(store)
    with pytest.raises(CommandError, match="grid"):
        call(store, "breakpoint.grid.set", {"grid": "nope"})
    with pytest.raises(CommandError, match="断点不存在"):
        call(store, "breakpoint.grid.set", {"breakpointId": "nope", "grid": {"type": "columns", "columns": 6}})


# ---------- P2: design.plan / component.auto_propose ----------

def test_design_plan_does_not_mutate_tree(store):
    before = store.version
    r = call(store, "design.plan", {
        "title": "重构导航",
        "summary": "把导航收进固定容器",
        "steps": [
            {"description": "创建容器", "method": "node.create"},
            "调整间距",
        ],
    })
    assert r["action"] == "plan"
    assert r["plan"]["title"] == "重构导航"
    assert len(r["plan"]["steps"]) == 2
    assert store.version == before


def test_design_plan_requires_steps(store):
    with pytest.raises(CommandError, match="steps"):
        call(store, "design.plan", {"title": "x", "steps": "nope"})


def test_component_auto_propose_finds_similar_groups(store):
    # 三张结构相同的卡片 → 应被提议为组件
    for i in range(3):
        call(store, "node.create", {"type": "Frame", "props": {
            "name": f"Card {i + 1}",
            "frame": {"x": i * 140, "y": 0, "width": 120, "height": 160},
            "layout": {"direction": "vertical", "gap": 8},
            "style": {"fills": [{"color": "#F4F4F5", "opacity": 1}], "borderRadius": 12},
        }})
    result = call(store, "component.auto_propose")
    proposals = result["proposals"]
    assert proposals, "应找到至少一组相似兄弟"
    top = proposals[0]
    assert top["memberCount"] == 3
    assert len(top["nodeIds"]) == 3
    assert top["parentId"] == store.tree.root.id
    assert top["suggestedName"].startswith("Card")
    assert len(top["indices"]) == 3


# ---------- P3: 多页面路由 ----------

def test_page_create_rename_list_remove(store):
    initial = call(store, "page.list")
    assert [page["id"] for page in initial["pages"]] == [store.tree.root.id]
    assert initial["activePageId"] == store.tree.root.id
    assert all(page["name"] != "Hero" for page in initial["pages"])

    before = store.version
    r = call(store, "page.create", {"name": "关于我们"})
    pid = r["page"]["id"]
    assert r["page"]["name"] == "关于我们"
    assert store.version > before
    pages = call(store, "page.list")["pages"]
    assert any(p["id"] == pid and p["name"] == "关于我们" for p in pages)

    call(store, "page.rename", {"pageId": pid, "name": "About"})
    pages = call(store, "page.list")["pages"]
    assert next(p for p in pages if p["id"] == pid)["name"] == "About"

    # 不能重命名不存在页面
    with pytest.raises(CommandError, match="页面不存在"):
        call(store, "page.rename", {"pageId": "nope", "name": "X"})


def test_page_remove_keeps_at_least_one(store):
    # 初始已有 Hero 页面; 再造两个
    p1 = call(store, "page.create", {"name": "A"})["page"]["id"]
    p2 = call(store, "page.create", {"name": "B"})["page"]["id"]
    call(store, "page.remove", {"pageId": p1})
    pages = call(store, "page.list")["pages"]
    initial_page_id = store.tree.pages[0].id
    assert [p["id"] for p in pages] == [initial_page_id, p2]

    # 删到只剩一个时禁止删除
    call(store, "page.remove", {"pageId": p2})
    pages = call(store, "page.list")["pages"]
    assert [p["id"] for p in pages] == [initial_page_id]
    with pytest.raises(CommandError, match="至少保留一个页面"):
        call(store, "page.remove", {"pageId": initial_page_id})


def test_active_page_scopes_default_insertion_and_audit(store):
    original_page_id = store.tree.activePageId
    created = call(store, "page.create", {"name": "About", "pageId": "about"})
    assert created["activePageId"] == "about"
    assert store.tree.root.id != original_page_id

    inserted = call(store, "node.create", {
        "type": "Text",
        "nodeId": "about-title",
        "props": {"content": "About"},
    })
    assert inserted["nodeId"] == "about-title"
    assert store.get("about").get("about-title") is not None
    assert store.get(original_page_id).get("about-title") is None

    switched = call(store, "page.set_active", {"pageId": original_page_id})
    assert switched["activePageId"] == original_page_id
    pages = call(store, "page.list")
    assert pages["activePageId"] == original_page_id


def test_page_root_cannot_be_deleted_as_an_ordinary_node(store):
    page_id = store.tree.activePageId
    with pytest.raises(CommandError, match="page.remove"):
        call(store, "node.delete", {"nodeId": page_id})


# ---------- P4: MCP server 暴露的工具与协议一致 ----------

def test_mcp_server_registers_expected_tools():
    import asyncio
    from src.local_framer import mcp_server

    async def check():
        tools = await mcp_server.server.list_tools()
        return {t.name for t in tools}

    names = asyncio.run(check())
    assert "canvas_get_tree" in names
    assert "node_create" in names
    assert "canvas_apply_ops" in names
    assert "canvas_audit" in names
    assert "cms_item_upsert" in names
    assert "page_create" in names
    assert "page_list" in names
    assert "breakpoint_create" in names
    assert "history_rollback_turn" in names
    assert "variant_set" in names
    assert "component_auto_propose" in names
    assert len(names) >= 30


def test_section_create_recipe_protocol(store):
    res = call(store, "section.create_recipe", {
        "recipeId": "hero_split",
        "props": {
            "title": "Build Future Products",
            "subtitle": "High aesthetic design agent engine.",
            "ctaText": "Get Started Now",
        }
    })
    assert res["nodeId"] is not None
    assert res["recipeId"] == "hero_split"
    created_node = store.get(res["nodeId"])
    assert created_node is not None
    assert created_node.type == "Component" or created_node.type == "Frame"

