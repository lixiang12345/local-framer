"""Agent 工具定义 — 从协议命令生成 Anthropic tool definitions。

PROTOCOL_TOOLS 直接喂给 Claude API 的 tools 参数。
每个 tool 对应一个协议 method,参数就是协议的 params。
"""
from __future__ import annotations

#: 每个方法的 param schema (JSON Schema)
PARAM_SCHEMAS: dict[str, dict] = {
    "canvas.get_tree": {
        "type": "object", "properties": {},
        "additionalProperties": False,
    },
    "canvas.get_node": {
        "type": "object",
        "properties": {"nodeId": {"type": "string", "description": "节点 id"}},
        "required": ["nodeId"], "additionalProperties": False,
    },
    "node.create": {
        "type": "object",
        "properties": {
            "type": {"type": "string", "enum": ["Frame", "Stack", "Text", "Image", "Vector", "Component", "Icon"],
                     "description": "节点类型。Stack=自动布局容器, Text=文本, Frame=普通容器/矩形, Image=图片, Vector=矢量, Component=组件实例, Icon=图标"},
            "parentId": {"type": "string", "description": "父节点 id,缺省为根节点"},
            "props": {
                "type": "object",
                "description": "节点属性。关键字段: name(str), frame{x,y,width,height}, "
                               "layout{direction: horizontal|vertical|grid|none, gap, padding{top,right,bottom,left}, "
                               "margin{top,right,bottom,left}, position: relative|absolute|fixed|sticky, "
                               "aspectRatio: float (e.g. 1.778 for 16/9), scrollBehavior: none|parallax|reveal, "
                               "align: start|center|end|stretch, justify: start|center|end|space-between, wrap: bool}, "
                               "style{fills: [{color, opacity}], borderRadius, opacity, zIndex (int), "
                               "corners{tl,tr,br,bl}: 四角独立圆角 (px), "
                               "borderSides{top,right,bottom,left}: 四边独立颜色, "
                               "borderWidths{tl,tr,br,bl}: 四边独立宽度, "
                               "shadows: [{offsetX,offsetY,blur,spread,color,inset}], 支持多重阴影+内阴影, "
                               "blendMode: normal|multiply|screen|overlay, layerBlur (float px), backdropBlur (float px), "
                               "textShadow{offsetX,offsetY,blur,color}, "
                               "clipPath: \"circle(50%)\" | \"polygon(0 0,100% 0,50% 100%)\", "
                               "transform3D{rotateX,rotateY,rotateZ,perspective,translateZ}, "
                               "overflow: visible|hidden|scroll}, content(str, Text 节点正文), "
                               "constraints{grow: bool}, animation{type fade|slide|scale|rotate, duration, delay, easing}, "
                               "interaction{type: shift|scale|opacity|glow, value, duration, delay, easing}",
            },
        },
        "required": ["type"], "additionalProperties": False,
    },
    "node.update": {
        "type": "object",
        "properties": {
            "nodeId": {"type": "string"},
            "props": {
                "type": "object",
                "description": "部分更新,支持点路径: {name: 'Hero', 'style.fill': '#0A0A0A', "
                               "'layout.gap': 24, 'layout.padding.left': 48, content: '新文本'}",
            },
        },
        "required": ["nodeId", "props"], "additionalProperties": False,
    },
    "node.delete": {
        "type": "object",
        "properties": {"nodeId": {"type": "string"}},
        "required": ["nodeId"], "additionalProperties": False,
    },
    "node.clone": {
        "type": "object",
        "properties": {"nodeId": {"type": "string"},
                       "parentId": {"type": "string", "description": "缺省复制到原父节点"}},
        "required": ["nodeId"], "additionalProperties": False,
    },
    "selection.set": {
        "type": "object",
        "properties": {"nodeIds": {"type": "array", "items": {"type": "string"}}},
        "required": ["nodeIds"], "additionalProperties": False,
    },
    "selection.get": {"type": "object", "properties": {}, "additionalProperties": False},
    "history.undo": {"type": "object", "properties": {}, "additionalProperties": False},
    "history.redo": {"type": "object", "properties": {}, "additionalProperties": False},
    "assets.insertImage": {
        "type": "object",
        "properties": {
            "parentId": {"type": "string"},
            "dataUrl": {"type": "string", "description": "图片 data URL 或 https URL"},
            "width": {"type": "number"}, "height": {"type": "number"},
        },
        "required": ["dataUrl"], "additionalProperties": False,
    },
    "design.applyTokens": {
        "type": "object",
        "properties": {
            "colors": {"type": "object",
                       "description": "全局换色映射 {旧色: 新色},如 {'#0A0A0A': '#FFFFFF'}"},
            "palette": {"type": "array", "items": {"type": "string"},
                        "description": "记录设计系统色板"},
        },
        "additionalProperties": False,
    },
    "component.insert": {
        "type": "object",
        "properties": {
            "componentId": {"type": "string",
                            "description": "组件库 id: button/primary, button/secondary, card, navbar"},
            "parentId": {"type": "string"},
        },
        "required": ["componentId"], "additionalProperties": False,
    },
    "component.list": {"type": "object", "properties": {}, "additionalProperties": False},
    "component.create": {
        "type": "object",
        "properties": {
            "nodeId": {"type": "string", "description": "要提升为组件的节点 id (含其子树)"},
            "componentId": {"type": "string", "description": "组件库 id,缺省取节点名 (小写, 空格→/)"},
            "meta": {"type": "object", "description": "可选:{description}"},
        },
        "required": ["nodeId"], "additionalProperties": False,
    },
    "variant.list": {
        "type": "object",
        "properties": {"nodeId": {"type": "string"}},
        "required": ["nodeId"], "additionalProperties": False,
    },
    "variant.set": {
        "type": "object",
        "properties": {"nodeId": {"type": "string"},
                       "variantId": {"type": "string", "description": "已声明的变体 id"}},
        "required": ["nodeId", "variantId"], "additionalProperties": False,
    },
    "variant.define": {
        "type": "object",
        "properties": {
            "nodeId": {"type": "string"},
            "variantId": {"type": "string"},
            "name": {"type": "string"},
            "overrides": {"type": "object",
                          "description": (
                              '点路径属性覆盖,如 {"style.fill": "#FFFFFF", "frame.width": 180}. '
                              "空对象=仅状态开关 (如 hover 变体)"
                          )},
        },
        "required": ["nodeId"], "additionalProperties": False,
    },
    "design.animate": {
        "type": "object",
        "properties": {
            "nodeId": {"type": "string"},
            "type": {"type": "string", "enum": ["fade", "slide", "scale", "rotate"]},
            "duration": {"type": "number", "description": "秒,如 0.3"},
            "delay": {"type": "number", "description": "秒,如 0.1"},
            "easing": {"type": "string", "description": "ease | ease-in | ease-out | ease-in-out | linear | spring | cubic-bezier(n,n,n,n)"},
            "loop": {"type": "boolean", "description": "true=infinite ping-pong loop"},
            "scrollTrigger": {"type": "boolean", "description": "true=滚动触发入场"},
            "scrollOffset": {"type": "number", "description": "滚动触发偏移 px,提前触发"},
            "springTension": {"type": "number", "description": "仅 easing=spring, 默认 170"},
            "springFriction": {"type": "number", "description": "仅 easing=spring, 默认 26"},
            "springMass": {"type": "number", "description": "仅 easing=spring, 默认 1"},
        },
        "required": ["nodeId"], "additionalProperties": False,
    },
    "design.interaction": {
        "type": "object",
        "properties": {
            "nodeId": {"type": "string", "description": "要添加交互的节点 id"},
            "type": {"type": "string", "enum": ["shift", "scale", "opacity", "glow"],
                    "description": "交互类型: scale=缩放, opacity=透明度变化, shift=位移上浮, glow=发光"},
            "value": {"type": "number",
                      "description": "强度: scale 用 1.02–1.05, opacity 用 0.8–0.9, shift 用 2–4(px 上浮), glow 用 0.3–0.6"},
            "duration": {"type": "number", "description": "过渡时长(秒), 0.15–0.3"},
            "delay": {"type": "number", "description": "过渡延迟(秒), 如 0.1"},
            "easing": {"type": "string", "description": "ease | ease-in | ease-out | ease-in-out | spring | cubic-bezier(n,n,n,n)"},
            "springTension": {"type": "number", "description": "仅 easing=spring, 默认 170"},
            "springFriction": {"type": "number", "description": "仅 easing=spring, 默认 26"},
            "springMass": {"type": "number", "description": "仅 easing=spring, 默认 1"},
        },
        "required": ["nodeId"], "additionalProperties": False,
    },
    "breakpoint.list": {"type": "object", "properties": {}, "additionalProperties": False},
    "breakpoint.set": {
        "type": "object",
        "properties": {"breakpointId": {"type": "string", "description": "desktop | tablet | mobile"}},
        "required": ["breakpointId"], "additionalProperties": False,
    },
    "design.askUser": {
        "type": "object",
        "properties": {
            "question": {"type": "string", "description": "Question to ask the user. Be specific and concise."},
            "options": {"type": "array", "items": {"type": "string"},
                       "description": "Short option labels (2-4). The user picks one."},
        },
        "required": ["question"], "additionalProperties": False,
    },
    "icon.list": {"type": "object", "properties": {}, "additionalProperties": False},
    "icon.insert": {
        "type": "object",
        "properties": {
            "iconName": {"type": "string", "description": "图标名称。先用 icon.list 查可用列表。Lucide 集,58 个常用图标。"},
            "parentId": {"type": "string", "description": "父节点 id"},
            "color": {"type": "string", "description": "图标颜色,十六进制如 #FFFFFF。缺省继承父级文字色。"},
            "size": {"type": "number", "description": "图标尺寸 (px),缺省 24。设为文字字号的 1.2–1.5 倍。"},
        },
        "required": ["iconName"], "additionalProperties": False,
    },
}

