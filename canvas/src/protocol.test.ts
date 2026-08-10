import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ProtocolClient } from "./protocol";

class FakeWebSocket {
  static OPEN = 1;
  static instances: FakeWebSocket[] = [];

  readyState = 0;
  bufferedAmount = 0;
  onopen: (() => void) | null = null;
  onmessage: ((event: { data: string }) => void) | null = null;
  onclose: (() => void) | null = null;

  constructor(public readonly url: string) {
    FakeWebSocket.instances.push(this);
  }

  open() {
    this.readyState = FakeWebSocket.OPEN;
    this.onopen?.();
  }

  send(_payload: string) {}

  close() {
    this.readyState = 3;
    this.onclose?.();
  }
}

describe("ProtocolClient lifecycle", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    FakeWebSocket.instances = [];
    vi.stubGlobal("WebSocket", FakeWebSocket);
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    vi.useRealTimers();
  });

  it("does not reconnect after an intentional close", () => {
    const client = new ProtocolClient();
    client.connect("ws://example.test/ws");
    FakeWebSocket.instances[0].open();

    client.close();
    vi.advanceTimersByTime(1500);

    expect(FakeWebSocket.instances).toHaveLength(1);
  });

  it("rejects pending commands when the socket closes", async () => {
    const client = new ProtocolClient();
    client.connect("ws://example.test/ws");
    FakeWebSocket.instances[0].open();
    const pending = client.command("canvas.get_tree");

    client.close();

    await expect(pending).rejects.toThrow("连接已关闭");
  });
});
