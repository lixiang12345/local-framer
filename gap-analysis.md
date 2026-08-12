# local-framer Agent vs Framer Design Agent 功能差距分析

生成时间: 2026-08-11

## 执行状态概览

| 工作项 | 状态 | 完成度 | 关键缺失 |
|--------|------|--------|----------|
| **DA-001** Turn coordinator & Plan gate | 🟡 部分完成 | 70% | 前端 plan 审批 UI + 消息处理 |
| **DA-002** Atomic turn journal & recovery | 🟡 部分完成 | 60% | 操作日志持久化、错误恢复完整性 |
| **DA-003** Durable sessions & resumable conversation | ❌ 未实现 | 0% | 完全缺失 |
| **DA-004** Completion gate & visual evidence | 🟡 部分完成 | 40% | 证据收集要求、completion gate 强制 |
| **DA-005** Review, retry, cancel, rollback UX | ❌ 未实现 | 10% | 前端 UI 完全缺失 |
| **DA-006** Active page & context correctness | ✅ 已实现 | 95% | 基本完备 |
| **DA-007** Scenario evaluation harness | ❌ 未实现 | 0% | 无确定性测试场景 |

---

## DA-001: Turn Coordinator & Plan Gate (70% ✅)

### ✅ 已实现
- `TurnCoordinator` 类 (`server/main.py:232`)
  - 项目级回合锁 (同时最多一个变更回合)
  - 单调递增 `turnId` (`turn-{seq}`)
  - 状态机: `preparing → awaiting_plan → executing → review_ready`
- 并发控制: 第二个回合收到 `agent.busy` 响应
- `turn.state` 生命周期事件广播
- `design.plan` 工具定义 (`src/local_framer/tools.py`)
- Plan 拒绝时自动回滚 (`_PlanRejected` 异常处理)

### ❌ 缺失
1. **前端 Plan 审批流程**
   - 缺少 `plan.accept` / `plan.reject` WebSocket 消息处理
   - 缺少 Plan 审批 UI 组件 (AgentPanel.tsx 需扩展)
   - 用户无法显式接受或拒绝方案

2. **Plan Gate 强制执行**
   - 当前依赖模型主动调用 `design.plan`,无服务端强制
   - 结构性变更 (删除页面/节点、全局 tokens、多断点) 应被拦截要求 Plan
   - 需要在 `_execute_command` 或 `protocol.execute` 中加入 Plan 拦截逻辑

3. **Plan 元数据记录**
   - 未持久化 Plan 内容 (title, summary, steps)
   - 无法在回合历史中追溯审批决策

---

## DA-002: Atomic Turn Journal & Recovery (60% ✅)

### ✅ 已实现
- Turn baseline 快照 (`store.snapshot_turn_baseline()`)
- 失败时回滚 (`store.rollback_turn()`)
- `canvas.apply_ops` 原子批量操作
- 断线、超时、Plan 拒绝时自动回滚
- `recover_failed_turn()` 恢复函数

### ❌ 缺失
1. **操作日志持久化**
   - 未记录每个 tool 调用的 baseline/params/result
   - 无法审计回合中执行了哪些操作
   - 无法重放或调试失败的回合

2. **部分失败恢复**
   - 当前只有全回合回滚,无细粒度恢复
   - 模型超时/API 错误后无法从中断点续传

3. **版本校验**
   - `baseVersion` 检查未严格执行
   - 多客户端并发时可能出现版本冲突

4. **Journal 结构**
   ```python
   # 需要新增数据模型
   class TurnJournal:
       turnId: str
       baseVersion: int
       operations: list[dict]  # {method, params, result, timestamp}
       finalVersion: int | None
       status: str  # completed | rolled_back | failed
   ```

---

## DA-003: Durable Sessions & Resumable Conversation (0% ❌)

### ❌ 完全缺失
1. **会话持久化**
   - 无 `AgentSession` / `AgentTurn` / `TurnEvent` 数据模型
   - 无对话历史存储 (user/assistant messages)
   - 刷新页面后对话丢失

2. **上下文管理**
   - 每次对话从零开始,无历史上下文
   - 无法引用先前回合的决策
   - 长对话会超出 context window,无摘要机制

3. **需要实现的存储**
   ```python
   # 需要新增的持久化层
   .local-framer/
     project.json          # 已存在,但需扩展
     sessions/
       {sessionId}.json    # 会话元数据
       {sessionId}/
         turns/
           {turnId}.json   # 回合记录
         messages.jsonl    # 对话历史
   ```

