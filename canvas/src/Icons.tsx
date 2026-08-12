// 单色线性图标集 — 替掉顶栏/Tab 里的 emoji:
// emoji 在不同平台字重色彩都不一致, 缺字形时还会渲染成灰方块 (🗑/📋 就是这样)。
import React from "react";

interface IconProps { size?: number }

const base = (size: number) => ({
  width: size,
  height: size,
  viewBox: "0 0 16 16",
  fill: "none",
  stroke: "currentColor",
  strokeWidth: 1.6,
  strokeLinecap: "round" as const,
  strokeLinejoin: "round" as const,
  "aria-hidden": true,
  focusable: false,
});

export function IconChevron({ size = 12 }: IconProps) {
  return <svg {...base(size)}><path d="M4 6.5 8 10.5l4-4" /></svg>;
}
export function IconUndo({ size = 15 }: IconProps) {
  return <svg {...base(size)}><path d="M3.2 7.2h6.3a3.4 3.4 0 0 1 0 6.8H6" /><path d="M5.8 4.2 2.9 7.1l2.9 2.9" /></svg>;
}
export function IconRedo({ size = 15 }: IconProps) {
  return <svg {...base(size)}><path d="M12.8 7.2H6.5a3.4 3.4 0 0 0 0 6.8H10" /><path d="M10.2 4.2 13.1 7.1l-2.9 2.9" /></svg>;
}
export function IconTrash({ size = 15 }: IconProps) {
  return <svg {...base(size)}><path d="M2.8 4.5h10.4" /><path d="M6.4 4.5V3.2h3.2v1.3" /><path d="M4.3 4.5l.6 8.3h6.2l.6-8.3" /><path d="M6.7 7v3.4M9.3 7v3.4" /></svg>;
}
export function IconCopy({ size = 15 }: IconProps) {
  return <svg {...base(size)}><rect x="5.6" y="5.6" width="7.6" height="7.6" rx="1.6" /><path d="M10.4 3.4V3a1 1 0 0 0-1-1H3.8a1 1 0 0 0-1 1v5.6a1 1 0 0 0 1 1h.4" /></svg>;
}
export function IconGrid({ size = 15 }: IconProps) {
  return <svg {...base(size)}><path d="M6 2.4v11.2M10 2.4v11.2M2.4 6h11.2M2.4 10h11.2" /></svg>;
}
export function IconExport({ size = 15 }: IconProps) {
  return <svg {...base(size)}><path d="M8 2.6v7.2" /><path d="M5.2 7 8 9.8 10.8 7" /><path d="M3 11.4v1.1a1 1 0 0 0 1 1h8a1 1 0 0 0 1-1v-1.1" /></svg>;
}
export function IconPlus({ size = 14 }: IconProps) {
  return <svg {...base(size)}><path d="M8 3.4v9.2M3.4 8h9.2" /></svg>;
}
export function IconChat({ size = 14 }: IconProps) {
  return <svg {...base(size)}><path d="M13.4 8.6c0 2.5-2.4 4.5-5.4 4.5-.8 0-1.6-.1-2.3-.4l-3 1.1 1-2.5a4.3 4.3 0 0 1-1.1-2.7c0-2.5 2.4-4.5 5.4-4.5s5.4 2 5.4 4.5Z" /></svg>;
}
export function IconPalette({ size = 14 }: IconProps) {
  return <svg {...base(size)}><path d="M8 13.6a5.6 5.6 0 1 1 5.6-5.6c0 1.5-1.2 2.2-2.4 2.2h-1c-.8 0-1.4.6-1.4 1.4 0 1-.4 2-.8 2Z" /><circle cx="5.6" cy="6.6" r=".9" fill="currentColor" stroke="none" /><circle cx="8.6" cy="5.2" r=".9" fill="currentColor" stroke="none" /></svg>;
}
export function IconComponent({ size = 14 }: IconProps) {
  return <svg {...base(size)}><path d="M8 2.2 10.6 5 8 7.8 5.4 5 8 2.2ZM8 8.2 10.6 11 8 13.8 5.4 11 8 8.2Z" /></svg>;
}
export function IconAttach({ size = 15 }: IconProps) {
  return <svg {...base(size)}><path d="M13 7.4l-5.2 5.2a3 3 0 0 1-4.2-4.2l5.6-5.6a2 2 0 0 1 2.8 2.8l-5.6 5.6a1 1 0 0 1-1.4-1.4l5-5" /></svg>;
}
export function IconSend({ size = 13 }: IconProps) {
  return <svg {...base(size)}><path d="M8 13V3.4" /><path d="M4 7.2 8 3.2l4 4" /></svg>;
}
export function IconPlan({ size = 14 }: IconProps) {
  return <svg {...base(size)}><rect x="3.4" y="2.6" width="9.2" height="11" rx="1.6" /><path d="M6 2.6V4h4V2.6" /><path d="M5.8 8.4 7.2 9.8l3-3.2" /></svg>;
}
export function IconBulb({ size = 14 }: IconProps) {
  return <svg {...base(size)}><path d="M8 2.4a4 4 0 0 0-2.3 7.3v1.5h4.6V9.7A4 4 0 0 0 8 2.4Z" /><path d="M6.6 13.4h2.8" /></svg>;
}
export function IconTool({ size = 12 }: IconProps) {
  return <svg {...base(size)}><circle cx="8" cy="8" r="2.2" /><path d="M8 1.8v1.6M8 12.6v1.6M1.8 8h1.6M12.6 8h1.6M3.6 3.6l1.1 1.1M11.3 11.3l1.1 1.1M12.4 3.6l-1.1 1.1M4.7 11.3l-1.1 1.1" /></svg>;
}
export function IconWarning({ size = 14 }: IconProps) {
  return <svg {...base(size)}><path d="M8 2.8 14 13H2L8 2.8Z" /><path d="M8 6.6v3M8 11.2v.1" /></svg>;
}
export function IconZoomIn({ size = 13 }: IconProps) {
  return <svg {...base(size)}><circle cx="7" cy="7" r="4.3" /><path d="M10.2 10.2 13.6 13.6M5.2 7h3.6M7 5.2v3.6" /></svg>;
}
export function IconZoomOut({ size = 13 }: IconProps) {
  return <svg {...base(size)}><circle cx="7" cy="7" r="4.3" /><path d="M10.2 10.2 13.6 13.6M5.2 7h3.6" /></svg>;
}
export function IconFit({ size = 13 }: IconProps) {
  return <svg {...base(size)}><path d="M6 2.6H3.4a.8.8 0 0 0-.8.8V6M10 2.6h2.6a.8.8 0 0 1 .8.8V6M6 13.4H3.4a.8.8 0 0 1-.8-.8V10M10 13.4h2.6a.8.8 0 0 0 .8-.8V10" /></svg>;
}
export function IconLog({ size = 13 }: IconProps) {
  return <svg {...base(size)}><path d="M3 4h10M3 8h10M3 12h6" /></svg>;
}
export function IconClose({ size = 12 }: IconProps) {
  return <svg {...base(size)}><path d="M4 4l8 8M12 4l-8 8" /></svg>;
}
export function IconStop({ size = 13 }: IconProps) {
  return <svg {...base(size)}><rect x="4" y="4" width="8" height="8" rx="1" fill="currentColor" stroke="none" /></svg>;
}
export function IconRetry({ size = 13 }: IconProps) {
  return <svg {...base(size)}><path d="M12.8 5.8A5.3 5.3 0 1 0 13 9" /><path d="M9.8 5.6h3.3V2.3" /></svg>;
}
export function IconCheck({ size = 13 }: IconProps) {
  return <svg {...base(size)}><path d="m3.2 8.2 3 3 6.6-6.6" /></svg>;
}
export function IconRevert({ size = 13 }: IconProps) {
  return <svg {...base(size)}><path d="M3.2 7.2h6.3a3.4 3.4 0 0 1 0 6.8H6" /><path d="M5.8 4.2 2.9 7.1l2.9 2.9" /></svg>;
}

