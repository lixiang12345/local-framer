# local-framer

一个本地运行的 **Framer 风格设计画布**,核心特征:

- **双向实时画布** — React/Vite 前端 + FastAPI 后端,WebSocket 同步节点树
- **Agent 驱动设计** — 对话式生成/修改界面,流式思考 + 工具调用 + 画布高亮
- **单一 schema 驱动** — 画布前端、协议实现、Agent 工具定义共享一份契约
- **Framer 能力子集** — auto-layout / 变体 / 组件库 / 入场动画 / 交互 / Code Override

```
┌─────────────────────────┐   WebSocket (JSON-RPC 2.0)   ┌──────────────────────────┐
│  canvas/   React 画布    │ ◄──────────────────────────► │  server/   FastAPI 后端   │
│  - 节点树渲染 (renderer)  │        tree.snapshot /       │  - 协议执行 (protocol.py) │
│  - 属性面板 (Inspector)   │ tree.delta / agent.* 事件     │  - Agent 对话循环         │
│  - Agent 对话面板         │                              │  - 状态管理 (store.py)    │
└─────────────────────────┘                              └──────────────────────────┘
```

## 快速开始

### Docker(推荐)

```bash
docker build -t local-framer .
docker run -p 8178:8177 -e LOCAL_FRAMER_API_KEY=... -e LOCAL_FRAMER_BASE_URL=... local-framer
```

打开 http://localhost:8178。

- `LOCAL_FRAMER_API_KEY` — Agent 用的 API 密钥(必填)
- `LOCAL_FRAMER_BASE_URL` — 可选,自定义 API 端点(代理网关,如 `https://api.krill-ai.net/codex/v1`)
- `LF_MODEL` — 模型名,默认 `gpt-5.6-sol`。`gpt-*`/`o*` 走 OpenAI 格式通道(`/chat/completions`),其余走 Anthropic 通道(`/messages`)
- `LF_REASONING_EFFORT` — 推理强度 `low|medium|high|xhigh`(OpenAI 通道,默认 `high`;深度设计评审时再使用 `xhigh`)
- `LF_STATE` — 初始画布文件,默认空画布(`/app/canvas/state.empty.json`);加载 demo 用 `/app/canvas/state.json`

### 本地开发

```bash
# 后端 (端口 8177)
pip install -r requirements.txt
uvicorn server.main:app --port 8177 --reload

# 前端 (端口 5173,代理 /api 与 /ws 到 8177)
cd canvas
npm install
npm run dev
```

打开 http://localhost:5173。

## 核心概念

### 节点模型

一棵节点树即整个画布状态。根是 `Frame`。模型采用“视觉原语 + 能力 traits”而不是把每个 HTML 语义都做成独立节点类型:

| 类型 | 说明 |
|------|------|
| `Frame` | 画布容器 |
| `Stack` | 旧协议兼容别名；新节点用 `Frame + layout.direction` 表达 Stack/Grid |
| `Text` / `RichText` | 普通文本 / CMS 可绑定富文本 |
| `Image` / `Vector` | 图片 / 矢量 |
| `ComponentInstance` | 可通过 controls / variant 覆盖的组件实例 |
| `Component` | 旧项目中的组件实例兼容类型 |
| `Shape` / `Video` / `Embed` | 几何、视频和嵌入媒体原语 |
| `Form*` | 原生文本、文本域、复选、单选与选择输入 |
| `FixedOverlay` / `RelativeOverlay` | 模态与相对浮层 |
| `Icon` | Lucide 图标(58 个内置) |

`section` / `nav` / `header` / `footer` / `button` / `form` / `label` 是 `htmlTag` 属性，不是新节点类型；`href` / `target` 是任意可视节点的链接能力，`Link` 只是旧协议别名。节点属性分层:`frame`(几何)、`layout`(自动布局:direction / gap / padding / align / justify / wrap / position / aspectRatio)、`style`(fills / border / corners / shadows / filters / transform3D / clipPath / cursor / overflow …)、`text`(字体/颜色/装饰)、`constraints`(grow / stretch)、语义与数据 traits(`htmlTag` / `semanticRole` / `ariaLabel` / `collectionList` / `dataBinding`)。

