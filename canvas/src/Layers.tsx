// 图层树:按节点层级展示画布结构,点击选中。
// 深层子节点默认折叠 — 一个 50 节点的页面全展开时,面板会变成一堵 "T Text" 的墙。
import React, { useCallback, useMemo, useState } from "react";
import type { LFNode } from "./types";
import { IconChevron } from "./Icons";

const ICON: Record<string, string> = {
  Frame: "▭",
  Stack: "⧉",
  Text: "T",
  Image: "◫",
  Vector: "✧",
  Component: "◈",
  ComponentInstance: "◈",
  Shape: "◇",
  Video: "▶",
  Embed: "↗",
  Link: "⌁",
  RichText: "T",
  FormPlainTextInput: "▤",
  FormTextArea: "▤",
  FormCheckbox: "☑",
  FormRadio: "◉",
  FormSelect: "⌄",
  FixedOverlay: "▣",
  RelativeOverlay: "▱",
};

/** 默认展开到这一层为止,再深的结构等用户主动打开。 */
const AUTO_OPEN_DEPTH = 2;

interface Props {
  root: LFNode;
  selectedId: string | null;
  onSelect: (id: string) => void;
}

interface RowProps {
  node: LFNode;
  depth: number;
  selectedId: string | null;
  isOpen: (node: LFNode, depth: number) => boolean;
  onToggle: (id: string, open: boolean) => void;
  onSelect: (id: string) => void;
}

function Row({ node, depth, selectedId, isOpen, onToggle, onSelect }: RowProps) {
  const sel = node.id === selectedId;
  const hasKids = node.children.length > 0;
  const open = hasKids && isOpen(node, depth);
  return (
    <div>
      <div
        className={"layer" + (sel ? " sel" : "")}
        onClick={(ev) => { ev.stopPropagation(); onSelect(node.id); }}
        title={`${node.name} · ${node.type}`}
      >
        <button
          className={"layer-chevron" + (hasKids ? (open ? "" : " closed") : " leaf")}
          onClick={(ev) => { ev.stopPropagation(); onToggle(node.id, !open); }}
          tabIndex={hasKids ? 0 : -1}
          aria-label={open ? "折叠" : "展开"}
        >
          <IconChevron />
        </button>
        <span className="type-ic">{ICON[node.type] ?? "•"}</span>
        <span className="layer-name">{node.name}</span>
      </div>
      {open && (
        <div className="layer-branch">
          {node.children.map((c) => (
            <Row key={c.id} node={c} depth={depth + 1} selectedId={selectedId}
              isOpen={isOpen} onToggle={onToggle} onSelect={onSelect} />
          ))}
        </div>
      )}
    </div>
  );
}

function countAll(node: LFNode): number {
  return 1 + node.children.reduce((sum, child) => sum + countAll(child), 0);
}

export function Layers({ root, selectedId, onSelect }: Props) {
  // 只记录被用户显式改过的节点,其余交给 AUTO_OPEN_DEPTH 决定。
  const [overrides, setOverrides] = useState<Record<string, boolean>>({});
  const total = useMemo(() => countAll(root), [root]);

  const isOpen = useCallback(
    (node: LFNode, depth: number) => overrides[node.id] ?? depth < AUTO_OPEN_DEPTH,
    [overrides],
  );
  const onToggle = useCallback((id: string, open: boolean) => {
    setOverrides((prev) => ({ ...prev, [id]: open }));
  }, []);

  return (
    <div className="panel left">
      <div className="panel-head">
        <span className="title">图层</span>
        <span className="count">{total}</span>
      </div>
      <div className="layer-tree">
        <Row node={root} depth={0} selectedId={selectedId}
          isOpen={isOpen} onToggle={onToggle} onSelect={onSelect} />
      </div>
    </div>
  );
}
