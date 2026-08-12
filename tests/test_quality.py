from __future__ import annotations

from src.local_framer.models import (
    Breakpoint,
    DesignBrief,
    Fill,
    Layout,
    Node,
    NodeTree,
    Rect,
    Style,
    TextStyle,
)
from src.local_framer.quality import audit_tree


def _text(
    node_id: str,
    content: str,
    *,
    color: str = "#111111",
    width: float = 240,
    height: float = 40,
) -> Node:
    return Node(
        id=node_id,
        type="Text",
        content=content,
        frame=Rect(width=width, height=height),
        style=Style(text=TextStyle(color=color, fontSize=16, lineHeight=1.5)),
    )


def _tree(children: list[Node], *, background: str = "#FFFFFF", responsive: bool = True) -> NodeTree:
    breakpoints = []
    if responsive:
        breakpoints = [
            Breakpoint(id="desktop", name="Desktop", width=1440),
            Breakpoint(id="tablet", name="Tablet", width=768),
            Breakpoint(id="mobile", name="Mobile", width=390),
        ]
    return NodeTree(
        root=Node(
            id="root",
            type="Frame",
            name="Page",
            frame=Rect(width=1440, height=1200),
            layout=Layout(direction="vertical"),
            style=Style(fills=[Fill(color=background)]),
            children=children,
        ),
        breakpoints=breakpoints,
    )


def test_clean_tree_has_no_errors_and_high_score():
    report = audit_tree(_tree([_text("headline", "A concise headline")]))

    assert report["summary"]["errors"] == 0
    assert report["score"] >= 90


def test_empty_vela_landing_is_explicitly_incomplete_and_cannot_score_high():
    tree = _tree([])
    tree.designBrief = DesignBrief(
        objective="Launch VELA's premium urban e-bike",
        audience="Design-conscious city riders",
        brand="VELA",
        pageType="Product landing page",
        visualDirection="Cool industrial editorial",
    )

    report = audit_tree(tree)
    incomplete = next(issue for issue in report["issues"] if issue["code"] == "incomplete-landing-page")

    assert incomplete["severity"] == "error"
    assert incomplete["details"]["status"] == "incomplete"
    assert set(incomplete["details"]["missing"]) == {"hero", "main-content", "cta", "footer", "visual-asset"}
    assert report["status"] == "incomplete"
    assert report["score"] < 80


def test_placeholder_only_canvas_is_incomplete_without_relying_on_tree_size():
    tree = _tree([Node(id="placeholder", type="Frame", name="Placeholder")])

    report = audit_tree(tree)
    issue = next(issue for issue in report["issues"] if issue["code"] == "incomplete-canvas")

    assert issue["details"]["status"] == "incomplete"
    assert report["score"] < 100


def test_reports_low_contrast_and_text_overflow_risk():
    tree = _tree([
        _text(
            "body",
            "This paragraph is deliberately long enough to wrap across several lines in a narrow frame.",
            color="#AAAAAA",
            width=120,
            height=20,
        )
    ])

    report = audit_tree(tree)
    codes = {issue["code"] for issue in report["issues"]}

    assert "low-contrast-text" in codes
    assert "text-overflow-risk" in codes
    assert report["status"] == "needs-fixes"
    assert report["summary"]["errors"] >= 1


def test_hug_height_text_does_not_use_fixed_frame_overflow_estimate():
    copy = _text(
        "hug-copy",
        "This copy can grow to its rendered line count without clipping.",
        width=120,
        height=20,
    )
    copy.frame.heightUnit = "hug"

    report = audit_tree(_tree([copy]))

    assert not any(
        issue["code"] == "text-overflow-risk" and issue["nodeId"] == "hug-copy"
        for issue in report["issues"]
    )


def test_browser_measurement_overrides_static_text_overflow_estimate():
    copy = _text(
        "measured-copy",
        "A wide display line that the rough character estimate may wrap even though the browser has measured the rendered font and found no overflow.",
        width=760,
        height=40,
    )
    layout_report = {
        "nodes": {
            "measured-copy": {
                "clientWidth": 760,
                "clientHeight": 48,
                "scrollWidth": 760,
                "scrollHeight": 48,
                "overflowX": False,
                "overflowY": False,
            },
        },
        "overflow": [],
    }

    report = audit_tree(_tree([copy]), layout_report=layout_report)

    assert not any(
        issue["code"] == "text-overflow-risk" and issue["nodeId"] == "measured-copy"
        for issue in report["issues"]
    )


