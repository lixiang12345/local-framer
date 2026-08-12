"""Deterministic design-quality checks for a local-framer node tree.

The agent can use this report before and after visual review. These checks are
intentionally conservative: they flag measurable defects and avoid pretending
that aesthetic quality can be reduced to a single heuristic score.
"""
from __future__ import annotations

import math
import re
from collections import Counter
from typing import Any, Iterable

from .models import Node, NodeTree


_SEVERITY_ORDER = {"error": 0, "warning": 1, "info": 2}
_LANDING_PAGE_TERMS = (
    "landing", "homepage", "home page", "marketing page", "product page",
    "website", "web site",
    "落地页", "首页", "官网", "产品页", "营销页",
)
_PLACEHOLDER_TEXT = {
    "placeholder", "lorem ipsum", "untitled", "sample text", "headline",
    "heading", "body copy", "text",
    "占位", "占位符", "示例文本", "标题", "正文",
}
_RECIPE_PLACEHOLDERS = (
    "put the promise first",
    "explain the value in one specific sentence",
    "state one clear capability",
    "use one concrete benefit",
    "add a short, sourced customer quote",
    "customer name, role, organization",
)
_RESPONSIVE_PROP_PREFIXES = (
    "frame.", "layout.", "constraints.", "style.text.fontSize", "style.text.lineHeight",
    "style.text.textAlign", "style.overflow", "style.overflowX", "style.overflowY",
    "visible", "objectFit", "objectPosition",
)