4. **恢复逻辑**
   - 前端需在 `/ws/agent` 连接时传递 `sessionId`
   - 服务端需加载历史 messages 并注入到模型上下文
   - Review 状态需在刷新后恢复

---

## DA-004: Completion Gate & Visual Evidence (40% 🟡)

### ✅ 已实现
- `canvas.screenshot` 工具 (多模态截图)
- `canvas.audit` 确定性设计审计
- `canvas.getLayout` 浏览器真实几何反馈
- `review_ready` 状态转换

### ❌ 缺失
1. **Completion Gate 强制执行**
   - 当前模型可以不调用 `canvas.audit` / `canvas.screenshot` 就结束回合
   - 缺少服务端验证: "视觉回合必须有新鲜证据"
   - 需要在 `agent.done` 前检查:
     ```python
     def _check_completion_gate(store, turn_context):
         required_evidence = {
             "audit": False,
             "layout": False,
             "screenshot": False,
         }
         for tool_call in turn_context.tool_calls:
             if tool_call.method == "canvas.audit":
                 required_evidence["audit"] = True
             # ...
         if not all(required_evidence.values()):
             raise CompletionGateError("缺少必需的视觉证据")
     ```

2. **证据元数据收集**
   - 未记录哪些节点被修改
   - 未记录证据时间戳和版本对应关系
   - `review_ready` 事件缺少 `changedNodeIds` / `evidence` 字段

3. **多断点覆盖要求**
   - 响应式设计未强制验证所有断点
   - 缺少"为每个断点截图"的策略

4. **Stale Evidence 检测**
   - `canvas.getLayout` 有 `stale` 标记,但未阻止回合完成
   - 需要在 completion gate 检查 `layout.version == store.version`

---

## DA-005: Review, Retry, Cancel, Rollback UX (10% ❌)

### ✅ 已实现
- `turn.state` 事件推送到前端
- 基础的 Agent 消息流显示 (AgentPanel.tsx)

### ❌ 缺失
1. **Review UI 组件**
   - 无"Accept changes" / "Revert turn" 按钮
   - 无证据展示卡片 (audit 结果、截图、layout 报告)
   - 无 changed nodes 列表

2. **交互控制**
   - 无 Stop 按钮 (取消正在执行的回合)
   - 无 Retry 按钮 (重新执行相同 prompt)
   - 无明确的 accept/reject 交互

3. **状态可见性**
   - 回合状态 (preparing/executing/review_ready) 未在 UI 显示
   - 无进度指示 (如"已调用 3/5 个工具")

4. **断线恢复**
   - 断线后重连无法恢复当前回合状态
   - 无"上次回合未完成"提示

5. **需要的 WebSocket 消息**
   ```typescript
   // 前端 → 后端
   { type: "turn.cancel", turnId }
   { type: "turn.retry", turnId }
   { type: "turn.accept", turnId }
   { type: "turn.rollback", turnId }
   
   // 后端 → 前端 (已有 turn.state,需扩展数据)
   { 
     event: "turn.state", 
     turnId, 
     state: "review_ready",
     evidence: {
       changedNodeIds: string[],
       audit: {...},
       screenshots: [{nodeId, dataUrl}],
       layoutVersion: number
     }
   }
   ```

---

## DA-006: Active Page & Context Correctness (95% ✅)

### ✅ 已实现
- 多页面支持 (`page.*` 命令)
- `activeBreakpoint` 断点管理
- 上下文注入 (`_canvas_context` 函数)
  - 裁剪过的根 outline
  - Focus 子树 (选择 + 最近变更)
  - 风格统计
- 页面切换时前端正确渲染

### ⚠️ 小问题
- Agent 上下文中缺少"当前活动页面"的明确标识
- 多页面项目中,Agent 可能编辑错误的页面 (虽然协议支持 `pageId`,但上下文未强调)

### 建议改进
```python
def _canvas_context(store: Store) -> dict:
    # 添加活动页面提示
    return {
        "activePageId": store.tree.root.children[active_idx].id,
        "activePageName": "Home",  # 明确告知模型当前在哪个页面
        ...
    }
```

---

## DA-007: Scenario Evaluation Harness (0% ❌)

### ❌ 完全缺失
1. **确定性测试场景**
   - 无 fake provider (模拟 LLM 响应)
   - 无预定义的 tool 调用序列测试

2. **场景覆盖**
   需要以下测试场景:
   - Landing page 生成
   - Dashboard 创建
   - Mobile screen 设计
   - Multi-page prototype
   - Reference image 重设计
   - Failed turn recovery
   - Plan approval flow
   - Responsive breakpoint coverage

