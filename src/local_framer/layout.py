"""布局引擎 — 计算节点树在渲染时的最终几何。

规则与前端 renderer.ts 一一对应 (同一契约):
- direction=none:子节点用自身 frame 绝对定位
- direction=horizontal/vertical:沿主轴排布,间距 = gap,
  padding 内缩,constraints.grow 占满剩余空间
- align:交叉轴对齐 (start/center/end/stretch)
- justify:主轴分布 (start/center/end/space-between)

返回 {node_id: Rect} 的解析结果映射。
"""
from __future__ import annotations

from .models import Node, Rect


def resolve_layout(root: Node) -> dict[str, Rect]:
    """对整棵树做布局求解,返回所有节点的最终坐标。"""
    out: dict[str, Rect] = {}
    _resolve(root, Rect(x=0, y=0, width=root.frame.width, height=root.frame.height), out)
    return out


def _resolve(node: Node, box: Rect, out: dict[str, Rect]) -> None:
    # 节点自身位置 = 父盒子的内容区起点 + 自身偏移
    x = box.x + node.frame.x
    y = box.y + node.frame.y
    w = node.frame.width
    h = node.frame.height
    out[node.id] = Rect(x=x, y=y, width=w, height=h)

    if node.layout.direction == "none":
        for child in node.children:
            _resolve(child, out[node.id], out)
        return

    # 自动布局:内容区 = 自身盒去掉 padding
    p = node.layout.padding
    content = Rect(
        x=x + p.left, y=y + p.top,
        width=max(0.0, w - p.left - p.right),
        height=max(0.0, h - p.top - p.bottom),
    )
    vertical = node.layout.direction == "vertical"
    gap = node.layout.gap
    children = node.children

    # 主轴尺寸:grow 子节点均分剩余空间,其余用自身 frame 尺寸
    main_size = (content.height if vertical else content.width)
    fixed = sum(
        (c.frame.height if vertical else c.frame.width)
        for c in children if not c.constraints.grow
    )
    grow_count = sum(1 for c in children if c.constraints.grow)
    remaining = main_size - fixed - gap * max(0, len(children) - 1)
    grow_size = max(0.0, remaining / grow_count) if grow_count else 0.0

    # 主轴起点:justify 决定非 grow 场景下整块的偏移
    cursor = 0.0
    if not grow_count:
        total = fixed + gap * max(0, len(children) - 1)
        if node.layout.justify == "center":
            cursor = (main_size - total) / 2
        elif node.layout.justify == "end":
            cursor = main_size - total

    # space-between:把剩余空间摊到间距上
    step_gap = gap
    if node.layout.justify == "space-between" and not grow_count and len(children) > 1:
        step_gap = (main_size - fixed) / (len(children) - 1)

    for child in children:
        if vertical:
            # 交叉轴宽度:align=stretch 时占满,否则用自身宽度再对齐
            cw = content.width if node.layout.align == "stretch" else child.frame.width
            ch = child.frame.height if not child.constraints.grow else grow_size
            cx = _align_offset(cw, content.width, node.layout.align)
            cy = cursor
        else:
            cw = child.frame.width if not child.constraints.grow else grow_size
            ch = content.height if node.layout.align == "stretch" else child.frame.height
            cx = cursor
            cy = _align_offset(ch, content.height, node.layout.align)

        child_box = Rect(x=content.x + cx, y=content.y + cy, width=cw, height=ch)
        _resolve(child, child_box, out)
        cursor += (ch if vertical else cw) + step_gap


def _align_offset(child_size: float, parent_size: float, align: str) -> float:
    if align == "center":
        return (parent_size - child_size) / 2
    if align == "end":
        return parent_size - child_size
    return 0.0