### Agent 协议

画布与 Agent 之间通过 JSON-RPC 2.0 命令通信,共 46 个方法(单一 schema 驱动):

```
node.create / node.update / node.delete / node.clone
component.insert / component.list / component.create / component.auto_propose
variant.set / variant.define / variant.list
design.animate / design.interaction / design.applyTokens / design.askUser / design.plan
design.brief.get / design.brief.set
history.undo / history.redo / history.rollback_turn
node.reorder
page.list / page.create / page.rename / page.remove
breakpoint.list / breakpoint.set / breakpoint.override.set / breakpoint.grid.set / breakpoint.grid.clear
canvas.get_tree / canvas.get_node / canvas.apply_ops / canvas.audit / canvas.getLayout / canvas.screenshot / canvas.styles
icon.list / icon.insert / assets.searchImages / assets.insertImage
selection.set / selection.get
cms.collection.list / cms.collection.upsert / cms.item.upsert
```

`node.update` 支持**点路径**(如 `"style.text.fontSize": 40`),可任意深度更新嵌套字段。
服务端事件:`tree.snapshot` / `tree.delta` / `agent.text` / `agent.thinking` / `agent.activity` / `agent.tool` / `agent.askUser` / `agent.done` / `agent.error`。初次握手、撤销重做与复杂批量变更使用完整快照；可确定的单节点变更使用带 `baseVersion` 的增量事件，漏包时前端自动拉取快照恢复。画布在渲染稳定后通过 `canvas.layout_report` 通知服务端真实 DOM 几何与 overflow。

`canvas.getLayout` 读取最近一次浏览器测量结果,包含 `version` / `currentVersion` / `breakpointId` / `currentBreakpointId` / `stale` / `nodes` / `overflow` / `measuredAt`。测量采用约 220ms 尾沿 debounce,并在字体、图片、动画或容器尺寸稳定后重测;最多采集 1000 个节点,超出时返回 `truncated=true`。没有已连接画布、当前版本尚未上报或断点不匹配时,`stale=true`。

### 特性清单

