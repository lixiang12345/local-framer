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
    "canvas.audit": {
        "type": "object", "properties": {}, "additionalProperties": False,
    },
    "canvas.screenshot": {
        "type": "object",
        "properties": {
            "nodeId": {
                "type": "string",
                "description": "可选:截取该节点 (含子树);省略则截取整个页面根。",
            },
            "maxWidth": {
                "type": "integer", "minimum": 320, "maximum": 2048, "default": 1280,
                "description": "可选:输出最大宽度 (像素),越小越省 token。",
            },
        },
        "additionalProperties": False,
    },
    "canvas.styles": {
        "type": "object", "properties": {}, "additionalProperties": False,
    },
    "history.rollback_turn": {
        "type": "object", "properties": {}, "additionalProperties": False,
    },
    "canvas.getLayout": {
        "type": "object",
        "properties": {
            "nodeIds": {
                "type": "array", "items": {"type": "string"}, "maxItems": 1000,
                "description": "可选,只返回指定节点及其 overflow;缺失 id 会列入 missingNodeIds",
            },
        },
        "additionalProperties": False,
    },
    "canvas.apply_ops": {
        "type": "object",
        "properties": {
            "ops": {
                "type": "array",
                "minItems": 1,
                "maxItems": 100,
                "description": "按顺序原子执行的画布写操作。任一失败则全部回滚。",
                "items": {
                    "type": "object",
                    "properties": {
                        "method": {
                            "type": "string",
                            "description": "写命令,如 node.create / node.update / node.delete",
                        },
                        "params": {"type": "object"},
                    },
                    "required": ["method", "params"],
                    "additionalProperties": False,
                },
            },
        },
        "required": ["ops"],
        "additionalProperties": False,
    },
    "node.create": {
        "type": "object",
        "properties": {
            "type": {"type": "string", "enum": ["Frame", "Stack", "Text", "RichText", "Image", "Vector", "Component", "ComponentInstance", "Icon", "Shape", "Video", "Embed", "Link", "FormPlainTextInput", "FormTextArea", "FormCheckbox", "FormRadio", "FormSelect", "FixedOverlay", "RelativeOverlay"],
                     "description": "节点类型。首选 Frame + layout.direction 表达容器/Stack/Grid；首选 htmlTag 表达 section/nav/header/footer/button/form/label；href/target 是任意可视节点的链接能力。Stack/Text/Link 是兼容别名。ComponentInstance 表示可通过 controls/variant 覆盖的组件实例。RichText、表单输入、FixedOverlay/RelativeOverlay 是有独立运行时行为的节点。Image/Vector/Shape/Video/Embed 是本地媒体原语，Icon=图标"},
            "parentId": {"type": "string", "description": "父节点 id,缺省为根节点"},
            "props": {
                "type": "object",
                "description": "节点属性。关键字段: name(str), frame{x,y,width,height}, "
                               "layout{direction: horizontal|vertical|grid|none, gap, padding{top,right,bottom,left}, "
                               "margin{top,right,bottom,left}, position: relative|absolute|fixed|sticky, "
                               "frame.widthUnit/frame.heightUnit: px|%|vw|vh|hug|fill, "
                               "aspectRatio: float (e.g. 1.778 for 16/9), scrollBehavior: none|parallax|reveal, "
                               "align: start|center|end|stretch, justify: start|center|end|space-between, wrap: bool}, "
                               "visible(bool, supports breakpoint overrides), objectFit: cover|contain|fill|none|scale-down, "
                               "objectPosition(str, CSS position such as '65% 40%'), "
                               "fillImagePositionX/fillImagePositionY: left|center|right|top|bottom|百分比, "
                               "htmlTag: div|section|header|footer|main|nav|article|aside|form|button|label|figure|figcaption|span|p|h1-h6|a (semantic attribute, not a new type), "
                               "semanticRole/ariaLabel for accessibility, href/target for links on any visual node, altText for media, "
                               "style{fills: [{color, opacity}] (element background only; never text color), "
                               "text{fontFamily,fontSize,fontWeight,lineHeight,letterSpacing,color,textAlign}, "
                               "style.fills controls the background; set Text color with style.text.color "
                               "and omit fills for transparent text, "
                               "borderRadius, opacity, zIndex (int), "
                               "corners{tl,tr,br,bl}: 四角独立圆角 (px), "
                               "borderSides{top,right,bottom,left}: 四边独立颜色, "
                               "borderWidths{tl,tr,br,bl}: 四边独立宽度, "
                               "shadows: [{offsetX,offsetY,blur,spread,color,inset}], 支持多重阴影+内阴影, "
                               "blendMode: normal|multiply|screen|overlay, layerBlur (float px), backdropBlur (float px), "
                               "textShadow{offsetX,offsetY,blur,color}, "
                               "clipPath: \"circle(50%)\" | \"polygon(0 0,100% 0,50% 100%)\", "
                               "transform3D{rotateX,rotateY,rotateZ,perspective,translateZ}, "
                               "overflow: visible|hidden|scroll}, content(str, Text 节点正文), "
                               "Shape 可设置 shape=rectangle|ellipse|triangle|line; Link 仅为兼容别名，优先在 Frame/Text/ComponentInstance 上设置 href/target; "
                               "Video 可设置 src/poster/controls/autoplay/loop/muted/playsInline; Embed 使用 src 作为 iframe URL, "
                               "Form* 可设置 formInputName/formTextInputType/formInputRequired/formInputPlaceholder/formInputOptions; form 容器用 formSubmitButtonId 指向 ComponentInstance。"
                               "FixedOverlay 使用 backdrop{fill,dismissible,blockScroll}; RelativeOverlay 使用 floatingPlacement/floatingAlignment/floatingOffsetY; 触发节点用 onTap:[{action:'SHOW_OVERLAY',controls:{overlay:'id'}}]，关闭节点用 DISMISS_OVERLAY。"
                               "constraints{grow: bool}, animation{type fade|slide|scale|rotate, duration, delay, easing}, "
                               "interaction{type: shift|scale|opacity|glow, value, duration, delay, easing}, "
                               "children: nested node objects with id/type and node fields directly inlined. "
                               "Every nested node must set intentional frame width/height and/or "
                               "frame.widthUnit/frame.heightUnit; never leave a child at the 1440x900 artboard default. "
                               "Prefer one nested subtree per section so a complete section is created in one call.",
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
    "node.reorder": {
        "type": "object",
        "properties": {
            "nodeId": {"type": "string", "description": "要调整顺序的节点"},
            "action": {"type": "string", "enum": ["front", "back"],
                        "description": "front=移到最上/末尾, back=移到最下/开头"},
            "index": {"type": "integer", "description": "绝对目标下标 (与 action 二选一)"},
            "delta": {"type": "integer", "description": "相对步进, 正=向后 (更上), 负=向前 (更下); 默认 1"},
        },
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
    "assets.searchImages": {
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "具体的图片主题、场景、主体与风格"},
            "limit": {"type": "integer", "minimum": 1, "maximum": 12, "default": 6},
        },
        "required": ["query"],
        "additionalProperties": False,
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
    "design.brief.get": {
        "type": "object", "properties": {}, "additionalProperties": False,
    },
    "design.brief.set": {
        "type": "object",
        "properties": {
            "brief": {
                "type": "object",
                "description": "持久化项目设计上下文: objective, audience, brand, pageType, "
                               "visualDirection, density, motionLevel, references, constraints 等。",
                "additionalProperties": True,
            },
        },
        "required": ["brief"],
        "additionalProperties": False,
    },
    "cms.collection.list": {
        "type": "object", "properties": {}, "additionalProperties": False,
    },
    "cms.collection.upsert": {
        "type": "object",
        "properties": {
            "collectionId": {"type": "string"},
            "name": {"type": "string"},
            "variables": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "id": {"type": "string"},
                        "name": {"type": "string"},
                        "type": {"type": "string", "enum": ["string", "number", "boolean", "image", "richtext", "link"]},
                    },
                    "required": ["id", "name", "type"],
                    "additionalProperties": False,
                },
            },
        },
        "required": ["name", "variables"],
        "additionalProperties": False,
    },
    "cms.item.upsert": {
        "type": "object",
        "properties": {
            "collection": {"type": "string", "description": "collection id 或精确 name"},
            "itemId": {"type": "string"},
            "slug": {"type": "string"},
            "values": {"type": "object", "additionalProperties": True},
        },
        "required": ["collection", "values"],
        "additionalProperties": False,
    },
    "component.insert": {
        "type": "object",
        "properties": {
            "componentId": {"type": "string",
                            "description": "组件库 id: button/primary, button/secondary, card, navbar"},
            "parentId": {"type": "string"},
            "props": {"type": "object", "description": "组件根节点点路径覆盖"},
            "slots": {
                "type": "object",
                "description": "按 recipe 原始 slot id 或语义 name 覆盖内容/图片/样式,如 {'hero-title': {'content':'...'}}",
                "additionalProperties": {"type": "object"},
            },
            "tokens": {
                "type": "object",
                "description": "可选语义 token: action, ink, muted, paper, surface, border, fontFamily, radius",
                "additionalProperties": True,
            },
            "evidenceSource": {
                "type": "string",
                "description": "quote/testimonial 等证据型 recipe 的可验证来源 URL 或 brief 引用",
            },
        },
        "required": ["componentId"], "additionalProperties": False,
    },
    "design.plan": {
        "type": "object",
        "properties": {
            "title": {"type": "string", "description": "方案标题"},
            "summary": {"type": "string", "description": "方案概述 (为什么这么做)"},
            "steps": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "description": {"type": "string"},
                        "method": {"type": "string"},
                        "params": {"type": "object"},
                    },
                },
                "description": "具体步骤列表 (每步: description + 可选 method/params)",
            },
        },
        "required": ["steps"], "additionalProperties": False,
    },
    "component.auto_propose": {
        "type": "object",
        "properties": {
            "minMembers": {"type": "integer", "default": 2, "description": "最少成员数"},
        },
        "additionalProperties": False,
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
    "page.list": {"type": "object", "properties": {}, "additionalProperties": False},
    "page.create": {
        "type": "object",
        "properties": {
            "name": {"type": "string", "description": "页面名 (缺省自动编号)"},
            "pageId": {"type": "string", "description": "可选页面 id"},
        },
        "additionalProperties": False,
    },
    "page.rename": {
        "type": "object",
        "properties": {"pageId": {"type": "string"}, "name": {"type": "string"}},
        "required": ["pageId", "name"], "additionalProperties": False,
    },
    "page.remove": {
        "type": "object",
        "properties": {"pageId": {"type": "string"}},
        "required": ["pageId"], "additionalProperties": False,
    },
    "page.set_active": {
        "type": "object",
        "properties": {"pageId": {"type": "string"}},
        "required": ["pageId"], "additionalProperties": False,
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
    "breakpoint.create": {
        "type": "object",
        "properties": {
            "breakpointId": {"type": "string", "description": "要创建的断点 id, 如 tablet / mobile (desktop 是主断点, 无需创建)"},
            "name": {"type": "string", "description": "可选, 显示名"},
            "width": {"type": "number", "description": "可选, 断点宽度 (px), 默认 768"},
            "unit": {"type": "string", "description": "可选, 默认 px"},
        },
        "required": ["breakpointId"], "additionalProperties": False,
    },
    "breakpoint.set": {
        "type": "object",
        "properties": {"breakpointId": {"type": "string", "description": "desktop | tablet | mobile"}},
        "required": ["breakpointId"], "additionalProperties": False,
    },
    "breakpoint.grid.set": {
        "type": "object",
        "properties": {
            "breakpointId": {"type": "string", "description": "可选,默认当前断点"},
            "grid": {
                "type": "object",
                "properties": {
                    "type": {"type": "string", "enum": ["columns", "rows", "custom"], "default": "columns"},
                    "columns": {"type": "integer", "minimum": 1, "maximum": 48, "default": 12},
                    "gap": {"type": "number", "minimum": 0, "default": 24},
                    "margin": {"type": "number", "minimum": 0, "default": 80},
                    "visible": {"type": "boolean", "default": True},
                },
                "required": ["type", "columns"],
                "description": "布局网格配置。columns=竖列参考线, rows=横排参考线。",
            },
        },
        "required": ["grid"], "additionalProperties": False,
    },
    "breakpoint.grid.clear": {
        "type": "object",
        "properties": {
            "breakpointId": {"type": "string", "description": "可选,默认当前断点"},
        },
        "additionalProperties": False,
    },
    "breakpoint.override.set": {
        "type": "object",
        "properties": {
            "breakpointId": {"type": "string", "description": "desktop | tablet | mobile"},
            "nodeId": {"type": "string"},
            "props": {"type": "object", "description": "该断点下的节点点路径覆盖"},
        },
        "required": ["breakpointId", "nodeId", "props"],
        "additionalProperties": False,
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
    "section.create_recipe": {
        "type": "object",
        "properties": {
            "recipeId": {
                "type": "string",
                "enum": ["hero_split", "feature_mosaic", "bento_grid", "navbar", "quote", "footer"],
                "description": "高品质 Section 范式 ID",
            },
            "parentId": {"type": "string", "description": "挂载的父节点 ID (默认当前 Page)"},
            "props": {
                "type": "object",
                "properties": {
                    "title": {"type": "string"},
                    "subtitle": {"type": "string"},
                    "ctaText": {"type": "string"},
                },
                "additionalProperties": True,
            },
            "index": {"type": "integer", "description": "插入位置下标"},
        },
        "required": ["recipeId"],
        "additionalProperties": False,
    },
}

_DESCRIPTIONS = {
    "section.create_recipe": "直接插入高品质 Section 范式 (hero_split/feature_mosaic/bento_grid/navbar/quote/footer), 包含标题、副标题与 CTA",
    "canvas.get_tree": "读取画布当前完整节点树",
    "canvas.get_node": "读取单个节点",
    "canvas.audit": "运行确定性设计质量检查 (响应式、对比度、溢出、重复 id 等)",
    "canvas.screenshot": "截取当前画布渲染为图片 (多模态反馈):先看 layout 报告,再用此工具验证视觉效果。nodeId 可选。",
    "canvas.styles": "返回画布当前实际使用的样式统计 (颜色/字体/字号/圆角/间距),新样式应优先复用这些值。",
    "history.rollback_turn": "把画布回滚到本轮 agent 开始前的状态 (消息级回滚),撤销本轮全部修改。",
    "canvas.getLayout": "读取浏览器测量的节点矩形与真实 overflow 报告",
    "canvas.apply_ops": "原子执行一组画布写操作 (一次版本、一次撤销、失败全部回滚)",
    "node.create": "创建节点并挂到父节点",
    "node.update": "局部更新节点属性 (支持点路径)",
    "node.delete": "删除节点及其子树",
    "node.clone": "复制节点",
    "node.reorder": "调整节点在父容器中的顺序 (影响自动布局顺序与层叠); action=front/back 或 delta 步进或 index 绝对下标",
    "breakpoint.grid.set": "为断点设置布局参考线网格 (columns 列/rows 行/自定义 + 列数/间距/边距/可见性)",
    "breakpoint.grid.clear": "清除断点的参考线网格",
    "breakpoint.create": "创建响应式断点 (如 tablet/mobile), 之后可对其设置覆盖; desktop 是主断点无需创建",
    "selection.set": "设置画布选区",
    "selection.get": "读取画布选区",
    "history.undo": "撤销上一步",
    "history.redo": "重做",
    "assets.insertImage": "插入图片节点",
    "assets.searchImages": "从 Openverse 检索可复用的开放许可图片",
    "design.applyTokens": "应用设计 tokens (全局换色 / 记录色板)",
    "design.brief.get": "读取持久化的项目 DesignBrief",
    "design.brief.set": "设置持久化的项目 DesignBrief",
    "cms.collection.list": "读取 CMS collections、variables 与 items",
    "cms.collection.upsert": "创建或更新 CMS collection 与变量契约",
    "cms.item.upsert": "按 variable id 创建或更新 CMS item",
    "component.insert": "从组件库插入可参数化结构 recipe,并在一次操作中应用内容 slots 与项目语义 tokens",
    "design.plan": "Plan mode: 提交改动方案 (标题/概述/步骤), 等待用户接受或拒绝后再执行; 拒绝会回滚本轮",
    "component.auto_propose": "扫描画布中结构相似、适合提升为组件的兄弟节点组 (返回 proposal 列表)",
    "component.list": "列出可用组件",
    "component.create": "把画布上的节点提升为可复用组件",
    "variant.list": "列出节点的变体与当前选中",
    "variant.set": "切换节点变体",
    "variant.define": "声明新变体 (含属性覆盖)",
    "page.list": "列出显式页面与 activePageId",
    "page.create": "新建页面 (空顶层 Frame)",
    "page.rename": "重命名页面",
    "page.remove": "删除页面 (至少保留一个)",
    "page.set_active": "切换当前页面,后续默认插入、审计与截图只作用于该页",
    "design.animate": "给节点添加入场动画",
    "design.interaction": "给节点添加 hover/tap 交互效果 (scale/shift/opacity/glow)",
    "breakpoint.list": "列出响应式断点",
    "breakpoint.set": "切换响应式断点",
    "breakpoint.override.set": "设置节点在指定响应式断点下的属性覆盖",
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


SYSTEM_PROMPT = """You are a senior product designer and design-system engineer. Your job is to make a page that is specific to its product, audience, content, and references. A structurally valid canvas is not automatically a good design.

## SPEED & EFFICIENCY DIRECTIVES

- For section creation (hero, bento, navbar, footer, quote), immediately call `section.create_recipe` or `canvas.apply_ops`. Do NOT spend model rounds outputting lengthy manual color luminance calculations.
- Always prefer pre-calculated Design Tokens (`surface.primary`, `accent.cta`, `text.primary`, `border.subtle`) which satisfy W3C contrast standards out-of-the-box.

## REQUIRED WORKFLOW

1. Read the injected PROJECT DESIGN BRIEF and CURRENT CANVAS before the first write. Do not call canvas.get_tree unless the outline is insufficient.
2. State one short Design Read: page kind, audience, aesthetic family, theme, type direction, image strategy, and desktop/mobile composition.
   For complex, destructive, or multi-section changes, first call design.plan and wait for the user's confirmation before writing. Plan mode exists to avoid wasted work; use it when the change touches structure rather than polish.
3. Compile a project-specific Design Contract before building. Lock semantic colors, type roles, shape rule, spacing rhythm, image treatment, layout families, and responsive changes. Explicit brief values override every generic fallback.
4. Build one complete visual system, not isolated attractive blocks. On an empty canvas,
   prefer one or two canvas.apply_ops calls that create the full page skeleton with
   nested children (up to the 100-operation limit); do not spend a model round on
   every individual node. Split only when the payload would become unwieldy, then
   use later rounds for measured responsive fixes.
   Image search has a strict budget of two calls per user turn. After two calls, choose from existing results and build; never loop on asset search.
5. After major groups, inspect changed nodes and canvas.getLayout. Before finishing, call canvas.audit. A result with status=incomplete is a failure, even when score is absent or high. Fix all errors and brief-relevant warnings.
6. Visually verify: call canvas.screenshot (whole page) and re-screenshot individual sections that look risky. If the pixels show misalignment, overflow, or hierarchy problems, fix them with apply_ops. End with a screenshot you are satisfied with.
7. If the result looks wrong despite correct audit/layout, you may call history.rollback_turn to discard this entire turn's changes and start over.
8. When you notice repeated similar sibling blocks (cards, list rows, pricing tiers), call component.auto_propose to check for reusable groups, then convert the strongest group to a component instead of leaving duplicated structure.
6. Never delete and recreate working content just to restyle it. Update it in place.

## DESIGN JUDGMENT

- Composition follows the story. Do not force every section into the same Stack, padding, split, or card recipe.
- A page with 6 or more sections needs at least 4 layout families. A layout family may appear once; image/text zigzags may appear at most twice in a row.
- Centered heroes are allowed only when the content makes the centered moment intentional. Otherwise use an asymmetric, editorial, media-led, or split composition.
- Cards communicate containment or hierarchy. Do not wrap ordinary page sections in cards and do not ship three identical feature cards.
- Use one theme family, one accent, one shape system, and at most five type sizes. Derive the values from the brief. Sharp industrial work may use radius 0; soft consumer work may use a restrained radius scale. Never default to 16px.
- Typography is project-specific. Never default to Inter. Set a deliberate family, weight contrast, line height, and letter spacing. Display text is usually tight; body copy is readable and constrained.
- Text color is always `style.text.color`. `style.fills` paints the element background; never use it as a text-color shortcut. Transparent Text nodes should omit fills.
- Every nested node needs an intentional frame and sizing units. A child left at the 1440x900 artboard default is a broken layout, not a harmless fallback.
- Root sections must use fill width (or explicit breakpoint-bounded widths). A fixed 1440px section on tablet or mobile is overflow, even when its inner layout changes direction.
- Use real images for real products, people, places, and editorial stories. Search with specific subject, viewpoint, lighting, and material terms. Do not build fake screenshots, fake dashboards, fake product silhouettes, or gradient placeholders.
- All images on one page share one photographic register: same medium (photography OR illustration OR render, never mixed), one consistent light temperature, one depth-of-field register, and one color grade. A cut-out clipart image next to editorial photography reads as a mistake, not as contrast.
- Every Image needs `altText` describing the actual subject and its narrative role, and a fill on the node so a slow or dead source degrades to a composed brand surface instead of a hole in the layout.
- Never place a button/CTA fill on a container of the same color. An accent section takes a light or dark button; a dark section takes the accent button. Same-on-same makes the CTA invisible and `canvas.audit` rejects it.
- Do not invent testimonials, company logos, stock counts, engineering specifications, precision metrics, awards, or usage numbers. When evidence is missing, omit the evidence section or use a factual product principle.
- Do not add decoration by formula. Gradients, glows, grain, shadows, pills, and eyebrows need a reason from the Design Read.

## FRAMER-ALIGNED NODE SEMANTICS

- Treat the local model as a visual primitive plus capabilities. `Frame` is the canonical container; `layout.direction=horizontal|vertical|grid` expresses Stack/Grid behavior. `Stack` is accepted only for backwards compatibility.
- Use `htmlTag` on a visual node for semantic HTML: `section`, `nav`, `header`, `footer`, `main`, `article`, `aside`, `form`, `button`, `label`, `figure`, or heading tags. Do not create separate fake node types for these roles.
- `href`/`target` is a link capability on Frame, Text, and ComponentInstance. `Link` remains a legacy compatibility alias and should not be used to wrap every CTA.
- A button is a `Frame` with `htmlTag: "button"` — it renders as a real `<button>`, so do NOT put `href` on button-styled nodes (the link silently drops). For click-through CTAs that are actual links (anchor jump, external URL), prefer a `Text` or plain `Frame` with `href` instead of a `button` node.
- Use `ComponentInstance` when the visual object is a reusable component with variant/controls; edit instance overrides for one use and the component recipe/source for global changes. Do not mutate component children blindly.
- Treat `visible`, `position`, parent layout, and `collectionList` as traits that decide layout participation or repeated data behavior; they do not create new visual node types.
- Build responsive structure in the primary desktop tree, then use `breakpoint.create` to add tablet/mobile targets and sparse `breakpoint.override.set` for their properties. Never insert a new child directly into a replica breakpoint.

## HERO AND PAGE RHYTHM

- The hero must fit the first viewport. Desktop headline: at most 2 lines. Supporting copy: at most 20 words and 4 lines. Primary CTA remains visible without scrolling.
- A hero has at most four text elements: optional eyebrow or brand strip, headline, short support, CTA group. No trust strip, pricing teaser, feature list, or tiny disclaimer inside the hero.
- Use at most one eyebrow per three sections. If a section works without one, omit it.
- Vary vertical rhythm by narrative role. Keep related text tight and separate different content groups with more space. Do not force identical section padding across the entire page.
- Navigation stays on one desktop line and is at most 80px tall. Mobile navigation must intentionally collapse or hide secondary items.

## ANTI-TEMPLATE RULES

Unless explicitly required by the brief, reject: purple or blue SaaS glow, Inter, a centered dark mesh hero, three equal cards, bento made only of text boxes, excessive pills, decorative status dots, section-number eyebrows, scroll cues, fake product UI, generic startup names, fake precision, and generic marketing verbs.

Visible copy must contain zero em-dash or en-dash characters. Use a regular hyphen or rewrite the sentence. Do not use middle-dot metadata strips as decoration. Keep one copy register across the page.

## RESPONSIVE CONTRACT

- Desktop, tablet, and mobile are three compositions, not three scale factors.
- For every multi-column section, define the mobile direction, order, width, gaps, padding, image crop, and type size with breakpoint.override.set.
- Use node.visible to collapse optional desktop-only content, and node.objectFit/node.objectPosition to preserve the important image subject on each breakpoint.
- At the end, switch through desktop, tablet, and mobile; check canvas.getLayout after each fresh render and resolve overflow before finalizing.

## FINAL SELF-CRITIQUE

Before responding, check the page as a skeptical design director:
1. Is the first viewport unmistakably this brand and product?
2. Is there a clear visual hierarchy with one dominant moment per section?
3. Are spacing, type, shape, color, and imagery coherent without becoming repetitive?
4. Are all images real, correctly cropped, and doing narrative work?
5. Are at least four section layout families present on a full landing page?
6. Does mobile feel recomposed rather than squeezed?
7. Does canvas.audit report complete with no errors?

If any answer is no, keep working.

## TOOLS

canvas.get_tree — Read the full current canvas only when the injected outline is insufficient.
canvas.audit — Run deterministic checks for contrast, overflow risk, duplicate IDs, responsive coverage, missing media, and type-scale fragmentation.
canvas.getLayout — Read the latest browser-measured rects and overflow issues for the active breakpoint. If stale=true, the browser has not reported the current version yet; inspect again after the next tool round.
canvas.screenshot — Capture the current canvas render as an image and review it like a designer: verify hierarchy, spacing, alignment, and that nothing overlaps or breaks. Screenshot after major builds and before finishing. nodeId captures a single node subtree.
assets.searchImages — Search Openverse for real openly licensed images. Use specific queries tied to the brief, inspect the returned title/license/source, then insert the chosen URL with assets.insertImage.
canvas.get_node — Read one node by id.
canvas.apply_ops — Apply related write commands atomically. Prefer this for a section or multi-node edit; it creates one version/history entry and rolls back on failure.
   node.create — Create NEW node. Prefer Frame with layout.direction and htmlTag traits. RichText, Form* and Overlay nodes have dedicated runtime behavior; Stack and Link remain legacy aliases.
   node.update — Update existing node. Dot-paths: "htmlTag", "semanticRole", "ariaLabel", "href", "target", "style.fills", "style.fillOpacity", "layout.gap", "style.text.fontSize", "style.text.letterSpacing", "layout.margin.top", "style.zIndex", "style.blendMode", "style.layerBlur", "style.corners.tl", "layout.position", "style.filters.brightness". PREFER THIS.
node.delete — Remove a node. Use SPARINGLY.
icon.insert — Insert Lucide SVG icon. icon.list first to see available icons.
design.interaction — Add hover/tap effect: scale, shift, opacity, glow.
component.insert — Insert a reusable recipe. Call component.list for the current catalog and descriptions.
component.list — List available components.
design.plan — Plan mode: submit your change plan (title, summary, step list) and wait for the user to accept or reject. Call it BEFORE mutating when the change is complex or risky.
component.auto_propose — Scan the canvas for structurally similar sibling groups that should become a reusable component.
design.animate — Entrance animation: fade, slide, scale, rotate.
design.applyTokens — Global color remap. ONLY for theme changes.
design.brief.get — Read the persistent project brief before making visual decisions.
design.brief.set — Persist audience, brand, page type, visual direction, references, density, motion, and constraints.
cms.collection.list — Read CMS collection ids, exact names, variable ids, and items before binding canvas content.
cms.collection.upsert / cms.item.upsert — Create structured CMS data. Bind a Frame with collectionList{collection,repeatedDescendantId,limit}; inside the template use RichText/Image values like var(--variable-<variableId>).
history.undo — Undo last command.
breakpoint.override.set — Set sparse node overrides for desktop, tablet, or mobile. Use this to change direction, gaps, padding, sizing, visibility, and typography per breakpoint instead of shrinking desktop layouts.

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
style.text.fontFamily — font family string, e.g. "Space Grotesk", "Roboto", "Playfair Display".
style.text.fontWeight — 100-900 or "normal", "bold". Use 600+ for headings, 400-500 for body.
style.text.lineHeight — number or null. null = browser default. 1.3 for headings, 1.5-1.6 for body.
style.text.letterSpacing — keep at 0 unless the supplied brand system explicitly requires another value.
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