3. **断言维度**
   - Tool 调用顺序正确性
   - Plan approval 强制执行
   - Visual evidence 完整性
   - Rollback 后版本一致性
   - User-visible 事件正确性

4. **建议实现**
   ```python
   # tests/test_design_agent_scenarios.py
   class FakeModelProvider:
       """Deterministic fake for reproducible agent tests."""
       def __init__(self, script: list[dict]):
           self.script = script  # [{text?, tool_use?}, ...]
       
       async def stream(self):
           for event in self.script:
               yield event
   
   async def test_landing_page_with_plan_approval():
       provider = FakeModelProvider([
           {"text": "我将创建一个着陆页"},
           {"tool_use": {"name": "design.plan", "input": {...}}},
           # 等待 plan.accept 消息
           {"tool_use": {"name": "node.create", "input": {...}}},
           {"tool_use": {"name": "canvas.audit", "input": {}}},
           {"tool_use": {"name": "canvas.screenshot", "input": {}}},
           {"text": "完成"}
       ])
       # 断言 plan approval 必须先发生
       # 断言最终有 audit + screenshot 证据
   ```

---

## 优先级排序建议

### P0 (阻塞核心体验)
1. **DA-005 前半部分**: Review UI + Stop/Retry 按钮
   - 用户当前无法显式接受/拒绝回合结果
   - 无法取消正在执行的生成

2. **DA-001 Plan 审批流程**
   - 前端缺少 `plan.accept` / `plan.reject` 消息处理
   - Plan 方案显示在面板,但无交互按钮

### P1 (质量保障)
3. **DA-004 Completion Gate**
   - 防止模型在无证据时结束回合
   - 确保视觉变更有截图和 audit 验证

4. **DA-002 操作日志**
   - 持久化 tool 调用历史
   - 支持回合审计和调试

### P2 (用户体验提升)
5. **DA-003 会话持久化**
   - 刷新后恢复对话历史
   - 支持多轮对话引用先前决策

6. **DA-005 证据展示**
   - 在 Review UI 展示 audit 结果
   - 显示修改的节点列表

### P3 (测试基础设施)
7. **DA-007 测试场景**
   - 确定性回归测试
   - 覆盖关键用户流程

---

## 快速启动建议 (下一步行动)

### 1. 先通 Plan 审批闭环 (2-3 天)
```typescript
// canvas/src/AgentPanel.tsx
// 添加 Plan 审批卡片
{turnState === 'awaiting_plan' && pendingPlan && (
  <div className="plan-review">
    <h3>{pendingPlan.title}</h3>
    <p>{pendingPlan.summary}</p>
    <ul>{pendingPlan.steps.map(s => <li>{s}</li>)}</ul>
    <button onClick={() => acceptPlan()}>Accept</button>
    <button onClick={() => rejectPlan()}>Reject</button>
  </div>
)}
```

```python
# server/main.py - ws_agent 添加消息处理
async def ws_agent(ws: WebSocket):
    while True:
        msg = json.loads(await ws.receive_text())
        if msg.get("type") == "plan.accept":
            # 解除 awaiting_plan 阻塞,继续执行
        elif msg.get("type") == "plan.reject":
            # 触发 _PlanRejected 异常,回滚
```

### 2. 加入 Review UI (2-3 天)
- 添加 Stop/Accept/Revert 按钮
- 在 `review_ready` 状态显示证据摘要
- 实现 `turn.accept` / `turn.rollback` 消息

### 3. 强化 Completion Gate (1-2 天)
- 在 `agent.done` 前检查必需证据
- 缺少证据时自动提示模型补充

---

## 测量指标

实现完成度可通过以下指标衡量:

| 指标 | 当前 | 目标 |
|------|------|------|
| Plan 审批流程可用 | ❌ | ✅ |
| Review UI 可交互 | ❌ | ✅ |
| 会话刷新后恢复 | ❌ | ✅ |
| 视觉回合必有证据 | 🟡 (模型自律) | ✅ (服务端强制) |
| 回合操作可审计 | ❌ | ✅ |
| 确定性测试场景覆盖 | 0/7 | 7/7 |

---

## 附录: 关键代码位置

- Turn Coordinator: `server/main.py:232-297`
- Turn 执行入口: `server/main.py:1308 run_agent_turn()`
- Turn 回滚: `src/local_framer/store.py:176 rollback_turn()`
- Agent 工具定义: `src/local_framer/tools.py`
- 前端 Agent 面板: `canvas/src/AgentPanel.tsx`
- 协议执行: `src/local_framer/protocol.py`
