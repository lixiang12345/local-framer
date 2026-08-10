// Agent 对话面板:prompt → /ws/agent → 流式文本 + 工具调用记录。
// 支持: thinking 流、activity 高亮、askUser 暂停问答。
// 插件: toolbar buttons + detail panel from plugin registry。
import React, { useCallback, useEffect, useRef, useState } from "react";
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
  const [plan, setPlan] = useState<PlanDoc | null>(null);
  const [suggestion, setSuggestion] = useState<ComponentProposal | null>(null);
  const [suggesting, setSuggesting] = useState(false);
  const [showThinking, setShowThinking] = useState(false);
  const [activePluginId, setActivePluginId] = useState<string | null>(null);
  const wsRef = useRef<WebSocket | null>(null);
  const scrollRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const thinkingAcc = useRef("");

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
        setMsgs((p) => [...p, { kind: "user", text: `📎 附带 ${refImagesRef.current.length} 张参考图` }]);
        refImagesRef.current = [];
        setRefImages([]);
      }
    } else {
      setMsgs((p) => [...p, { kind: "error", text: "agent 通道未连接 (需要后端 + LOCAL_FRAMER_API_KEY)" }]);
      setBusy(false);
    }
    setInput("");
  }, [busy]);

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
      if (d.event === "agent.text") {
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
        push({ kind: "agent", text: "🤔 " + d.question });
      } else if (d.event === "agent.done") {
        onActivity([], false);
        setActivity(null);
        setBusy(false);
      } else if (d.event === "canvas.plan_request") {
        // P2: Plan mode — 等待用户接受/拒绝方案
        setPlan(d.plan as PlanDoc);
        setBusy(true);
        setActivity({ text: "等待你确认方案…", phase: "plan" });
        push({ kind: "agent", text: `📋 方案:${(d.plan as PlanDoc)?.title ?? ""} — 请确认或拒绝。` });
      } else if (d.event === "canvas.component_suggestion") {
        setSuggestion(d.proposal as ComponentProposal);
        push({ kind: "agent", text: `💡 ${(d as { note?: string }).note ?? "检测到相似结构"}` });
      } else if (d.event === "agent.error") {
        onActivity([], false);
        setActivity(null);
        push({ kind: "error", text: d.text });
        setBusy(false);
      }
      // Forward all agent events to plugins
      for (const plugin of getPlugins()) {
        try { plugin.onAgentEvent?.(d as any); } catch { /* plugin shouldn't break the panel */ }
      }
    };
    ws.onclose = () => { if (!busy) setBusy(false); };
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
        <div style={{
          padding: "3px 12px", fontSize: 11, color: "#93c5fd", background: "rgba(59,130,246,0.08)",
          display: "flex", alignItems: "center", gap: 6, borderBottom: "1px solid var(--panel-border)",
        }}>
          <span style={{ width: 6, height: 6, borderRadius: "50%", background: "#60a5fa", animation: "lf-pulse 1s infinite", display: "inline-block" }} />
          <span style={{ minWidth: 0, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
            {activity?.text || (askUser ? "等待你的回复…" : "正在准备设计上下文…")}
          </span>
        </div>
      )}

      {/* Ask-user overlay */}
      {askUser && (
        <div style={{ padding: "8px 12px", borderBottom: "1px solid var(--panel-border)", background: "rgba(168,85,247,0.08)" }}>
          <div style={{ fontSize: 12, color: "var(--text)", marginBottom: 6, fontWeight: 500 }}>{askUser.question}</div>
          <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
            {askUser.options.map((opt) => (
              <button key={opt} className="tool-btn" style={{ fontSize: 11, padding: "3px 10px" }}
                onClick={() => answerUser(opt)}>{opt}</button>
            ))}
            {!askUser.options.length && (
              <div style={{ display: "flex", gap: 6, width: "100%" }}>
                <textarea id="askUserInput" rows={1} placeholder="输入你的回答…"
                  style={{ flex: 1, fontSize: 12, padding: "4px 8px", background: "#18181b", color: "var(--text)", border: "1px solid var(--panel-border)", borderRadius: 6, resize: "none" }} />
                <button className="tool-btn" style={{ fontSize: 11 }}
                  onClick={() => { const el = document.getElementById("askUserInput") as HTMLTextAreaElement; if (el?.value.trim()) answerUser(el.value.trim()); }}>回复</button>
              </div>
            )}
          </div>
        </div>
      )}

      {/* Plan-mode 卡片: 方案待确认 */}
      {plan && (
        <div style={{ padding: "10px 12px", borderBottom: "1px solid var(--panel-border)", background: "rgba(96,165,250,0.07)" }}>
          <div style={{ fontSize: 12, fontWeight: 600, color: "var(--text)", marginBottom: 4 }}>📋 {plan.title || "改动方案"}</div>
          {plan.summary && <div style={{ fontSize: 11, color: "var(--text-dim)", marginBottom: 6 }}>{plan.summary}</div>}
          {plan.steps.length > 0 && (
            <ol style={{ margin: "0 0 8px", paddingLeft: 18, fontSize: 11, color: "var(--text-dim)", display: "flex", flexDirection: "column", gap: 2 }}>
              {plan.steps.map((s, i) => <li key={i}>{s.description}</li>)}
            </ol>
          )}
          <div style={{ display: "flex", gap: 6 }}>
            <button className="tool-btn" style={{ fontSize: 11, padding: "4px 12px", background: "#3b82f6", color: "#fff", border: "none" }} onClick={() => decidePlan(true)}>✓ 接受并继续</button>
            <button className="tool-btn" style={{ fontSize: 11, padding: "4px 12px" }} onClick={() => decidePlan(false)}>✕ 拒绝</button>
          </div>
        </div>
      )}

      {/* 组件化建议卡片 */}
      {suggestion && (
        <div style={{ padding: "10px 12px", borderBottom: "1px solid var(--panel-border)", background: "rgba(34,197,94,0.07)" }}>
          <div style={{ fontSize: 12, fontWeight: 600, color: "var(--text)", marginBottom: 4 }}>💡 检测到 {suggestion.memberCount} 个相似元素</div>
          <div style={{ fontSize: 11, color: "var(--text-dim)", marginBottom: 8 }}>{suggestion.notes ?? `结构相同的 ${suggestion.type} 节点,可合并为组件。`}</div>
          <button className="tool-btn" disabled={suggesting} style={{ fontSize: 11, padding: "4px 12px", background: "#16a34a", color: "#fff", border: "none" }} onClick={applySuggestion}>
            {suggesting ? "转换中…" : `转为组件「${suggestion.suggestedName}」`}
          </button>
        </div>
      )}

      <div style={fill ? { flex: 1, minHeight: 0, display: "flex", flexDirection: "column" } : { height: 200, display: "flex", flexDirection: "column" }}>
        <div style={{ padding: "8px 12px 0", fontSize: 11, fontWeight: 600, color: "var(--text-dim)", textTransform: "uppercase", letterSpacing: "0.05em", display: "flex", justifyContent: "space-between", alignItems: "center" }}>
          <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
            <span>Design Agent</span>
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
          {busy && <span style={{ color: "#60a5fa", fontSize: 10, textTransform: "none", letterSpacing: 0 }}>
            {activity?.round ? `第 ${activity.round} 轮` : "准备中"}
          </span>}
        </div>
        <div ref={scrollRef} style={{ flex: 1, overflowY: "auto", padding: "4px 12px", display: "flex", flexDirection: "column", gap: 4 }}>
          {visibleMsgs.map((m, i) => (
            <div key={i} style={{
              fontSize: 12, lineHeight: 1.45, padding: m.kind === "activity" ? "2px 0" : "5px 9px", borderRadius: 7,
              maxWidth: "92%", alignSelf: m.kind === "user" ? "flex-end" : "flex-start",
              background: m.kind === "user" ? "var(--accent)" :
                          m.kind === "thinking" ? "transparent" :
                          m.kind === "activity" ? "transparent" :
                          "#2a2a30",
              color: m.kind === "user" ? "#fff" :
                     m.kind === "thinking" ? "#71717a" :
                     m.kind === "error" ? "#f87171" : "var(--text)",
              whiteSpace: "pre-wrap",
              fontStyle: m.kind === "thinking" ? "italic" : undefined,
              borderLeft: m.kind === "thinking" ? "2px solid #3f3f46" : undefined,
              paddingLeft: m.kind === "thinking" ? 7 : undefined,
            }}>
              {m.kind === "tool" && (
                <span style={{ fontFamily: "ui-monospace, monospace", fontSize: 11, color: "#93c5fd", display: "block", marginBottom: 1 }}>
                  ⚙ {m.method} {m.text}
                </span>
              )}
              {m.text}
            </div>
          ))}
        </div>

        {/* Thinking toggle */}
        <div style={{ padding: "0 12px 4px", display: "flex", gap: 8, alignItems: "center" }}>
          <label style={{ fontSize: 10, color: "#71717a", display: "flex", alignItems: "center", gap: 4, cursor: "pointer", userSelect: "none" }}>
            <input type="checkbox" checked={showThinking} onChange={() => setShowThinking(v => !v)}
              style={{ width: 12, height: 12, accentColor: "#6E56CF" }} />
            显示思考过程
          </label>
        </div>

        <div style={{ padding: "0 12px 8px", display: "flex", gap: 6, flexWrap: "wrap" }}>
          {SUGGESTIONS.map((s) => (
            <button key={s} className="tool-btn" style={{ fontSize: 11 }} disabled={busy} onClick={() => send(s)}>
              {s}
            </button>
          ))}
        </div>
        <div style={{ padding: "0 12px 10px", display: "flex", gap: 8, alignItems: "flex-end" }}>
          {refImages.length > 0 && (
            <div style={{ display: "flex", gap: 4, alignItems: "center", flexWrap: "wrap", width: "100%", marginBottom: -2 }}>
              {refImages.map((src, i) => (
                <span key={i} style={{ position: "relative", display: "inline-flex" }}>
                  <img src={src} alt={`参考图 ${i + 1}`} style={{ width: 44, height: 44, objectFit: "cover", borderRadius: 6, border: "1px solid var(--panel-border)" }} />
                  <button onClick={() => {
                    refImagesRef.current = refImagesRef.current.filter((_, idx) => idx !== i);
                    setRefImages([...refImagesRef.current]);
                  }} style={{ position: "absolute", top: -6, right: -6, width: 16, height: 16, borderRadius: "50%", background: "#3f3f46", color: "#fff", border: "none", fontSize: 10, lineHeight: "16px", cursor: "pointer" }}>×</button>
                </span>
              ))}
            </div>
          )}
          <textarea
            ref={inputRef}
            rows={1}
            value={input}
            placeholder="描述你想生成的设计…"
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(input); }
            }}
            style={{
              flex: 1, background: "#18181b", color: "var(--text)", border: "1px solid var(--panel-border)",
              borderRadius: 8, padding: "8px 12px", fontSize: 13, resize: "none", outline: "none",
            }}
          />
          <button className="tool-btn" title="附加参考图 (最多 4 张)" disabled={busy || refImages.length >= 4}
            onClick={() => fileInputRef.current?.click()} style={{ alignSelf: "flex-end" }}>
            📎
          </button>
          <input ref={fileInputRef} type="file" accept="image/*" multiple hidden
            onChange={(e) => { void attachImages(e.target.files); e.target.value = ""; }} />
          <button className="tool-btn" onClick={() => send(input)} disabled={busy || !input.trim()}
            style={{ alignSelf: "flex-end" }}>
            发送
          </button>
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
