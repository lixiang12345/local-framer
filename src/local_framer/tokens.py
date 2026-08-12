"""Design Tokens System for local-framer.

Provides a unified token contract (colors, spacing, typography, radius) aligned
with Framer Design Agent standards to enforce aesthetic consistency and contrast safety.
"""
from __future__ import annotations

from typing import Any, NamedTuple


class ColorToken(NamedTuple):
    light: str
    dark: str
    description: str


COLOR_TOKENS: dict[str, ColorToken] = {
    # Surfaces
    "surface.primary": ColorToken("#FFFFFF", "#171918", "Main section background"),
    "surface.secondary": ColorToken("#F8F9FA", "#242725", "Card or secondary block background"),
    "surface.tertiary": ColorToken("#F3F4F6", "#323634", "Nested element or tag background"),
    
    # Accents & Call to Actions
    "accent.solid": ColorToken("#171918", "#F8F9FA", "Primary action or high-contrast element"),
    "accent.cta": ColorToken("#E56555", "#E56555", "Brand CTA color (terracotta highlight)"),
    "accent.subtle": ColorToken("#FEE2E2", "#3A2321", "Light tinted highlight background"),
    
    # Typography Colors
    "text.primary": ColorToken("#171918", "#F8F9FA", "High contrast body/headline text"),
    "text.muted": ColorToken("#6B7280", "#9CA3AF", "Secondary or caption text"),
    "text.contrast": ColorToken("#FFFFFF", "#171918", "Text rendered on top of solid accents"),
    
    # Borders
    "border.subtle": ColorToken("#E5E7EB", "#374151", "Light card/divider outline"),
    "border.strong": ColorToken("#9CA3AF", "#6B7280", "High contrast element outline"),
}

VALID_SPACING_SCALE: set[int] = {0, 1, 4, 8, 12, 16, 24, 32, 48, 64, 80, 96, 128, 160}

TYPOGRAPHY_SCALE: dict[str, dict[str, Any]] = {
    "display.xl": {"fontSize": 52, "lineHeight": 1.1, "fontWeight": 700, "letterSpacing": "-0.02em"},
    "heading.lg": {"fontSize": 38, "lineHeight": 1.2, "fontWeight": 600, "letterSpacing": "-0.01em"},
    "heading.md": {"fontSize": 24, "lineHeight": 1.3, "fontWeight": 600, "letterSpacing": "-0.005em"},
    "body.lg": {"fontSize": 18, "lineHeight": 1.5, "fontWeight": 400},
    "body.md": {"fontSize": 16, "lineHeight": 1.5, "fontWeight": 400},
    "label.sm": {"fontSize": 12, "lineHeight": 1.4, "fontWeight": 500, "letterSpacing": "0.05em"},
}

RADIUS_TIERS: dict[str, float] = {
    "none": 0.0,
    "sm": 4.0,
    "md": 8.0,
    "lg": 16.0,
    "full": 9999.0,
}


def resolve_color_token(name: str, is_dark: bool = False) -> str:
    """Resolve a token name (e.g. 'accent.cta' or 'surface.primary') to a hex color."""
    if name in COLOR_TOKENS:
        token = COLOR_TOKENS[name]
        return token.dark if is_dark else token.light
    return name  # Fallback to direct string if not a recognized token key


def get_design_system_summary() -> dict[str, Any]:
    """Return a clean dictionary representation of design tokens for system prompts."""
    return {
        "color_tokens": {
            name: {"light": tok.light, "dark": tok.dark, "role": tok.description}
            for name, tok in COLOR_TOKENS.items()
        },
        "spacing_scale": sorted(VALID_SPACING_SCALE),
        "typography_scale": TYPOGRAPHY_SCALE,
        "radius_tiers": RADIUS_TIERS,
    }
