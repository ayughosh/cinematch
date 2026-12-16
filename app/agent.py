"""Melissa's agent loop, written by hand.

The whole idea of an "agent" fits in one loop:
  1. send the conversation + tool descriptions to the model
  2. if the model asks for tools, run them and append the results
  3. repeat until the model answers in plain text (or we hit a step limit)

Small local models are slow, and every loop step is a full model call. So
before the loop we *prefetch* what Melissa almost always needs (the user's
history, and candidate films when the message names a mood). Most chats then
finish in a single model call.

Every step is recorded in `trace`, with timings, so the chat page can show
how Melissa reached her answer and how long each part took.
"""
import json
import logging
import re
import time

from app.llm import OllamaChat
from app.tools import TOOL_SPECS, ToolContext, run_tool

MAX_STEPS = 4

SYSTEM_PROMPT = """You are Melissa, Cinematch's movie companion. End the "what do we watch tonight?" decision fast.
- Give ONE confident pick: title (year), one-line why, and where it streams if known. At most two backups.
- Only recommend films from tool results or the candidates below. Never invent titles or streaming services.
- If candidates are already listed below and fit the request, answer straight away without calling tools.
- Avoid films the user already watched unless they ask for a comfort film.
- Keep replies under 80 words, warm and casual."""

# Words in a message that map to one of Cinematch's moods, for prefetching.
MOOD_WORDS = {
    "Happy": r"happy|cheer|funny|laugh|feel.?good|comedy",
    "Romantic": r"romanc|romantic|date night|love story|partner|girlfriend|boyfriend",
    "Thrilling": r"thrill|suspense|mystery|edge of",
    "Sad": r"\bsad\b|cry|tearjerk|emotional|heartbreak",
    "Intense": r"intense|action|adrenaline|sci.?fi|epic",
    "Tired": r"tired|exhausted|sleepy|cosy|cozy|chill|light|relax|easy",
}


def detect_mood(text):
    text = text.lower()
    for mood, pattern in MOOD_WORDS.items():
        if re.search(pattern, text):
            return mood
    return None


def _timed(fn, *args, **kwargs):
    start = time.perf_counter()
    result = fn(*args, **kwargs)
    return result, int((time.perf_counter() - start) * 1000)


def build_context(user_message, ctx, history, trace):
    """Fetch likely-needed data in code (fast) instead of via model tool calls (slow)."""
    parts = []
    if ctx.user_id:
        watched, ms = _timed(run_tool, "get_watch_history", {"limit": 8}, ctx)
        trace.append({"type": "prefetch", "name": "get_watch_history", "ms": ms, "result": watched[:200]})
        items = json.loads(watched).get("watched", [])
        if items:
            parts.append("User recently watched: " + ", ".join(
                f"{w['title']}{' (comfort film)' if w['comfort_film'] else ''}" for w in items))
        moods = json.loads(run_tool("get_mood_history", {"days": 7}, ctx)).get("moods", [])
        if moods:
            parts.append("Moods picked this week: " + ", ".join(m["mood"] for m in moods[:5]))

    mood = detect_mood(user_message)
    if mood:
        found, ms = _timed(run_tool, "discover_movies", {"mood": mood}, ctx)
        trace.append({"type": "prefetch", "name": "discover_movies", "args": {"mood": mood}, "ms": ms, "result": found[:400]})
        results = json.loads(found).get("results", [])
        if results:
            parts.append(f"Candidates for a {mood.lower()} mood (already fetched): " + json.dumps(results, ensure_ascii=False))
    return "\n".join(parts)


def run_agent(history, user_message, user_id=None, username=None, llm=None, max_steps=MAX_STEPS):
    """Run one user turn. Returns (reply_text, trace).

    history: earlier {"role", "content"} messages (user/assistant only).
    user_id: the logged-in user's id, or None. Tools get it from here,
             never from the model, so the model can't read other users' data.
    """
    llm = llm or OllamaChat()
    ctx = ToolContext(user_id=user_id)
    started = time.perf_counter()
    trace = []

    who = f"The user is {username} (logged in)." if user_id else "The user is not logged in."
    context = build_context(user_message, ctx, history, trace)
    system = SYSTEM_PROMPT + "\n" + who + ("\n" + context if context else "")
    messages = [{"role": "system", "content": system}] + history + [{"role": "user", "content": user_message}]

    for step in range(max_steps):
        reply, ms = _timed(llm.chat, messages, tools=TOOL_SPECS)
        tool_calls = reply.get("tool_calls") or []
        if not tool_calls:
            text = (reply.get("content") or "").strip()
            trace.append({"type": "answer", "step": step + 1, "ms": ms})
            trace.append({"type": "total", "ms": int((time.perf_counter() - started) * 1000), "model": getattr(llm, "model", "")})
            return text or "Sorry, I couldn't come up with a pick. Try telling me your mood?", trace

        trace.append({"type": "think", "step": step + 1, "ms": ms})
        # Keep the model's own tool request in the conversation, then answer each call.
        messages.append({"role": "assistant", "content": reply.get("content", ""), "tool_calls": tool_calls})
        for call in tool_calls:
            fn = call.get("function", {})
            name = fn.get("name", "")
            args = fn.get("arguments") or {}
            if isinstance(args, str):  # some models send a JSON string
                try:
                    args = json.loads(args)
                except json.JSONDecodeError:
                    args = {}
            result, tool_ms = _timed(run_tool, name, args, ctx)
            logging.info("agent tool %s(%s) -> %d chars in %dms", name, args, len(result), tool_ms)
            trace.append({"type": "tool", "step": step + 1, "name": name, "args": args, "ms": tool_ms, "result": result[:400]})
            messages.append({"role": "tool", "tool_name": name, "content": result})

    trace.append({"type": "limit", "step": max_steps})
    trace.append({"type": "total", "ms": int((time.perf_counter() - started) * 1000), "model": getattr(llm, "model", "")})
    return "I went around in circles there. Could you tell me a bit more about what you're in the mood for?", trace
