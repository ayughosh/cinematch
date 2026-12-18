"""Tiny client for Ollama's chat API with tool calling.

Kept deliberately small so the whole request/response shape is visible:
https://docs.ollama.com/capabilities/tool-calling
"""
import contextvars
import json
import os
import socket
import threading

import requests

OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL") or os.getenv("BASE_URL") or "http://ollama:11434"
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "qwen3:1.7b")
# Keep the model in memory between chats; loading it is often the slowest part.
# Unload the model 5 minutes after the last message so an idle laptop isn't holding it.
OLLAMA_KEEP_ALIVE = os.getenv("OLLAMA_KEEP_ALIVE", "5m")
# CPU threads the model may use. 4 of the 6 cores keeps the laptop cooler and responsive,
# at the cost of somewhat slower replies. Raise it in .env if speed matters more than heat.
OLLAMA_NUM_THREAD = int(os.getenv("OLLAMA_NUM_THREAD", "4"))
# A smaller context window is faster on CPU; our prompts stay well under it.
OLLAMA_NUM_CTX = int(os.getenv("OLLAMA_NUM_CTX", "4096"))


_CAN_THINK = {}


# Set by the chat route for the reply being streamed. When it fires (Start over, or a
# newer message from the same chat), the request to Ollama is cut off at once, so
# the model stops working on an answer nobody will read and the next one starts sooner.
cancel_event = contextvars.ContextVar("cancel_event", default=None)


class Cancelled(Exception):
    """The person started over or sent another message; this reply is no longer wanted."""


def _cut_off(res, cancel, finished):
    """Wait until the reply is cancelled (or finishes); on cancel, close the socket under it."""
    while not cancel.wait(0.2):
        if finished.is_set():
            return
    try:
        res.raw._connection.sock.shutdown(socket.SHUT_RDWR)  # wakes the blocked read; Ollama sees the disconnect
    except Exception:
        pass
    try:
        res.close()
    except Exception:
        pass


class LLMError(RuntimeError):
    pass


class ThinkFilter:
    """Removes <think>...</think> blocks from streamed text, even when a tag is
    split across chunks."""

    def __init__(self):
        self.buffer, self.inside = "", False

    def feed(self, text):
        self.buffer += text
        out = []
        while self.buffer:
            tag = "</think>" if self.inside else "<think>"
            i = self.buffer.find(tag)
            if i >= 0:
                if not self.inside:
                    out.append(self.buffer[:i])
                self.buffer, self.inside = self.buffer[i + len(tag):], not self.inside
                continue
            # keep a possible partial tag at the end for the next chunk
            keep = next((k for k in range(len(tag) - 1, 0, -1) if self.buffer.endswith(tag[:k])), 0)
            if not self.inside:
                out.append(self.buffer[: len(self.buffer) - keep])
            self.buffer = self.buffer[len(self.buffer) - keep:] if keep else ""
            break
        return "".join(out)


class OllamaChat:
    def __init__(self, model=None, base_url=None, timeout=300):
        self.model = model or OLLAMA_MODEL
        self.base_url = (base_url or OLLAMA_BASE_URL).strip('"').rstrip("/")
        self.timeout = timeout

    def chat(self, messages, tools=None):
        """Send the conversation and return the assistant message dict.

        The returned dict has "content" and, when the model wants to use
        tools, "tool_calls": [{"function": {"name": ..., "arguments": {...}}}].
        """
        message = {}
        for kind, value in self.chat_stream(messages, tools):
            if kind == "message":
                message = value
        return message

    def _body(self, messages, tools, stream, max_tokens):
        body = {
            "model": self.model,
            "messages": messages,
            "stream": stream,
            "keep_alive": OLLAMA_KEEP_ALIVE,
            "options": {"temperature": 0.4, "num_ctx": OLLAMA_NUM_CTX, "num_predict": max_tokens, "num_thread": OLLAMA_NUM_THREAD},
        }
        if self._can_think():
            body["think"] = False  # skip hidden reasoning; much faster
        if tools:
            body["tools"] = tools
        return body

    def chat_stream(self, messages, tools=None, max_tokens=400):
        """Stream a reply. Yields ("text", chunk) as words arrive, then
        ("message", full_assistant_message) once, including any tool_calls."""
        cancel = cancel_event.get()
        if cancel is not None and cancel.is_set():
            raise Cancelled()
        body = self._body(messages, tools, True, max_tokens)
        content, tool_calls = [], []
        think_filter = ThinkFilter()
        finished = threading.Event()
        try:
            # (connect timeout, time allowed between streamed chunks)
            with requests.post(f"{self.base_url}/api/chat", json=body, stream=True,
                               timeout=(10, self.timeout)) as res:
                if cancel is not None:
                    threading.Thread(target=_cut_off, args=(res, cancel, finished), daemon=True).start()
                if res.status_code >= 400:
                    raise LLMError(f"Model error ({res.status_code}): {res.text[:200]}")
                for line in res.iter_lines():
                    if not line:
                        continue
                    chunk = json.loads(line)
                    if chunk.get("error"):
                        raise LLMError(f"Model error: {chunk['error']}")
                    msg = chunk.get("message", {})
                    # Some models think out loud inside <think>...</think>; hide that.
                    text = think_filter.feed(msg.get("content") or "")
                    if text:
                        content.append(text)
                        yield "text", text
                    tool_calls += msg.get("tool_calls") or []
                    if chunk.get("done"):
                        break
        except Exception as e:
            if cancel is not None and cancel.is_set():
                raise Cancelled() from e
            if isinstance(e, requests.RequestException):
                raise LLMError(f"Could not reach the model at {self.base_url}: {e}") from e
            raise
        finally:
            finished.set()
        if cancel is not None and cancel.is_set():
            raise Cancelled()
        message = {"role": "assistant", "content": "".join(content)}
        if tool_calls:
            message["tool_calls"] = tool_calls
        yield "message", message

    def _can_think(self):
        """Only send think=false to models that support thinking; some Ollama
        versions reject it for other models. Cached per model."""
        if self.model not in _CAN_THINK:
            try:
                info = requests.post(f"{self.base_url}/api/show", json={"model": self.model}, timeout=5).json()
                _CAN_THINK[self.model] = "thinking" in (info.get("capabilities") or [])
            except (requests.RequestException, ValueError):
                return self.model.startswith("qwen3")  # best guess; ask again next time
        return _CAN_THINK[self.model]

    def warm_up(self):
        """Load the model into memory without generating anything."""
        try:
            requests.post(
                f"{self.base_url}/api/generate",
                json={"model": self.model, "keep_alive": OLLAMA_KEEP_ALIVE},
                timeout=self.timeout,
            )
        except requests.RequestException:
            pass  # Ollama may still be starting; the first chat will load it
