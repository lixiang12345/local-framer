// Agent 对话面板:prompt → /ws/agent → 流式文本 + 工具调用记录。
// 支持: thinking 流、activity 高亮、askUser 暂停问答。
// 插件: toolbar buttons + detail panel from plugin registry。
import React, { useCallback, useEffect, useRef, useState } from "react";
import { IconAttach, IconBulb, IconCheck, IconPlan, IconRetry, IconRevert, IconSend, IconStop, IconTool } from "./Icons";
import { getPlugins } from "./plugins";

// ⑬ 参考图多模态: 把图片降采样为 JPEG dataURL, 控制体积上限
async function downscaleImage(file: File, maxEdge: number, quality: number): Promise<string> {
  const bitmap = await createImageBitmap(file);
  const scale = Math.min(1, maxEdge / Math.max(bitmap.width, bitmap.height));
  const canvas = document.createElement("canvas");
  canvas.width = Math.max(1, Math.round(bitmap.width * scale));
  canvas.height = Math.max(1, Math.round(bitmap.height * scale));
  const ctx = canvas.getContext("2d");
  if (!ctx) throw new Error("no ctx");
  ctx.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
  bitmap.close();
  return canvas.toDataURL("image/jpeg", quality);
}

interface Msg {
  kind: "user" | "agent" | "tool" | "error" | "thinking" | "activity";
  text: string;
  method?: string;
  collapsed?: boolean;
}
interface AskUser { question: string; options: string[]; }
interface AgentActivity { text: string; round?: number; phase?: string; }

interface AgentReview {
  turnId: string;
  version: number;
  baselineVersion?: number | null;
  changedNodeIds?: string[];
  evidence?: {
    audit?: { errors?: number; status?: string } | null;
    layout?: { stale?: boolean; nodeCount?: number } | null;
    screenshots?: number;
  };
  gate?: { passed?: boolean; failures?: string[] };
}

interface SessionTurn {
  id: string;
  state: string;
  prompt?: string;
  review?: AgentReview | null;
}

interface AgentSession {
  messages?: Array<{ role: "user" | "assistant"; text: string }>;
  turns?: SessionTurn[];
  lastReview?: AgentReview | null;
}

const SUGGESTIONS = [
  "把主色换成深蓝,重排 hero 区域",
  "插入一张卡片组件到按钮下方",
  "改造成深色主题的定价页",
  "撤销最后一步操作",
];

interface PlanDoc {
  title: string;
  summary: string;
  steps: Array<{ description: string; method?: string | null; params?: Record<string, unknown> | null }>;
}

interface ComponentProposal {
  nodeIds: string[];
  parentId: string;
  indices: number[];
  type: string;
  memberCount: number;
  suggestedName: string;
  notes?: string;
}