- **Auto-layout** — flexbox + grid,方向 / 间距 / 对齐 / 分布 / 换行 / 外边距
- **多层样式** — 多层 fills(含结构化渐变)、多层 shadows、四边独立 border、四角独立圆角
- **动效** — 入场动画(fade/slide/scale/rotate,支持 spring / loop / scroll-trigger)、hover/tap 交互(shift/scale/opacity/glow)
- **变体** — 节点多组属性覆盖,可切换生效
- **组件库** — 内置按钮、卡片、导航、split hero、feature mosaic、quote、footer 等 8 个设计 recipe;可从画布提升新组件
- **Plan mode** — Agent 做复杂改动前先提交方案, 经用户接受后才执行; 拒绝自动回滚本轮
- **回合生命周期 + 完成门禁** — 项目级回合锁 + 单调 `turnId` + `turn.state` 事件; 一个改过画布的回合必须带**当前版本**的干净 `canvas.audit` 与(有画布连接时)新鲜 `canvas.getLayout` / `canvas.screenshot` 才能收尾, 否则服务端最多追问 2 次, 仍不达标就以 `reviewRequired` 交人工复核(保留改动不回滚)。设计契约与下一步见 [`docs/design-agent-capability.md`](docs/design-agent-capability.md)
- **自动组件化** — 检测到相似兄弟结构时提议合并为组件, 一键转换 (保序替换为实例)
- **多页面路由** — root 顶层子树即页面, 顶栏切换/新建/删除; 每页可独立编辑
- **Framer 对齐的 HTML 导出** — 捕获当前页面为自包含单文件 HTML (内联计算样式 + 内联 hydration 运行时): 导出后 codeOverride / hover-tap 交互 / 入场动画 / overlay 弹层全部真实可运行 (WAAPI 动画 + 事件委托, 零外部依赖, 可离线打开)
- **参考图多模态** — 面板可附参考图 (自动降采样 ≤1536px), OpenAI/Anthropic 双通道图像输入
- **变体动画过渡** — 切换 variant 时节点平滑过渡 (位置/尺寸/颜色 320ms)
- **MCP server** — `python -m src.local_framer.mcp_server` 把画布暴露为 37 个 MCP 工具 (stdio), 与 Web 端同一协议
- **CMS 真实运行时** — `/cms/collections` `/cms/{id}` `/cms/{id}` (POST) `/cms/{id}/{item}` (DELETE) HTTP API, 与画布共享 Store, 外部客户端可实时读写集合与条目
- **表单与 Overlay** — 原生表单输入、提交实例、Fixed/Relative Overlay、遮罩关闭与滚动锁定
- **CMS** — Collection / Variable / Item 数据契约、模板重复、RichText 与图片变量绑定
- **Code Override** — 声明式事件+状态+条件,绑定 click / hover / scroll 交互逻辑
- **响应式** — desktop/tablet/mobile 真实画布宽度 + 节点级属性覆盖,支持每个断点独立调整方向、间距、尺寸和字体
- **设计令牌** — 全局颜色 / 字体 / 间距 / 圆角 / 阴影,一键主题化
- **质量闭环** — 持久化 DesignBrief + 确定性审计(对比度、溢出、断点、媒体、ID、字体尺度、CTA 与容器撞色) + 浏览器真实 DOM 布局反馈; 图片源缺失/加载失败时降级为品牌色占位面而不是碎图
- **性能** — 变更 ID 级增量同步与结构共享、批量命令单次 clone/单次版本/单次撤销,rAF 拖拽与平移,拖拽时世界坐标缓存,浏览器原生 `content-visibility`,图片延迟解码

### MCP server(本地画布作为 MCP 工具)

```bash
# 以 stdio 启动 (画布状态与 Web 端共享, 由 LF_STATE 指定)
LF_STATE=canvas/state.empty.json .venv/bin/python -m src.local_framer.mcp_server
```

暴露 **37 个工具**, 全部经 `protocol.execute` 走与 Web 端相同的单一契约 — 读取/写入/审计/组件化/多页面/变体/CMS 一应俱全:

| 类别 | 工具 |
| --- | --- |
| 读取 | `canvas_get_tree`, `canvas_get_node`, `canvas_styles`, `canvas_screenshot` (需画布连接, 无连接时降级提示), `selection_get`, `breakpoint_list`, `page_list`, `component_list`, `variant_list`, `design_brief_get`, `cms_collection_list` |
| 写入 | `node_create`, `node_update`, `node_delete`, `node_clone`, `node_reorder`, `canvas_apply_ops` (原子批量), `selection_set`, `breakpoint_set`, `breakpoint_create`, `page_create`, `page_rename`, `page_remove`, `variant_define`, `variant_set`, `design_brief_set`, `cms_item_upsert`, `cms_collection_upsert` |
| 质量 | `canvas_audit` (确定性审计) |
| 组件化 | `component_auto_propose` (相似块扫描), `component_create`, `component_insert` (slots/tokens) |
| 动效 | `design_animate`, `design_interaction` |
| 回滚 | `history_rollback_turn` (消息级回滚), `history_undo`, `history_redo` |

在 Claude Desktop / Cursor 等 MCP 客户端中注册:

```json
{
  "mcpServers": {
    "local-framer": {
      "command": "/absolute/path/.venv/bin/python",
      "args": ["-m", "src.local_framer.mcp_server"],
      "env": {"LF_STATE": "/absolute/path/canvas/state.empty.json"}
    }
  }
}
```

## 验收脚本(回归时可一键重跑)