def audit_tree(tree: NodeTree, layout_report: dict[str, Any] | None = None) -> dict[str, Any]:
    issues: list[dict[str, Any]] = []
    nodes = list(_walk(tree.root))
    rendered_nodes = list(_walk_rendered(tree.root))
    id_counts = Counter(node.id for node, _, _ in nodes)
    referenced_overlay_ids = {
        action.controls.overlay
        for node, _, _ in nodes
        for action in node.onTap
        if action.action == "SHOW_OVERLAY" and action.controls.overlay
    }

    has_design_context = _has_design_context(tree)
    is_landing_page = _is_landing_page(tree)
    if not has_design_context:
        issues.append(_issue(
            "missing-design-context",
            "warning",
            tree.root,
            "The project has no objective, audience, brand, or visual direction; "
            "generation will drift toward generic defaults.",
        ))

    if is_landing_page:
        requirements = _landing_requirements(tree.root, rendered_nodes)
        missing = [name for name, present in requirements.items() if not present]
        if missing:
            issues.append(_issue(
                "incomplete-landing-page",
                "error",
                tree.root,
                "The landing page is structurally incomplete and should not be treated as a finished design.",
                {
                    "status": "incomplete",
                    "missing": missing,
                    "present": [name for name, present in requirements.items() if present],
                    "required": list(requirements),
                },
            ))
    elif not _has_meaningful_canvas_content(rendered_nodes):
        issues.append(_issue(
            "incomplete-canvas",
            "error",
            tree.root,
            "The canvas is empty or contains only placeholder nodes.",
            {"status": "incomplete", "nodeCount": max(0, len(nodes) - 1)},
        ))

    required_breakpoints = {"desktop", "tablet", "mobile"}
    available_breakpoints = {bp.id for bp in tree.breakpoints}
    missing_breakpoints = sorted(required_breakpoints - available_breakpoints)
    responsive_targets = [bp for bp in tree.breakpoints if bp.id in {"tablet", "mobile"}]
    if missing_breakpoints:
        issues.append(_issue(
            "missing-responsive-breakpoints",
            "warning",
            tree.root,
            "The page is missing the standard desktop, tablet, and mobile review targets.",
            {"missing": missing_breakpoints, "available": sorted(available_breakpoints)},
        ))
    elif is_landing_page or len(nodes) >= 6:
        override_counts = {
            bp.id: _responsive_override_count(bp.overrides, set(id_counts))
            for bp in responsive_targets
        }
        adapted = [
            breakpoint_id for breakpoint_id in ("tablet", "mobile")
            if override_counts.get(breakpoint_id, 0) > 0
        ]
        unadapted = [
            breakpoint_id for breakpoint_id in ("tablet", "mobile")
            if override_counts.get(breakpoint_id, 0) == 0
        ]
        if unadapted:
            issues.append(_issue(
                "unadapted-responsive-layout",
                "warning",
                tree.root,
                "One or more small-screen targets have no layout adaptation evidence; "
                "review direction, spacing, type, and sizing instead of scaling desktop.",
                {
                    "adapted": adapted,
                    "unadapted": unadapted,
                    "overrideCounts": {
                        breakpoint_id: override_counts.get(breakpoint_id, 0)
                        for breakpoint_id in ("tablet", "mobile")
                    },
                },
            ))

    # A reusable component recipe can intentionally keep its intrinsic width;
    # responsive overflow is a page-level contract, so only audit root Frame
    # documents here. Component consumers can adapt instances at placement time.
    if not missing_breakpoints and tree.root.type == "Frame":
        fixed_widths: dict[str, tuple[Node, dict[str, float]]] = {}
        for breakpoint in responsive_targets:
            for section in tree.root.children:
                props = breakpoint.overrides.get(section.id, {})
                if props.get("visible", section.visible) is False:
                    continue
                width_unit = props.get("frame.widthUnit", section.frame.widthUnit)
                width = props.get("frame.width", section.frame.width)
                if (
                    width_unit == "px"
                    and isinstance(width, (int, float))
                    and float(width) > float(breakpoint.width) + 0.5
                ):
                    entry = fixed_widths.setdefault(section.id, (section, {}))
                    entry[1][breakpoint.id] = float(width)
        for section, breakpoints in fixed_widths.values():
            issues.append(_issue(
                "fixed-width-responsive-overflow",
                "error",
                section,
                "A root section remains wider than one or more responsive targets; use fill sizing or a bounded breakpoint width.",
                {"breakpoints": breakpoints},
            ))

    has_visual_asset = any(node.type in {"Image", "Vector", "Video"} and node.src for node in rendered_nodes)
    has_real_visual_asset = any(_is_real_visual_asset(node) for node in rendered_nodes)
    if (is_landing_page and not has_real_visual_asset) or (len(nodes) >= 6 and not has_visual_asset):
        issues.append(_issue(
            "missing-visual-assets",
            "warning",
            tree.root,
            "The page has no credible rendered media asset; use real product, place, "
            "object, or editorial media where the brief calls for it.",
            {"requiresRealMedia": is_landing_page},
        ))

    for node_id, count in sorted(id_counts.items()):
        if count > 1:
            duplicate = next(node for node, _, _ in nodes if node.id == node_id)
            issues.append(_issue(
                "duplicate-node-id",
                "error",
                duplicate,
                f"Node id '{node_id}' is used {count} times; selection and updates are ambiguous.",
                {"count": count},
            ))

    font_sizes: set[float] = set()
    inter_nodes: list[str] = []
    eyebrow_nodes: list[str] = []
    radius_values: set[float] = set()
    painted_ancestor_fills = _painted_ancestor_fills(tree.root)
    for node, depth, inherited_background in nodes:
        background = _solid_fill(node) or inherited_background

        container_fill = painted_ancestor_fills.get(id(node))
        if container_fill is not None and _is_button_like(node):
            button_fill = _solid_fill(node)
            if (
                button_fill is not None
                and not _has_visible_border(node)
                and _colors_are_similar(button_fill, container_fill, 0.10)
            ):
                issues.append(_issue(
                    "cta-collides-with-container",
                    "error",
                    node,
                    "Button or CTA uses the same fill as its container, so it is invisible; "
                    "invert to a contrasting surface (e.g. dark section + accent button, or accent section + light button).",
                    {"buttonFill": button_fill, "containerFill": container_fill},
                ))

        if node.collectionList:
            collection_ref = node.collectionList.get("collection")
            repeated_id = node.collectionList.get("repeatedDescendantId")
            collection = next((
                candidate for candidate in tree.collections
                if candidate.id == collection_ref or candidate.name == collection_ref
            ), None)
            template = next((child for child in node.children if child.id == repeated_id), None)
            if collection is None or template is None:
                issues.append(_issue(
                    "invalid-collection-list",
                    "error",
                    node,
                    "Collection List must reference an existing collection and a direct template child.",
                    {"collection": collection_ref, "repeatedDescendantId": repeated_id},
                ))
            else:
                variable_ids = {variable.id for variable in collection.variables}
                bound_ids = {
                    variable_id
                    for candidate, _, _ in _walk(template)
                    for value in (candidate.content, candidate.src or "", candidate.href or "", candidate.altText or "")
                    for variable_id in re.findall(r"var\(--variable-([^)]+)\)", value)
                }
                unknown = sorted(bound_ids - variable_ids)
                if unknown:
                    issues.append(_issue(
                        "invalid-cms-binding",
                        "error",
                        template,
                        "Template references variable ids that are not defined by its collection.",
                        {"unknownVariableIds": unknown},
                    ))

        if node.htmlTag == "form" and node.formSubmitButtonId:
            submit = next((child for child in node.children if child.id == node.formSubmitButtonId), None)
            if submit is None or submit.type != "ComponentInstance":
                issues.append(_issue(
                    "invalid-form-submit-button",
                    "error",
                    node,
                    "formSubmitButtonId must reference a direct ComponentInstance child.",
                    {"formSubmitButtonId": node.formSubmitButtonId},
                ))

        for action in node.onTap:
            if action.action != "SHOW_OVERLAY" or not action.controls.overlay:
                continue
            target = next((child for child in node.children if child.id == action.controls.overlay), None)
            if target is None or target.type not in {"FixedOverlay", "RelativeOverlay"}:
                issues.append(_issue(
                    "invalid-overlay-target",
                    "error",
                    node,
                    "SHOW_OVERLAY must reference a direct FixedOverlay or RelativeOverlay child.",
                    {"overlayId": action.controls.overlay},
                ))

        if node.type in {"FixedOverlay", "RelativeOverlay"} and node.id not in referenced_overlay_ids:
            issues.append(_issue(
                "orphan-overlay",
                "warning",
                node,
                "Overlay has no parent SHOW_OVERLAY action and cannot be opened.",
            ))

        if node.style.borderRadius > 0:
            radius_values.add(round(float(node.style.borderRadius), 2))

        if depth > 0 and _is_default_artboard_rect(node):
            issues.append(_issue(
                "nested-default-frame",
                "warning",
                node,
                "Nested node still uses the 1440x900 artboard default; set an intentional size or Hug/Fill behavior.",
            ))

        if node.type == "Image" and not node.src:
            issues.append(_issue(
                "missing-image-source",
                "error",
                node,
                "Image node has no asset source.",
            ))
        elif node.type == "Image" and node.src and not (node.altText or "").strip():
            issues.append(_issue(
                "missing-image-alt",
                "warning",
                node,
                "A rendered image has no descriptive alt text; describe the actual subject and its role.",
            ))

        if node.type not in {"Text", "RichText"} or not node.style.text:
            continue

        text = node.style.text
        font_sizes.add(round(float(text.fontSize), 2))
        if text.fontFamily.strip().lower() == "inter":
            inter_nodes.append(node.id)
        if "\u2014" in node.content or "\u2013" in node.content:
            issues.append(_issue(
                "generated-copy-dash",
                "warning",
                node,
                "Visible copy contains an em-dash or en-dash, a repeated generated-copy tell.",
            ))
        if has_design_context and any(
            placeholder in node.content.strip().lower() for placeholder in _RECIPE_PLACEHOLDERS
        ):
            issues.append(_issue(
                "unresolved-recipe-copy",
                "error",
                node,
                "A structural recipe placeholder is still visible and must be replaced with project copy.",
            ))
        if (
            text.fontSize <= 14
            and len(node.content.strip()) <= 48
            and (
                text.textTransform == "uppercase"
                or (node.content.strip().isupper() and any(char.isalpha() for char in node.content))
            )
        ):
            eyebrow_nodes.append(node.id)
        contrast = _contrast_ratio(text.color, background)
        if contrast is not None:
            is_large_text = text.fontSize >= 24 or (
                text.fontSize >= 18 and _weight_value(text.fontWeight) >= 700
            )
            min_ratio = 3.0 if is_large_text else 4.5
            if contrast < min_ratio:
                issues.append(_issue(
                    "low-contrast-text",
                    "error",
                    node,
                    f"Text contrast is {contrast:.2f}:1; expected at least {min_ratio:.1f}:1.",
                    {
                        "ratio": round(contrast, 2),
                        "minimum": min_ratio,
                        "foreground": text.color,
                        "background": background,
                    },
                ))

        estimated_height = _estimated_text_height(node)
        measured = (
            layout_report.get("nodes", {}).get(node.id)
            if isinstance(layout_report, dict) and isinstance(layout_report.get("nodes"), dict)
            else None
        )
        measured_without_overflow = (
            isinstance(measured, dict)
            and measured.get("overflowX") is False
            and measured.get("overflowY") is False
        )
        if (
            node.frame.heightUnit == "px"
            and not measured_without_overflow
            and estimated_height is not None
            and node.frame.height > 0
            and estimated_height > node.frame.height + 1
        ):
            issues.append(_issue(
                "text-overflow-risk",
                "error",
                node,
                "Text is likely to exceed its fixed frame height.",
                {"estimatedHeight": round(estimated_height, 1), "frameHeight": node.frame.height},
            ))

    if len(font_sizes) > 6:
        issues.append(_issue(
            "fragmented-type-scale",
            "warning",
            tree.root,
            f"The page uses {len(font_sizes)} distinct font sizes; consolidate the typography scale.",
            {"fontSizes": sorted(font_sizes)},
        ))

    if inter_nodes and has_design_context:
        issues.append(_issue(
            "generic-default-font",
            "warning",
            tree.root,
            "The project still uses Inter even though a project brief exists; verify that this is intentional.",
            {"nodeIds": inter_nodes[:20], "count": len(inter_nodes)},
        ))

    section_count = max(1, len(tree.root.children))
    eyebrow_limit = math.ceil(section_count / 3)
    if len(eyebrow_nodes) > eyebrow_limit:
        issues.append(_issue(
            "excessive-eyebrows",
            "warning",
            tree.root,
            "Small uppercase labels repeat too often and make the page feel templated.",
            {"count": len(eyebrow_nodes), "limit": eyebrow_limit, "nodeIds": eyebrow_nodes[:20]},
        ))

    if len(radius_values) > 3:
        issues.append(_issue(
            "fragmented-radius-system",
            "warning",
            tree.root,
            "The page uses too many unrelated corner radii; lock one shape rule.",
            {"radii": sorted(radius_values)},
        ))

    if is_landing_page and len(tree.root.children) >= 6:
        layout_families = {_section_layout_family(child) for child in tree.root.children}
        if len(layout_families) < 4:
            issues.append(_issue(
                "repetitive-section-layouts",
                "warning",
                tree.root,
                "A full landing page needs more compositional variety across sections.",
                {"sectionCount": len(tree.root.children), "layoutFamilyCount": len(layout_families)},
            ))
        content_sections = [
            child for child in tree.root.children
            if not _matches_role(child, ("nav", "header", "footer", "cta", "call-to-action", "导航", "页脚"))
        ]
        split_sections = [child for child in content_sections if _is_horizontal_band(child)]
        if len(split_sections) >= 3 and len(split_sections) * 2 >= len(content_sections):
            issues.append(_issue(
                "overused-horizontal-bands",
                "warning",
                tree.root,
                "Horizontal split bands dominate the page; introduce a materially different composition for narrative rhythm.",
                {
                    "count": len(split_sections),
                    "contentSectionCount": len(content_sections),
                    "nodeIds": [section.id for section in split_sections],
                },
            ))

    if isinstance(layout_report, dict):
        for overflow in layout_report.get("overflow", []):
            if not isinstance(overflow, dict):
                continue
            node_id = overflow.get("nodeId")
            node = tree.get(node_id) if isinstance(node_id, str) else None
            if node is None or not (overflow.get("overflowX") or overflow.get("overflowY")):
                continue
            issues.append(_issue(
                "rendered-overflow",
                "error",
                node,
                "The current browser render overflows its measured box.",
                {
                    "overflowX": overflow.get("overflowX") is True,
                    "overflowY": overflow.get("overflowY") is True,
                },
            ))

    issues.sort(key=lambda item: (_SEVERITY_ORDER[item["severity"]], item["code"], item.get("nodeId", "")))
    summary = {
        "errors": sum(issue["severity"] == "error" for issue in issues),
        "warnings": sum(issue["severity"] == "warning" for issue in issues),
        "info": sum(issue["severity"] == "info" for issue in issues),
    }
    score = max(0, 100 - summary["errors"] * 18 - summary["warnings"] * 7 - summary["info"] * 2)
    incomplete = any(issue["code"] in {"incomplete-canvas", "incomplete-landing-page"} for issue in issues)
    status = "incomplete" if incomplete else ("needs-fixes" if summary["errors"] else "complete")
    return {"status": status, "score": score, "summary": summary, "issues": issues}


