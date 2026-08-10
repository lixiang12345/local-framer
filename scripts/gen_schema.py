#!/usr/bin/env python3
"""gen_schema.py — 从协议实现生成 schema/protocol.json。

画布前端 (protocol.ts) 与 agent 工具定义 (tools.py) 都以此为源。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.local_framer import protocol  # noqa: E402
from src.local_framer.tools import PARAM_SCHEMAS, _DESCRIPTIONS  # noqa: E402

OUT = Path(__file__).resolve().parents[1] / "schema" / "protocol.json"


def build() -> dict:
    methods = []
    for m in protocol.methods():
        methods.append({
            "name": m,
            "description": _DESCRIPTIONS.get(m, ""),
            "params": PARAM_SCHEMAS.get(m, {"type": "object", "properties": {}}),
        })
    return {
        "title": "LocalFramerAgentProtocol",
        "version": "0.1.0",
        "transport": "json-rpc 2.0 over WebSocket",
        "description": "画布与 agent 之间的统一协议。方法 = 命令,通知 = 事件。",
        "events": {
            "canvas.layout_report": "画布向服务端上报真实 DOM 测量 {version, breakpointId, nodes, overflow, measuredAt}",
            "tree.snapshot": "节点树整树快照广播 {root, version}",
            "tree.delta": "增量节点广播 {baseVersion, version, upserts, deletedIds, breakpoints, activeBreakpoint}",
            "agent.text": "agent 流式文本 {text}",
            "agent.thinking": "agent 思考流 {text}",
            "agent.activity": "agent 正在执行的方法 {method, nodeIds, hint}",
            "agent.tool": "agent 工具调用 {method, params, result}",
            "agent.askUser": "agent 暂停等待用户回答 {question, options}",
            "agent.done": "agent 本轮结束 {text, version}",
            "agent.error": "agent 错误 {text}",
        },
        "methods": methods,
    }


def main() -> None:
    schema = build()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(schema, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"✓ {OUT}  ({len(schema['methods'])} 个方法)")


if __name__ == "__main__":
    main()
