"""A stand-in for the vendors' APIs on localhost: tests cover the HTTP requests without a key."""

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer


class ModelServer:
    """Answers with the next queued reply (the last one repeats) and keeps what it was sent."""

    def __init__(self, *replies, stop=None, status=200):
        self.replies, self.stop, self.status, self.requests = list(replies), stop, status, []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["content-length"])))
                outer.requests.append((self.path, dict(self.headers), body))
                data = json.dumps(outer._reply(self.path)).encode()
                self.send_response(outer.status)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *args):
                pass

        self._server = HTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self._server.server_port}"

    def _reply(self, path):
        if self.status >= 400:
            return {"type": "error", "error": {"type": "error", "message": "refused by the test"}}
        reply = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        text = reply if isinstance(reply, str) else json.dumps(reply)
        if path.endswith("/messages"):
            return {
                "id": "m",
                "type": "message",
                "role": "assistant",
                "model": "test",
                "content": [{"type": "text", "text": text}],
                "stop_reason": self.stop or "end_turn",
                "usage": {"input_tokens": 100, "output_tokens": 20},
            }
        if path.endswith("/chat/completions"):
            return {
                "id": "c",
                "object": "chat.completion",
                "created": 1,
                "model": "test",
                "choices": [
                    {
                        "index": 0,
                        "finish_reason": self.stop or "stop",
                        "message": {"role": "assistant", "content": text},
                    }
                ],
                "usage": {"prompt_tokens": 100, "completion_tokens": 20, "total_tokens": 120},
            }
        return {
            "candidates": [
                {
                    "content": {"role": "model", "parts": [{"text": text}]},
                    "finishReason": self.stop or "STOP",
                }
            ],
            "usageMetadata": {
                "promptTokenCount": 100,
                "candidatesTokenCount": 20,
                "totalTokenCount": 120,
            },
        }

    def __enter__(self):
        threading.Thread(target=self._server.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *exc):
        self._server.shutdown()
        self._server.server_close()