def test_reports_root_sections_that_stay_wider_than_small_breakpoints():
    section = Node(
        id="fixed-section",
        type="Stack",
        name="Hero",
        frame=Rect(width=1440, height=600, widthUnit="px", heightUnit="px"),
        children=[_text("hero-title", "Move through the city")],
    )
    tree = _tree([section])
    next(bp for bp in tree.breakpoints if bp.id == "tablet").overrides = {
        "fixed-section": {"layout.gap": 24},
    }
    next(bp for bp in tree.breakpoints if bp.id == "mobile").overrides = {
        "fixed-section": {"layout.direction": "vertical"},
    }

    report = audit_tree(tree)
    issue = next(issue for issue in report["issues"] if issue["code"] == "fixed-width-responsive-overflow")

    assert issue["severity"] == "error"
    assert issue["details"]["breakpoints"] == {"tablet": 1440.0, "mobile": 1440.0}


def test_reports_missing_breakpoints_images_duplicate_ids_and_default_frames():
    tree = _tree(
        [
            Node(id="asset", type="Image", name="Hero image"),
            Node(id="asset", type="Frame", name="Accidental default frame"),
        ],
        responsive=False,
    )

    report = audit_tree(tree)
    codes = {issue["code"] for issue in report["issues"]}

    assert "missing-responsive-breakpoints" in codes
    assert "missing-image-source" in codes
    assert "duplicate-node-id" in codes
    assert "nested-default-frame" in codes


def test_report_is_stable_and_grouped_by_severity():
    tree = _tree([Node(id="asset", type="Image")], responsive=False)

    report = audit_tree(tree)

    assert set(report["summary"]) == {"errors", "warnings", "info"}
    severities = [issue["severity"] for issue in report["issues"]]
    assert severities == sorted(severities, key={"error": 0, "warning": 1, "info": 2}.get)


def test_reports_missing_design_context_visuals_and_breakpoint_adaptation():
    children = [_text(f"copy-{index}", f"Section {index}") for index in range(5)]
    report = audit_tree(_tree(children))
    codes = {issue["code"] for issue in report["issues"]}

    assert "missing-design-context" in codes
    assert "missing-visual-assets" in codes
    assert "unadapted-responsive-layout" in codes


def test_responsive_audit_requires_layout_evidence_at_each_small_breakpoint():
    tree = _tree([_text(f"copy-{index}", f"Section {index}") for index in range(5)])
    tablet = next(bp for bp in tree.breakpoints if bp.id == "tablet")
    mobile = next(bp for bp in tree.breakpoints if bp.id == "mobile")
    tablet.overrides = {"copy-0": {"frame.width": 680}}
    mobile.overrides = {"copy-0": {"style.text.color": "#222222"}}

    report = audit_tree(tree)
    issue = next(issue for issue in report["issues"] if issue["code"] == "unadapted-responsive-layout")

    assert issue["details"]["adapted"] == ["tablet"]
    assert issue["details"]["unadapted"] == ["mobile"]
    assert issue["details"]["overrideCounts"] == {"tablet": 1, "mobile": 0}


def test_hero_section_cannot_double_count_as_main_content():
    hero = Node(
        id="hero-section",
        type="Stack",
        name="Hero section",
        frame=Rect(width=1200, height=620, widthUnit="fill"),
        children=[
            _text("hero-title", "VELA moves the city", width=520, height=64),
            _text("hero-cta", "Book a test ride", width=180, height=40),
            Node(
                id="hero-bike",
                type="Image",
                name="VELA city e-bike",
                src="https://images.openverse.org/vela-city-bike.jpg",
                frame=Rect(width=560, height=520),
            ),
        ],
    )
    footer = Node(
        id="site-footer",
        type="Stack",
        name="Footer",
        frame=Rect(width=1200, height=160),
        children=[_text("footer-copy", "VELA Urban Mobility", width=240, height=40)],
    )
    tree = _tree([hero, footer])
    tree.designBrief = DesignBrief(
        objective="Launch the VELA city e-bike",
        audience="Urban commuters",
        brand="VELA",
        pageType="Product landing page",
        visualDirection="Industrial editorial",
    )

    report = audit_tree(tree)
    issue = next(issue for issue in report["issues"] if issue["code"] == "incomplete-landing-page")

    assert "main-content" in issue["details"]["missing"]


