// 画布 ↔ 后端协议客户端 (WebSocket, JSON-RPC 2.0)。
// 与 schema/protocol.json 对应。命令结果按 id 解析 Promise,
// 服务端广播事件 (tree.snapshot / tree.delta / agent.*) 通过 onEvent 回调。

import type { RpcResponse, ServerEvent, TreeSnapshot } from "./types";

type EventHandler = (event: ServerEvent) => void;

export class ProtocolClient {
  private ws: WebSocket | null = null;
  private seq = 0;
  private pending = new Map<number, (r: RpcResponse) => void>();
  private handlers = new Map<string, EventHandler[]>();
  private reconnectTimer: ReturnType<typeof setTimeout> | null = null;
  private closed = false;
  onOpen: (() => void) | null = null;
  onClose: (() => void) | null = null;

  connect(url: string): void {
    this.closed = false;
    if (this.reconnectTimer) clearTimeout(this.reconnectTimer);
    this.reconnectTimer = null;
    const socket = new WebSocket(url);
    this.ws = socket;
    socket.onopen = () => this.onOpen?.();
    socket.onmessage = (ev) => this.dispatch(JSON.parse(ev.data));
    socket.onclose = () => {
      if (this.ws !== socket) return;
      this.ws = null;
      this.rejectPending("连接已断开");
      this.onClose?.();
      if (!this.closed) {
        // 断线自动重连 (代理/后端重启后自愈)
        this.reconnectTimer = setTimeout(() => this.connect(url), 1200);
      }
    };
  }

  on(event: string, fn: EventHandler): () => void {
    const list = this.handlers.get(event) ?? [];
    list.push(fn);
    this.handlers.set(event, list);
    return () => {
      const l = this.handlers.get(event);
      if (l) this.handlers.set(event, l.filter((x) => x !== fn));
    };
  }

  command<T = unknown>(method: string, params: Record<string, unknown> = {}): Promise<T> {
    return new Promise((resolve, reject) => {
      if (!this.ws || this.ws.readyState !== WebSocket.OPEN) {
        reject(new Error("连接未就绪"));
        return;
      }
      const id = ++this.seq;
      this.pending.set(id, (r) => {
        if (r.error) reject(new Error(r.error.message));
        else resolve(r.result as T);
      });
      this.ws.send(JSON.stringify({ jsonrpc: "2.0", id, method, params }));
    });
  }

  notify(event: string, data: Record<string, unknown>): void {
    if (this.ws?.readyState === WebSocket.OPEN) {
      this.ws.send(JSON.stringify({ event, ...data }));
    }
  }

  undo(): Promise<{ version: number }> { return this.command("history.undo"); }
  redo(): Promise<{ version: number }> { return this.command("history.redo"); }
  getTree(): Promise<TreeSnapshot> { return this.command("canvas.get_tree"); }
  getNode<T = unknown>(nodeId: string): Promise<T> { return this.command("canvas.get_node", { nodeId }); }
  createNode(type: string, props: Record<string, unknown>, parentId?: string) {
    return this.command("node.create", { type, props, parentId });
  }
  updateNode(nodeId: string, props: Record<string, unknown>) {
    return this.command("node.update", { nodeId, props });
  }
  deleteNode(nodeId: string) {
    return this.command("node.delete", { nodeId });
  }
  cloneNode(nodeId: string) {
    return this.command("node.clone", { nodeId });
  }
  reorderNode(nodeId: string, params: Record<string, unknown>) {
    return this.command("node.reorder", { nodeId, ...params });
  }
  applyOps(ops: Array<{ method: string; params: Record<string, unknown> }>) {
    return this.command("canvas.apply_ops", { ops });
  }
  gridSet(breakpointId: string, grid: Record<string, unknown>) {
    return this.command("breakpoint.grid.set", { breakpointId, grid });
  }
  gridClear(breakpointId: string) {
    return this.command("breakpoint.grid.clear", { breakpointId });
  }
  insertComponent(componentId: string, parentId?: string) {
    return this.command("component.insert", { componentId, parentId });
  }

  close(): void {
    this.closed = true;
    if (this.reconnectTimer) clearTimeout(this.reconnectTimer);
    this.reconnectTimer = null;
    const socket = this.ws;
    this.ws = null;
    this.rejectPending("连接已关闭");
    socket?.close();
  }

  private rejectPending(message: string): void {
    const error: RpcResponse = { error: { code: -32000, message } };
    for (const callback of this.pending.values()) callback(error);
    this.pending.clear();
  }

  private dispatch(msg: RpcResponse | ServerEvent): void {
    if (msg && typeof msg === "object" && "jsonrpc" in msg) {
      const r = msg as RpcResponse;
      if (r.id != null && this.pending.has(r.id)) {
        const cb = this.pending.get(r.id)!;
        this.pending.delete(r.id);
        cb(r);
      }
      return;
    }
    const ev = msg as ServerEvent;
    const list = this.handlers.get(ev.event) ?? [];
    for (const fn of list) {
      try { fn(ev); } catch (e) { console.error("[protocol] handler error", e); }
    }
  }
}
