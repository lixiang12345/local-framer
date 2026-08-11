// 右侧面板:Framer 风格 — 可切换 Tab(对话 / 样式 / 组件)。
// 所有面板常驻挂载(display:none 隐藏),切换时保留各自状态(对话记录、组件列表等)。
import React from "react";

export interface RightTab {
  id: string;
  label: string;
  icon: React.ReactNode;
  /** 非激活时显示小圆点,提示有内容待查看 */
  dot?: boolean;
  panel: React.ReactNode;
}

interface Props {
  tabs: RightTab[];
  active: string;
  onTabChange: (id: string) => void;
}

export function RightPanel({ tabs, active, onTabChange }: Props) {
  return (
    <div className="right-panel">
      <div className="tabbar">
        {tabs.map((t) => (
          <button
            key={t.id}
            className={"tab" + (t.id === active ? " active" : "")}
            onClick={() => onTabChange(t.id)}
            title={t.label}
          >
            <span className="tab-ic">{t.icon}</span>
            <span>{t.label}</span>
            {t.dot && <span className="dot" />}
          </button>
        ))}
      </div>
      <div className="tab-body">
        {tabs.map((t) => (
          <div key={t.id} className={"tab-pane" + (t.id === active ? " on" : "")}>
            {t.panel}
          </div>
        ))}
      </div>
    </div>
  );
}