def test_hidden_nodes_do_not_satisfy_landing_completeness():
    hero = Node(
        id="hero",
        type="Stack",
        name="Hero",
        frame=Rect(width=1200, height=620),
        children=[
            _text("hero-title", "VELA moves the city", width=520, height=64),
            _text("hero-cta", "Book a test ride", width=180, height=40),
            Node(
                id="hidden-hero-bike",
                type="Image",
                name="VELA city e-bike",
                src="https://images.openverse.org/vela-city-bike.jpg",
                visible=False,
                frame=Rect(width=560, height=520),
            ),
        ],
    )
    main = Node(
        id="product-story",
        type="Stack",
        name="Product story",
        frame=Rect(width=1200, height=420, widthUnit="fill"),
        children=[_text("story-copy", "Designed around the daily ride", width=420, height=48)],
    )
    footer = Node(
        id="hidden-footer",
        type="Stack",
        name="Footer",
        visible=False,
        frame=Rect(width=1200, height=160, widthUnit="fill"),
        children=[_text("footer-copy", "VELA Urban Mobility", width=240, height=40)],
    )
    tree = _tree([hero, main, footer])
    tree.designBrief = DesignBrief(
        objective="Launch the VELA city e-bike",
        audience="Urban commuters",
        brand="VELA",
        pageType="Product landing page",
        visualDirection="Industrial editorial",
    )

    report = audit_tree(tree)
    issue = next(issue for issue in report["issues"] if issue["code"] == "incomplete-landing-page")

    assert {"footer", "visual-asset"}.issubset(issue["details"]["missing"])


def test_complete_landing_has_required_sections_real_media_and_responsive_evidence():
    hero = Node(
        id="hero",
        type="Stack",
        name="Hero",
        frame=Rect(width=1200, height=620, widthUnit="fill"),
        layout=Layout(direction="horizontal", gap=48),
        children=[
            _text("hero-title", "VELA moves the city", width=520, height=64),
            Node(
                id="hero-bike",
                type="Image",
                name="VELA city e-bike",
                src="https://images.openverse.org/vela-city-bike.jpg",
                frame=Rect(width=560, height=520),
            ),
            _text("hero-cta", "Book a test ride", width=180, height=40),
        ],
    )
    main = Node(
        id="product-story",
        type="Stack",
        name="Product story",
        frame=Rect(width=1200, height=420, widthUnit="fill"),
        layout=Layout(direction="horizontal", gap=32),
        children=[
            _text("story-title", "Designed around the daily ride", width=420, height=48),
            _text(
                "story-copy",
                "A balanced frame, integrated lights, and serviceable components.",
                width=520,
                height=72,
            ),
        ],
    )
    footer = Node(
        id="site-footer",
        type="Stack",
        name="Footer",
        frame=Rect(width=1200, height=160, widthUnit="fill"),
        children=[_text("footer-copy", "VELA Urban Mobility", width=240, height=40)],
    )
    tree = _tree([hero, main, footer])
    tree.designBrief = DesignBrief(
        objective="Launch the VELA city e-bike",
        audience="Urban commuters",
        brand="VELA",
        pageType="Product landing page",
        visualDirection="Industrial editorial",
    )
    next(bp for bp in tree.breakpoints if bp.id == "tablet").overrides = {
        "hero": {"layout.direction": "vertical", "layout.gap": 32},
    }
    next(bp for bp in tree.breakpoints if bp.id == "mobile").overrides = {
        "hero": {"layout.direction": "vertical", "layout.gap": 20},
        "product-story": {"layout.direction": "vertical"},
    }

    report = audit_tree(tree)
    codes = {issue["code"] for issue in report["issues"]}

    assert "incomplete-landing-page" not in codes
    assert "missing-visual-assets" not in codes
    assert "unadapted-responsive-layout" not in codes
    assert report["summary"]["errors"] == 0
    assert report["status"] == "complete"
    assert report["score"] >= 90


