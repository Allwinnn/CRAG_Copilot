import { useRef, useCallback } from "react";
import type { StreamEvent } from "@/types";

const WS_URL = process.env.NEXT_PUBLIC_WS_URL || "ws://localhost:8000";

export function useWebSocket() {
  const wsRef = useRef<WebSocket | null>(null);
  const abortedRef = useRef(false);

  const sendMessage = useCallback(
    (
      conversationId: string,
      message: string,
      onEvent: (event: StreamEvent) => void
    ) => {
      return new Promise<void>((resolve, reject) => {
        abortedRef.current = false;
        const ws = new WebSocket(`${WS_URL}/ws/chat/${conversationId}`);
        wsRef.current = ws;
        let settled = false;

        ws.onopen = () => {
          ws.send(JSON.stringify({ message }));
        };

        ws.onmessage = (event) => {
          try {
            const data: StreamEvent = JSON.parse(event.data);
            onEvent(data);
            if (data.type === "done") {
              settled = true;
              ws.close();
              resolve();
            } else if (data.type === "error") {
              settled = true;
              ws.close();
              reject(new Error(data.content || "Server failed to generate response"));
            }
          } catch {
            if (!settled) {
              settled = true;
              ws.close();
              reject(new Error("Invalid WebSocket message payload"));
            }
          }
        };

        ws.onerror = () => {
          if (!settled) {
            settled = true;
            reject(new Error("WebSocket connection failed"));
          }
        };

        ws.onclose = () => {
          wsRef.current = null;
          if (!settled) {
            settled = true;
            if (abortedRef.current) {
              resolve();
            } else {
              reject(new Error("WebSocket closed before completion"));
            }
          }
        };
      });
    },
    []
  );

  const disconnect = useCallback(() => {
    abortedRef.current = true;
    wsRef.current?.close();
    wsRef.current = null;
  }, []);

  return { sendMessage, disconnect };
}
