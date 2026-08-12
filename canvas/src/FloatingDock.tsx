import React, { useCallback, useEffect, useRef, useState } from "react";
import { IconAttach, IconSend, IconPlan, IconStop } from "./Icons";

interface FloatingDockProps {
  onSendPrompt: (prompt: string, images?: string[]) => void;
  busy: boolean;
  activityHint?: string | null;
  onCancelTurn?: () => void;
}

const SUGGESTIONS = [
  "创建 Hero 分割版块并换成陶土点缀色",
  "插入 Bento Grid 特性展示区域",
  "应用黑夜暗色主题与 8px 圆角",
  "优化导航栏与页脚结构",
];

export function FloatingDock({
  onSendPrompt,
  busy,
  activityHint,
  onCancelTurn,
}: FloatingDockProps) {
  const [prompt, setPrompt] = useState("");
  const [expanded, setExpanded] = useState(false);
  const [images, setImages] = useState<string[]>([]);
  const inputRef = useRef<HTMLInputElement>(null);

  // ⌘K 全局唤醒焦点
  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        inputRef.current?.focus();
        setExpanded(true);
      }
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, []);

  const handleSubmit = useCallback((e?: React.FormEvent) => {
    e?.preventDefault();
    const text = prompt.trim();
    if (!text || busy) return;
    onSendPrompt(text, images);
    setPrompt("");
    setImages([]);
  }, [prompt, busy, images, onSendPrompt]);

  return (
    <div
      style={{
        position: "fixed",
        bottom: 24,
        left: "50%",
        transform: "translateX(-50%)",
        zIndex: 1000,
        display: "flex",
        flexDirection: "column",
        alignItems: "center",
        gap: 8,
        width: "min(680px, 92vw)",
        fontFamily: "-apple-system, BlinkMacSystemFont, 'SF Pro Display', sans-serif",
      }}
    >
      {/* Activity / Status Indicator Tag */}
      {(busy || activityHint) && (
        <div
          style={{
            display: "flex",
            alignItems: "center",
            gap: 8,
            padding: "6px 14px",
            borderRadius: 16,
            background: "rgba(23, 25, 24, 0.88)",
            backdropFilter: "blur(12px)",
            WebkitBackdropFilter: "blur(12px)",
            border: "1px solid rgba(255, 255, 255, 0.12)",
            color: "#F3F4F1",
            fontSize: 12,
            fontWeight: 500,
            boxShadow: "0 8px 32px rgba(0, 0, 0, 0.3)",
          }}
        >
          <span
            style={{
              width: 8,
              height: 8,
              borderRadius: "50%",
              background: busy ? "#FFFFFF" : "#71717A",
              boxShadow: busy ? "0 0 10px rgba(255,255,255,0.6)" : "none",
              animation: busy ? "pulse 1.2s infinite" : "none",
            }}
          />
          <span>{activityHint || (busy ? "Agent 正在实时设计推演..." : "Agent 就绪")}</span>
          {busy && onCancelTurn && (
            <button
              onClick={onCancelTurn}
              style={{
                background: "transparent",
                border: "none",
                color: "#9CA3AF",
                cursor: "pointer",
                padding: "2px 4px",
                display: "flex",
                alignItems: "center",
              }}
              title="取消生成"
            >
              <IconStop size={12} />
            </button>
          )}
        </div>
      )}

      {/* Main Glassmorphism Command Palette Bar */}
      <form
        onSubmit={handleSubmit}
        style={{
          width: "100%",
          display: "flex",
          alignItems: "center",
          gap: 10,
          padding: "8px 12px 8px 18px",
          borderRadius: 28,
          background: "rgba(23, 25, 24, 0.92)",
          backdropFilter: "blur(20px)",
          WebkitBackdropFilter: "blur(20px)",
          border: "1px solid rgba(255, 255, 255, 0.15)",
          boxShadow: "0 16px 40px rgba(0, 0, 0, 0.4), inset 0 1px 0 rgba(255, 255, 255, 0.1)",
          transition: "all 0.25s cubic-bezier(0.16, 1, 0.3, 1)",
        }}
      >
        <span
          style={{
            fontSize: 14,
            fontWeight: 700,
            color: "#FFFFFF",
            letterSpacing: "-0.02em",
            userSelect: "none",
          }}
        >
          ❖
        </span>

        <input
          ref={inputRef}
          type="text"
          value={prompt}
          onChange={(e) => setPrompt(e.target.value)}
          onFocus={() => setExpanded(true)}
          placeholder="描述你想修改或生成的界面 (按 ⌘K 唤醒)..."
          disabled={busy}
          style={{
            flex: 1,
            background: "transparent",
            border: "none",
            outline: "none",
            color: "#FFFFFF",
            fontSize: 14,
            fontWeight: 450,
          }}
        />

        <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
          <kbd
            style={{
              padding: "2px 6px",
              borderRadius: 6,
              background: "rgba(255, 255, 255, 0.08)",
              border: "1px solid rgba(255, 255, 255, 0.1)",
              color: "#9CA3AF",
              fontSize: 11,
              fontFamily: "inherit",
            }}
          >
            ⌘K
          </kbd>

          <button
            type="submit"
            disabled={!prompt.trim() || busy}
            style={{
              width: 34,
              height: 34,
              borderRadius: "50%",
              background: prompt.trim() && !busy ? "#E56555" : "rgba(255, 255, 255, 0.1)",
              border: "none",
              color: "#FFFFFF",
              display: "flex",
              alignItems: "center",
              justifyContent: "center",
              cursor: prompt.trim() && !busy ? "pointer" : "default",
              transition: "background 0.2s ease",
            }}
          >
            <IconSend size={14} />
          </button>
        </div>
      </form>

      {/* Suggested Quick Prompts */}
      {expanded && !busy && (
        <div
          style={{
            display: "flex",
            flexWrap: "wrap",
            gap: 6,
            justifyContent: "center",
            padding: "4px 8px",
          }}
        >
          {SUGGESTIONS.map((sug, i) => (
            <button
              key={i}
              onClick={() => {
                onSendPrompt(sug);
                setExpanded(false);
              }}
              style={{
                padding: "5px 12px",
                borderRadius: 14,
                background: "rgba(23, 25, 24, 0.75)",
                backdropFilter: "blur(10px)",
                border: "1px solid rgba(255, 255, 255, 0.08)",
                color: "#D1D5DB",
                fontSize: 12,
                cursor: "pointer",
                transition: "all 0.15s ease",
              }}
              onMouseEnter={(e) => (e.currentTarget.style.color = "#FFFFFF")}
              onMouseLeave={(e) => (e.currentTarget.style.color = "#D1D5DB")}
            >
              + {sug}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
