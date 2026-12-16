"""Tiny client for Ollama's chat API with tool calling.

Kept deliberately small so the whole request/response shape is visible:
https://docs.ollama.com/capabilities/tool-calling
"""
import os

import requests

OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL") or os.getenv("BASE_URL") or "http://ollama:11434"
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "qwen3:4b")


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
            "think": False,  # skip qwen3's long reasoning trace; much faster on CPU
            "options": {"temperature": 0.4},
        }
        if tools:
            body["tools"] = tools
        try:
            res = requests.post(f"{self.base_url}/api/chat", json=body, timeout=self.timeout)
            res.raise_for_status()
        except requests.RequestException as e:
            raise LLMError(f"Could not reach the model at {self.base_url}: {e}") from e
        return res.json().get("message", {})