export function AgentPanel({ onActivity, fill, onApplySuggestion }: {
  onActivity: (nodeIds: string[], active: boolean) => void;
  /** 填满父容器(用于右侧面板 Tab);默认底部固定高度条 */
  fill?: boolean;
  /** P2: 把相似节点组转为可复用组件 */
  onApplySuggestion?: (proposal: ComponentProposal) => Promise<void> | void;
}) {
  const [msgs, setMsgs] = useState<Msg[]>([
    { kind: "agent", text: "我是设计 agent,能直接在你的画布上创建和修改设计。描述你要的页面,或者直接说「改哪里、改成什么样」。" },
  ]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [askUser, setAskUser] = useState<AskUser | null>(null);
  const [activity, setActivity] = useState<AgentActivity | null>(null);
  const [activeTurnId, setActiveTurnId] = useState<string | null>(null);
  const [review, setReview] = useState<AgentReview | null>(null);
  const [retryTurnId, setRetryTurnId] = useState<string | null>(null);
  const [plan, setPlan] = useState<PlanDoc | null>(null);
  const [suggestion, setSuggestion] = useState<ComponentProposal | null>(null);
  const [suggesting, setSuggesting] = useState(false);
  const [showThinking, setShowThinking] = useState(false);
  const [activePluginId, setActivePluginId] = useState<string | null>(null);
  const wsRef = useRef<WebSocket | null>(null);
  const scrollRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const thinkingAcc = useRef("");
  const sessionHydratedRef = useRef(false);

  const push = useCallback((m: Msg) => {
    setMsgs((prev) => {
      if (m.kind === "agent" || m.kind === "thinking") {
        const last = prev[prev.length - 1];
        if (last && last.kind === m.kind && !last.method) {
          return [...prev.slice(0, -1), { ...last, text: last.text + m.text }];
        }
      }
      return [...prev, m];
    });
  }, []);

  const send = useCallback((text: string) => {
    const t = text.trim();
    if (!t || busy) return;
    setMsgs((p) => [...p, { kind: "user", text: t }]);
    setAskUser(null);
    setReview(null);
    setRetryTurnId(null);
    setBusy(true);
    setActivity({ text: "正在准备设计上下文…", phase: "prepare" });
    thinkingAcc.current = "";
    if (wsRef.current?.readyState === WebSocket.OPEN) {
      const payload: Record<string, unknown> = { type: "prompt", text: t };
      if (refImagesRef.current.length > 0) {
        payload.images = [...refImagesRef.current];
      }
      wsRef.current.send(JSON.stringify(payload));
      if (refImagesRef.current.length > 0) {
        setMsgs((p) => [...p, { kind: "user", text: `已附带 ${refImagesRef.current.length} 张参考图` }]);
        refImagesRef.current = [];
        setRefImages([]);
      }
    } else {
      setMsgs((p) => [...p, { kind: "error", text: "agent 通道未连接 (需要后端 + LOCAL_FRAMER_API_KEY)" }]);
      setBusy(false);
    }
    setInput("");
  }, [busy]);

  const sendControl = useCallback((payload: Record<string, unknown>) => {
    if (wsRef.current?.readyState !== WebSocket.OPEN) {
      push({ kind: "error", text: "agent 通道已断开，请刷新后重试" });
      return false;
    }
    wsRef.current.send(JSON.stringify(payload));
    return true;
  }, [push]);

  const stopTurn = useCallback(() => {
    if (!activeTurnId || !sendControl({ type: "turn.cancel", turnId: activeTurnId })) return;
    setActivity({ text: "正在停止并恢复本轮修改…", phase: "cancel" });
  }, [activeTurnId, sendControl]);

  const reviewTurn = useCallback((decision: "accept" | "revert") => {
    if (!review || !sendControl({ type: "turn.review", turnId: review.turnId, decision })) return;
    setActivity({ text: decision === "accept" ? "正在接受本轮修改…" : "正在恢复本轮开始前的画布…", phase: "review" });
  }, [review, sendControl]);

  const retryTurn = useCallback(() => {
    if (!retryTurnId || !sendControl({ type: "turn.retry", turnId: retryTurnId })) return;
    setBusy(true);
    setRetryTurnId(null);
    setReview(null);
    setActivity({ text: "正在重试上一轮…", phase: "retry" });
  }, [retryTurnId, sendControl]);

  // ---- P2: Plan mode 决策 ----------------
  const decidePlan = useCallback((accept: boolean) => {
    if (!plan) return;
    setPlan(null);
    if (wsRef.current?.readyState === WebSocket.OPEN) {
      setBusy(true);
      setActivity({ text: accept ? "方案已接受,继续执行…" : "方案被拒绝…", phase: "plan" });
      wsRef.current.send(JSON.stringify({ type: "plan", decision: accept ? "accept" : "reject" }));
      if (!accept) setBusy(false);
    } else {
      push({ kind: "error", text: "agent 通道已断开,无法确认方案" });
      setBusy(false);
    }
  }, [plan, push]);

  // ---- P2: 组件化建议 ----------------
  const applySuggestion = useCallback(async () => {
    if (!suggestion || suggesting) return;
    setSuggesting(true);
    try {
      await onApplySuggestion?.(suggestion);
      push({ kind: "agent", text: `已将 ${suggestion.memberCount} 个相似元素合并为组件「${suggestion.suggestedName}」,画布中其他同类元素已替换为组件实例。` });
    } catch {
      push({ kind: "error", text: "组件化失败,请重试或手动处理。" });
    } finally {
      setSuggestion(null);
      setSuggesting(false);
    }
  }, [onApplySuggestion, push, suggesting, suggestion]);

  const [refImages, setRefImages] = useState<string[]>([]);
  const refImagesRef = useRef<string[]>([]);
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  // ⑬ 参考图: 读取 → canvas 降采样 → JPEG dataURL (≤1536px, 上限 4 张)
  const attachImages = useCallback(async (files: FileList | null) => {
    if (!files?.length) return;
    const added: string[] = [];
    for (const file of Array.from(files).slice(0, 4 - refImagesRef.current.length)) {
      if (!file.type.startsWith("image/")) continue;
      try {
        added.push(await downscaleImage(file, 1536, 0.85));
      } catch { /* 忽略无法解码的图片 */ }
    }
    if (added.length) {
      refImagesRef.current = [...refImagesRef.current, ...added];
      setRefImages([...refImagesRef.current]);
    }
  }, []);

  const answerUser = useCallback((answer: string) => {
    // busy 在 askUser 事件到达时已被置 false — 只要求 askUser 存在即可发送
    if (!askUser) return;
    setAskUser(null);
    setMsgs((p) => [...p, { kind: "user", text: answer }]);
    if (wsRef.current?.readyState === WebSocket.OPEN) {
      setBusy(true);
      setActivity({ text: "正在处理你的回复…", phase: "input" });
      wsRef.current.send(JSON.stringify({ type: "answer", text: answer }));
    } else {
      setMsgs((p) => [...p, { kind: "error", text: "agent 通道已断开，请刷新后重试" }]);
    }
  }, [askUser]);

  useEffect(() => {
    const proto = location.protocol === "https:" ? "wss" : "ws";
    const ws = new WebSocket(`${proto}://${location.host}/ws/agent`);
    wsRef.current = ws;
    ws.onmessage = (ev) => {
      const d = JSON.parse(ev.data);
      if (d.event === "agent.session") {
        const session = d.session as AgentSession | undefined;
        if (session && !sessionHydratedRef.current) {
          const restored: Msg[] = (session.messages || []).map((message) => ({
            kind: message.role === "user" ? "user" : "agent",
            text: message.text,
          }));
          if (restored.length) setMsgs((previous) => [previous[0], ...restored]);
          const restoredReview = session.lastReview || null;
          if (restoredReview) setReview(restoredReview);
          const pending = (session.turns || []).slice().reverse().find((turn) =>
            ["review_ready", "failed", "rolled_back", "rejected", "cancelled"].includes(turn.state)
          );
          if (pending?.state === "review_ready" && pending.review) setReview(pending.review);
          if (pending && ["failed", "rolled_back", "rejected", "cancelled"].includes(pending.state)) {
            setRetryTurnId(pending.id);
          }
          sessionHydratedRef.current = true;
        }
      } else if (d.event === "turn.state") {
        setActiveTurnId(typeof d.turnId === "string" ? d.turnId : null);
        if (["preparing", "executing", "awaiting_plan"].includes(d.state)) setBusy(true);
        if (d.state === "review_ready" && d.review) setReview(d.review as AgentReview);
      } else if (d.event === "agent.text") {
        // End thinking block when text starts flowing
        if (thinkingAcc.current) { thinkingAcc.current = ""; }
        push({ kind: "agent", text: d.text });
      } else if (d.event === "agent.thinking") {
        thinkingAcc.current += d.text;
        push({ kind: "thinking", text: d.text, collapsed: true });
      } else if (d.event === "agent.activity") {
        // Show what agent is doing in the activity bar, highlight nodes
        push({ kind: "activity", text: d.hint || d.method, method: d.method });
        setActivity({ text: d.hint || d.method, round: d.round, phase: d.phase });
        onActivity(d.nodeIds || [], true);
      } else if (d.event === "agent.tool") {
        // Clear activity highlight
        onActivity([], false);
        setActivity({ text: "正在同步画布并检查结果…", round: d.round, phase: "sync" });
        push({ kind: "tool", method: d.method, text: shortToolText(d) });
      } else if (d.event === "agent.toolError") {
        onActivity([], false);
        setActivity({ text: "工具参数失败，Agent 正在修正…", round: d.round, phase: "tool" });
        push({ kind: "error", method: d.method, text: `${d.method}: ${d.message}` });
      } else if (d.event === "agent.askUser") {
        // Pause — agent needs human input
        onActivity([], false);
        setAskUser({ question: d.question, options: d.options || [] });
        setActivity({ text: "等待你的回复…", phase: "input" });
        setBusy(false);
        push({ kind: "agent", text: d.question });
      } else if (d.event === "agent.done") {
        onActivity([], false);
        setActivity(null);
        setBusy(false);
        setActiveTurnId(null);
        if (d.review) setReview(d.review as AgentReview);
        // DA-004: 门禁没通过的回合改动仍在画布上,必须让人看见待复核项,
        // 否则服务端拦下的问题会被静默吞掉。
        if (d.reviewRequired) {
          const review = d.review as { gate?: { failures?: string[] } } | undefined;
          const failures = review?.gate?.failures ?? [];
          push({
            kind: "error",
            text: "完成门禁未通过,本回合需人工复核:\n"
              + failures.map((f) => `• ${f}`).join("\n"),
          });
        }
      } else if (d.event === "canvas.plan_request") {
        // P2: Plan mode — 等待用户接受/拒绝方案
        setPlan(d.plan as PlanDoc);
        setBusy(true);
        setActivity({ text: "等待你确认方案…", phase: "plan" });
        push({ kind: "agent", text: `方案已就绪:${(d.plan as PlanDoc)?.title ?? ""} — 请在上方确认或拒绝。` });
      } else if (d.event === "canvas.component_suggestion") {
        setSuggestion(d.proposal as ComponentProposal);
        push({ kind: "agent", text: (d as { note?: string }).note ?? "检测到相似结构" });
      } else if (d.event === "agent.error") {
        onActivity([], false);
        setActivity(null);
        push({ kind: "error", text: d.text });
        setBusy(false);
        setActiveTurnId(null);
        if (typeof d.turnId === "string") setRetryTurnId(d.turnId);
      } else if (d.event === "turn.cancelled") {
        onActivity([], false);
        setBusy(false);
        setActiveTurnId(null);
        setRetryTurnId(typeof d.turnId === "string" ? d.turnId : null);
        setActivity(null);
        push({ kind: "error", text: "本轮已停止,画布已恢复到生成前状态。" });
      } else if (d.event === "turn.reviewed") {
        setActivity(null);
        setBusy(false);
        if (d.decision === "revert") {
          setReview(null);
          push({ kind: "agent", text: "本轮修改已回退,画布恢复到回合开始前。" });
        } else {
          setReview((current) => current ? { ...current } : null);
          push({ kind: "agent", text: "本轮修改已接受。" });
        }
      } else if (d.event === "turn.retrying") {
        setBusy(true);
        setActiveTurnId(null);
        setActivity({ text: "正在重试上一轮…", phase: "retry" });
      } else if (d.event === "agent.controlError") {
        setActivity(null);
        push({ kind: "error", text: d.text || "操作未完成" });
      }
      // Forward all agent events to plugins
      for (const plugin of getPlugins()) {
        try { plugin.onAgentEvent?.(d as any); } catch { /* plugin shouldn't break the panel */ }
      }
    };
    ws.onclose = () => { setBusy(false); setActiveTurnId(null); };
    return () => ws.close();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    scrollRef.current?.scrollTo({ top: scrollRef.current.scrollHeight, behavior: "smooth" });
  }, [msgs, busy, askUser]);

  const visibleMsgs = msgs.filter(m => m.kind !== "activity" && (m.kind !== "thinking" || showThinking));
  const plugins = getPlugins();
  const activePlugin = activePluginId ? plugins.find(p => p.id === activePluginId) : null;

  return (
    <div style={{
      borderTop: fill ? "none" : "1px solid var(--panel-border)",
      display: "flex", flexDirection: "column", flexShrink: 0,
      ...(fill ? { flex: 1, minHeight: 0 } : {}),
    }}>
      {/* Activity indicator bar — shows what agent is currently doing */}
      {(busy || askUser) && (
        <div className="activity-bar">
          <span className="pulse" />
          <span className="what">
            {activity?.text || (askUser ? "等待你的回复…" : "正在准备设计上下文…")}
          </span>
        </div>
      )}

      {/* Ask-user overlay */}
      {askUser && (
        <div className="agent-card" style={{ borderColor: "rgba(110,86,207,0.4)" }}>
          <div className="head">{askUser.question}</div>
          <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
            {askUser.options.map((opt) => (
              <button key={opt} className="chip" onClick={() => answerUser(opt)}>{opt}</button>
            ))}
            {!askUser.options.length && (
              <div style={{ display: "flex", gap: 6, width: "100%" }}>
                <textarea id="askUserInput" rows={1} placeholder="输入你的回答…"
                  style={{ flex: 1, fontSize: 12, padding: "5px 8px", background: "var(--panel)", color: "var(--text)", border: "1px solid var(--panel-border)", borderRadius: "var(--r-sm)", resize: "none", fontFamily: "inherit" }} />
                <button className="tool-btn primary"
                  onClick={() => { const el = document.getElementById("askUserInput") as HTMLTextAreaElement; if (el?.value.trim()) answerUser(el.value.trim()); }}>回复</button>
              </div>
            )}
          </div>
        </div>
      )}

      {/* Plan-mode 卡片: 方案待确认 */}
      {plan && (
        <div className="agent-card">
          <div className="head"><IconPlan /> {plan.title || "改动方案"}</div>
          {plan.summary && <div className="sub">{plan.summary}</div>}
          {plan.steps.length > 0 && (
            <ol>{plan.steps.map((s, i) => <li key={i}>{s.description}</li>)}</ol>
          )}
          <div className="actions">
            <button className="tool-btn primary" onClick={() => decidePlan(true)}>接受并继续</button>
            <button className="tool-btn" onClick={() => decidePlan(false)}>拒绝</button>
          </div>
        </div>
      )}

      {/* 组件化建议卡片 */}
      {suggestion && (
        <div className="agent-card">
          <div className="head"><IconBulb /> 检测到 {suggestion.memberCount} 个相似元素</div>
          <div className="sub">{suggestion.notes ?? `结构相同的 ${suggestion.type} 节点,可合并为组件。`}</div>
          <div className="actions">
            <button className="tool-btn primary" disabled={suggesting} onClick={applySuggestion}>
              {suggesting ? "转换中…" : `转为组件「${suggestion.suggestedName}」`}
            </button>
          </div>
        </div>
      )}

      {review && (
        <div className="agent-card review-card">
          <div className="head"><IconCheck /> 本轮修改待审阅</div>
          <div className="sub">
            v{review.version} · {review.changedNodeIds?.length || 0} 个节点 ·
            {review.gate?.passed ? " 视觉证据通过" : " 需要人工复核"}
          </div>
          {review.gate?.failures?.length ? (
            <ul className="review-failures">
              {review.gate.failures.slice(0, 4).map((failure) => <li key={failure}>{failure}</li>)}
            </ul>
          ) : null}
          <div className="actions">
            <button className="tool-btn primary" onClick={() => reviewTurn("accept")}>
              <IconCheck /> 接受修改
            </button>
            <button className="tool-btn danger" onClick={() => reviewTurn("revert")}>
              <IconRevert /> 回退本轮
            </button>
          </div>
        </div>
      )}

      <div style={fill ? { flex: 1, minHeight: 0, display: "flex", flexDirection: "column" } : { height: 200, display: "flex", flexDirection: "column" }}>
        <div className="agent-head">
          <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
            <span className="title">Design Agent</span>
            {/* Plugin toolbar buttons */}
            {plugins.filter(p => p.renderToolbarButton).map(p => (
              <span key={p.id}>
                {p.renderToolbarButton!({
                  active: activePluginId === p.id,
                  onClick: () => setActivePluginId(activePluginId === p.id ? null : p.id),
                })}
              </span>
            ))}
          </div>
          <div className="agent-head-actions">
            {busy && <span className="round">{activity?.round ? `第 ${activity.round} 轮` : "准备中"}</span>}
            {busy && activeTurnId && (
              <button className="tool-btn danger compact" onClick={stopTurn} title="停止当前回合">
                <IconStop /> 停止
              </button>
            )}
            {!busy && retryTurnId && (
              <button className="tool-btn compact" onClick={retryTurn} title="重试上一回合">
                <IconRetry /> 重试
              </button>
            )}
          </div>
        </div>
        <div ref={scrollRef} className="chat-scroll">
          {visibleMsgs.map((m, i) => (
            m.kind === "tool" ? (
              <div key={i} className="chat-msg tool">
                <IconTool />
                <span><span className="m">{m.method}</span> {m.text}</span>
              </div>
            ) : (
              <div key={i} className={"chat-msg " + m.kind}>{m.text}</div>
            )
          ))}
        </div>

        {/* Thinking toggle */}
        <div style={{ padding: "2px 12px 6px" }}>
          <label className="lf-check">
            <input type="checkbox" checked={showThinking} onChange={() => setShowThinking(v => !v)} />
            显示思考过程
          </label>
        </div>

        {/* 空对话时才给提示词入口 — 聊起来之后它们只是噪音 */}
        {visibleMsgs.length <= 1 && (
          <div className="chip-row">
            {SUGGESTIONS.map((s) => (
              <button key={s} className="chip" disabled={busy} onClick={() => send(s)}>{s}</button>
            ))}
          </div>
        )}

        <div className="composer">
          {refImages.length > 0 && (
            <div className="ref-thumbs">
              {refImages.map((src, i) => (
                <span key={i} className="ref-thumb">
                  <img src={src} alt={`参考图 ${i + 1}`} />
                  <button title="移除参考图" onClick={() => {
                    refImagesRef.current = refImagesRef.current.filter((_, idx) => idx !== i);
                    setRefImages([...refImagesRef.current]);
                  }}>×</button>
                </span>
              ))}
            </div>
          )}
          <textarea
            ref={inputRef}
            rows={2}
            value={input}
            placeholder="描述你想生成的设计…"
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(input); }
            }}
          />
          <div className="composer-actions">
            <button className="icon-btn" title="附加参考图 (最多 4 张)" disabled={busy || refImages.length >= 4}
              onClick={() => fileInputRef.current?.click()}>
              <IconAttach />
            </button>
            <input ref={fileInputRef} type="file" accept="image/*" multiple hidden
              onChange={(e) => { void attachImages(e.target.files); e.target.value = ""; }} />
            <button className="send" onClick={() => send(input)} disabled={busy || !input.trim()}>
              <IconSend /> 发送
            </button>
          </div>
        </div>
        {/* Active plugin detail panel */}
        {activePlugin?.renderDetailPanel && (
          activePlugin.renderDetailPanel({ onClose: () => setActivePluginId(null) })
        )}
      </div>
    </div>
  );
}

function shortToolText(d: Record<string, unknown>): string {
  const p = d.params as Record<string, unknown> | undefined;
  if (!p) return "";
  if (d.method === "node.create") return `类型=${p.type} name=${(p.props as Record<string, unknown>)?.name ?? ""}`;
  if (d.method === "node.update") return `nodeId=${p.nodeId}`;
  if (d.method === "node.delete") return `nodeId=${p.nodeId}`;
  if (d.method === "component.insert") return `组件=${p.componentId}`;
  if (d.method === "icon.insert") return `图标=${p.iconName}`;
  if (d.method === "history.undo") return "";
  return JSON.stringify(p).slice(0, 60);
}
