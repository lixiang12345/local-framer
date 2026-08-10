// 画布 ↔ 后端协议客户端 (WebSocket, JSON-RPC 2.0)。
// 与 schema/protocol.json 对应。命令结果按 id 解析 Promise,
// 服务端广播事件 (tree.snapshot / agent.*) 通过 onEvent 回调。

import type { RpcResponse, ServerEvent, TreeSnapshot } from "./types";

type EventHandler = (event: ServerEvent) => void;

export class ProtocolClient {
  private ws: WebSocket | null = null;
  private seq = 0;
  private pending = new Map<number, (r: RpcResponse) => void>();
  private handlers = new Map<string, EventHandler[]>();
  private reconnectTimer: ReturnType<typeof setTimeout> | null = null;
  onOpen: (() => void) | null = null;
  onClose: (() => void) | null = null;

  connect(url: string): void {
    this.ws = new WebSocket(url);
    this.ws.onopen = () => this.onOpen?.();
    this.ws.onmessage = (ev) => this.dispatch(JSON.parse(ev.data));
    this.ws.onclose = () => {
      this.onClose?.();
      // 断线自动重连 (代理/后端重启后自愈)
      this.reconnectTimer = setTimeout(() => this.connect(url), 1200);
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
  insertComponent(componentId: string, parentId?: string) {
    return this.command("component.insert", { componentId, parentId });
  }

  close(): void {
    if (this.reconnectTimer) clearTimeout(this.reconnectTimer);
    this.ws?.close();
    this.ws = null;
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