def summarize_styles(tree: NodeTree, *, limit: int = 8) -> dict[str, Any]:
    """统计画布实际使用的样式 — 注入 prompt 让 agent 沿用项目已有风格。

    统计范围: fill 颜色、文字颜色、字体族、字号、圆角、间距、布局方向。
    每个维度只返回出现频率最高的 limit 个值。
    """
    fill_counter: Counter = Counter()
    text_color_counter: Counter = Counter()
    font_counter: Counter = Counter()
    size_counter: Counter = Counter()
    radius_counter: Counter = Counter()
    gap_counter: Counter = Counter()
    padding_counter: Counter = Counter()
    direction_counter: Counter = Counter()
    total_nodes = 0

    for node, _depth, _bg in _walk(tree.root):
        total_nodes += 1
        for fill in node.style.fills:
            if fill.gradient:
                fill_counter["gradient"] += 1
            elif fill.color:
                fill_counter[fill.color.lower()] += 1
        text = node.style.text
        if text:
            text_color_counter[text.color.lower()] += 1
            family = text.fontFamily.strip().lower()
            if family:
                font_counter[family] += 1
            size_counter[round(float(text.fontSize), 1)] += 1
        if node.style.borderRadius > 0:
            radius_counter[round(float(node.style.borderRadius), 1)] += 1
        for corner in (node.style.corners.tl, node.style.corners.tr,
                       node.style.corners.br, node.style.corners.bl):
            if corner > 0:
                radius_counter[round(float(corner), 1)] += 1
        if node.layout.gap > 0:
            gap_counter[node.layout.gap] += 1
        for side in (node.layout.padding.top, node.layout.padding.right,
                     node.layout.padding.bottom, node.layout.padding.left):
            if side > 0:
                padding_counter[side] += 1
        direction_counter[node.layout.direction] += 1

    def _top(counter: Counter, scale: Any = lambda v: v) -> list[dict[str, Any]]:
        return [
            {"value": scale(value), "count": count}
            for value, count in counter.most_common(limit)
        ]

    has_styles = bool(
        fill_counter or text_color_counter or font_counter
        or size_counter or radius_counter or direction_counter
    )
    return {
        "nodeCount": total_nodes,
        "hasStyles": has_styles,
        "fillColors": _top(fill_counter),
        "textColors": _top(text_color_counter),
        "fontFamilies": _top(font_counter),
        "fontSizes": _top(size_counter, lambda v: float(v)),
        "radii": _top(radius_counter, lambda v: float(v)),
        "gaps": _top(gap_counter, lambda v: int(v)),
        "paddings": _top(padding_counter, lambda v: int(v)),
        "directions": _top(direction_counter),
    }