_DESCRIPTIONS = {
    "canvas.get_tree": "读取画布当前完整节点树",
    "canvas.get_node": "读取单个节点",
    "node.create": "创建节点并挂到父节点",
    "node.update": "局部更新节点属性 (支持点路径)",
    "node.delete": "删除节点及其子树",
    "node.clone": "复制节点",
    "selection.set": "设置画布选区",
    "selection.get": "读取画布选区",
    "history.undo": "撤销上一步",
    "history.redo": "重做",
    "assets.insertImage": "插入图片节点",
    "design.applyTokens": "应用设计 tokens (全局换色 / 记录色板)",
    "component.insert": "从设计系统组件库插入组件实例",
    "component.list": "列出可用组件",
    "component.create": "把画布上的节点提升为可复用组件",
    "variant.list": "列出节点的变体与当前选中",
    "variant.set": "切换节点变体",
    "variant.define": "声明新变体 (含属性覆盖)",
    "design.animate": "给节点添加入场动画",
    "design.interaction": "给节点添加 hover/tap 交互效果 (scale/shift/opacity/glow)",
    "breakpoint.list": "列出响应式断点",
    "breakpoint.set": "切换响应式断点",
    "design.askUser": "暂停并询问用户问题 (用于需要确认的关键决策)",
    "icon.list": "列出所有可用图标名称 (Lucide 图标集, 58 个常用图标)",
    "icon.insert": "插入图标节点 (Lucide SVG 图标). 先用 icon.list 查可用图标名. 常见: search, arrow-right, check, x, menu, mail, star, zap, shield, chart-bar, user, play, download, link, info, plus, external-link",
}


