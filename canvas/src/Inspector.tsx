// 属性面板:选中节点的双向绑定编辑。
import React from "react";
import type { LFNode, AnimType } from "./types";

interface Props {
  node: LFNode;
  onUpdate: (nodeId: string, props: Record<string, unknown>) => void;
  // M5 扩展
  onVariantSet?: (nodeId: string, variantId: string) => void;
  onVariantDefine?: (nodeId: string, id: string, name: string, overrides: Record<string, unknown>) => void;
  onAnimate?: (nodeId: string, type: AnimType, duration: number, delay: number, easing: string) => void;
  onAnimateRemove?: (nodeId: string) => void;
}

const DIRECTIONS = ["none", "horizontal", "vertical"];
const ALIGNS = ["start", "center", "end", "stretch"];
const JUSTIFIES = ["start", "center", "end", "space-between", "space-around", "space-evenly"];
const OVERFLOW = ["visible", "hidden", "clip", "scroll"];
const BLEND_MODES = ["normal", "multiply", "screen", "overlay", "darken", "lighten", "color-dodge", "color-burn", "difference", "exclusion"];
const CURSORS = ["auto", "pointer", "grab", "grabbing", "not-allowed", "crosshair", "move", "text", "wait", "help", "zoom-in", "zoom-out"];
const TEXT_DECORATIONS = ["none", "underline", "line-through", "overline", "underline overline"];
const TEXT_DECORATION_STYLES = ["solid", "double", "dotted", "dashed", "wavy"];
const TEXT_TRANSFORMS = ["none", "uppercase", "lowercase", "capitalize"];
const SEMANTIC_TAGS = ["div", "section", "header", "footer", "main", "nav", "article", "aside", "form", "button", "label", "figure", "figcaption", "span", "p", "h1", "h2", "h3", "h4", "h5", "h6", "a"];

function Field({ label, children }: { label: string; children?: React.ReactNode }) {
  return (
    <div className="prop-field">
      <label>{label}</label>
      {children}
    </div>
  );
}

function Num({ value, onCommit }: { value: number; onCommit: (v: number) => void }) {
  return (
    <input
      type="number"
      value={Number.isFinite(value) ? Math.round(value * 100) / 100 : 0}
      onChange={(e) => onCommit(parseFloat(e.target.value) || 0)}
    />
  );
}

