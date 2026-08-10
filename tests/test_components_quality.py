from __future__ import annotations

from src.local_framer.components import COMPONENTS
from src.local_framer.models import Breakpoint, NodeTree
from src.local_framer.quality import audit_tree


_BUILTIN_COMPONENT_IDS = {
    "button/primary",
    "button/secondary",
    "card",
    "navbar",
    "section/hero-split",
    "section/feature-mosaic",
    "section/quote",
    "footer/minimal",
}


def _walk(node):
    yield node
    for child in node.children:
        yield from _walk(child)


def test_component_catalog_contains_page_level_recipes():
    assert _BUILTIN_COMPONENT_IDS <= set(COMPONENTS)


def test_components_do_not_ship_generic_placeholder_brand_copy():
    banned_fragments = {
        "acme",
        "northstar",
        "mira chen",
        "product preview",
        "design system",
        "card title",
        "learn more →",
    }

    visible_copy = "\n".join(
        node.content.strip().lower()
        for component_id, component in COMPONENTS.items()
        if component_id in _BUILTIN_COMPONENT_IDS
        for node in _walk(component["node"])
        if node.type == "Text" and node.content.strip()
    )

    assert not {fragment for fragment in banned_fragments if fragment in visible_copy}


def test_builtin_recipe_text_uses_a_neutral_system_font():
    text_nodes = [
        node
        for component_id, component in COMPONENTS.items()
        if component_id in _BUILTIN_COMPONENT_IDS
        for node in _walk(component["node"])
        if node.type == "Text"
    ]

    assert text_nodes
    assert all(node.style.text is not None for node in text_nodes)
    assert {node.style.text.fontFamily for node in text_nodes} == {"system-ui"}


def test_builtin_recipes_do_not_force_a_saturated_brand_palette():
    colors = []
    for component_id, component in COMPONENTS.items():
        if component_id not in _BUILTIN_COMPONENT_IDS:
            continue
        for node in _walk(component["node"]):
            if node.style.text:
                colors.append(node.style.text.color)
            if node.style.borderColor:
                colors.append(node.style.borderColor)
            for fill in node.style.fills:
                if fill.color:
                    colors.append(fill.color)
                if fill.gradient:
                    colors.extend(stop.color for stop in fill.gradient.stops)

    hex_colors = [color for color in colors if color.startswith("#") and len(color) == 7]
    channel_spreads = [
        max(channels) - min(channels)
        for color in hex_colors
        for channels in [[int(color[index:index + 2], 16) for index in (1, 3, 5)]]
    ]

    assert hex_colors
    assert max(channel_spreads) <= 24


def test_hero_recipe_is_a_copy_media_skeleton_without_an_eyebrow():
    hero = COMPONENTS["section/hero-split"]["node"]
    names = {node.name for node in _walk(hero)}

    assert "Hero/Copy" in names
    assert "Hero/Media slot" in names
    assert not {name for name in names if "Eyebrow" in name}


def test_quote_recipe_requires_real_source_material():
    recipe = COMPONENTS["section/quote"]
    visible_copy = " ".join(
        node.content.lower()
        for node in _walk(recipe["node"])
        if node.type == "Text"
    )

    assert recipe["requiresSource"] is True
    assert "sourced" in visible_copy


def test_feature_recipe_is_asymmetric_instead_of_three_equal_cards():
    mosaic = COMPONENTS["section/feature-mosaic"]["node"]
    tiles = [node for node in _walk(mosaic) if node.name == "Feature/Tile"]

    assert len(tiles) == 3
    assert len({tile.frame.width for tile in tiles}) > 1


def test_navbar_uses_individual_link_nodes_and_readable_text():
    navbar = COMPONENTS["navbar"]["node"]
    link_nodes = [node for node in _walk(navbar) if node.name.startswith("Nav/")]

    assert len(link_nodes) == 3
    assert all(node.style.text and node.style.text.color != "#52525B" for node in link_nodes)


def test_footer_uses_individual_link_nodes():
    footer = COMPONENTS["footer/minimal"]["node"]
    link_nodes = [node for node in _walk(footer) if node.name.startswith("Footer/Link/")]

    assert len(link_nodes) == 3


def test_each_component_passes_deterministic_error_checks():
    breakpoints = [
        Breakpoint(id="desktop", name="Desktop", width=1440),
        Breakpoint(id="tablet", name="Tablet", width=768),
        Breakpoint(id="mobile", name="Mobile", width=390),
    ]

    for component_id, component in COMPONENTS.items():
        report = audit_tree(NodeTree(root=component["node"], breakpoints=breakpoints))
        assert report["summary"]["errors"] == 0, (component_id, report["issues"])
