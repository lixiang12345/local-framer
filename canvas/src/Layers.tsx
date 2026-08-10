// 图层树:按节点层级展示画布结构,点击选中。
import React from "react";
import type { LFNode } from "./types";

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

interface Props {
  root: LFNode;
  selectedId: string | null;
  onSelect: (id: string) => void;
}

function Row({ node, selectedId, onSelect, depth }: { node: LFNode; selectedId: string | null; onSelect: (id: string) => void; depth: number }) {
  const sel = node.id === selectedId;
  return (
    <div>
      <div
        className={"layer" + (sel ? " sel" : "")}
        style={{ paddingLeft: 8 + depth * 14 }}
        onClick={(ev) => { ev.stopPropagation(); onSelect(node.id); }}
      >
        <span className="type-ic">{ICON[node.type] ?? "•"}</span>
        <span style={{ overflow: "hidden", textOverflow: "ellipsis" }}>{node.name}</span>
      </div>
      {node.children.map((c) => (
        <Row key={c.id} node={c} selectedId={selectedId} onSelect={onSelect} depth={depth + 1} />
      ))}
    </div>
  );
}

export function Layers({ root, selectedId, onSelect }: Props) {
  return (
    <div className="panel left">
      <h3>图层</h3>
      <Row node={root} selectedId={selectedId} onSelect={onSelect} depth={0} />
    </div>
  );
}