def test_video_counts_as_real_media_for_a_complete_landing_page():
    hero = Node(
        id="hero",
        type="Stack",
        name="Hero",
        layout=Layout(direction="horizontal"),
        children=[
            _text("hero-title", "VELA moves the city", width=520, height=64),
            Node(
                id="hero-film",
                type="Video",
                name="VELA city ride film",
                src="https://cdn.vela.example/assets/city-ride.mp4",
                frame=Rect(width=560, height=520),
            ),
            _text("hero-cta", "Book a test ride", width=180, height=40),
        ],
    )
    main = Node(
        id="product-story",
        type="Stack",
        name="Product story",
        children=[_text("story-copy", "Designed around the daily ride")],
    )
    footer = Node(
        id="site-footer",
        type="Stack",
        name="Footer",
        children=[_text("footer-copy", "VELA Urban Mobility")],
    )
    tree = _tree([hero, main, footer])
    tree.designBrief = DesignBrief(
        objective="Launch the VELA city e-bike",
        audience="Urban commuters",
        brand="VELA",
        pageType="Product landing page",
        visualDirection="Industrial editorial film",
    )
    next(bp for bp in tree.breakpoints if bp.id == "tablet").overrides = {
        "hero": {"layout.direction": "vertical"},
    }
    next(bp for bp in tree.breakpoints if bp.id == "mobile").overrides = {
        "hero": {"layout.direction": "vertical"},
        "product-story": {"layout.direction": "vertical"},
    }

    report = audit_tree(tree)
    codes = {issue["code"] for issue in report["issues"]}

    assert "missing-visual-assets" not in codes
    assert "incomplete-landing-page" not in codes


def test_contrast_composites_translucent_text_and_surface():
    tree = _tree([_text("body", "Readable copy", color="rgba(0,0,0,0.8)")], background="#FFFFFF")
    tree.root.style.fills[0].opacity = 0.5
    report = audit_tree(tree)

    assert "low-contrast-text" not in {issue["code"] for issue in report["issues"]}


def test_flags_unresolved_recipe_copy_generated_dash_and_inter_after_brief():
    copy = _text("hero-title", "Put the promise first - then explain it.")
    copy.content = "Put the promise first \u2014 then explain it."
    copy.style.text.fontFamily = "Inter"
    tree = _tree([copy])
    tree.designBrief.objective = "Launch a project-specific product page"

    codes = {issue["code"] for issue in audit_tree(tree)["issues"]}

    assert "unresolved-recipe-copy" in codes
    assert "generated-copy-dash" in codes
    assert "generic-default-font" in codes


def test_flags_cta_that_matches_container_fill():
    cta = Node(
        id="cta-button",
        type="Frame",
        name="Reserve a ride",
        htmlTag="button",
        frame=Rect(width=200, height=56),
        style=Style(fills=[Fill(color="#E56555")]),
        children=[_text("cta-label", "Reserve a ride", color="#171918")],
    )
    section = Node(
        id="test-ride-cta",
        type="Frame",
        name="Test Ride CTA",
        frame=Rect(width=1440, height=420, widthUnit="fill"),
        style=Style(fills=[Fill(color="#E56555")]),
        children=[_text("cta-title", "Feel it", color="#F3F4F1"), cta],
    )
    tree = _tree([section])
    tree.designBrief = DesignBrief(
        objective="Launch the product",
        audience="Urban riders",
        brand="VELA",
        pageType="Product landing page",
        visualDirection="Industrial editorial",
    )

    report = audit_tree(tree)
    issue = next(issue for issue in report["issues"] if issue["code"] == "cta-collides-with-container")

    assert issue["severity"] == "error"
    assert issue["nodeId"] == "cta-button"
    assert issue["details"]["buttonFill"] == "#E56555"
    assert issue["details"]["containerFill"] == "#E56555"


def test_accent_button_on_dark_section_is_not_a_collision():
    cta = Node(
        id="cta-button",
        type="Frame",
        name="Book a test ride",
        htmlTag="button",
        frame=Rect(width=200, height=56),
        style=Style(fills=[Fill(color="#E56555")]),
        children=[_text("cta-label", "Book a test ride", color="#F3F4F1")],
    )
    section = Node(
        id="dark-cta",
        type="Frame",
        name="Hero CTA",
        frame=Rect(width=1440, height=420, widthUnit="fill"),
        style=Style(fills=[Fill(color="#171918")]),
        children=[cta],
    )
    tree = _tree([section])
    tree.designBrief = DesignBrief(
        objective="Launch the product",
        audience="Urban riders",
        brand="VELA",
        pageType="Product landing page",
        visualDirection="Industrial editorial",
    )

    report = audit_tree(tree)

    assert not any(
        issue["code"] == "cta-collides-with-container"
        for issue in report["issues"]
    )


