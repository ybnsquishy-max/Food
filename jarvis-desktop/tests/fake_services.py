"""Stand-ins for the Groq and ElevenLabs APIs, for testing without keys, network or credit.

They speak the same HTTP as the real services (OpenAI-style streaming chat, Whisper uploads,
ElevenLabs PCM streaming) and record every request so tests can check what Jarvis sent.
"""
from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse


class FakeServices:
    def __init__(self) -> None:
        self.models = ["whisper-large-v3-turbo", "whisper-large-v3", "openai/gpt-oss-20b", "openai/gpt-oss-120b"]
        self.transcript = "what's the weather like"
        self.reply = "Sure thing. The sky is doing its usual impression of grey. Bring a jacket, just in case."
        self.reply_for = None            # optional function(messages) -> str
        self.token_delay = 0.02          # seconds between streamed chat tokens
        self.tts_ms_per_char = 50        # length of fake speech
        self.tts_chunk_delay = 0.01
        self.fail = {}                   # e.g. {"chat": 500, "stt": 429, "tts": 401, "models": 401, "chat_drop": True}
        self.requests: list[dict] = []
        self._server = ThreadingHTTPServer(("127.0.0.1", 0), self._handler())
        self._server.daemon_threads = True
        self.url = f"http://127.0.0.1:{self._server.server_address[1]}"
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self._server.shutdown()

    def log(self, kind: str) -> list[dict]:
        return [r for r in self.requests if r["kind"] == kind]

    def _handler(self):
        svc = self

        class H(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                pass

            # -- helpers --------------------------------------------------------------
            def _json(self, code: int, obj) -> None:
                body = json.dumps(obj).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def _chunk(self, data: bytes) -> None:
                self.wfile.write(f"{len(data):X}\r\n".encode() + data + b"\r\n")
                self.wfile.flush()

            def _start_stream(self, ctype: str) -> None:
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Transfer-Encoding", "chunked")
                self.end_headers()

            def _body(self) -> bytes:
                n = int(self.headers.get("Content-Length") or 0)
                return self.rfile.read(n) if n else b""

            # -- routes ---------------------------------------------------------------
            def do_GET(self):
                path = urlparse(self.path).path
                if path == "/openai/v1/models":
                    svc.requests.append({"kind": "models", "t": time.perf_counter()})
                    if svc.fail.get("models"):
                        return self._json(svc.fail["models"], {"error": {"message": "Invalid API Key", "type": "invalid_request_error"}})
                    return self._json(200, {"object": "list", "data": [
                        {"id": m, "object": "model", "created": 0, "owned_by": "fake", "active": True} for m in svc.models]})
                if path == "/v1/models":
                    svc.requests.append({"kind": "tts_check", "key": self.headers.get("xi-api-key")})
                    if svc.fail.get("tts") == 401:
                        return self._json(401, {"detail": {"status": "invalid_api_key", "message": "Invalid API key"}})
                    return self._json(200, [])
                self._json(404, {"error": "not found"})

            def do_POST(self):
                url = urlparse(self.path)
                body = self._body()
                if url.path == "/openai/v1/audio/transcriptions":
                    svc.requests.append({"kind": "stt", "t": time.perf_counter(), "has_wav": b"RIFF" in body,
                                         "model": _form_field(body, "model"), "language": _form_field(body, "language"),
                                         "auth": self.headers.get("Authorization")})
                    if svc.fail.get("stt"):
                        return self._json(svc.fail["stt"], {"error": {"message": "fake failure"}})
                    return self._json(200, {"text": svc.transcript})

                if url.path == "/openai/v1/chat/completions":
                    req = json.loads(body)
                    svc.requests.append({"kind": "chat", "t": time.perf_counter(), "body": req})
                    if svc.fail.get("chat"):
                        return self._json(svc.fail["chat"], {"error": {"message": "fake failure", "type": "server_error"}})
                    text = svc.reply_for(req["messages"]) if svc.reply_for else svc.reply
                    self._start_stream("text/event-stream")
                    tokens = [w + " " for w in text.split(" ")]
                    for i, tok in enumerate(tokens):
                        if svc.fail.get("chat_drop") and i == len(tokens) // 2:
                            self.wfile.write(b"5\r\ndata:")     # cut the connection mid-chunk
                            self.wfile.flush()
                            self.close_connection = True
                            return
                        chunk = {"id": "x", "object": "chat.completion.chunk", "created": 0, "model": req["model"],
                                 "choices": [{"index": 0, "delta": {"role": "assistant", "content": tok}, "finish_reason": None}]}
                        self._chunk(b"data: " + json.dumps(chunk).encode() + b"\n\n")
                        svc.requests.append({"kind": "chat_token", "t": time.perf_counter()})
                        time.sleep(svc.token_delay)
                    end = {"id": "x", "object": "chat.completion.chunk", "created": 0, "model": req["model"],
                           "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]}
                    self._chunk(b"data: " + json.dumps(end).encode() + b"\n\n")
                    self._chunk(b"data: [DONE]\n\n")
                    self._chunk(b"")
                    return

                if url.path.startswith("/v1/text-to-speech/") and url.path.endswith("/stream"):
                    req = json.loads(body)
                    voice = url.path.split("/")[3]
                    fmt = parse_qs(url.query).get("output_format", [""])[0]
                    svc.requests.append({"kind": "tts", "t": time.perf_counter(), "text": req.get("text"),
                                         "model": req.get("model_id"), "voice": voice, "format": fmt,
                                         "key": self.headers.get("xi-api-key")})
                    code = svc.fail.get("tts")
                    if code == 401:
                        return self._json(401, {"detail": {"status": "quota_exceeded" if svc.fail.get("quota") else "invalid_api_key",
                                                           "message": "fake"}})
                    if code == "tier":
                        return self._json(400, {"detail": {"status": "voice_requires_upgrade",
                                                           "message": "You need to be on the creator tier or above to use this voice."}})
                    if code:
                        return self._json(code, {"detail": {"status": "error", "message": "fake failure"}})
                    rate = int(fmt.split("_")[1]) if "_" in fmt else 24000
                    n_bytes = int(rate * 2 * svc.tts_ms_per_char * len(req.get("text", "")) / 1000)
                    n_bytes += n_bytes % 2
                    self._start_stream("audio/pcm")
                    sent, step = 0, 4801                      # odd size on purpose: chunks split mid-sample
                    while sent < n_bytes:
                        part = min(step, n_bytes - sent)
                        self._chunk(b"\x01\x00" * (part // 2) + (b"\x01" if part % 2 else b""))
                        sent += part
                        time.sleep(svc.tts_chunk_delay)
                    self._chunk(b"")
                    return
                self._json(404, {"error": "not found"})

        return H


def _form_field(body: bytes, name: str) -> str | None:
    marker = f'name="{name}"'.encode()
    i = body.find(marker)
    if i < 0:
        return None
    start = body.find(b"\r\n\r\n", i) + 4
    end = body.find(b"\r\n", start)
    return body[start:end].decode(errors="replace")


class FakePlayer:
    """Pretends to be the speakers: takes real time to 'play' audio, and records what it got."""

    def __init__(self, sample_rate: int = 24000, realtime: float = 0.25) -> None:
        self.sample_rate = sample_rate
        self.realtime = realtime        # fraction of real playback time to actually wait
        self.bytes = 0
        self.first_write: float | None = None
        self.aborted = False
        self.finished = False
        self.odd_writes = 0

    def write(self, pcm: bytes) -> None:
        if self.aborted:
            return
        if self.first_write is None:
            self.first_write = time.perf_counter()
        if len(pcm) % 2:
            self.odd_writes += 1
        self.bytes += len(pcm)
        time.sleep(len(pcm) / 2 / self.sample_rate * self.realtime)

    def finish(self) -> None:
        self.finished = True

    def abort(self) -> None:
        self.aborted = True