def _has_design_context(tree: NodeTree) -> bool:
    brief = tree.designBrief
    return any((
        brief.objective,
        brief.audience,
        brief.brand,
        brief.pageType,
        brief.visualDirection,
        brief.contentTone,
        brief.references,
        brief.referenceImages,
        brief.goals,
        brief.constraints,
        brief.notes,
        brief.metadata,
    ))


def _is_landing_page(tree: NodeTree) -> bool:
    if not _has_design_context(tree):
        return False
    brief = tree.designBrief
    page_context = " ".join((brief.pageType, brief.objective, brief.notes, tree.root.name)).lower()
    return any(term in page_context for term in _LANDING_PAGE_TERMS)


def _landing_requirements(
    root: Node,
    rendered_nodes: list[Node],
) -> dict[str, bool]:
    all_nodes = rendered_nodes
    content_nodes = all_nodes[1:]
    rendered_object_ids = {id(node) for node in rendered_nodes}
    hero_nodes = [
        node for node in content_nodes
        if _matches_role(node, ("hero", "masthead", "banner", "首屏", "头图"))
    ]
    hero_containers = [node for node in hero_nodes if node.type in {"Frame", "Stack", "Component", "ComponentInstance"}]
    if not hero_nodes:
        first_content = next((
            child for child in root.children
            if id(child) in rendered_object_ids
            and _subtree_has_meaningful_text(child, rendered_object_ids)
        ), None)
        if first_content and _subtree_has_prominent_text(first_content, rendered_object_ids):
            hero_nodes.append(first_content)
            if first_content.type in {"Frame", "Stack", "Component", "ComponentInstance"}:
                hero_containers.append(first_content)

    hero_scope_ids = {
        candidate.id
        for node in hero_containers
        for candidate, _, _ in _walk(node)
        if id(candidate) in rendered_object_ids
    }
    hero_scope_ids.update(node.id for node in hero_nodes)
    utility_roles = ("nav", "header", "footer", "cta", "button", "hero", "导航", "页脚")

    has_main_content = any(
        node.type in {"Frame", "Stack", "Component", "ComponentInstance"}
        and node.id not in hero_scope_ids
        and not _matches_role(node, utility_roles)
        and _matches_role(node, (
            "feature", "benefit", "product", "story", "showcase", "spec", "detail", "content",
            "collection", "gallery", "testimonial", "case study", "section",
            "功能", "亮点", "产品", "故事", "展示", "规格", "详情", "内容", "画廊", "案例",
        )) and _subtree_has_meaningful_text(node, rendered_object_ids)
        for node in content_nodes
    )
    if not has_main_content:
        has_main_content = any(
            child.type in {"Frame", "Stack", "Component", "ComponentInstance"}
            and id(child) in rendered_object_ids
            and child.id not in hero_scope_ids
            and not _matches_role(child, utility_roles)
            and _subtree_has_meaningful_text(child, rendered_object_ids)
            for child in root.children
        )

    return {
        "hero": bool(hero_nodes),
        "main-content": has_main_content,
        "cta": any(_is_cta(node) for node in all_nodes),
        "footer": any(_matches_role(node, ("footer", "site-footer", "页脚")) for node in all_nodes),
        "visual-asset": any(_is_real_visual_asset(node) for node in all_nodes),
    }