export function IconSun({ size = 14 }: IconProps) {
  return <svg {...base(size)}><circle cx="8" cy="8" r="3" /><path d="M8 2v1.5M8 12.5V14M2 8h1.5M12.5 8H14M3.8 3.8l1 1M11.2 11.2l1 1M12.2 3.8l-1 1M4.8 11.2l-1 1" /></svg>;
}
export function IconMoon({ size = 14 }: IconProps) {
  return <svg {...base(size)}><path d="M12.3 9.4A5.5 5.5 0 1 1 6.6 3.7a4.4 4.4 0 0 0 5.7 5.7Z" /></svg>;
}
export function IconSparkles({ size = 14 }: IconProps) {
  return <svg {...base(size)}><path d="M8 2.2l1 2.8 2.8 1-2.8 1L8 9.8l-1-2.8L4.2 6l2.8-1L8 2.2ZM12.2 10.2l.6 1.6 1.6.6-1.6.6-.6 1.6-.6-1.6-1.6-.6 1.6-.6.6-1.6Z" /></svg>;
}
export function IconImage({ size = 14 }: IconProps) {
  return <svg {...base(size)}><rect x="2.5" y="2.5" width="11" height="11" rx="1.6" /><circle cx="5.5" cy="5.5" r="1" /><path d="M13.5 10.5l-3-3-5 5" /></svg>;
}
export function IconShield({ size = 14 }: IconProps) {
  return <svg {...base(size)}><path d="M8 2.5s4.5 1 5.5 1.5v4c0 3.5-3.5 5.5-5.5 6.5C6 13.5 2.5 11.5 2.5 8V4C3.5 3.5 8 2.5 8 2.5Z" /></svg>;
}