| 脚本 | 验证点 | 前提 |
| --- | --- | --- |
| `scripts/smoke_agent_e2e.py` | 真实模型端到端: activity/tool/done 事件流 + 画布节点断言 | 后端 8177 + `.env` 真实模型 |
| `scripts/smoke_agent_plan.py` | 真实模型 Plan mode: 模型提交 design.plan → 自动接受 → 继续执行 | 同上 (建议独立 `LF_STATE`) |
| `scripts/smoke_export_html.py` | 浏览器导出保真: CDP 真实点击导出按钮, 断言内联样式/hydration 运行时/动画 keyframes/data-node-id 锚点/无视口污染 | 后端 + 本机 Chrome |
| `scripts/smoke_export_hydration.py` | 导出产物交互验证: headless Chrome 打开产物, 验证 codeOverride 点击切换/交互 hover/overlay 弹层/WAAPI 入场动画 12 项断言 | 后端 + 本机 Chrome |
| `scripts/smoke_agent_error.py` | 错误路径: 无 key 时应收到 `agent.error` 而非挂死 | 后端 (不设 key) |

```bash
# 示例: 真实模型端到端 (先用独立状态, 避免污染仓库)
cp canvas/state.empty.json /tmp/lf-e2e.json && \
  LF_STATE=/tmp/lf-e2e.json .venv/bin/python -m uvicorn server.main:app --port 8177 & \
  sleep 2 && .venv/bin/python scripts/smoke_agent_e2e.py --timeout 300
```

## 项目结构

```
├── canvas/            React 前端
│   ├── src/
│   │   ├── renderer.tsx      节点树渲染引擎 (样式→CSS)
│   │   ├── Inspector.tsx     属性面板
│   │   ├── Viewport.tsx      画布视口 (pan/zoom/选择/拖拽)
│   │   ├── AgentPanel.tsx    Agent 对话面板
│   │   ├── protocol.ts       WebSocket 协议客户端
│   │   ├── types.ts          TS 类型契约 (Python 模型镜像)
│   │   └── plugins/          客户端插件 (session-log)
│   └── state.json / state.empty.json    初始画布状态
├── server/            FastAPI 后端
│   └── main.py        协议分发 + Agent 循环 + 静态托管
├── src/local_framer/
│   ├── models.py      节点模型 (Pydantic,权威契约)
│   ├── protocol.py    JSON-RPC 命令实现
│   ├── tools.py       Agent 工具定义 + 系统提示词
│   ├── store.py       状态机 (undo/redo/版本)
│   ├── components.py  组件库
│   ├── quality.py     确定性设计质量审计
│   ├── icons.py       Lucide 图标
│   └── layout.py      布局引擎 (Python 镜像,测试用)
├── schema/            protocol.json + nodes.json (单一 schema 源)
├── scripts/           gen_schema / extract_framer / extract_figma / build_sample
├── tests/             测试套件
└── fixtures/          Framer / Figma 导出样例
```

## 契约与对齐

三层契约严格一一对应,**schemata 由实现自动生成**,并有测试守卫防止漂移:

- Python `models.py` ↔ TypeScript `types.ts` — 21 个模型字段级一致
- 协议 `protocol.py` ↔ `tools.py` ↔ `schema/protocol.json` — 46 方法一致
- `schema/nodes.json` — 由 `NodeTree.model_json_schema()` 生成

重新生成 schema:

```bash
python3 scripts/gen_schema.py
python3 -c "from src.local_framer.models import NodeTree; import json; json.dump(NodeTree.model_json_schema(), open('schema/nodes.json','w'), ensure_ascii=False, indent=2)"
```

运行测试:

```bash
.venv/bin/pytest -q tests
cd canvas && npm test && npm run build
```

## 设计初衷

- **单一 schema 驱动三端** — 画布前端、后端协议、Agent 工具定义共享一份契约,改一处全同步
- **声明式而非命令式** — 交互/动画都是节点属性,Agent 只需写数据,渲染器负责绑定
- **本地优先** — 所有内容(画布状态、组件库、令牌)都是本地文件,无云依赖