def _matches_role(node: Node, terms: tuple[str, ...]) -> bool:
    descriptor = " ".join((node.id, node.name, node.componentId or "")).lower()
    return any(term in descriptor for term in terms)


def _section_layout_family(node: Node) -> str:
    """Coarse structural signature used only to catch whole-page repetition."""
    child_types = Counter(child.type for child in node.children)
    has_media = any(candidate.type in {"Image", "Video"} and candidate.src for candidate, _, _ in _walk(node))
    return "|".join((
        node.layout.direction,
        str(node.layout.gridColumns),
        ",".join(f"{kind}:{count}" for kind, count in sorted(child_types.items())),
        "media" if has_media else "no-media",
    ))


def _is_horizontal_band(node: Node) -> bool:
    return node.layout.direction == "horizontal" and 2 <= len(node.children) <= 4


def _is_cta(node: Node) -> bool:
    if _matches_role(node, ("cta", "call-to-action", "button", "primary-action", "行动按钮")):
        return True
    if node.type not in {"Text", "RichText"} or not _is_meaningful_text(node.content) or len(node.content.strip()) > 80:
        return False
    content = node.content.strip().lower()
    action_starts = (
        "buy", "shop", "book", "get", "start", "explore", "discover", "contact", "join", "sign up",
        "request", "view", "reserve", "pre-order", "preorder", "try", "schedule", "learn", "download",
        "subscribe", "立即", "购买", "预订", "预约", "开始", "探索",
        "了解", "联系", "加入", "试驾",
        "查看", "获取",
    )
    return content.startswith(action_starts)