export function Inspector({ node, onUpdate, onVariantSet, onVariantDefine, onAnimate, onAnimateRemove }: Props) {
  const u = (props: Record<string, unknown>) => onUpdate(node.id, props);
  const p = (k: string) => `layout.padding.${k}` as const;

  return (
    <div className="panel right in-tab">
      <h3>属性</h3>

      <div className="prop-section">
        <Field label="名称">
          <input type="text" value={node.name} onChange={(e) => u({ name: e.target.value })} />
        </Field>
        <div className="field-grid" style={{ padding: "0 12px 6px" }}>
          <Field label="语义标签">
            <select value={node.htmlTag ?? "div"} onChange={(e) => u({ htmlTag: e.target.value === "div" ? null : e.target.value })}>
              {SEMANTIC_TAGS.map((tag) => <option key={tag} value={tag}>{tag}</option>)}
            </select>
          </Field>
          <Field label="ARIA role">
            <input type="text" value={node.semanticRole ?? ""} placeholder="可选" onChange={(e) => u({ semanticRole: e.target.value || null })} />
          </Field>
        </div>
        <div className="field-grid" style={{ padding: "0 12px 6px" }}>
          <Field label="链接地址">
            <input type="text" value={node.href ?? ""} placeholder="/about 或 https://..." onChange={(e) => u({ href: e.target.value || null })} />
          </Field>
          <Field label="打开方式">
            <select value={node.target} onChange={(e) => u({ target: e.target.value })}>
              <option value="_self">当前窗口</option><option value="_blank">新窗口</option><option value="_parent">父窗口</option><option value="_top">顶层窗口</option>
            </select>
          </Field>
        </div>
        <div className="field-grid">
          <Field label="类型">
            <input type="text" value={node.type} disabled style={{ opacity: 0.6 }} />
          </Field>
          <Field label="变体">
            <input type="text" value={node.variant} onChange={(e) => u({ variant: e.target.value })} />
          </Field>
        </div>
      </div>

      <div className="prop-section">
        <Field label="位置 · 尺寸" />
        <div className="field-grid" style={{ padding: "0 12px 6px" }}>
          <Field label="X"><Num value={node.frame.x} onCommit={(v) => u({ "frame.x": v })} /></Field>
          <Field label="Y"><Num value={node.frame.y} onCommit={(v) => u({ "frame.y": v })} /></Field>
          <Field label="宽"><Num value={node.frame.width} onCommit={(v) => u({ "frame.width": v })} /></Field>
          <Field label="高"><Num value={node.frame.height} onCommit={(v) => u({ "frame.height": v })} /></Field>
          <Field label="minW"><Num value={node.frame.minWidth ?? 0} onCommit={(v) => u({ "frame.minWidth": v || null })} /></Field>
          <Field label="maxW"><Num value={node.frame.maxWidth ?? 0} onCommit={(v) => u({ "frame.maxWidth": v || null })} /></Field>
          <Field label="minH"><Num value={node.frame.minHeight ?? 0} onCommit={(v) => u({ "frame.minHeight": v || null })} /></Field>
          <Field label="maxH"><Num value={node.frame.maxHeight ?? 0} onCommit={(v) => u({ "frame.maxHeight": v || null })} /></Field>
        </div>
      </div>

      <div className="prop-section">
        <Field label="布局" />
        <div className="field-grid" style={{ padding: "0 12px 6px" }}>
          <Field label="方向">
            <select value={node.layout.direction} onChange={(e) => u({ "layout.direction": e.target.value })}>
              {DIRECTIONS.map((d) => <option key={d} value={d}>{d}</option>)}
            </select>
          </Field>
          <Field label="间距"><Num value={node.layout.gap} onCommit={(v) => u({ "layout.gap": v })} /></Field>
          <Field label="对齐">
            <select value={node.layout.align} onChange={(e) => u({ "layout.align": e.target.value })}>
              {ALIGNS.map((d) => <option key={d} value={d}>{d}</option>)}
            </select>
          </Field>
          <Field label="分布">
            <select value={node.layout.justify} onChange={(e) => u({ "layout.justify": e.target.value })}>
              {JUSTIFIES.map((d) => <option key={d} value={d}>{d}</option>)}
            </select>
          </Field>
        </div>
        <div className="field-grid" style={{ padding: "0 12px 6px" }}>
          <Field label="上"><Num value={node.layout.padding.top} onCommit={(v) => u({ [p("top")]: v })} /></Field>
          <Field label="右"><Num value={node.layout.padding.right} onCommit={(v) => u({ [p("right")]: v })} /></Field>
          <Field label="下"><Num value={node.layout.padding.bottom} onCommit={(v) => u({ [p("bottom")]: v })} /></Field>
          <Field label="左"><Num value={node.layout.padding.left} onCommit={(v) => u({ [p("left")]: v })} /></Field>
        </div>
      </div>

      <div className="prop-section">
        <Field label="外观" />
        <div className="field-grid" style={{ padding: "0 12px 6px" }}>
          <Field label="填充">
            <input type="color"
              value={cssColorToHex(node.style.fills?.[0]?.color ?? null)}
              onChange={(e) => u({ "style.fills": [{ color: e.target.value, opacity: 1 }] })}
            />
          </Field>
          <Field label="圆角"><Num value={node.style.borderRadius} onCommit={(v) => u({ "style.borderRadius": v })} /></Field>
          <Field label="透明度"><Num value={node.style.opacity} onCommit={(v) => u({ "style.opacity": v })} /></Field>
          <Field label="描边宽"><Num value={node.style.borderWidth} onCommit={(v) => u({ "style.borderWidth": v })} /></Field>
        </div>
        <div className="field-grid" style={{ padding: "0 12px 6px" }}>
          <Field label="模糊"><Num value={node.style.layerBlur} onCommit={(v) => u({ "style.layerBlur": v })} /></Field>
          <Field label="背景模糊"><Num value={node.style.backdropBlur} onCommit={(v) => u({ "style.backdropBlur": v })} /></Field>
          <Field label="溢出">
            <select value={node.style.overflow} onChange={(e) => u({ "style.overflow": e.target.value })}>
              {OVERFLOW.map((o) => <option key={o} value={o}>{o}</option>)}
            </select>
          </Field>
          <Field label="宽高比"><Num value={node.layout.aspectRatio ?? 0} onCommit={(v) => u({ "layout.aspectRatio": v || null })} /></Field>
        </div>
        <div className="field-grid" style={{ padding: "0 12px 6px" }}>
          <Field label="光标">
            <select value={node.style.cursor ?? "auto"} onChange={(e) => u({ "style.cursor": e.target.value === "auto" ? null : e.target.value })}>
              {CURSORS.map((c) => <option key={c} value={c}>{c}</option>)}
            </select>
          </Field>
          <Field label="混合模式">
            <select value={node.style.blendMode} onChange={(e) => u({ "style.blendMode": e.target.value })}>
              {BLEND_MODES.map((m) => <option key={m} value={m}>{m}</option>)}
            </select>
          </Field>
          <Field label="描边色">
            <input type="text" value={node.style.borderColor ?? ""} placeholder="#ccc"
              onChange={(e) => u({ "style.borderColor": e.target.value || null })} />
          </Field>
        </div>
      </div>

      {(node.type === "Text" || node.type === "RichText") && (
        <div className="prop-section">
          <Field label="文本">
            <textarea
              rows={3}
              value={node.content}
              onChange={(e) => u({ content: e.target.value })}
              style={{ width: "100%", background: "#18181b", color: "var(--text)", border: "1px solid var(--panel-border)", borderRadius: 5, padding: 6, fontSize: 12, resize: "vertical" }}
            />
          </Field>
          <div className="field-grid" style={{ padding: "0 12px 6px" }}>
            <Field label="字体">
              <input type="text" value={node.style.text?.fontFamily ?? "Inter"} onChange={(e) => u({ "style.text.fontFamily": e.target.value || "Inter" })} style={{ fontSize: 11 }} />
            </Field>
            <Field label="字号"><Num value={node.style.text?.fontSize ?? 16} onCommit={(v) => u({ "style.text.fontSize": v })} /></Field>
            <Field label="字重">
              <input type="number" value={node.style.text?.fontWeight ?? 400}
                onChange={(e) => u({ "style.text.fontWeight": parseInt(e.target.value) || 400 })} />
            </Field>
          </div>
          <div className="field-grid" style={{ padding: "0 12px 6px" }}>
            <Field label="字色">
              <input type="color" value={cssColorToHex(node.style.text?.color ?? "#111111")}
                onChange={(e) => u({ "style.text.color": e.target.value })} />
            </Field>
            <Field label="行高"><Num value={node.style.text?.lineHeight ?? 0} onCommit={(v) => u({ "style.text.lineHeight": v || null })} /></Field>
            <Field label="字距"><Num value={node.style.text?.letterSpacing ?? 0} onCommit={(v) => u({ "style.text.letterSpacing": v })} /></Field>
            <Field label="对齐">
              <select value={node.style.text?.textAlign ?? "left"} onChange={(e) => u({ "style.text.textAlign": e.target.value })}>
                <option value="left">左</option><option value="center">中</option><option value="right">右</option>
              </select>
            </Field>
            <Field label="装饰">
              <select value={node.style.text?.textDecoration ?? "none"} onChange={(e) => u({ "style.text.textDecoration": e.target.value })}>
                {TEXT_DECORATIONS.map((d) => <option key={d} value={d}>{d}</option>)}
              </select>
            </Field>
            <Field label="装饰样式">
              <select value={node.style.text?.textDecorationStyle ?? "solid"} onChange={(e) => u({ "style.text.textDecorationStyle": e.target.value })}>
                {TEXT_DECORATION_STYLES.map((s) => <option key={s} value={s}>{s}</option>)}
              </select>
            </Field>
          </div>
          <div className="field-grid" style={{ padding: "0 12px 6px" }}>
            <Field label="大小写">
              <select value={node.style.text?.textTransform ?? "none"} onChange={(e) => u({ "style.text.textTransform": e.target.value })}>
                {TEXT_TRANSFORMS.map((t) => <option key={t} value={t}>{t}</option>)}
              </select>
            </Field>
            <Field label="描边色">
              <input type="color" value={cssColorToHex(node.style.text?.textStroke ?? null)}
                onChange={(e) => u({ "style.text.textStroke": e.target.value })} />
            </Field>
            <Field label="描边宽"><Num value={node.style.text?.textStrokeWidth ?? 0} onCommit={(v) => u({ "style.text.textStrokeWidth": v })} /></Field>
          </div>
        </div>
      )}

      {node.type === "Image" && (
        <div className="prop-section">
          <Field label="图片地址">
            <input type="text" value={node.src ?? ""} onChange={(e) => u({ src: e.target.value || null })} />
          </Field>
          <Field label="替代文本">
            <input type="text" value={node.altText ?? ""} onChange={(e) => u({ altText: e.target.value || null })} />
          </Field>
          <div className="field-grid" style={{ padding: "0 12px 6px" }}>
            <Field label="适配">
              <select value={node.objectFit} onChange={(e) => u({ objectFit: e.target.value })}>
                {['cover', 'contain', 'fill', 'none', 'scale-down'].map((fit) => <option key={fit} value={fit}>{fit}</option>)}
              </select>
            </Field>
            <Field label="焦点 X">
              <input type="text" value={node.fillImagePositionX ?? ""} placeholder="center 或 50%" onChange={(e) => u({ fillImagePositionX: e.target.value || null })} />
            </Field>
            <Field label="焦点 Y">
              <input type="text" value={node.fillImagePositionY ?? ""} placeholder="center 或 50%" onChange={(e) => u({ fillImagePositionY: e.target.value || null })} />
            </Field>
          </div>
        </div>
      )}

      {node.htmlTag === "form" && (
        <div className="prop-section">
          <Field label="提交按钮节点">
            <input type="text" value={node.formSubmitButtonId ?? ""} placeholder="ComponentInstance id" onChange={(e) => u({ formSubmitButtonId: e.target.value || null })} />
          </Field>
        </div>
      )}

      {(["FormPlainTextInput", "FormTextArea", "FormCheckbox", "FormRadio", "FormSelect"] as string[]).includes(node.type) && (
        <div className="prop-section">
          <Field label="表单字段" />
          <div className="field-grid" style={{ padding: "0 12px 6px" }}>
            <Field label="名称"><input type="text" value={node.formInputName ?? ""} onChange={(e) => u({ formInputName: e.target.value || null })} /></Field>
            <Field label="占位文本"><input type="text" value={node.formInputPlaceholder ?? ""} onChange={(e) => u({ formInputPlaceholder: e.target.value || null })} /></Field>
            {node.type === "FormPlainTextInput" && (
              <Field label="输入类型">
                <select value={node.formTextInputType ?? "text"} onChange={(e) => u({ formTextInputType: e.target.value })}>
                  {["text", "email", "password", "tel", "url", "number", "search"].map((type) => <option key={type} value={type}>{type}</option>)}
                </select>
              </Field>
            )}
            <Field label="必填"><input type="checkbox" checked={node.formInputRequired ?? false} onChange={(e) => u({ formInputRequired: e.target.checked })} /></Field>
          </div>
          {node.type === "FormSelect" && (
            <Field label="选项">
              <input type="text" value={(node.formInputOptions ?? []).join(", ")} placeholder="One, Two, Three" onChange={(e) => u({ formInputOptions: e.target.value.split(",").map((item) => item.trim()).filter(Boolean) })} />
            </Field>
          )}
        </div>
      )}

      {(node.type === "FixedOverlay" || node.type === "RelativeOverlay") && (
        <div className="prop-section">
          <Field label="Overlay" />
          {node.type === "FixedOverlay" ? (
            <div className="field-grid" style={{ padding: "0 12px 6px" }}>
              <Field label="背景"><input type="text" value={node.backdrop?.fill ?? "rgba(0,0,0,0.6)"} onChange={(e) => u({ "backdrop.fill": e.target.value })} /></Field>
              <Field label="点击关闭"><input type="checkbox" checked={node.backdrop?.dismissible ?? true} onChange={(e) => u({ "backdrop.dismissible": e.target.checked })} /></Field>
              <Field label="锁定滚动"><input type="checkbox" checked={node.backdrop?.blockScroll ?? true} onChange={(e) => u({ "backdrop.blockScroll": e.target.checked })} /></Field>
            </div>
          ) : (
            <div className="field-grid" style={{ padding: "0 12px 6px" }}>
              <Field label="方位">
                <select value={node.floatingPlacement ?? "bottom"} onChange={(e) => u({ floatingPlacement: e.target.value })}>
                  {["top", "right", "bottom", "left"].map((value) => <option key={value} value={value}>{value}</option>)}
                </select>
              </Field>
              <Field label="对齐">
                <select value={node.floatingAlignment ?? "start"} onChange={(e) => u({ floatingAlignment: e.target.value })}>
                  {["start", "center", "end"].map((value) => <option key={value} value={value}>{value}</option>)}
                </select>
              </Field>
              <Field label="垂直偏移"><Num value={node.floatingOffsetY ?? 0} onCommit={(value) => u({ floatingOffsetY: value })} /></Field>
            </div>
          )}
        </div>
      )}

      {(node.onTap?.some((action) => action.action === "SHOW_OVERLAY") || node.children.some((child) => child.type === "FixedOverlay" || child.type === "RelativeOverlay")) && (
        <div className="prop-section">
          <Field label="打开 Overlay">
            <input
              type="text"
              value={node.onTap?.find((action) => action.action === "SHOW_OVERLAY")?.controls?.overlay ?? ""}
              placeholder="overlay node id"
              onChange={(e) => u({ onTap: e.target.value ? [{ action: "SHOW_OVERLAY", controls: { overlay: e.target.value } }] : [] })}
            />
          </Field>
        </div>
      )}

      {node.collectionList && (
        <div className="prop-section">
          <Field label="Collection List" />
          <Field label="集合">
            <input
              type="text"
              value={String(node.collectionList.collection ?? "")}
              onChange={(e) => u({ "collectionList.collection": e.target.value })}
            />
          </Field>
          <div className="field-grid" style={{ padding: "0 12px 6px" }}>
            <Field label="模板节点">
              <select
                value={String(node.collectionList.repeatedDescendantId ?? "")}
                onChange={(e) => u({ "collectionList.repeatedDescendantId": e.target.value })}
              >
                <option value="">选择子节点</option>
                {node.children.map((child) => <option key={child.id} value={child.id}>{child.name}</option>)}
              </select>
            </Field>
            <Field label="数量">
              <Num
                value={Number(node.collectionList.limit ?? 0)}
                onCommit={(value) => u({ "collectionList.limit": Math.max(0, Math.floor(value)) })}
              />
            </Field>
          </div>
        </div>
      )}

      {(node.type === "Video" || node.type === "Embed") && (
        <div className="prop-section">
          <Field label={node.type === "Video" ? "视频地址" : "嵌入地址"}>
            <input type="text" value={node.src ?? ""} onChange={(e) => u({ src: e.target.value || null })} />
          </Field>
          {node.type === "Video" && (
            <>
              <Field label="封面地址">
                <input type="text" value={node.poster ?? ""} onChange={(e) => u({ poster: e.target.value || null })} />
              </Field>
              <div className="field-grid" style={{ padding: "0 12px 6px" }}>
                <Field label="控件"><input type="checkbox" checked={node.controls} onChange={(e) => u({ controls: e.target.checked })} /></Field>
                <Field label="自动播放"><input type="checkbox" checked={node.autoplay} onChange={(e) => u({ autoplay: e.target.checked })} /></Field>
                <Field label="循环"><input type="checkbox" checked={node.loop} onChange={(e) => u({ loop: e.target.checked })} /></Field>
                <Field label="静音"><input type="checkbox" checked={node.muted} onChange={(e) => u({ muted: e.target.checked })} /></Field>
                <Field label="行内播放"><input type="checkbox" checked={node.playsInline} onChange={(e) => u({ playsInline: e.target.checked })} /></Field>
              </div>
            </>
          )}
        </div>
      )}

      {node.type === "Shape" && (
        <div className="prop-section">
          <Field label="图形">
            <select value={node.shape} onChange={(e) => u({ shape: e.target.value })}>
              <option value="rectangle">矩形</option>
              <option value="ellipse">椭圆</option>
              <option value="triangle">三角形</option>
              <option value="line">线条</option>
            </select>
          </Field>
        </div>
      )}

      {/* ---- M5: 变体 ---- */}
      <div className="prop-section">
        <Field label="变体">
          <select
            value={node.variant}
            onChange={(e) => onVariantSet?.(node.id, e.target.value)}
          >
            <option value="default">Default</option>
            {node.variants.map((v) => (
              <option key={v.id} value={v.id}>{v.name}</option>
            ))}
          </select>
        </Field>
        {node.variant !== "default" && (
          <Field label="当前变体覆盖">
            <pre style={{ fontSize: 11, color: "#93c5fd", padding: 4, margin: 0, maxHeight: 80, overflow: "auto" }}>
              {JSON.stringify(node.variants.find((v) => v.id === node.variant)?.overrides ?? {}, null, 1)}
            </pre>
          </Field>
        )}
      </div>

      {/* ---- M5: 动画 ---- */}
      <div className="prop-section">
        <Field label="入场动画">
          {node.animation ? (
            <div style={{ display: "flex", gap: 6, alignItems: "center", flexWrap: "wrap" }}>
              <select
                value={node.animation.type}
                onChange={(e) => onAnimate?.(node.id, e.target.value as AnimType, node.animation!.duration, node.animation!.delay, node.animation!.easing)}
              >
                {(["fade", "slide", "scale", "rotate"] as AnimType[]).map((t) => (
                  <option key={t} value={t}>{t}</option>
                ))}
              </select>
              <button className="tool-btn" style={{ fontSize: 10, padding: "1px 6px" }} onClick={() => onAnimateRemove?.(node.id)}>×</button>
            </div>
          ) : (
            <button className="tool-btn" style={{ width: "100%", fontSize: 11 }}
              onClick={() => onAnimate?.(node.id, "fade", 0.3, 0, "ease")}>
              + 添加入场动画
            </button>
          )}
        </Field>
      </div>

      {/* ---- Code Override ---- */}
      <div className="prop-section">
        <Field label="Code Override">
          {node.codeOverride ? (
            <div style={{ fontSize: 11 }}>
              {/* State editor */}
              <div style={{ marginBottom: 8 }}>
                <span style={{ color: "#a1a1aa" }}>State</span>
                {Object.entries(node.codeOverride.state).map(([k, v], i) => (
                  <div key={i} style={{ display: "flex", gap: 4, marginTop: 2 }}>
                    <input
                      style={{ flex: 1, background: "#18181b", color: "#e4e4e7", border: "1px solid var(--panel-border)", borderRadius: 4, padding: "1px 4px", fontSize: 11 }}
                      value={k}
                      onChange={(e) => {
                        const newState = { ...node.codeOverride!.state };
                        delete newState[k];
                        newState[e.target.value] = v;
                        u({ "codeOverride.state": newState });
                      }}
                      placeholder="key"
                    />
                    <input
                      style={{ flex: 1, background: "#18181b", color: "#e4e4e7", border: "1px solid var(--panel-border)", borderRadius: 4, padding: "1px 4px", fontSize: 11 }}
                      value={String(v)}
                      onChange={(e) => {
                        const newState = { ...node.codeOverride!.state };
                        newState[k] = tryParse(e.target.value);
                        u({ "codeOverride.state": newState });
                      }}
                      placeholder="value"
                    />
                    <button
                      style={{ background: "none", border: "none", color: "#ef4444", cursor: "pointer", fontSize: 12 }}
                      onClick={() => {
                        const newState = { ...node.codeOverride!.state };
                        delete newState[k];
                        u({ "codeOverride.state": newState });
                      }}
                    >×</button>
                  </div>
                ))}
                <button
                  className="tool-btn"
                  style={{ width: "100%", fontSize: 10, marginTop: 4 }}
                  onClick={() => u({ "codeOverride.state": { ...(node.codeOverride?.state ?? {}), "active": false } })}
                >+ state</button>
              </div>

              {/* Triggers */}
              <span style={{ color: "#a1a1aa" }}>Triggers</span>
              {(node.codeOverride.triggers ?? []).map((t: any, ti: number) => (
                <div key={ti} style={{ background: "#18181b", borderRadius: 6, padding: 6, marginTop: 4, border: "1px solid var(--panel-border)" }}>
                  <div style={{ display: "flex", gap: 4, alignItems: "center", marginBottom: 4 }}>
                    <select
                      style={{ flex: 1, background: "#27272a", color: "#e4e4e7", border: "1px solid var(--panel-border)", borderRadius: 4, padding: "1px 4px", fontSize: 10 }}
                      value={t.event}
                      onChange={(e) => {
                        const triggers = [...(node.codeOverride?.triggers ?? [])];
                        triggers[ti] = { ...triggers[ti], event: e.target.value as "click" | "hover" | "hoverEnd" | "scrollIn" | "scrollOut" };
                        u({ "codeOverride.triggers": triggers });
                      }}
                    >
                      {["click", "hover", "hoverEnd", "scrollIn", "scrollOut"].map((ev) => (
                        <option key={ev} value={ev}>{ev}</option>
                      ))}
                    </select>
                    <button
                      style={{ background: "none", border: "none", color: "#ef4444", cursor: "pointer", fontSize: 12 }}
                      onClick={() => {
                        const triggers = [...(node.codeOverride?.triggers ?? [])];
                        triggers.splice(ti, 1);
                        u({ "codeOverride.triggers": triggers });
                      }}
                    >×</button>
                  </div>

                  {/* Condition */}
                  <div style={{ display: "flex", gap: 4, marginBottom: 4, alignItems: "center" }}>
                    <span style={{ color: "#71717a", fontSize: 10, width: 50 }}>Condition:</span>
                    <input style={{ width: 80, background: "#27272a", color: "#e4e4e7", border: "1px solid var(--panel-border)", borderRadius: 4, padding: "1px 4px", fontSize: 10 }}
                      value={t.fieldPath ?? ""} placeholder="state.active"
                      onChange={(e) => {
                        const triggers = [...(node.codeOverride?.triggers ?? [])];
                        triggers[ti] = { ...triggers[ti], fieldPath: e.target.value };
                        u({ "codeOverride.triggers": triggers });
                      }}
                    />
                    <select style={{ width: 48, background: "#27272a", color: "#e4e4e7", border: "1px solid var(--panel-border)", borderRadius: 4, fontSize: 10 }}
                      value={t.compare ?? "=="}
                      onChange={(e) => {
                        const triggers = [...(node.codeOverride?.triggers ?? [])];
                        triggers[ti] = { ...triggers[ti], compare: e.target.value as "==" | "!=" | ">" | "<" | ">=" | "<=" | "includes" };
                        u({ "codeOverride.triggers": triggers });
                      }}
                    >
                      {["==", "!=", ">", "<", ">=", "<=", "includes"].map((op) => (
                        <option key={op} value={op}>{op}</option>
                      ))}
                    </select>
                    <input style={{ flex: 1, background: "#27272a", color: "#e4e4e7", border: "1px solid var(--panel-border)", borderRadius: 4, padding: "1px 4px", fontSize: 10 }}
                      value={t.value === true ? "true" : t.value === false ? "false" : String(t.value ?? "")}
                      onChange={(e) => {
                        const triggers = [...(node.codeOverride?.triggers ?? [])];
                        triggers[ti] = { ...triggers[ti], value: tryParse(e.target.value) };
                        u({ "codeOverride.triggers": triggers });
                      }}
                      placeholder="true"
                    />
                  </div>

                  {/* Target */}
                  <div style={{ display: "flex", gap: 4, marginBottom: 4 }}>
                    <span style={{ color: "#71717a", fontSize: 10, width: 50 }}>Target ID:</span>
                    <input style={{ flex: 1, background: "#27272a", color: "#e4e4e7", border: "1px solid var(--panel-border)", borderRadius: 4, padding: "1px 4px", fontSize: 10 }}
                      value={t.targetId ?? ""} placeholder="(self)"
                      onChange={(e) => {
                        const triggers = [...(node.codeOverride?.triggers ?? [])];
                        triggers[ti] = { ...triggers[ti], targetId: e.target.value };
                        u({ "codeOverride.triggers": triggers });
                      }}
                    />
                  </div>

                  {/* Transition */}
                  <div style={{ display: "flex", gap: 4, marginBottom: 4 }}>
                    <span style={{ color: "#71717a", fontSize: 10, width: 50 }}>Transition:</span>
                    <input style={{ flex: 1, background: "#27272a", color: "#e4e4e7", border: "1px solid var(--panel-border)", borderRadius: 4, padding: "1px 4px", fontSize: 10 }}
                      value={t.transition ?? ""} placeholder="0.3s ease"
                      onChange={(e) => {
                        const triggers = [...(node.codeOverride?.triggers ?? [])];
                        triggers[ti] = { ...triggers[ti], transition: e.target.value };
                        u({ "codeOverride.triggers": triggers });
                      }}
                    />
                  </div>

                  {/* Target Props (match) */}
                  <div style={{ marginBottom: 4 }}>
                    <span style={{ color: "#22c55e", fontSize: 10 }}>targetProps (match):</span>
                    <KeyValueEditor
                      entries={t.targetProps ?? {}}
                      onChange={(newProps) => {
                        const triggers = [...(node.codeOverride?.triggers ?? [])];
                        triggers[ti] = { ...triggers[ti], targetProps: newProps };
                        u({ "codeOverride.triggers": triggers });
                      }}
                    />
                  </div>

                  {/* Else Props */}
                  <div>
                    <span style={{ color: "#f97316", fontSize: 10 }}>elseProps (no match):</span>
                    <KeyValueEditor
                      entries={t.elseProps ?? {}}
                      onChange={(newProps) => {
                        const triggers = [...(node.codeOverride?.triggers ?? [])];
                        triggers[ti] = { ...triggers[ti], elseProps: newProps };
                        u({ "codeOverride.triggers": triggers });
                      }}
                    />
                  </div>
                </div>
              ))}

              <div style={{ display: "flex", gap: 4, marginTop: 4 }}>
                <button
                  className="tool-btn"
                  style={{ flex: 1, fontSize: 10 }}
                  onClick={() => {
                    const triggers = [...(node.codeOverride?.triggers ?? []), {
                      event: "click",
                      fieldPath: "active",
                      compare: "==",
                      value: false,
                      targetId: "",
                      targetProps: { "style.opacity": "1", "state.active": true },
                      elseProps: { "style.opacity": "0.5", "state.active": false },
                      transition: "0.3s ease",
                    }];
                    u({ "codeOverride.triggers": triggers });
                  }}
                >+ trigger</button>
                <button
                  className="tool-btn"
                  style={{ fontSize: 10, color: "#ef4444" }}
                  onClick={() => u({ "codeOverride": null })}
                >移除</button>
              </div>
            </div>
          ) : (
            <button className="tool-btn" style={{ width: "100%", fontSize: 11 }}
              onClick={() => u({ "codeOverride": { state: { "active": false }, triggers: [] } })}>
              + Code Override
            </button>
          )}
        </Field>
      </div>
    </div>
  );
}

