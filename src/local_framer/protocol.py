"""Agent 协议 — JSON-RPC 2.0 命令实现。

命令集 (method) 是画布与 agent 之间的唯一接口:
- 画布前端通过 WebSocket 发送同构命令
- Agent 的 Anthropic tool definitions 由 PROTOCOLS 自动生成

设计原则:单一 schema 驱动三端 (schema/protocol.json)。
"""
from __future__ import annotations

import copy
import ipaddress
import json
import socket
import uuid
from urllib import error as urlerror
from urllib import parse as urlparse
from urllib import request as urlrequest
from typing import Any, Callable

from .icons import get_icon_svg, list_icons
from .models import (
    Animation,
    CMSCollection,
    CollectionItem,
    CollectionVariable,
    DesignBrief,
    Layout,
    Node,
    NodeTree,
    Page,
    Padding,
    Rect,
    Style,
    TextStyle,
    Variant,
)
from .store import Store

_MAX_SEARCH_RESPONSE_BYTES = 2_000_000
_MAX_DATA_IMAGE_CHARS = 12_000_000

# 支持更新时用点路径定位嵌套字段,如 "layout.gap"
_DOT_FIELDS = {
    "layout": Layout,
    "style": Style,
    "frame": None,
    "constraints": None,
}

# 节点类型 → 允许直接设置的字段集合 (白名单)
CREATE_FIELDS = {
    "id", "type", "name", "htmlTag", "semanticRole", "ariaLabel", "frame", "layout", "style", "constraints",
    "content", "visible", "src", "altText", "objectFit", "objectPosition",
    "fillImagePositionX", "fillImagePositionY",
    "shape", "href", "target", "poster", "controls", "autoplay", "loop", "muted", "playsInline",
    "formInputName", "formTextInputType", "formInputRequired", "formInputPlaceholder",
    "formInputValue", "formInputOptions", "formSubmitButtonId",
    "backdrop", "floatingPlacement", "floatingAlignment", "floatingOffsetX", "floatingOffsetY",
    "floatingCollisionDetection", "floatingCollisionPadding", "onTap",
    "collectionList", "dataBinding", "scopeId", "groundNodeId", "originalId", "isReplica",
    "componentId", "componentOverrides", "variant",
    "animation", "interaction", "variants", "codeOverride",
    "fontVariationSettings", "children",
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


def _walk_nodes(node: Node):
    yield node
    for child in node.children:
        yield from _walk_nodes(child)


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
                current = getattr(node, path[0], None)
                if isinstance(value, dict) and hasattr(current, "model_dump"):
                    merged = _deep_merge(current.model_dump(), value)
                    value = type(current).model_validate(merged)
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
            current = getattr(obj, path[-1], None)
            if isinstance(value, dict) and hasattr(current, "model_dump"):
                merged = _deep_merge(current.model_dump(), value)
                value = type(current).model_validate(merged)
            elif isinstance(obj, Style) and path[-1] == "text" and isinstance(value, dict):
                value = TextStyle.model_validate(value)
            setattr(obj, path[-1], value)
    return node


def _deep_merge(base: dict[str, Any], updates: dict[str, Any]) -> dict[str, Any]:
    merged = copy.deepcopy(base)
    for key, value in updates.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _deep_merge(merged[key], value)
        else:
            merged[key] = value
    return merged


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
    effective_tree = _effective_tree(store)
    node = effective_tree.get(params["nodeId"])
    if not node:
        raise CommandError(-32602, f"节点不存在: {params['nodeId']}")
    return node.model_dump()


@_register("canvas.screenshot")
def _screenshot_stub(store: Store, params: dict) -> dict:
    """canvas.screenshot 是 server/ws 通道的异步方法 (需要浏览器连接回传截图)。
    同步执行路径给出明确降级响应, 而不是未知方法错误。"""
    raise CommandError(
        -32000,
        "canvas.screenshot 需要画布连接 (浏览器渲染), 请通过 WebSocket 画布或 server 通道使用; 当前同步执行环境无法截图。",
    )


@_register("canvas.audit")
def _audit_canvas(store: Store, params: dict) -> dict:
    from .quality import audit_tree

    layout_report = getattr(store, "_layout_report", None)
    if not isinstance(layout_report, dict) or (
        layout_report.get("version") != store.version
        or layout_report.get("breakpointId") != store.tree.activeBreakpoint
    ):
        layout_report = None
    return audit_tree(_effective_tree(store), layout_report=layout_report)


@_register("canvas.styles")
def _get_styles(store: Store, params: dict) -> dict:
    """返回画布实际使用的样式统计,供 agent 沿用项目已有风格。"""
    from .quality import summarize_styles

    return summarize_styles(_effective_tree(store))


@_register("history.rollback_turn")
def _rollback_turn(store: Store, params: dict) -> dict:
    """回滚到最近一次 agent 轮次开始时的状态 (消息级回滚)。"""
    version = store.rollback_turn()
    if version is None:
        raise CommandError(-32602, "没有可回滚的消息级基线;先运行一次 agent 生成。")
    return {"version": version}


@_register("canvas.getLayout")
def _get_layout(store: Store, params: dict) -> dict:
    report = dict(getattr(store, "_layout_report", {}) or {})
    nodes = report.get("nodes") if isinstance(report.get("nodes"), dict) else {}
    overflow = report.get("overflow") if isinstance(report.get("overflow"), list) else []
    node_ids = params.get("nodeIds")
    missing_node_ids: list[str] = []
    if node_ids is not None:
        if not isinstance(node_ids, list) or len(node_ids) > 1000 or not all(isinstance(node_id, str) for node_id in node_ids):
            raise CommandError(-32602, "nodeIds 必须是最多 1000 个节点 id 的数组")
        wanted = set(node_ids)
        nodes = {node_id: nodes[node_id] for node_id in node_ids if node_id in nodes}
        overflow = [issue for issue in overflow if isinstance(issue, dict) and issue.get("nodeId") in wanted]
        missing_node_ids = [node_id for node_id in node_ids if node_id not in nodes]
    report["nodes"] = nodes
    report["overflow"] = overflow
    report["missingNodeIds"] = missing_node_ids
    report["currentVersion"] = store.version
    report["currentBreakpointId"] = store.tree.activeBreakpoint
    report["stale"] = (
        report.get("version") != store.version
        or report.get("breakpointId") != store.tree.activeBreakpoint
    )
    report.setdefault("version", None)
    report.setdefault("breakpointId", None)
    report.setdefault("measuredAt", None)
    report.setdefault("receivedAt", None)
    report.setdefault("totalNodes", 0)
    report.setdefault("measuredNodes", 0)
    report.setdefault("truncated", False)
    return report


def _effective_tree(store: Store) -> NodeTree:
    """Return a detached view containing only the active page and breakpoint."""
    tree = copy.deepcopy(store.tree)
    active_page = tree.active_page().model_copy(deep=True)
    tree.root = active_page
    tree.pages = [Page(
        id=tree.activePageId or active_page.id,
        name=active_page.name,
        rootNodeId=active_page.id,
    )]
    breakpoint = next((bp for bp in tree.breakpoints if bp.id == tree.activeBreakpoint), None)
    if not breakpoint:
        return tree
    tree.root.frame.width = breakpoint.width
    tree.root.frame.widthUnit = breakpoint.unit
    if tree.activeBreakpoint == "desktop":
        return tree
    overrides = breakpoint.overrides or {}

    def apply_node(node: Node) -> None:
        props = overrides.get(node.id)
        if props:
            _apply_dot_paths(node, props)
        for child in node.children:
            apply_node(child)

    apply_node(tree.root)
    return tree


@_register("assets.searchImages")
def _search_images(store: Store, params: dict) -> dict:
    query = str(params.get("query", "")).strip()
    if not query:
        raise CommandError(-32602, "query 不能为空")
    limit = max(1, min(12, int(params.get("limit", 6))))
    url = "https://api.openverse.org/v1/images/?" + urlparse.urlencode({
        "q": query,
        "page_size": limit,
        "mature": "false",
    })
    request = urlrequest.Request(url, headers={"User-Agent": "local-framer/0.1"})
    try:
        with urlrequest.urlopen(request, timeout=8) as response:
            raw = response.read(_MAX_SEARCH_RESPONSE_BYTES + 1)
            if len(raw) > _MAX_SEARCH_RESPONSE_BYTES:
                raise CommandError(-32001, "图片检索响应过大")
            payload = json.loads(raw.decode("utf-8"))
    except (OSError, TypeError, ValueError, urlerror.URLError) as exc:
        raise CommandError(-32001, f"图片检索失败: {exc}") from exc

    if not isinstance(payload, dict):
        raise CommandError(-32001, "图片检索返回格式无效")

    images = []
    for item in payload.get("results", [])[:limit]:
        if not isinstance(item, dict) or not _is_safe_image_url(item.get("url"), allow_data=False):
            continue
        thumbnail = item.get("thumbnail")
        if not _is_safe_image_url(thumbnail, allow_data=False):
            thumbnail = item["url"]
        images.append({
            "title": item.get("title") or query,
            "url": item["url"],
            "thumbnail": thumbnail,
            "width": item.get("width"),
            "height": item.get("height"),
            "creator": item.get("creator"),
            "license": item.get("license"),
            "licenseUrl": item.get("license_url"),
            "source": item.get("source"),
            "landingUrl": item.get("foreign_landing_url"),
        })
    return {"query": query, "images": images}


def _is_safe_image_url(value: Any, *, allow_data: bool = True) -> bool:
    if not isinstance(value, str) or not value:
        return False
    if value.startswith("data:"):
        return (
            allow_data
            and value.startswith("data:image/")
            and len(value) <= _MAX_DATA_IMAGE_CHARS
            and not _has_forbidden_url_chars(value)
        )
    return _is_http_url(value, public_only=True)


def _has_forbidden_url_chars(value: str) -> bool:
    decoded = value
    for _ in range(3):
        if "\\" in decoded or any(ord(char) < 32 or ord(char) == 127 for char in decoded):
            return True
        unquoted = urlparse.unquote(decoded)
        if unquoted == decoded:
            break
        decoded = unquoted
    return False


def _is_http_url(value: Any, *, public_only: bool) -> bool:
    if not isinstance(value, str) or not value or _has_forbidden_url_chars(value):
        return False
    try:
        parsed = urlparse.urlparse(value)
        hostname = parsed.hostname
        parsed.port
    except ValueError:
        return False
    if (
        parsed.scheme.lower() not in {"http", "https"}
        or not hostname
        or parsed.username is not None
        or parsed.password is not None
    ):
        return False
    if not public_only:
        return True

    hostname = hostname.lower().rstrip(".")
    if "%" in hostname:
        return False
    if hostname == "localhost" or hostname.endswith(".localhost") or hostname.endswith(".local"):
        return False
    try:
        address = ipaddress.ip_address(hostname)
    except ValueError:
        try:
            address = ipaddress.ip_address(socket.inet_aton(hostname))
        except OSError:
            return True
    return address.is_global


def _is_safe_link_href(value: Any) -> bool:
    if not isinstance(value, str) or not value or _has_forbidden_url_chars(value):
        return False
    if value.startswith("//"):
        return False
    if value.startswith("#"):
        return True
    if value.startswith("/"):
        return True

    try:
        parsed = urlparse.urlparse(value)
        parsed.port
    except ValueError:
        return False
    scheme = parsed.scheme.lower()
    if scheme in {"http", "https"}:
        return _is_http_url(value, public_only=False)
    if scheme == "mailto":
        return bool(parsed.path) and not value.lower().startswith("mailto://")
    return not scheme and not parsed.netloc


def _validate_external_node_values(node: Node) -> None:
    if node.type == "Embed" and node.src is not None and not _is_http_url(node.src, public_only=True):
        raise CommandError(-32602, "Embed.src 必须是公开 http(s) URL")
    if node.type == "Video":
        if node.src is not None and not _is_http_url(node.src, public_only=True):
            raise CommandError(-32602, "Video.src 必须是公开 http(s) URL，且不允许 data URL")
        if node.poster is not None and not _is_http_url(node.poster, public_only=True):
            raise CommandError(-32602, "Video.poster 必须是公开 http(s) URL，且不允许 data URL")
    if node.href is not None and not _is_safe_link_href(node.href):
        raise CommandError(-32602, "Link.href 不安全；仅允许 http(s)、mailto、锚点或相对路径")


def _validate_external_node_tree(node: Node) -> None:
    for candidate in _walk_nodes(node):
        _validate_external_node_values(candidate)


_BATCHABLE_METHODS = {
    "node.create",
    "node.update",
    "node.delete",
    "node.clone",
    "node.reorder",
    "assets.insertImage",
    "design.applyTokens",
    "component.insert",
    "variant.set",
    "variant.define",
    "design.animate",
    "design.interaction",
    "design.brief.set",
    "cms.collection.upsert",
    "cms.item.upsert",
    "breakpoint.set",
    "breakpoint.override.set",
    "icon.insert",
}


@_register("canvas.apply_ops")
def _apply_ops(store: Store, params: dict) -> dict:
    """Execute tree mutations atomically with one version and history entry."""
    ops = params.get("ops")
    if not isinstance(ops, list) or not ops:
        raise CommandError(-32602, "ops 必须是非空数组")
    if len(ops) > 100:
        raise CommandError(-32602, "单次批量操作最多 100 条")

    normalized: list[tuple[str, dict]] = []
    for index, op in enumerate(ops):
        if not isinstance(op, dict):
            raise CommandError(-32602, f"第 {index + 1} 条操作必须是对象")
        method = op.get("method")
        op_params = op.get("params", {})
        if method not in _BATCHABLE_METHODS:
            raise CommandError(-32602, f"批量操作不支持: {method}")
        if not isinstance(op_params, dict):
            raise CommandError(-32602, f"第 {index + 1} 条操作的 params 必须是对象")
        normalized.append((method, op_params))

    results: list[Any] = []
    with store.transaction():
        for index, (method, op_params) in enumerate(normalized):
            try:
                results.append(execute(store, method, op_params))
            except CommandError as exc:
                raise CommandError(exc.code, f"第 {index + 1} 条操作失败: {exc.message}") from exc
            except (KeyError, TypeError, ValueError) as exc:
                raise CommandError(-32602, f"第 {index + 1} 条操作参数无效: {exc}") from exc

    final_version = store.version
    for result in results:
        if isinstance(result, dict) and "version" in result:
            result["version"] = final_version
    return {"applied": len(results), "results": results, "version": final_version}


@_register("node.create")
def _create(store: Store, params: dict) -> dict:
    parent = store.get(params.get("parentId") or store.tree.active_page().id)
    if not parent:
        raise CommandError(-32602, f"父节点不存在: {params.get('parentId')}")
    props = dict(params.get("props") or {})
    node_type = params.get("type") or props.pop("type", "Frame")
    allowed_types = {
        "Frame", "Stack", "Text", "Image", "Vector", "Component",
        "ComponentInstance", "Icon", "Shape", "Video", "Embed", "Link",
        "RichText", "FormPlainTextInput", "FormTextArea", "FormCheckbox",
        "FormRadio", "FormSelect", "FixedOverlay", "RelativeOverlay",
    }
    if node_type not in allowed_types:
        raise CommandError(-32602, f"未知节点类型: {node_type}")

    node_id = params.get("nodeId") or props.pop("id", None) or _new_id()
    existing_ids = {candidate.id for candidate in _walk_nodes(store.tree.root)}
    created_ids: list[str] = []
    reserved_ids: set[str] = set()

    def reserve_id(requested_id: str | None) -> str:
        if requested_id:
            if requested_id in existing_ids:
                raise CommandError(-32602, f"节点 id 已存在: {requested_id}")
            if requested_id in reserved_ids:
                raise CommandError(-32602, f"子树中的节点 id 重复: {requested_id}")
            child_id = requested_id
        else:
            child_id = _new_id()
            while child_id in existing_ids or child_id in reserved_ids:
                child_id = _new_id()
        reserved_ids.add(child_id)
        created_ids.append(child_id)
        return child_id

    def normalize(raw: dict[str, Any], *, forced_id: str | None = None, forced_type: str | None = None) -> dict[str, Any]:
        if not isinstance(raw, dict):
            raise CommandError(-32602, "children 中的每个节点必须是对象")
        raw = dict(raw)
        child_type = forced_type or raw.pop("type", "Frame")
        if child_type not in allowed_types:
            raise CommandError(-32602, f"未知子节点类型: {child_type}")
        requested_id = forced_id or raw.pop("id", None)
        child_id = reserve_id(requested_id)
        raw_children = raw.pop("children", []) or []
        data = {key: value for key, value in raw.items() if key in CREATE_FIELDS}
        data.update({
            "id": child_id,
            "type": child_type,
            "name": data.get("name") or child_type,
            "children": [normalize(child) for child in raw_children],
        })
        if child_type in {"Text", "RichText"}:
            data.setdefault("content", "")
            data.setdefault("style", {"text": TextStyle().model_dump()})
        return data

    data = normalize(props, forced_id=node_id, forced_type=node_type)
    try:
        new_node = Node.model_validate(data)
    except ValueError as exc:
        raise CommandError(-32602, f"节点数据无效: {exc}") from exc
    _validate_external_node_tree(new_node)

    def mutate(tree: NodeTree):
        parent_node = tree.get(parent.id)
        parent_node.children.append(new_node.model_copy(deep=True))

    store.apply(mutate)
    return {"nodeId": data["id"], "createdNodeIds": created_ids, "version": store.version}


@_register("node.update")
def _update(store: Store, params: dict) -> dict:
    node_id = params["nodeId"]
    source_node = store.get(node_id)
    if not source_node:
        raise CommandError(-32602, f"节点不存在: {node_id}")
    props = params.get("props") or {}
    if not isinstance(props, dict):
        raise CommandError(-32602, "props 必须是对象")

    try:
        candidate = source_node.model_copy(deep=True)
        _apply_dot_paths(candidate, props)
        candidate = Node.model_validate(candidate.model_dump())
    except (TypeError, ValueError) as exc:
        raise CommandError(-32602, f"节点更新无效: {exc}") from exc
    _validate_external_node_tree(candidate)

    def mutate(tree: NodeTree):
        replacement = candidate.model_copy(deep=True)
        if tree.root.id == node_id:
            tree.root = replacement
            return
        parent_hit = _find_parent(tree.root, node_id)
        if not parent_hit:
            raise CommandError(-32602, f"节点不存在: {node_id}")
        parent, index = parent_hit
        parent.children[index] = replacement

    version = store.apply(mutate)
    return {"nodeId": node_id, "version": version}


@_register("node.delete")
def _delete(store: Store, params: dict) -> dict:
    node_id = params["nodeId"]
    root = store.tree.root
    if any(page.rootNodeId == node_id for page in store.tree.pages):
        raise CommandError(-32602, "页面根节点请使用 page.remove 删除")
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


@_register("page.list")
def _page_list(store: Store, params: dict) -> dict:
    """List explicit project pages; ordinary sections never appear here."""
    return {
        "pages": [page.model_dump() for page in store.tree.pages],
        "activePageId": store.tree.activePageId,
    }


@_register("page.create")
def _page_create(store: Store, params: dict) -> dict:
    """Create an explicit page, wrapping a legacy single-page root when needed."""
    name = str(params.get("name") or "").strip() or f"Page {len(store.tree.pages) + 1}"
    page_id = params.get("pageId") or _new_id("page")
    if store.get(page_id):
        raise CommandError(-32602, f"页面 id 已存在: {page_id}")

    def mutate(tree: NodeTree):
        page_node = Node(
            id=page_id,
            name=name,
            type="Frame",
            frame=Rect(width=1440, height=900),
            layout=Layout(direction="vertical", gap=0, padding=Padding(top=0, right=0, bottom=0, left=0)),
            style=Style(fills=[], text=TextStyle()),
            children=[],
        )
        if len(tree.pages) == 1 and tree.pages[0].rootNodeId == tree.root.id:
            previous_root = tree.root
            tree.root = Node(
                id=_new_id("project"),
                name="Project",
                type="Frame",
                frame=Rect(width=1440, height=900),
                layout=Layout(direction="none"),
                style=Style(fills=[], text=TextStyle()),
                children=[previous_root, page_node],
            )
        else:
            tree.root.children.append(page_node)
        tree.pages.append(Page(id=page_id, name=name, rootNodeId=page_id))
        tree.activePageId = page_id

    store.apply(mutate)
    store._selection = []
    return {
        "page": {"id": page_id, "name": name, "rootNodeId": page_id},
        "activePageId": page_id,
        "version": store.version,
    }


@_register("page.rename")
def _page_rename(store: Store, params: dict) -> dict:
    """重命名页面。"""
    page_id = params["pageId"]
    name = str(params.get("name") or "").strip()
    if not name:
        raise CommandError(-32602, "name 不能为空")
    page = next((page for page in store.tree.pages if page.id == page_id), None)
    if not page:
        raise CommandError(-32602, f"页面不存在: {page_id}")

    def mutate(tree: NodeTree):
        target_page = next((item for item in tree.pages if item.id == page_id), None)
        target = tree.get(target_page.rootNodeId) if target_page else None
        if target_page:
            target_page.name = name
        if target:
            target.name = name

    store.apply(mutate)
    return {"page": {"id": page_id, "name": name}, "version": store.version}


@_register("page.remove")
def _page_remove(store: Store, params: dict) -> dict:
    """删除页面 (至少保留一个页面)。"""
    page_id = params["pageId"]
    if len(store.tree.pages) <= 1:
        raise CommandError(-32602, "至少保留一个页面")
    page = next((page for page in store.tree.pages if page.id == page_id), None)
    if page is None:
        raise CommandError(-32602, f"页面不存在: {page_id}")

    def mutate(tree: NodeTree):
        target = next(item for item in tree.pages if item.id == page_id)
        _remove_recursive(tree.root, target.rootNodeId)
        tree.pages = [item for item in tree.pages if item.id != page_id]
        if tree.activePageId == page_id:
            tree.activePageId = tree.pages[0].id

    store.apply(mutate)
    store._selection = []
    return {"activePageId": store.tree.activePageId, "version": store.version}


@_register("page.set_active")
def _page_set_active(store: Store, params: dict) -> dict:
    page_id = params["pageId"]
    if not any(page.id == page_id for page in store.tree.pages):
        raise CommandError(-32602, f"页面不存在: {page_id}")
    if store.tree.activePageId == page_id:
        return {"activePageId": page_id, "version": store.version}

    def mutate(tree: NodeTree):
        tree.activePageId = page_id

    store.apply(mutate)
    store._selection = []
    return {"activePageId": page_id, "version": store.version}


@_register("node.reorder")
def _reorder(store: Store, params: dict) -> dict:
    """调整节点在父容器中的顺序 (影响自动布局排列与 DOM 层叠顺序)。

    三种模式:
      - index=N         绝对目标下标
      - action=front    移到末尾 (最上层)
      - action=back     移到开头 (最底层)
      - 默认            按 delta (正数向后/更上,负数向前/更下)
    """
    node_id = params.get("nodeId")
    if not isinstance(node_id, str):
        raise CommandError(-32602, "nodeId 必填")
    if node_id == store.tree.root.id:
        raise CommandError(-32602, "不能调整根节点顺序")
    action = params.get("action")
    if action is not None and action not in {"front", "back"}:
        raise CommandError(-32602, "action 只能是 front 或 back")
    raw_index = params.get("index")
    if raw_index is not None and (not isinstance(raw_index, int) or isinstance(raw_index, bool)):
        raise CommandError(-32602, "index 必须是整数")
    raw_delta = params.get("delta", 1)
    if not isinstance(raw_delta, int) or isinstance(raw_delta, bool):
        raise CommandError(-32602, "delta 必须是整数")

    def _find_parent(node: Node, target: str) -> Node | None:
        for child in node.children:
            if child.id == target:
                return node
            found = _find_parent(child, target)
            if found is not None:
                return found
        return None

    parent = _find_parent(store.tree.root, node_id)
    if parent is None:
        raise CommandError(-32602, f"节点不存在: {node_id}")

    def mutate(tree: NodeTree):
        par = _find_parent(tree.root, node_id)
        if par is None:
            return
        children = par.children
        idx = next((i for i, c in enumerate(children) if c.id == node_id), -1)
        if idx < 0:
            return
        child = children.pop(idx)
        if raw_index is not None:
            new_idx = max(0, min(len(children), raw_index))
        elif action == "front":
            new_idx = len(children)
        elif action == "back":
            new_idx = 0
        else:
            new_idx = max(0, min(len(children), idx + raw_delta))
        children.insert(new_idx, child)

    store.apply(mutate)
    return {"nodeId": node_id, "index": raw_index, "version": store.version}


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
    parent = store.get(params.get("parentId") or store.tree.active_page().id)
    if not parent:
        raise CommandError(-32602, "父节点不存在")
    data_url = params.get("dataUrl")
    if not _is_safe_image_url(data_url):
        raise CommandError(-32602, "图片地址必须是公开 http(s) URL 或受限大小的 image data URL")
    node_id = params.get("nodeId") or _new_id("img")
    w = float(params.get("width", 300))
    h = float(params.get("height", 200))

    def mutate(tree: NodeTree):
        img = Node(id=node_id, type="Image", name="Image", src=data_url,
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


@_register("design.brief.get")
def _get_design_brief(store: Store, params: dict) -> dict:
    return {"brief": store.tree.designBrief.model_dump()}


@_register("design.brief.set")
def _set_design_brief(store: Store, params: dict) -> dict:
    raw_brief = params.get("brief")
    if not isinstance(raw_brief, dict):
        raise CommandError(-32602, "brief 必须是对象")
    try:
        brief = DesignBrief.model_validate(raw_brief)
    except ValueError as exc:
        raise CommandError(-32602, f"DesignBrief 无效: {exc}") from exc

    version = store.apply(lambda tree: setattr(tree, "designBrief", brief))
    return {"brief": brief.model_dump(), "version": version}


def _find_collection(store: Store, collection_id_or_name: str) -> CMSCollection | None:
    return next((
        collection for collection in store.tree.collections
        if collection.id == collection_id_or_name or collection.name == collection_id_or_name
    ), None)


@_register("cms.collection.list")
def _list_collections(store: Store, params: dict) -> dict:
    return {"collections": [collection.model_dump() for collection in store.tree.collections]}


@_register("cms.collection.upsert")
def _upsert_collection(store: Store, params: dict) -> dict:
    collection_id = params.get("collectionId") or _new_id("collection")
    name = str(params.get("name") or "").strip()
    if not name:
        raise CommandError(-32602, "CMS collection name 不能为空")
    raw_variables = params.get("variables") or []
    if not isinstance(raw_variables, list):
        raise CommandError(-32602, "variables 必须是数组")
    try:
        variables = [CollectionVariable.model_validate(variable) for variable in raw_variables]
    except ValueError as exc:
        raise CommandError(-32602, f"CMS variables 无效: {exc}") from exc
    variable_ids = [variable.id for variable in variables]
    if len(variable_ids) != len(set(variable_ids)):
        raise CommandError(-32602, "CMS variable id 不能重复")

    def mutate(tree: NodeTree) -> None:
        existing = next((item for item in tree.collections if item.id == collection_id), None)
        if existing:
            existing.name = name
            existing.variables = [variable.model_copy(deep=True) for variable in variables]
        else:
            tree.collections.append(CMSCollection(
                id=collection_id,
                name=name,
                variables=[variable.model_copy(deep=True) for variable in variables],
            ))

    version = store.apply(mutate)
    return {"collectionId": collection_id, "name": name, "version": version}


@_register("cms.item.upsert")
def _upsert_collection_item(store: Store, params: dict) -> dict:
    collection_ref = str(params.get("collection") or "")
    collection = _find_collection(store, collection_ref)
    if collection is None:
        raise CommandError(-32602, f"CMS collection 不存在: {collection_ref}")
    item_id = params.get("itemId") or _new_id("item")
    values = params.get("values") or {}
    if not isinstance(values, dict):
        raise CommandError(-32602, "values 必须是对象")
    allowed_variables = {variable.id for variable in collection.variables}
    unknown = sorted(set(values) - allowed_variables)
    if unknown:
        raise CommandError(-32602, f"CMS values 包含未知 variable id: {', '.join(unknown)}")
    try:
        candidate = CollectionItem(
            id=item_id,
            slug=str(params.get("slug") or ""),
            values=values,
        )
    except ValueError as exc:
        raise CommandError(-32602, f"CMS item 无效: {exc}") from exc

    def mutate(tree: NodeTree) -> None:
        target = next(item for item in tree.collections if item.id == collection.id)
        for index, existing in enumerate(target.items):
            if existing.id == item_id:
                target.items[index] = candidate.model_copy(deep=True)
                break
        else:
            target.items.append(candidate.model_copy(deep=True))

    version = store.apply(mutate)
    return {"collectionId": collection.id, "itemId": item_id, "version": version}


@_register("component.insert")
def _insert_component(store: Store, params: dict) -> dict:
    from .components import COMPONENTS
    comp = COMPONENTS.get(params["componentId"])
    if not comp:
        raise CommandError(-32602, f"组件不存在: {params['componentId']}")
    parent = store.get(params.get("parentId") or store.tree.active_page().id)
    if not parent:
        raise CommandError(-32602, "父节点不存在")
    node_id = params.get("nodeId") or _new_id(params["componentId"])
    root_props = params.get("props") or {}
    slot_overrides = params.get("slots") or {}
    tokens = params.get("tokens") or {}
    if not all(isinstance(value, dict) for value in (root_props, slot_overrides, tokens)):
        raise CommandError(-32602, "props、slots 与 tokens 必须是对象")
    if comp.get("requiresSource") and not str(params.get("evidenceSource", "")).strip():
        raise CommandError(-32602, "该证据型组件需要 evidenceSource,无真实来源时请不要插入")

    source = comp["node"].model_copy(deep=True)
    semantic_defaults = {
        "action": "#242424",
        "ink": "#1C1C1C",
        "muted": "#5C5C5C",
        "paper": "#FFFFFF",
        "surface": "#F1F1F1",
        "border": "#D8D8D8",
    }
    color_map = {
        default: tokens[name]
        for name, default in semantic_defaults.items()
        if isinstance(tokens.get(name), str) and tokens[name]
    }

    def configure(n: Node) -> None:
        override = slot_overrides.get(n.id) or slot_overrides.get(n.name)
        if override:
            _apply_dot_paths(n, override)
        for fill in n.style.fills:
            if fill.color in color_map:
                fill.color = color_map[fill.color]
        if n.style.borderColor in color_map:
            n.style.borderColor = color_map[n.style.borderColor]
        if n.style.text:
            if n.style.text.color in color_map:
                n.style.text.color = color_map[n.style.text.color]
            if isinstance(tokens.get("fontFamily"), str) and tokens["fontFamily"]:
                n.style.text.fontFamily = tokens["fontFamily"]
        if isinstance(tokens.get("radius"), (int, float)) and n.style.borderRadius:
            n.style.borderRadius = float(tokens["radius"])
        for child in n.children:
            configure(child)

    configure(source)
    if root_props:
        _apply_dot_paths(source, root_props)

    slot_ids: dict[str, str] = {}

    def reid(n: Node, *, is_root: bool = False) -> Node:
        new_id = node_id if is_root else _new_id("node")
        slot_ids[n.id] = new_id
        slot_ids[n.name] = new_id
        return Node.model_validate({
            **n.model_dump(),
            "id": new_id,
            "children": [reid(c) for c in n.children],
        })

    def mutate(tree: NodeTree):
        inst = reid(source, is_root=True)
        inst.type = "ComponentInstance"
        inst.componentId = params["componentId"]
        tree.get(parent.id).children.append(inst)

    store.apply(mutate)
    return {
        "nodeId": node_id,
        "slots": slot_ids,
        "evidenceSource": params.get("evidenceSource"),
        "version": store.version,
    }


@_register("section.create_recipe")
def _create_section_recipe_handler(store: Store, params: dict) -> dict:
    from .components import create_section_recipe
    recipe_id = params.get("recipeId") or "hero_split"
    props = params.get("props") or {}
    parent_id = params.get("parentId") or store.tree.active_page().id
    parent = store.get(parent_id)
    if not parent:
        raise CommandError(-32602, f"父节点不存在: {parent_id}")

    recipe_node = create_section_recipe(recipe_id, props)

    import uuid
    id_map = {}

    def reid_subtree(n: Node) -> Node:
        new_id = f"{recipe_id}-{uuid.uuid4().hex[:6]}"
        id_map[n.id] = new_id
        cloned = n.model_copy(deep=True)
        cloned.id = new_id
        cloned.children = [reid_subtree(c) for c in n.children]
        return cloned

    section_node = reid_subtree(recipe_node)

    def mutate(tree: NodeTree):
        target_parent = tree.get(parent.id)
        index = params.get("index")
        if index is not None and isinstance(index, int) and 0 <= index <= len(target_parent.children):
            target_parent.children.insert(index, section_node)
        else:
            target_parent.children.append(section_node)

    version = store.apply(mutate)
    return {
        "nodeId": section_node.id,
        "recipeId": recipe_id,
        "version": version,
    }



@_register("design.plan")
def _design_plan(store: Store, params: dict) -> dict:
    """Plan mode: 声明接下来要执行的改动方案 (不修改画布), 等待用户确认。

    服务端会广播方案到面板, 用户接受后 Agent 才继续执行; 拒绝则回滚本轮。
    """
    title = params.get("title") or ""
    summary = params.get("summary") or ""
    steps = params.get("steps") or []
    if not isinstance(steps, list):
        raise CommandError(-32602, "steps 必须是数组")
    if not title and not summary:
        raise CommandError(-32602, "请提供 title 或 summary")
    normalized_steps = []
    for step in steps:
        if isinstance(step, dict):
            normalized_steps.append({
                "description": str(step.get("description", "")),
                "method": step.get("method"),
                "params": step.get("params"),
            })
        else:
            normalized_steps.append({"description": str(step), "method": None, "params": None})
    return {
        "action": "plan",
        "plan": {
            "title": str(title),
            "summary": str(summary),
            "steps": normalized_steps,
        },
    }


@_register("component.auto_propose")
def _component_auto_propose(store: Store, params: dict) -> dict:
    """扫描画布, 找出结构相似、适合提升为组件的兄弟节点组。"""
    return {"proposals": _similar_sibling_groups(store)}


def _similar_sibling_groups(store: Store, min_members: int = 2, max_members: int = 12) -> list[dict]:
    """启发式: 同级节点中 type + 布局 + 主要样式相同的为一组。"""
    from collections import defaultdict
    import re as _re

    def key_of(node: Node) -> tuple:
        st = node.style
        text = st.text
        fills = st.fills[0].color if st.fills else None
        pad = node.layout.padding
        return (
            node.type,
            node.layout.direction,
            node.layout.gap,
            round(node.layout.gridColumns or 0),
            round(st.borderRadius or 0, 1),
            fills,
            text.fontFamily if text else None,
            round(text.fontSize) if text else None,
            round(pad.top, 1),
            round(pad.left, 1),
        )

    proposals: list[dict] = []
    seen: set[tuple[str, ...]] = set()

    def walk(node: Node) -> None:
        buckets: dict[tuple, list[Node]] = defaultdict(list)
        for child in node.children:
            if child.type in {"ComponentInstance", "Component", "FixedOverlay", "RelativeOverlay", "Video", "Embed", "FormPlainTextInput", "FormTextArea", "FormSelect"}:
                continue
            buckets[key_of(child)].append(child)
        for bucket in buckets.values():
            if len(bucket) < min_members or len(bucket) > max_members:
                continue
            canonical = tuple(sorted(c.id for c in bucket))
            if canonical in seen:
                continue
            seen.add(canonical)
            name = bucket[0].name or ""
            stem = _re.sub(r"[\s\-_]*\d+$", "", name) or bucket[0].type
            same_text = all(
                (c.content or "") == (bucket[0].content or "") for c in bucket
            )
            proposals.append({
                "nodeIds": [c.id for c in bucket],
                "parentId": node.id,
                "indices": [node.children.index(c) for c in bucket],
                "type": bucket[0].type,
                "memberCount": len(bucket),
                "suggestedName": stem,
                "notes": "同构节点,适合合并为组件" if same_text else "结构相同、内容不同 — 建议转为带变体/插槽的组件",
            })
        for child in node.children:
            walk(child)

    walk(store.tree.root)
    proposals.sort(key=lambda p: -p["memberCount"])
    return proposals[:8]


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
    if store.tree.activeBreakpoint == bid:
        return {"breakpointId": bid, "version": store.version}
    version = store.apply(lambda tree: setattr(tree, "activeBreakpoint", bid))
    return {"breakpointId": bid, "version": version}


@_register("breakpoint.grid.set")
def _breakpoint_grid_set(store: Store, params: dict) -> dict:
    """设置断点参考线网格 (columns/rows/custom + 列数/间距/边距/可见性)。"""
    from .models import GridConfig

    bp_id = params.get("breakpointId") or store.tree.activeBreakpoint
    if not any(b.id == bp_id for b in store.tree.breakpoints):
        raise CommandError(-32602, f"断点不存在: {bp_id}")
    grid_params = params.get("grid")
    if not isinstance(grid_params, dict) or not grid_params:
        raise CommandError(-32602, "grid 必须是非空对象 {type, columns, gap, margin, visible}")
    try:
        grid = GridConfig.model_validate(grid_params)
    except Exception as exc:
        raise CommandError(-32602, f"grid 参数无效: {exc}") from exc

    def mutate(tree: NodeTree):
        for bp in tree.breakpoints:
            if bp.id == bp_id:
                bp.grid = grid

    version = store.apply(mutate)
    return {"breakpointId": bp_id, "grid": grid.model_dump(), "version": version}


@_register("breakpoint.grid.clear")
def _breakpoint_grid_clear(store: Store, params: dict) -> dict:
    """清除断点的参考线网格。"""
    bp_id = params.get("breakpointId") or store.tree.activeBreakpoint

    def mutate(tree: NodeTree):
        for bp in tree.breakpoints:
            if bp.id == bp_id:
                bp.grid = None

    version = store.apply(mutate)
    return {"breakpointId": bp_id, "grid": None, "version": version}


@_register("breakpoint.create")
def _create_breakpoint(store: Store, params: dict) -> dict:
    """创建响应式断点 (tablet/mobile 等)。desktop 是主断点, 无需创建。"""
    from .models import Breakpoint

    bid = params.get("breakpointId") or params.get("id")
    if not bid or not isinstance(bid, str) or not bid.strip():
        raise CommandError(-32602, "breakpointId 必填 (tablet/mobile/...)")
    bid = bid.strip()
    if bid == "desktop":
        raise CommandError(-32602, "desktop 是主断点, 无需创建")
    if any(b.id == bid for b in store.tree.breakpoints):
        raise CommandError(-32602, f"断点已存在: {bid}")
    try:
        width = float(params.get("width", 768))
    except (TypeError, ValueError):
        raise CommandError(-32602, "width 必须是数字") from None

    bp = Breakpoint(
        id=bid,
        name=str(params.get("name") or bid),
        width=width,
        unit=str(params.get("unit") or "px"),
    )

    def mutate(tree: NodeTree):
        tree.breakpoints.append(bp)
        tree.activeBreakpoint = bid  # 创建后立即激活, 便于马上做覆盖

    version = store.apply(mutate)
    return {"breakpoint": bp.model_dump(), "activeBreakpoint": bid, "version": version}


@_register("breakpoint.override.set")
def _set_breakpoint_override(store: Store, params: dict) -> dict:
    breakpoint_id = params["breakpointId"]
    node_id = params["nodeId"]
    props = params.get("props")
    if not isinstance(props, dict) or not props:
        raise CommandError(-32602, "props 必须是非空对象")
    if not any(bp.id == breakpoint_id for bp in store.tree.breakpoints):
        raise CommandError(-32602, f"断点不存在: {breakpoint_id}")
    if not store.get(node_id):
        raise CommandError(-32602, f"节点不存在: {node_id}")

    # Desktop is the canonical base tree. Treat a desktop override as a normal
    # node update so the Inspector can never be masked by a stale override.
    if breakpoint_id == "desktop":
        version = store.apply(lambda tree: _apply_dot_paths(tree.get(node_id), props))
        return {"breakpointId": breakpoint_id, "nodeId": node_id, "props": props, "version": version}

    def mutate(tree: NodeTree) -> None:
        breakpoint = next(bp for bp in tree.breakpoints if bp.id == breakpoint_id)
        current = breakpoint.overrides.setdefault(node_id, {})
        for key, value in props.items():
            if value is None:
                current.pop(key, None)
            else:
                current[key] = value
        if not current:
            breakpoint.overrides.pop(node_id, None)

    version = store.apply(mutate)
    return {"breakpointId": breakpoint_id, "nodeId": node_id, "props": props, "version": version}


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

    parent = store.get(params.get("parentId") or store.tree.active_page().id)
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