def _has_meaningful_canvas_content(nodes: list[Node]) -> bool:
    return any(
        (node.type in {"Text", "RichText"} and _is_meaningful_text(node.content))
        or _is_real_visual_asset(node)
        or (node.type in {"Vector", "Icon"} and bool(node.src))
        or (node.type in {"Component", "ComponentInstance"} and bool(node.componentId))
        for node in nodes[1:]
    )


def _subtree_has_meaningful_text(node: Node, rendered_object_ids: set[int]) -> bool:
    return any(
        id(candidate) in rendered_object_ids
        and candidate.type in {"Text", "RichText"}
        and _is_meaningful_text(candidate.content)
        for candidate, _, _ in _walk(node)
    )


def _subtree_has_prominent_text(node: Node, rendered_object_ids: set[int]) -> bool:
    return any(
        id(candidate) in rendered_object_ids
        and candidate.type in {"Text", "RichText"}
        and _is_meaningful_text(candidate.content)
        and candidate.style.text is not None
        and candidate.style.text.fontSize >= 28
        for candidate, _, _ in _walk(node)
    )


def _is_meaningful_text(content: str) -> bool:
    normalized = " ".join(content.strip().lower().split())
    if not normalized:
        return False
    return normalized not in _PLACEHOLDER_TEXT and not normalized.startswith("lorem ipsum")


