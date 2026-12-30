"""A stand-in for llama.cpp's server, for the tests of Boswas AI's window. No model runs.

It speaks what ``boswas_cli.assistant`` asks of a model's server, over real HTTP on 127.0.0.1: ``GET /v1/models``
and ``POST /v1/chat/completions``, the reply streamed in chunks as llama-server streams it. Each chat request is
answered with the next of the replies it was given:

    {"say": "text"}                           the text, in pieces
    {"say": "text", "call": {"name": "read_log", "arguments": {"lines": 5}}}    then a tool call, in parts
    {"say": "text", "stall": true}            the text, then nothing more: the reply stays open until the client
                                              hangs up (Stop) or the server is released or closed
    {"status": 500, "error": "out of memory"} a refusal

In a test, on a thread: ``Server(*replies, model="qwen3-4b", key="", loading=False)``; ``requests`` are the chat
requests it got, ``hung_up`` is set when a client went away in the middle of a reply.

As a program it is what a test installs as ``llama-server`` (the window then starts it as it starts the real
one): ``--port N --alias NAME`` as llama-server takes them, the key it requires in ``LLAMA_API_KEY``, and a JSON
file that says how it behaves, read when it starts: ``replies`` (the list of replies), ``requests`` (a file the
chat requests are appended to, one JSON object a line), ``loading`` (seconds during which it says 503, as a server
that still loads its model) and ``exit`` (it ends at once with this code).
"""

from __future__ import annotations

import json
import os
import select
import socket
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PIECE = 7


def free_port() -> int:
    """A port of 127.0.0.1 that nothing listens on now."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def lines_of(reply: dict) -> list[bytes]:
    """A reply as the lines of its stream, without the last one (``data: [DONE]``)."""
    deltas: list[dict] = [{"role": "assistant", "content": None}]
    text = reply.get("say") or ""
    deltas += [{"content": text[at:at + PIECE]} for at in range(0, len(text), PIECE)]
    call = reply.get("call")
    if call:
        raw = json.dumps(call.get("arguments", {})) if not isinstance(call.get("arguments"), str) else call["arguments"]
        half = len(raw) // 2
        deltas += [{"tool_calls": [{"index": 0, "id": "x", "type": "function",
                                    "function": {"name": call["name"], "arguments": ""}}]},
                   {"tool_calls": [{"index": 0, "function": {"arguments": raw[:half]}}]},
                   {"tool_calls": [{"index": 0, "function": {"arguments": raw[half:]}}]}]
    return [b"data: " + json.dumps({"choices": [{"index": 0, "delta": delta}]}).encode() + b"\n\n" for delta in deltas]


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *_arguments) -> None:
        pass

    def _allowed(self) -> bool:
        key = self.server.key
        if not key or self.headers.get("Authorization") == f"Bearer {key}":
            return True
        self._plain(401, {"error": {"message": "Invalid API Key"}})
        return False

    def _plain(self, status: int, document: dict) -> None:
        body = json.dumps(document).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(body)
        self.close_connection = True

    def do_GET(self) -> None:       # noqa: N802  (the name http.server calls)
        if not self._allowed():
            return
        if not self.path.endswith("/models"):
            self._plain(404, {"error": {"message": "not found"}})
        elif self.server.loading:
            self._plain(503, {"error": {"message": "Loading model"}})
        else:
            self._plain(200, {"data": [{"id": self.server.model}]})

    def do_POST(self) -> None:      # noqa: N802
        if not self._allowed():
            return
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        try:
            request = json.loads(body)
        except ValueError:
            request = {"unreadable": True}
        self.server.took(request)
        reply = self.server.next_reply()
        if reply is None:
            self._plain(500, {"error": {"message": "the test gave this server no further reply"}})
            return
        if reply.get("status"):
            self._plain(reply["status"], {"error": {"message": reply.get("error", "refused")}})
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Transfer-Encoding", "chunked")
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True
        try:
            for line in lines_of(reply):
                self._chunk(line)
                if reply.get("delay"):
                    time.sleep(reply["delay"])
            if reply.get("stall"):
                self.server.stalled.set()
                self._hold()
                return
            self._chunk(b"data: [DONE]\n\n")
            self.wfile.write(b"0\r\n\r\n")
            self.wfile.flush()
        except OSError:                 # the client hung up
            self.server.hung_up.set()

    def _chunk(self, data: bytes) -> None:
        self.wfile.write(f"{len(data):x}\r\n".encode() + data + b"\r\n")
        self.wfile.flush()

    def _hold(self) -> None:
        """Say nothing more and keep the reply open until the client goes away or the server lets go."""
        while not self.server.released.is_set():
            readable, _, _ = select.select([self.connection], [], [], 0.02)
            if readable:
                try:
                    gone = self.connection.recv(1, socket.MSG_PEEK) == b""
                except OSError:
                    gone = True
                if gone:
                    self.server.hung_up.set()
                    return


class _Listening(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, port: int, replies, model: str, key: str, loading: bool, requests_file: str = "") -> None:
        super().__init__(("127.0.0.1", port), _Handler)
        self.replies, self.model, self.key, self.loading = list(replies), model, key, loading
        self.requests: list[dict] = []
        self.requests_file = requests_file
        self.hung_up, self.released, self.stalled = threading.Event(), threading.Event(), threading.Event()
        self._lock = threading.Lock()

    def took(self, request: dict) -> None:
        with self._lock:
            self.requests.append(request)
            if self.requests_file:
                with open(self.requests_file, "a", encoding="utf-8") as handle:
                    handle.write(json.dumps(request) + "\n")

    def next_reply(self) -> dict | None:
        with self._lock:
            return self.replies.pop(0) if self.replies else None


class Server:
    """The stand-in on a thread of the test. ``close()`` it when the test ends."""

    def __init__(self, *replies: dict, model: str = "qwen3-4b", key: str = "", loading: bool = False,
                 port: int | None = None) -> None:
        self.port = port or free_port()
        self._server = _Listening(self.port, replies, model, key, loading)
        self._thread = threading.Thread(target=self._server.serve_forever, kwargs={"poll_interval": 0.02},
                                        name="fake-llama", daemon=True)
        self._thread.start()

    requests = property(lambda self: self._server.requests)
    hung_up = property(lambda self: self._server.hung_up)
    stalled = property(lambda self: self._server.stalled)
    released = property(lambda self: self._server.released)

    def add(self, *replies: dict) -> None:
        self._server.replies += list(replies)

    def set_loading(self, loading: bool) -> None:
        self._server.loading = loading

    def close(self) -> None:
        self._server.released.set()
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(5)


def main(argv: list[str], behaviour: str = "") -> int:
    told = {}
    if behaviour:
        with open(behaviour, encoding="utf-8") as handle:
            told = json.load(handle)
    if told.get("exit") is not None:
        sys.stderr.write("fake llama-server: told to fail as it starts\n")
        return int(told["exit"])
    port = int(argv[argv.index("--port") + 1])
    model = argv[argv.index("--alias") + 1] if "--alias" in argv else "a-model"
    loading = float(told.get("loading") or 0)
    server = _Listening(port, told.get("replies") or [], model, os.environ.get("LLAMA_API_KEY", ""), loading > 0,
                        told.get("requests") or "")
    if loading > 0:
        threading.Timer(loading, lambda: setattr(server, "loading", False)).start()
    try:
        server.serve_forever(poll_interval=0.02)
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