function cssColorToHex(c: string | null): string {
  if (!c) return "#ffffff";
  if (c.startsWith("#")) return c.slice(0, 7);
  if (c.startsWith("rgb")) {
    const m = c.match(/[\d.]+/g);
    if (m) {
      const [r, g, b] = m.map(Number);
      return "#" + [r, g, b].map((v) => Math.max(0, Math.min(255, v)).toString(16).padStart(2, "0")).join("");
    }
  }
  return "#ffffff";
}

function tryParse(v: string): unknown {
  if (v === "true") return true;
  if (v === "false") return false;
  if (v === "null") return null;
  const n = Number(v);
  if (!isNaN(n) && v.trim() !== "") return n;
  return v;
}

/** Inline key-value editor for targetProps/elseProps. */
function KeyValueEditor({ entries, onChange }: { entries: Record<string, unknown>; onChange: (e: Record<string, unknown>) => void }) {
  const items = Object.entries(entries);
  return (
    <div style={{ marginLeft: 4 }}>
      {items.map(([k, v], i) => (
        <div key={i} style={{ display: "flex", gap: 3, marginTop: 2 }}>
          <input
            style={{ flex: 1.2, background: "#27272a", color: "#e4e4e7", border: "1px solid var(--panel-border)", borderRadius: 3, padding: "0 3px", fontSize: 10 }}
            value={k} placeholder="style.opacity"
            onChange={(e) => {
              const next = { ...entries };
              delete next[k];
              if (e.target.value) next[e.target.value] = v;
              onChange(next);
            }}
          />
          <input
            style={{ flex: 1, background: "#27272a", color: "#e4e4e7", border: "1px solid var(--panel-border)", borderRadius: 3, padding: "0 3px", fontSize: 10 }}
            value={String(v)} placeholder="1"
            onChange={(e) => {
              const next = { ...entries, [k]: tryParse(e.target.value) };
              onChange(next);
            }}
          />
          <button
            style={{ background: "none", border: "none", color: "#ef4444", cursor: "pointer", fontSize: 11, padding: 0 }}
            onClick={() => {
              const next = { ...entries };
              delete next[k];
              onChange(next);
            }}
          >×</button>
        </div>
      ))}
      <button className="tool-btn" style={{ fontSize: 9, marginTop: 2 }}
        onClick={() => onChange({ ...entries, "style.opacity": "1" })}
      >+ prop</button>
    </div>
  );
}
