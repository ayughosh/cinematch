"""Tiny client for Ollama's chat API with tool calling.

Kept deliberately small so the whole request/response shape is visible:
https://docs.ollama.com/capabilities/tool-calling
"""
import os

import requests

OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL") or os.getenv("BASE_URL") or "http://ollama:11434"
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "qwen3:1.7b")
# Keep the model in memory between chats; loading it is often the slowest part.
OLLAMA_KEEP_ALIVE = os.getenv("OLLAMA_KEEP_ALIVE", "30m")
# A smaller context window is faster on CPU; our prompts stay well under it.
OLLAMA_NUM_CTX = int(os.getenv("OLLAMA_NUM_CTX", "4096"))


class LLMError(RuntimeError):
    pass


class OllamaChat:
    def __init__(self, model=None, base_url=None, timeout=120):
        self.model = model or OLLAMA_MODEL
        self.base_url = (base_url or OLLAMA_BASE_URL).strip('"').rstrip("/")
        self.timeout = timeout

    def chat(self, messages, tools=None):
        """Send the conversation and return the assistant message dict.

        The returned dict has "content" and, when the model wants to use
        tools, "tool_calls": [{"function": {"name": ..., "arguments": {...}}}].
        """
        body = {
            "model": self.model,
            "messages": messages,
            "stream": False,
            "keep_alive": OLLAMA_KEEP_ALIVE,
            "options": {"temperature": 0.4, "num_ctx": OLLAMA_NUM_CTX, "num_predict": 400},
        }
        if self.model.startswith("qwen3"):
            body["think"] = False  # skip qwen3's long hidden reasoning; much faster
        if tools:
            body["tools"] = tools
        try:
            res = requests.post(f"{self.base_url}/api/chat", json=body, timeout=self.timeout)
            res.raise_for_status()
        except requests.RequestException as e:
            raise LLMError(f"Could not reach the model at {self.base_url}: {e}") from e
        return res.json().get("message", {})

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