def _is_real_visual_asset(node: Node) -> bool:
    if node.type not in {"Image", "Video"} or not node.src:
        return False
    source = node.src.strip().lower()
    if not source:
        return False
    placeholder_sources = (
        "placeholder", "placehold.co", "dummyimage", "example.com",
        "picsum.photos", "loremflickr",
    )
    if any(marker in source for marker in placeholder_sources):
        return False
    data_prefix = "data:image/" if node.type == "Image" else "data:video/"
    extension_pattern = (
        r"\.(?:avif|gif|jpe?g|png|webp)(?:[?#].*)?$"
        if node.type == "Image"
        else r"\.(?:m3u8|mov|mp4|ogv|webm)(?:[?#].*)?$"
    )
    credible_source = (
        source.startswith(("https://", "http://", data_prefix, "blob:", "/", "./", "../"))
        or bool(re.search(extension_pattern, source))
    )
    return credible_source


def _responsive_override_count(overrides: dict[str, dict[str, Any]], node_ids: set[str]) -> int:
    return sum(
        node_id in node_ids
        and isinstance(props, dict)
        and any(any(prop.startswith(prefix) for prefix in _RESPONSIVE_PROP_PREFIXES) for prop in props)
        for node_id, props in overrides.items()
    )


def _walk(node: Node, depth: int = 0, background: str | None = "#FFFFFF") -> Iterable[tuple[Node, int, str | None]]:
    solid = _solid_fill(node)
    own_background = solid if solid else (None if any(fill.gradient for fill in node.style.fills) else background)
    yield node, depth, background
    for child in node.children:
        yield from _walk(child, depth + 1, own_background)


def _walk_rendered(node: Node, ancestors_visible: bool = True) -> Iterable[Node]:
    visible = ancestors_visible and node.visible
    if visible:
        yield node
    for child in node.children:
        yield from _walk_rendered(child, visible)


def _issue(
    code: str,
    severity: str,
    node: Node,
    message: str,
    details: dict[str, Any] | None = None,
) -> dict[str, Any]:
    issue: dict[str, Any] = {
        "code": code,
        "severity": severity,
        "nodeId": node.id,
        "nodeName": node.name,
        "message": message,
    }
    if details:
        issue["details"] = details
    return issue


def _is_default_artboard_rect(node: Node) -> bool:
    return (
        math.isclose(node.frame.width, 1440.0)
        and math.isclose(node.frame.height, 900.0)
        and node.frame.widthUnit == "px"
        and node.frame.heightUnit == "px"
    )


def _estimated_text_height(node: Node) -> float | None:
    text = node.style.text
    if not text or not node.content or node.frame.width <= 0:
        return None
    average_glyph_width = max(1.0, text.fontSize * 0.52)
    chars_per_line = max(1, int(node.frame.width / average_glyph_width))
    lines = 0
    for paragraph in node.content.splitlines() or [node.content]:
        lines += max(1, math.ceil(len(paragraph) / chars_per_line))
    line_height = text.lineHeight if text.lineHeight is not None else 1.2
    return lines * text.fontSize * line_height


def _solid_fill(node: Node) -> str | None:
    if not node.style.fills:
        return None
    fill = node.style.fills[0]
    if fill.gradient or not fill.color:
        return None
    opacity = max(0.0, min(1.0, float(fill.opacity) * float(node.style.fillOpacity)))
    if opacity >= 1:
        return fill.color
    return _with_alpha(fill.color, opacity)


def _colors_are_similar(color: str, other: str, tolerance: float) -> bool:
    """True when two colors are near-identical (e.g. same accent on same accent)."""
    a = _parse_color(color)
    b = _parse_color(other)
    if a is None or b is None:
        return False
    ra, ga, ba = _composite(a, (255, 255, 255))
    rb, gb, bb = _composite(b, (255, 255, 255))
    return (
        abs(ra - rb) <= tolerance * 255
        and abs(ga - gb) <= tolerance * 255
        and abs(ba - bb) <= tolerance * 255
    )


