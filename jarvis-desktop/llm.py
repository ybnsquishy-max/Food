"""The brain: Groq chat completions, streamed, with a short memory of the conversation.

Ready for tool use later: pass `tools=` any object with `schemas()` (OpenAI-style function
definitions) and `call(name, arguments_json) -> str`, and the model can call them mid-reply.
Ready for interruption later: set the `cancel` event and the reply stops streaming.
"""
from __future__ import annotations

import logging
import threading
from typing import Callable, Iterator, Protocol

import groq
import httpx

from personality import Personality

log = logging.getLogger("jarvis.llm")
MAX_TOOL_ROUNDS = 4


class Tools(Protocol):
    def schemas(self) -> list[dict]: ...
    def call(self, name: str, arguments: str) -> str: ...


class LLMError(Exception):
    """The chat call failed. `kind`: connection, auth, rate_limit or other."""

    def __init__(self, message: str, kind: str = "other") -> None:
        super().__init__(message)
        self.kind = kind


class Brain:
    def __init__(self, client: groq.Groq, model: str, personality: Personality,
                 history_turns: int = 10, tools: Tools | None = None) -> None:
        self.client = client
        self.model = model
        self.personality = personality
        self.history_turns = history_turns
        self.tools = tools
        self.turns: list[list[dict]] = []     # each turn: the user message, then the reply (and any tool steps)
        self._lock = threading.Lock()

    def reset(self) -> None:
        with self._lock:
            self.turns.clear()

    def _messages(self, current: list[dict]) -> list[dict]:
        with self._lock:
            recent = self.turns[-self.history_turns:] if self.history_turns > 0 else []
        msgs = [{"role": "system", "content": self.personality.text()}]
        for turn in recent:
            msgs.extend(turn)
        return msgs + current

    def respond(self, user_text: str, cancel: threading.Event | None = None,
                on_first_token: Callable[[], None] | None = None) -> Iterator[str]:
        """Yield the reply in small pieces as it streams in. Raises LLMError on failure."""
        cancel = cancel or threading.Event()
        turn: list[dict] = [{"role": "user", "content": user_text}]
        first = True
        try:
            for round_no in range(MAX_TOOL_ROUNDS + 1):
                use_tools = self.tools is not None and round_no < MAX_TOOL_ROUNDS
                stream = self._open_stream(self._messages(turn), use_tools)
                parts: list[str] = []
                calls: dict[int, dict] = {}
                try:
                    for chunk in stream:
                        if cancel.is_set():
                            break
                        if not chunk.choices:
                            continue
                        delta = chunk.choices[0].delta
                        if delta.content:
                            if first:
                                first = False
                                if on_first_token:
                                    on_first_token()
                            parts.append(delta.content)
                            yield delta.content
                        for tc in delta.tool_calls or []:
                            _merge_tool_delta(calls, tc)
                except (groq.APIError, httpx.HTTPError) as exc:      # the stream dropped part-way
                    raise _wrap(exc) from exc
                finally:
                    close = getattr(stream, "close", None)
                    if close:
                        close()

                text = "".join(parts)
                if cancel.is_set():
                    if text:
                        turn.append({"role": "assistant", "content": text + " …"})
                    return
                if not calls:
                    turn.append({"role": "assistant", "content": text})
                    return
                # The model asked to use tools: run them and let it carry on with the results.
                ordered = [calls[i] for i in sorted(calls)]
                for i, c in enumerate(ordered):
                    c["id"] = c["id"] or f"call_{round_no}_{i}"
                turn.append({"role": "assistant", "content": text or None, "tool_calls": [
                    {"id": c["id"], "type": "function", "function": {"name": c["name"], "arguments": c["args"] or "{}"}}
                    for c in ordered]})
                for c in ordered:
                    result = self.tools.call(c["name"], c["args"]) if self.tools else "Error: no tools available."
                    log.info("tool %s(%s) -> %s", c["name"], c["args"], result[:200])
                    turn.append({"role": "tool", "tool_call_id": c["id"], "content": result})
        finally:
            # Remember the exchange if Jarvis said anything (keeps context even after an interruption).
            if len(turn) > 1 and turn[-1]["role"] == "assistant" and not turn[-1].get("tool_calls"):
                with self._lock:
                    self.turns.append(turn)
                    del self.turns[:-max(self.history_turns, 1)]

    def _open_stream(self, messages: list[dict], use_tools: bool):
        kwargs: dict = dict(model=self.model, messages=messages, stream=True, temperature=0.7, max_completion_tokens=400)
        if "gpt-oss" in self.model:
            # gpt-oss models think before answering; keep that short so Jarvis starts talking quickly.
            kwargs.update(reasoning_effort="low", include_reasoning=False)
        if use_tools:
            kwargs.update(tools=self.tools.schemas(), tool_choice="auto")
        try:
            return self.client.chat.completions.create(**kwargs)
        except groq.BadRequestError as exc:
            if use_tools and "tool_use_failed" in str(exc):
                # The model wrote a malformed tool call; answer without tools rather than fail.
                kwargs.pop("tools"); kwargs.pop("tool_choice")
                try:
                    return self.client.chat.completions.create(**kwargs)
                except groq.APIError as exc2:
                    raise _wrap(exc2) from exc2
            raise _wrap(exc) from exc
        except groq.APIError as exc:
            raise _wrap(exc) from exc


def _merge_tool_delta(calls: dict[int, dict], tc) -> None:
    """Tool calls arrive in fragments while streaming; stitch them together by index."""
    entry = calls.setdefault(tc.index if tc.index is not None else len(calls), {"id": "", "name": "", "args": ""})
    if tc.id:
        entry["id"] = tc.id
    if tc.function is not None:
        entry["name"] += tc.function.name or ""
        entry["args"] += tc.function.arguments or ""


def _wrap(exc: Exception) -> LLMError:
    if isinstance(exc, groq.AuthenticationError):
        return LLMError(str(exc), "auth")
    if isinstance(exc, groq.RateLimitError):
        return LLMError(str(exc), "rate_limit")
    if isinstance(exc, (groq.APIConnectionError, groq.APITimeoutError, groq.InternalServerError, httpx.HTTPError)):
        return LLMError(str(exc), "connection")
    return LLMError(str(exc))