def test_tonal_card_that_matches_section_is_not_misclassified_as_collision():
    card = Node(
        id="info-card",
        type="Frame",
        name="Ride principles card",
        frame=Rect(width=320, height=280),
        style=Style(fills=[Fill(color="#F3F4F1")]),
    )
    section = Node(
        id="principles",
        type="Frame",
        name="Ride Principles",
        frame=Rect(width=1440, height=600, widthUnit="fill"),
        style=Style(fills=[Fill(color="#F3F4F1")]),
        children=[card],
    )
    tree = _tree([section])

    report = audit_tree(tree)

    assert not any(
        issue["code"] == "cta-collides-with-container"
        for issue in report["issues"]
    )


def test_outline_button_on_matching_surface_is_legible_and_not_flagged():
    cta = Node(
        id="ghost-button",
        type="Frame",
        name="Learn more",
        htmlTag="button",
        frame=Rect(width=180, height=48),
        style=Style(
            fills=[Fill(color="#FFFFFF")],
            borderColor="#D8D8D8",
            borderWidth=1,
        ),
    )
    section = Node(
        id="light-band",
        type="Frame",
        name="Detail band",
        frame=Rect(width=1440, height=320, widthUnit="fill"),
        style=Style(fills=[Fill(color="#FFFFFF")]),
        children=[cta],
    )

    report = audit_tree(_tree([section]))

    assert not any(
        issue["code"] == "cta-collides-with-container"
        for issue in report["issues"]
    )


def test_standalone_button_recipe_has_no_synthetic_page_container():
    button = Node(
        id="btn",
        type="Component",
        name="Button/Secondary",
        htmlTag="button",
        frame=Rect(width=160, height=44),
        style=Style(fills=[Fill(color="#FFFFFF")]),
    )

    report = audit_tree(NodeTree(
        root=button,
        breakpoints=[
            Breakpoint(id="desktop", name="Desktop", width=1440),
            Breakpoint(id="tablet", name="Tablet", width=768),
            Breakpoint(id="mobile", name="Mobile", width=390),
        ],
    ))

    assert not any(
        issue["code"] == "cta-collides-with-container"
        for issue in report["issues"]
    )


def test_flags_missing_image_alt_and_horizontal_band_dominance():
    def section(node_id: str, direction: str) -> Node:
        return Node(
            id=node_id,
            type="Frame",
            name=node_id,
            frame=Rect(width=1200, height=420, widthUnit="fill"),
            layout=Layout(direction=direction),
            children=[_text(f"{node_id}-a", "One"), _text(f"{node_id}-b", "Two")],
        )

    hero = section("hero", "horizontal")
    hero.children.append(Node(
        id="hero-image",
        type="Image",
        src="https://images.openverse.org/product.jpg",
        frame=Rect(width=480, height=360),
    ))
    tree = _tree([
        section("navigation", "horizontal"),
        hero,
        section("product-story", "horizontal"),
        section("details", "horizontal"),
        section("editorial", "vertical"),
        section("test-ride-cta", "horizontal"),
        section("site-footer", "horizontal"),
    ])
    tree.designBrief = DesignBrief(
        objective="Launch the product",
        audience="Urban riders",
        brand="VELA",
        pageType="Product landing page",
        visualDirection="Industrial editorial",
    )

    report = audit_tree(tree)
    codes = {issue["code"] for issue in report["issues"]}

    assert "missing-image-alt" in codes
    assert "overused-horizontal-bands" in codes


def test_design_tokens_module():
    from src.local_framer.tokens import resolve_color_token, get_design_system_summary
    assert resolve_color_token("accent.cta") == "#E56555"
    assert resolve_color_token("surface.primary", is_dark=True) == "#171918"
    summary = get_design_system_summary()
    assert "accent.cta" in summary["color_tokens"]
    assert 16 in summary["spacing_scale"]


def test_cta_name_collision_detection():
    container = Node(
        id="cta-section",
        type="Frame",
        name="Test Ride CTA",
        frame=Rect(width=1200, height=400),
        style=Style(fills=[Fill(color="#E56555")]),
        children=[
            Node(
                id="cta-btn",
                type="Frame",
                name="CTA Action Button",
                frame=Rect(width=200, height=50),
                style=Style(fills=[Fill(color="#E56555")]),
                children=[
                    Node(id="btn-text", type="Text", content="Book Ride", style=Style(text=TextStyle(color="#FFFFFF"))),
                ],
            )
        ],
    )
    tree = _tree([container])
    report = audit_tree(tree)
    codes = {issue["code"] for issue in report["issues"]}
    assert "cta-collides-with-container" in codes