def _weight_value(weight: int | str) -> int:
    if isinstance(weight, int):
        return weight
    if weight == "bold":
        return 700
    if weight == "normal":
        return 400
    try:
        return int(weight)
    except (TypeError, ValueError):
        return 400


def _contrast_ratio(foreground: str, background: str | None) -> float | None:
    if background is None:
        return None
    fg = _parse_color(foreground)
    bg = _parse_color(background)
    if fg is None or bg is None:
        return None
    bg_rgb = _composite(bg, (255, 255, 255))
    fg_rgb = _composite(fg, bg_rgb)
    fg_l = _relative_luminance(fg_rgb)
    bg_l = _relative_luminance(bg_rgb)
    lighter, darker = max(fg_l, bg_l), min(fg_l, bg_l)
    return (lighter + 0.05) / (darker + 0.05)


def _is_button_like(node: Node) -> bool:
    """A node acting as a tappable button/CTA surface.

    Conservative: requires an explicit button semantic, onTap action, button-like name,
    or CTA role so ordinary tonal cards (same-color fills on a section) are not misclassified.
    """
    if node.htmlTag == "button":
        return True
    if node.type in {"Button", "ComponentInstance"}:
        return True
    if node.onTap:
        return True
    if node.name and any(kw in node.name.lower() for kw in ("button", "cta", "action", "btn", "行动按钮", "按钮")):
        return True
    return _matches_role(node, ("cta", "call-to-action", "button", "primary-action", "行动按钮"))



def _painted_ancestor_fills(root: Node) -> dict[int, str]:
    """Map each node to its nearest ancestor's explicitly painted solid fill.

    Unlike `_walk`, this never seeds a synthetic page white, so a white outline
    button audited as a standalone component recipe has no container to collide
    with.
    """
    fills: dict[int, str] = {}

    def visit(node: Node, ancestor_fill: str | None) -> None:
        if ancestor_fill is not None:
            fills[id(node)] = ancestor_fill
        own = _solid_fill(node)
        inherited = own if own is not None else ancestor_fill
        for child in node.children:
            visit(child, inherited)

    visit(root, None)
    return fills


def _has_visible_border(node: Node) -> bool:
    """A contrasting outline keeps a same-fill button legible."""
    if node.style.borderWidth > 0 and node.style.borderColor:
        return True
    sides = node.style.borderSides
    return any(side for side in (sides.top, sides.right, sides.bottom, sides.left))


def _parse_color(value: str) -> tuple[int, int, int, float] | None:
    value = value.strip()
    if re.fullmatch(r"#[0-9a-fA-F]{3}", value):
        return (*tuple(int(char * 2, 16) for char in value[1:]), 1.0)  # type: ignore[return-value]
    if re.fullmatch(r"#[0-9a-fA-F]{6}", value):
        return (*tuple(int(value[index:index + 2], 16) for index in (1, 3, 5)), 1.0)  # type: ignore[return-value]
    match = re.fullmatch(r"rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)(?:\s*,\s*([\d.]+))?\)", value)
    if match:
        red, green, blue, alpha = match.groups()
        return (
            min(255, int(red)), min(255, int(green)), min(255, int(blue)),
            max(0.0, min(1.0, float(alpha or 1))),
        )
    return None


def _relative_luminance(rgb: tuple[int, int, int]) -> float:
    def channel(value: int) -> float:
        normalized = value / 255
        return normalized / 12.92 if normalized <= 0.04045 else ((normalized + 0.055) / 1.055) ** 2.4

    red, green, blue = (channel(value) for value in rgb)
    return red * 0.2126 + green * 0.7152 + blue * 0.0722


def _composite(
    color: tuple[int, int, int, float],
    backdrop: tuple[int, int, int],
) -> tuple[int, int, int]:
    red, green, blue, alpha = color
    channels = zip((red, green, blue), backdrop)
    return tuple(  # type: ignore[return-value]
        round(channel * alpha + base * (1 - alpha))
        for channel, base in channels
    )


def _with_alpha(color: str, alpha: float) -> str:
    parsed = _parse_color(color)
    if parsed is None:
        return color
    red, green, blue, source_alpha = parsed
    return f"rgba({red},{green},{blue},{alpha * source_alpha:.4f})"