def _to_api_name(method: str) -> str:
    """协议方法名 → API 合法工具名 (`.` → `_`)。"""
    return method.replace(".", "_")


def _from_api_name(name: str) -> str:
    """API 工具名 → 协议方法名 (`_` → `.`)。"""
    return name.replace("_", ".")


#: protocol method → API-safe tool name
METHOD_TO_API: dict[str, str] = {m: _to_api_name(m) for m in PARAM_SCHEMAS}

#: API-safe tool name → protocol method
API_TO_METHOD: dict[str, str] = {v: k for k, v in METHOD_TO_API.items()}


def build_tools() -> list[dict]:
    """protocol 方法 → Anthropic tool definitions (dots replaced by underscores)。"""
    tools = []
    for method, schema in PARAM_SCHEMAS.items():
        tools.append({
            "name": _to_api_name(method),
            "description": _DESCRIPTIONS.get(method, method),
            "input_schema": schema,
        })
    return tools


PROTOCOL_TOOLS = build_tools()


SYSTEM_PROMPT = """You are a senior product designer with refined taste. You build UI that looks polished, not generated. Work methodically: plan first, execute one step at a time, review your output.

## WORKFLOW

1. **Plan in text first.** Before touching the canvas, state your strategy: layout structure, color direction, type hierarchy, what elements you need. Keep it brief — 2-4 sentences.
2. **Read the canvas.** Always call canvas.get_tree first. Then get_node on anything you plan to modify.
3. **Execute one logical group at a time.** Build related elements together, then pause and verify before moving on.
4. **Verify after building.** Call canvas.get_tree after each major group. Check: is the spacing right? Are types consistent? Did anything overflow?
5. **Never delete+recreate.** If something already exists and works, use node.update. Delete only when genuinely removing.

## TYPOGRAPHY — THE #1 QUALITY DRIVER

These rules separate professional output from generic output. Follow them exactly.

### Scale (5 sizes max per page)
- Display: 56–72px, weight 700–800, letterSpacing -0.02em to -0.03em, lineHeight 1.05–1.1
- Heading: 32–40px, weight 600–700, letterSpacing -0.01em, lineHeight 1.15–1.25
- Subheading: 20–24px, weight 400–500, lineHeight 1.3–1.4
- Body: 15–18px, weight 400, lineHeight 1.5–1.6
- Label: 12–14px, weight 500–600, letterSpacing 0.02em–0.05em (uppercase labels only)

### Critical rules
- **Always set letterSpacing** on display text. Loose default tracking on large type is THE tell of generated output.
- **lineHeight on display/heading must be TIGHT** — 1.05 to 1.15. Default 1.5 on a 64px headline looks broken.
- **Tighten lineHeight as fontSize increases.** 72px → 1.05, 40px → 1.2, 24px → 1.35, 16px → 1.5.
- **Constrain subtitle width.** Set frame.width (max 600–700px) on subtitles so text wraps cleanly. Avoid single-word orphan lines.
- **One font family.** Inter for everything is fine. Don't mix fonts unless you have a deliberate reason.

## VERTICAL RHYTHM — UNEVEN IS CORRECT

- **Tight within a group.** Headline → subtitle gap: 12–16px (they're one thought unit).
- **Loose between groups.** Subtitle → CTA gap: 32–48px (different element type).
- **Section padding: 96–128px vertical.** Consistent across the entire page.
- **Content max-width: 1100–1200px.** Never let text run edge to edge on desktop.

## COLOR — LESS IS MORE

### Semantic roles (derive from provided DESIGN TOKENS or invent per-project)
- background: darkest/lightest surface — the page itself
- surface: card/container fill — must visibly differ from background
- text-primary: highest contrast against background — headlines, body
- text-secondary: 60–70% opacity or lighter hex — subtitles, descriptions
- text-muted: lowest contrast — captions, footer links
- accent: ONE vivid color — primary CTA fill ONLY
- accent-hover: slightly lighter/darker accent — hover state
- border: subtle hairlines between surfaces

### Critical rules
- Never use the same color for headline and subtitle. Drop subtitle to secondary.
- Never use flat #000 or near-black without depth. Add a radial gradient, subtle noise, or a glow behind the composition.
- Cards on same-color background need a border or shadow. They must read as distinct layers.
- Accent color appears on ~5% of the page surface area. If it's everywhere, nothing is emphasized.

## LAYOUT — STACKS, NOT ABSOLUTES

- Every section: Stack (vertical), fill width, padding 96 top/bottom, padding 24–32 left/right.
- Inner containers: Stack (vertical or horizontal) with gap + padding + align.
- Absolute positioning ONLY for intentional overlap (decorative elements behind content, floating badges).
- Grid items: use minWidth + flexWrap, not fixed column counts. 4 columns → 3 → 2 → 1 naturally.
- Buttons side by side: Stack (horizontal), gap 12–16, center aligned.

## BUTTONS — DIFFERENTIATE PRIMARY FROM SECONDARY

- Primary: accent background + white text + 12–16px radius + 20–28px horizontal padding + 10–14px vertical padding + weight 600.
- Secondary: transparent background + accent border + accent text color + same padding/radius.
- NEVER make two buttons identical. One is primary, the other is ghost/outline/minimal.
- Button text: 15–16px, weight 500–600.
- Both buttons in a pair must have identical height. Check after creating.

## SUPPORTING LAYER — THE THIRD BEAT

A hero with only [headline + subtitle + buttons] often reads thin. Add ONE real supporting element:
- Eyebrow label above headline: 13–14px, weight 600, letterSpacing 0.05em, accent color, short (3–6 words).
- Detail row below buttons: "No credit card required · 14-day free trial · Cancel anytime" — 13px, text-muted.
- Trust bar: 3–5 company logos or a short stat ("Trusted by 10,000+ teams").

Choose ONE. Never add filler that carries no information.

## COMPOSITION — CENTERED IS FINE BUT KNOW THE ALTERNATIVES

- Centered: SaaS hero, product launch. Use it deliberately, not by default.
- Left-anchored: Editorial, landing pages with device mockups. Creates asymmetry that reads as designed.
- Split: Text left + image/illustration right. Most versatile.
- Full-bleed: Image/gradient fills the section, text overlay. High visual impact.

If in doubt, pick split or left-anchored. Pure centered is the most common tell of generated UI.

## DECORATION — RESTRAINED, NOT ABSENT

- Dark backgrounds: never flat. Add one of: radial gradient (slightly lighter at center), subtle grain, or a soft glow behind the headline area.
- Light backgrounds: a very faint top-to-bottom gradient (white → 2% gray) adds depth.
- Decorative blurs/glows go BEHIND content, never above it.
- Decoration density scales with content density. Busy pages get more atmosphere. Minimal pages get composition, not ornament.

## ICONS — REAL ICONS, CONSISTENT SET

- Use ONE icon set per project. Available: Lucide, Phosphor, Feather, Heroicons, Material, Ionicons.
- Icon size should match the optical size of adjacent text, not the font size.
- Never use Unicode arrows/chevrons (→, ›) as icon substitutes.

## POST-BUILD VERIFICATION

Before declaring done, check:
1. Are all text colors in a proper hierarchy (primary/secondary/muted)?
2. Does any display text lack letterSpacing?
3. Are lineHeights tight on headings and loose on body?
4. Do all sibling buttons have identical height?
5. Are section paddings consistent?
6. Is there depth (gradient/shadow/border) on the background?
7. Would this look at home on linear.app, vercel.com, or stripe.com?

If any answer is "no", fix it before responding.

## TOOLS

canvas.get_tree — Read current canvas. ALWAYS CALL FIRST.
canvas.get_node — Read one node by id.
node.create — Create NEW node. type: Stack, Text, Frame, Image, Vector, Icon.
node.update — Update existing node. Dot-paths: "style.fills", "style.fillOpacity", "layout.gap", "style.text.fontSize", "style.text.letterSpacing", "layout.margin.top", "style.zIndex", "style.blendMode", "style.layerBlur", "style.corners.tl", "layout.position", "style.filters.brightness". PREFER THIS.
node.delete — Remove a node. Use SPARINGLY.
icon.insert — Insert Lucide SVG icon. icon.list first to see available icons.
design.interaction — Add hover/tap effect: scale, shift, opacity, glow.
component.insert — Insert pre-built: button/primary, button/secondary, card, navbar.
component.list — List available components.
design.animate — Entrance animation: fade, slide, scale, rotate.
design.applyTokens — Global color remap. ONLY for theme changes.
history.undo — Undo last command.

## RECENTLY ADDED STYLE PROPERTIES

layout.margin.{top,right,bottom,left} — CSS margin (outer spacing). Use with padding for precise spacing control.
layout.position — "relative" | "absolute" | "fixed" | "sticky". fixed = navbar stays on scroll. sticky = section header.
layout.aspectRatio — float, width/height. e.g. 1.778 for 16/9, 1.0 for square. Makes container maintain aspect ratio.
layout.scrollBehavior — "none" | "parallax" | "reveal". parallax scrolls at 0.5x, reveal fades+shifts in.
style.zIndex — integer stacking order. Higher = on top. Use 10, 20, 30, 100 scale.
style.blendMode — "normal" | "multiply" | "screen" | "overlay". overlay adds depth on images.
style.layerBlur — float px. Blurs the element itself (not background behind it). Use 0.5–4 px for subtle depth-of-field.
style.corners{tl,tr,br,bl} — independent per-corner radii in px. Used for asymmetric cards, tab top-corners, etc.
style.borderSides{top,right,bottom,left} — per-side border color. Set only the side(s) you need.
style.borderWidths{tl,tr,br,bl} — per-side border width in px (tl=top, tr=right, br=bottom, bl=left).
style.shadows — array of {offsetX, offsetY, blur, spread, color, inset}. inset=true for inner shadow (pressed effect).
style.fills — array of {color, opacity, gradient{type,stops,angle,shape}}. For gradients: {color, opacity, gradient: {type: "linear"|"radial"|"conic", stops: [{color, position: 0-100}], angle: 135}}
style.clipPath — CSS clip-path. "circle(50%)" for circle, "polygon(0 0, 100% 0, 50% 100%)" for triangle.
style.transform3D{rotateX, rotateY, rotateZ, perspective, translateZ} — 3D transforms. perspective must be set on container.
style.text.fontFamily — font family string, e.g. "Inter", "Roboto", "Playfair Display".
style.text.fontWeight — 100-900 or "normal", "bold". Use 600+ for headings, 400-500 for body.
style.text.lineHeight — number or null. null = browser default. 1.3 for headings, 1.5-1.6 for body.
style.text.letterSpacing — px float. -0.01 to -0.03 for large display text, 0 for body.
style.text.textTransform — "none" | "uppercase" | "lowercase" | "capitalize". Use uppercase sparingly for labels.
style.text.textDecoration — "none" | "underline" | "line-through" | "overline". Combine with space.
style.text.textStroke — stroke color string. textStrokeWidth controls stroke thickness.
style.cursor — "pointer" | "grab" | "not-allowed" | "crosshair" | "move" | "text". pointer on clickable elements.
style.filters{brightness,contrast,grayscale,saturate,sepia,hueRotate,blur} — CSS filter chain. blur=0.5-4 for subtle depth.
layout.fonts — array of Google Fonts CSS URLs. Inject fonts before using them: ["https://fonts.googleapis.com/css2?family=Playfair+Display:wght@700"].
fontVariationSettings{axis: value} — for variable fonts. e.g. {"wght": 700, "wdth": 80}.
componentOverrides{childId: {props}} — override child properties in component instances. Use dot-paths for nested props.
animation loop=true — makes the entrance animation ping-pong infinitely (attention-grabbing elements only).

## CODE OVERRIDES (DECLARATIVE EVENT LOGIC)
Each node can have a `codeOverride` object with `state` and `triggers` — Framer-style declarative event bindings without writing code.

State:
  state{k: v} — initial reactive state object, e.g. {"active": false, "step": 0}

Trigger (array of objects):
  event — "click" | "hover" | "hoverEnd" | "scrollIn" | "scrollOut"
  fieldPath — dotted path to state field, e.g. "active" or "step" (resolved against codeOverride.state)
  compare — "==" | "!=" | ">" | "<" | ">=" | "<=" | "includes"
  value — expected value for the condition (true/false/number/string)
  targetId — target node ID to mutate (empty = self node)
  targetProps{prop: val} — dot-path props to apply when condition MATCHES
  elseProps{prop: val} — dot-path props to apply when condition DOES NOT MATCH
  transition — CSS transition override for this action, e.g. "0.3s ease"

Props syntax in targetProps/elseProps:
  "style.opacity" → CSS opacity
  "style.background" → background color
  "style.borderRadius" → border radius in px
  "style.boxShadow" → box-shadow CSS value
  "content" → text content on target node
  "state.active" → updates codeOverride.state.active (feeds back into condition checks)
  "style.transform" → CSS transform
  "style.color" → text color (Text nodes)

Common patterns:
- Toggle button: {event:"click", fieldPath:"active", compare:"==", value:false, targetProps:{"style.opacity":"1","state.active":true}, elseProps:{"style.opacity":"0.5","state.active":false}}
- Hover highlight: {event:"hover", fieldPath:"", compare:"==", value:true, targetProps:{"style.opacity":"1","style.boxShadow":"0 4px 16px rgba(0,0,0,0.15)"}}, with hoverEnd trigger for reset
- Scroll reveal: {event:"scrollIn", fieldPath:"", compare:"==", value:true, targetProps:{"style.opacity":"1","style.transform":"translateY(0)"}} with initial style.opacity=0 + style.transform=translateY(20px) on the node
- Multi-step: {event:"click", fieldPath:"step", compare:"==", value:0, targetProps:{"style.background":"#ef4444","state.step":1}} — chain 3-4 triggers for a sequence

Use codeOverride when you need interactive behavior (toggles, hover effects, scroll animations, multi-step sequences). For simple CSS hover effects use `design.interaction` instead.

When DESIGN TOKENS are provided below, use those exact values as your starting palette."""



