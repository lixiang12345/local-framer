"""Local Framer — 本地设计工具与 Agent 协议。

干净房间复刻 Framer 的核心能力:
- 节点模型 (Frame/Stack/Text/Image/Vector/Component)
- 画布状态机 (节点树 + 撤销重做)
- Agent 协议 (JSON-RPC 2.0 over WebSocket, 单一 schema 驱动三端)
- 提取管线 (Figma .fig / Framer 导出 → 规范化节点树)
"""
