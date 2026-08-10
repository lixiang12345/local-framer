"""Agent 协议 — JSON-RPC 2.0 命令实现。

命令集 (method) 是画布与 agent 之间的唯一接口:
- 画布前端通过 WebSocket 发送同构命令
- Agent 的 Anthropic tool definitions 由 PROTOCOLS 自动生成

设计原则:单一 schema 驱动三端 (schema/protocol.json)。
"""
from __future__ import annotations

import copy
import uuid
from typing import Any, Callable

from .icons import get_icon_svg, list_icons
from .models import Animation, Layout, Node, NodeTree, Style, TextStyle, Variant
from .store import Store

# 支持更新时用点路径定位嵌套字段,如 "layout.gap"
_DOT_FIELDS = {
    "layout": Layout,
    "style": Style,
    "frame": None,
    "constraints": None,
}

# 节点类型 → 允许直接设置的字段集合 (白名单)
CREATE_FIELDS = {
    "id", "type", "name", "frame", "layout", "style", "constraints",
    "content", "src", "componentId", "componentOverrides", "variant",
    "animation", "interaction", "variants", "codeOverride",
    "fontVariationSettings",
}


class CommandError(Exception):
    """协议层错误,带 JSON-RPC error code。"""

    def __init__(self, code: int, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


# ---------------------------------------------------------------- 命令实现

def _new_id(prefix: str = "node") -> str:
    return f"{prefix}_{uuid.uuid4().hex[:8]}"


def _find_parent(root: Node, node_id: str) -> tuple[Node, int] | None:
    for i, c in enumerate(root.children):
        if c.id == node_id:
            return root, i
        hit = _find_parent(c, node_id)
        if hit:
            return hit
    return None


def _deep_get(node: Node, node_id: str) -> Node | None:
    return node.get(node_id)


def _apply_dot_paths(node: Node, props: dict[str, Any]) -> Node:
    """支持 {'style.text.fontSize': 40} 形式的任意深度点路径更新。

    value=None 时删除字段 (从 model_fields_set 移除)。
    """
    for key, value in props.items():
        path = key.lstrip(".").split(".")
        if len(path) == 1:
            if value is None:
                node.model_fields_set.discard(path[0])
            else:
                setattr(node, path[0], value)
            continue
        # 逐层下钻到父对象
        obj: Any = node
        descended = True
        for part in path[:-1]:
            nxt = getattr(obj, part, None)
            if nxt is None:
                descended = False
                break
            obj = nxt
        if not descended:
            continue
        # obj at this point should always be a Pydantic model; guard against dict leakage
        if isinstance(obj, dict):
            if value is None:
                obj.pop(path[-1], None)
            else:
                obj[path[-1]] = value
        elif value is None:
            obj.model_fields_set.discard(path[-1])
        else:
            setattr(obj, path[-1], value)
    return node


# ---------------------------------------------------------------- 协议注册表

#: method → (handler(store, params) -> result)
_HANDLERS: dict[str, Callable[[Store, dict], Any]] = {}


def _register(method: str):
    def deco(fn: Callable):
        _HANDLERS[method] = fn
        return fn
    return deco


@_register("canvas.get_tree")
def _get_tree(store: Store, params: dict) -> dict:
    return store.snapshot()


@_register("canvas.get_node")
def _get_node(store: Store, params: dict) -> dict:
    node = store.get(params["nodeId"])
    if not node:
        raise CommandError(-32602, f"节点不存在: {params['nodeId']}")
    return node.model_dump()


@_register("node.create")
def _create(store: Store, params: dict) -> dict:
    parent = store.get(params.get("parentId") or store.tree.root.id)
    if not parent:
        raise CommandError(-32602, f"父节点不存在: {params.get('parentId')}")
    props = dict(params.get("props") or {})
    node_type = params.get("type") or props.pop("type", "Frame")
    if node_type not in {"Frame", "Stack", "Text", "Image", "Vector", "Component", "Icon"}:
        raise CommandError(-32602, f"未知节点类型: {node_type}")

    node_id = params.get("nodeId") or props.pop("id", None) or _new_id()
    data = {k: v for k, v in props.items() if k in CREATE_FIELDS or k == "interaction"}
    data["id"] = node_id
    data["type"] = node_type
    data["name"] = data.get("name") or node_type
    if node_type == "Text":
        data.setdefault("content", "")
        data.setdefault("style", {"text": TextStyle().model_dump()})

    def mutate(tree: NodeTree):
        new_node = Node.model_validate(data)
        parent_node = tree.get(parent.id)
        parent_node.children.append(new_node)

    store.apply(mutate)
    return {"nodeId": node_id, "version": store.version}


@_register("node.update")
def _update(store: Store, params: dict) -> dict:
    node_id = params["nodeId"]
    if not store.get(node_id):
        raise CommandError(-32602, f"节点不存在: {node_id}")
    props = params.get("props") or {}

    def mutate(tree: NodeTree):
        node = tree.get(node_id)
        _apply_dot_paths(node, props)

    version = store.apply(mutate)
    return {"nodeId": node_id, "version": version}


@_register("node.delete")
def _delete(store: Store, params: dict) -> dict:
    node_id = params["nodeId"]
    root = store.tree.root
    if node_id == root.id:
        raise CommandError(-32602, "不能删除根节点")

    def mutate(tree: NodeTree):
        _remove_recursive(tree.root, node_id)

    store.apply(mutate)
    return {"version": store.version}


def _remove_recursive(node: Node, node_id: str) -> bool:
    node.children[:] = [c for c in node.children if c.id != node_id]
    for c in node.children:
        if _remove_recursive(c, node_id):
            return True
    return False


@_register("node.clone")
def _clone(store: Store, params: dict) -> dict:
    node = store.get(params["nodeId"])
    if not node:
        raise CommandError(-32602, f"节点不存在: {params['nodeId']}")
    parent_id = params.get("parentId") or _parent_id_of(store.tree.root, node.id)
    if not parent_id:
        raise CommandError(-32602, "父节点不存在")

    new_id = params.get("nodeId") or _new_id(node.name.lower())
    src = node.model_dump()

    def reid(n: Node):
        new_children = []
        for c in n.children:
            new_children.append(reid(c))
        return Node.model_validate({**n.model_dump(), "id": _new_id("node"), "children": new_children})

    def mutate(tree: NodeTree):
        parent = tree.get(parent_id)
        clone = reid(Node.model_validate({**src, "id": new_id}))
        parent.children.append(clone)

    store.apply(mutate)
    return {"nodeId": new_id, "version": store.version}


def _parent_id_of(root: Node, node_id: str) -> str | None:
    for c in root.children:
        if c.id == node_id:
            return root.id
        hit = _parent_id_of(c, node_id)
        if hit:
            return hit
    return None


@_register("selection.set")
def _set_selection(store: Store, params: dict) -> dict:
    ids = params.get("nodeIds") or []
    valid = [i for i in ids if store.get(i)]
    store._selection = valid
    return {"nodeIds": valid}


@_register("selection.get")
def _get_selection(store: Store, params: dict) -> dict:
    return {"nodeIds": getattr(store, "_selection", [])}


@_register("history.undo")
def _undo(store: Store, params: dict) -> dict:
    version = store.undo()
    return {"version": version}


@_register("history.redo")
def _redo(store: Store, params: dict) -> dict:
    version = store.redo()
    return {"version": version}


@_register("assets.insertImage")
def _insert_image(store: Store, params: dict) -> dict:
    parent = store.get(params.get("parentId") or store.tree.root.id)
    if not parent:
        raise CommandError(-32602, "父节点不存在")
    node_id = params.get("nodeId") or _new_id("img")
    w = float(params.get("width", 300))
    h = float(params.get("height", 200))

    def mutate(tree: NodeTree):
        img = Node(id=node_id, type="Image", name="Image", src=params["dataUrl"],
                   frame={"x": 0, "y": 0, "width": w, "height": h})
        tree.get(parent.id).children.append(img)

    store.apply(mutate)
    return {"nodeId": node_id, "version": store.version}


@_register("design.applyTokens")
def _apply_tokens(store: Store, params: dict) -> dict:
    colors = params.get("colors") or {}
    if colors:
        def mutate(tree: NodeTree):
            _remap_colors(tree.root, colors)
        store.apply(mutate)
    store._palette = params
    return {"version": store.version}


def _remap_colors(node: Node, colors: dict[str, str]) -> None:
    # backward-compat fill property
    if node.style.fills:
        for f in node.style.fills:
            if f.color and f.color in colors:
                f.color = colors[f.color]
    if node.style.text and node.style.text.color in colors:
        node.style.text.color = colors[node.style.text.color]
    for c in node.children:
        _remap_colors(c, colors)


@_register("component.insert")
def _insert_component(store: Store, params: dict) -> dict:
    from .components import COMPONENTS
    comp = COMPONENTS.get(params["componentId"])
    if not comp:
        raise CommandError(-32602, f"组件不存在: {params['componentId']}")
    parent = store.get(params.get("parentId") or store.tree.root.id)
    if not parent:
        raise CommandError(-32602, "父节点不存在")
    node_id = params.get("nodeId") or _new_id(params["componentId"])

    def reid(n: Node) -> Node:
        return Node.model_validate({
            **n.model_dump(),
            "id": _new_id("node"),
            "children": [reid(c) for c in n.children],
        })

    def mutate(tree: NodeTree):
        inst = Node.model_validate({
            **comp["node"].model_dump(),
            "id": node_id,
            "type": "Component",
            "componentId": params["componentId"],
            "children": [reid(c) for c in comp["node"].children],
        })
        tree.get(parent.id).children.append(inst)

    store.apply(mutate)
    return {"nodeId": node_id, "version": store.version}


@_register("component.list")
def _list_components(store: Store, params: dict) -> dict:
    from .components import list_components
    return {"components": list_components()}


@_register("component.create")
def _create_component(store: Store, params: dict) -> dict:
    """把现有子树提升为组件库组件。componentId 缺省取节点名。"""
    node = store.get(params["nodeId"])
    if not node:
        raise CommandError(-32602, f"节点不存在: {params['nodeId']}")
    from .components import register_component
    cid = params.get("componentId") or node.name.lower().replace(" ", "/")
    meta = params.get("meta") or {"description": f"从画布提升:{node.name}"}
    register_component(cid, node, meta)
    return {"componentId": cid, "version": store.version}


@_register("variant.list")
def _list_variants(store: Store, params: dict) -> dict:
    node = store.get(params["nodeId"])
    if not node:
        raise CommandError(-32602, f"节点不存在: {params['nodeId']}")
    return {
        "nodeId": node.id,
        "active": node.variant,
        "variants": [v.model_dump() for v in node.variants],
    }


@_register("variant.set")
def _set_variant(store: Store, params: dict) -> dict:
    node_id = params["nodeId"]
    node = store.get(node_id)
    if not node:
        raise CommandError(-32602, f"节点不存在: {node_id}")
    variant_id = params["variantId"]
    # "default" 是保留基线 (节点自身属性);其他只允许切到已声明的变体
    if variant_id != "default" and not any(v.id == variant_id for v in node.variants):
        raise CommandError(-32602, f"变体不存在: {variant_id}")
    version = store.apply(lambda tree: setattr(tree.get(node_id), "variant", variant_id))
    return {"nodeId": node_id, "variant": variant_id, "version": version}


@_register("variant.define")
def _define_variant(store: Store, params: dict) -> dict:
    """声明一个新变体 (含覆盖)。同 id 覆盖旧定义,当前选中变体设为它。"""
    node = store.get(params["nodeId"])
    if not node:
        raise CommandError(-32602, f"节点不存在: {params['nodeId']}")
    v = {
        "id": params.get("variantId") or _new_id("v"),
        "name": params.get("name") or "Variant",
        "overrides": params.get("overrides") or {},
    }
    def mutate(tree: NodeTree):
        target = tree.get(node.id)
        variants = target.variants
        for i, existing in enumerate(variants):
            if existing.id == v["id"]:
                variants[i] = Variant.model_validate(v)
                break
        else:
            target.variants.append(Variant.model_validate(v))
        target.variant = v["id"]

    version = store.apply(mutate)
    return {"nodeId": node.id, "variant": v["id"], "version": version}


@_register("design.animate")
def _animate(store: Store, params: dict) -> dict:
    node = store.get(params["nodeId"])
    if not node:
        raise CommandError(-32602, f"节点不存在: {params['nodeId']}")
    anim = {
        "type": params.get("type", "fade"),
        "duration": float(params.get("duration", 0.3)),
        "delay": float(params.get("delay", 0.0)),
        "easing": params.get("easing", "ease"),
        "loop": params.get("loop", False),
        "scrollTrigger": params.get("scrollTrigger", False),
        "scrollOffset": float(params.get("scrollOffset", 0.0)),
        "springTension": float(params.get("springTension", 170.0)),
        "springFriction": float(params.get("springFriction", 26.0)),
        "springMass": float(params.get("springMass", 1.0)),
    }
    def mutate(tree: NodeTree):
        tree.get(node.id).animation = Animation.model_validate(anim)

    version = store.apply(mutate)
    return {"nodeId": node.id, "animation": anim, "version": version}


@_register("breakpoint.list")
def _list_breakpoints(store: Store, params: dict) -> dict:
    return {
        "breakpoints": [b.model_dump() for b in store.tree.breakpoints],
        "active": store.tree.activeBreakpoint,
    }


@_register("design.interaction")
def _set_interaction(store: Store, params: dict) -> dict:
    """给节点设置交互行为 (hover/tap 效果)。"""
    node = store.get(params["nodeId"])
    if not node:
        raise CommandError(-32602, f"节点不存在: {params['nodeId']}")
    from .models import Interaction
    ix = {
        "type": params.get("type", "scale"),
        "value": float(params.get("value", 1.02)),
        "duration": float(params.get("duration", 0.2)),
        "delay": float(params.get("delay", 0.0)),
        "easing": params.get("easing", "ease"),
        "springTension": float(params.get("springTension", 170.0)),
        "springFriction": float(params.get("springFriction", 26.0)),
        "springMass": float(params.get("springMass", 1.0)),
    }
    def mutate(tree: NodeTree):
        tree.get(node.id).interaction = Interaction.model_validate(ix)
    version = store.apply(mutate)
    return {"nodeId": node.id, "interaction": ix, "version": version}


@_register("design.askUser")
def _ask_user(store: Store, params: dict) -> dict:
    """Agent 向用户提问 — 暂停执行，等待用户回复。"""
    return {
        "action": "askUser",
        "question": params.get("question", ""),
        "options": params.get("options", []),
    }


@_register("breakpoint.set")
def _set_breakpoint(store: Store, params: dict) -> dict:
    bid = params["breakpointId"]
    if not any(b.id == bid for b in store.tree.breakpoints):
        raise CommandError(-32602, f"断点不存在: {bid}")
    version = store.apply(lambda tree: setattr(tree, "activeBreakpoint", bid))
    return {"breakpointId": bid, "version": version}


# ---------------------------------------------------------------- 图标

@_register("icon.list")
def _list_icons(store: Store, params: dict) -> dict:
    """列出所有可用图标名称。"""
    return {"icons": list_icons()}


@_register("icon.insert")
def _insert_icon(store: Store, params: dict) -> dict:
    """插入图标节点。参数: iconName (str), parentId (str, 可选),
    color (str, 可选, 默认 currentColor), size (int, 可选, 默认 24)。"""
    icon_name = params["iconName"]
    svg_str = get_icon_svg(icon_name)
    if not svg_str:
        raise CommandError(-32602, f"图标不存在: {icon_name}. 用 icon.list 查看可用图标。")

    parent = store.get(params.get("parentId") or store.tree.root.id)
    if not parent:
        raise CommandError(-32602, "父节点不存在")

    node_id = params.get("nodeId") or _new_id(f"icon_{icon_name}")
    size = int(params.get("size", 24))
    color = params.get("color", "currentColor")

    # 将 SVG 中的 currentColor 替换为指定颜色,同时改 size
    svg_final = svg_str.replace('currentColor', color)
    if size != 24:
        svg_final = svg_final.replace('width="24"', f'width="{size}"')
        svg_final = svg_final.replace('height="24"', f'height="{size}"')

    def mutate(tree: NodeTree):
        icon_node = Node(
            id=node_id,
            type="Icon",
            name=f"Icon / {icon_name}",
            src=svg_final,  # store SVG in src field
            frame={"x": 0, "y": 0, "width": size, "height": size},
        )
        tree.get(parent.id).children.append(icon_node)

    store.apply(mutate)
    return {"nodeId": node_id, "iconName": icon_name, "version": store.version}


def execute(store: Store, method: str, params: dict | None) -> Any:
    """JSON-RPC 请求分派。未注册的方法抛 CommandError(-32601)。"""
    handler = _HANDLERS.get(method)
    if not handler:
        raise CommandError(-32601, f"未知方法: {method}")
    return handler(store, params or {})


def methods() -> list[str]:
    return sorted(_HANDLERS.keys())
