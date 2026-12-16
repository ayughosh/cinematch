"""Melissa's agent loop, written by hand.

The whole idea of an "agent" fits in one loop:
  1. send the conversation + tool descriptions to the model
  2. if the model asks for tools, run them and append the results
  3. repeat until the model answers in plain text (or we hit a step limit)

Three tricks keep it fast on a laptop CPU:
  - Small talk ("hey, how are you?") skips tools entirely: one short call.
  - Before the loop we *prefetch* in code what Melissa almost always needs
    (history, films for a named mood, a named title and where it streams),
    so most movie asks finish in a single model call.
  - Replies are streamed word by word, so the first words appear quickly.

stream_agent() yields events for the chat page; run_agent() collects them.
Every step is recorded in a trace, with timings.
"""
import json
import logging
import re
import time

from app.llm import OllamaChat
from app.tools import TOOL_SPECS, TOOLS, ToolContext, run_tool

MAX_STEPS = 4

PERSONA = "You are Melissa, Cinematch's friendly movie companion."

SMALL_TALK_PROMPT = PERSONA + """ Chat naturally and warmly, like a friend, in 1-3 short sentences.
If it fits, offer to pick a movie for tonight. Don't recommend specific titles in small talk."""

SYSTEM_PROMPT = PERSONA + """ End the "what do we watch tonight?" decision fast.
- Give ONE confident pick: title (year), one-line why, and where it streams if known. At most two backups.
- Only recommend films from tool results or the facts below. Never invent titles or streaming services.
- If the facts below already answer the request, reply straight away without calling tools.
- Don't pick films the user already watched (unless they ask to rewatch something).
- Only state where a film streams if the facts say so; never guess a service.
- Don't repeat the user's message back to them. Keep replies under 70 words, warm and casual."""

# Words in a message that map to one of Cinematch's moods, for prefetching.
MOOD_WORDS = {
    "Happy": r"happy|cheer|funny|laugh|feel.?good|comedy",
    "Romantic": r"romanc|romantic|date night|love story|partner|girlfriend|boyfriend",
    "Thrilling": r"thrill|suspense|mystery|edge of",
    "Sad": r"\bsad\b|cry|tearjerk|emotional|heartbreak",
    "Intense": r"intense|action|adrenaline|sci.?fi|epic",
    "Tired": r"tired|exhausted|sleepy|cosy|cozy|chill|light|relax|easy",
}
MOVIE_WORDS = (r"movie|film|watch|stream|recommend|suggest|pick|show me|tonight|genre|actor|"
               r"netflix|prime|hotstar|series|anime|similar|like [A-Z0-9]|comfort|" + "|".join(MOOD_WORDS.values()))
TITLE_PATTERN = re.compile(
    r"(?i:similar to|something like|movies? like|films? like|stream|watch|about|is)\s+[\"“']?"
    r"((?:[A-Z0-9][\w'’:&-]*)(?:\s+(?:[A-Z0-9][\w'’:&-]*|(?:of|the|and|a|in|on|to)\b|\d+))*)")


def detect_mood(text):
    text = text.lower()
    for mood, pattern in MOOD_WORDS.items():
        if re.search(pattern, text):
            return mood
    return None


def detect_title(text):
    m = TITLE_PATTERN.search(text)
    return m.group(1).strip(" '\"”") if m else None


def is_small_talk(text):
    """Greetings and chit-chat: short messages with no sign of a movie request."""
    return len(text.split()) <= 15 and not re.search(MOVIE_WORDS, text, re.IGNORECASE)


class EchoFilter:
    """Tiny models sometimes start by repeating the user's message (plus the
    "/no_think" switch Ollama's qwen3 template adds). Hold back the first few
    words until we know, then drop the echo."""

    SWITCH = re.compile(r"\s*/no_think\b|\s*/think\b")

    def __init__(self, user_message):
        self.target = self._norm(user_message)
        self.buffer, self.decided = "", False

    @staticmethod
    def _norm(text):
        return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()

    def _strip_echo(self, text):
        out = self.SWITCH.sub("", text)
        if self.target and self._norm(out).startswith(self.target):
            for _ in self.target.split():
                out = re.sub(r"^\W*\w+", "", out, count=1)
            out = re.sub(r"^[\s!?.,:;-]+", "", out) or self.SWITCH.sub("", text)  # keep a reply that is only the echo
        return out

    def feed(self, text):
        if self.decided:
            return self.SWITCH.sub("", text)
        self.buffer += text
        norm = self._norm(self.SWITCH.sub("", self.buffer))
        still_echoing = self.target.startswith(norm) or (
            norm.startswith(self.target) and len(norm.split()) < len(self.target.split()) + 3)
        if self.target and still_echoing and not self.buffer.endswith("/"):
            return ""  # could still be an echo (or a half-written /no_think): wait
        if self.buffer.rstrip().endswith(("/", "/no", "/no_", "/no_th", "/no_thi", "/no_thin")):
            return ""
        self.decided = True
        return self._strip_echo(self.buffer)

    def flush(self):
        return "" if self.decided else self._strip_echo(self.buffer)


def clean_reply(text, user_message):
    f = EchoFilter(user_message)
    return (f.feed(text) + f.flush()).strip()


def _only_echo(text, user_message):
    norm = EchoFilter._norm(EchoFilter.SWITCH.sub("", text))
    return not norm or norm == EchoFilter._norm(user_message)


def _timed(fn, *args, **kwargs):
    start = time.perf_counter()
    result = fn(*args, **kwargs)
    return result, int((time.perf_counter() - start) * 1000)


def _prefetch(trace, name, args, ctx):
    result, ms = _timed(run_tool, name, args, ctx)
    trace.append({"type": "prefetch", "name": name, "args": args, "ms": ms, "result": result[:300]})
    return json.loads(result)


def build_context(user_message, ctx, trace):
    """Fetch likely-needed data in code (fast) instead of via model tool calls (slow)."""
    parts = []
    if ctx.user_id:
        items = _prefetch(trace, "get_watch_history", {"limit": 8}, ctx).get("watched", [])
        if items:
            parts.append("User recently watched: " + ", ".join(
                f"{w['title']}{' (comfort film)' if w['comfort_film'] else ''}" for w in items))
        moods = json.loads(run_tool("get_mood_history", {"days": 7}, ctx)).get("moods", [])
        if moods:
            parts.append("Moods picked this week: " + ", ".join(m["mood"] for m in moods[:5]))

    title = detect_title(user_message)
    if title:
        found = _prefetch(trace, "search_movies", {"query": title}, ctx).get("results", [])
        if found:
            top = found[0]
            where = _prefetch(trace, "where_to_watch", {"movie_id": top["id"]}, ctx)
            top["stream"] = where.get("stream", [])
            wants_similar = re.search(r"like|similar", user_message, re.IGNORECASE)
            if wants_similar and top.get("genres"):
                similar = []
                for genres in (top["genres"][:2], top["genres"][-1:]):  # both genres first, then the most specific one
                    found_similar = _prefetch(trace, "discover_movies", {"genres": genres, "match_all": True}, ctx).get("results", [])
                    similar += [m for m in found_similar if m["id"] != top["id"] and m not in similar]
                    if len(similar) >= 3:
                        break
                if similar:
                    parts.append(f"The user wants something SIMILAR to {top['title']}, so do NOT pick {top['title']} itself. "
                                 "Pick from these similar films (already fetched): " + json.dumps(similar, ensure_ascii=False))
            else:
                parts.append(f"Looked up '{title}': " + json.dumps(top, ensure_ascii=False))

    mood = detect_mood(user_message)
    if mood:
        results = _prefetch(trace, "discover_movies", {"mood": mood}, ctx).get("results", [])
        if results:
            parts.append(f"Candidates for a {mood.lower()} mood (already fetched): " + json.dumps(results, ensure_ascii=False))
    return "\n".join(parts)


def _text_tool_call(content):
    """Small models sometimes write a tool call as text instead of using the API.
    Recognise {"name": ..., "arguments": {...}} inside the text."""
    m = re.search(r"\{.*\"name\"\s*:\s*\"(\w+)\".*\}", content or "", re.DOTALL)
    if not m or m.group(1) not in TOOLS:
        return None
    try:
        data = json.loads(m.group(0))
    except json.JSONDecodeError:
        return None
    return [{"function": {"name": data.get("name"), "arguments": data.get("arguments") or data.get("parameters") or {}}}]


def stream_agent(history, user_message, user_id=None, username=None, llm=None, max_steps=MAX_STEPS):
    """Run one user turn, yielding events:
       {"type": "text", "text": ...}   words of the reply as they arrive
       {"type": "reset"}               discard streamed text (it was a tool call)
       {"type": "step", ...}           a trace entry
       {"type": "done", "reply": ..., "trace": [...]}
    """
    llm = llm or OllamaChat()
    ctx = ToolContext(user_id=user_id)
    started = time.perf_counter()
    trace = []

    def finish(reply):
        trace.append({"type": "total", "ms": int((time.perf_counter() - started) * 1000),
                      "model": getattr(llm, "model", "")})
        return {"type": "done", "reply": reply, "trace": trace}

    # Fast path: plain conversation, no tools, no lookups.
    if is_small_talk(user_message):
        messages = [{"role": "system", "content": SMALL_TALK_PROMPT}] + history[-4:] + [{"role": "user", "content": user_message}]
        t, text, echo = time.perf_counter(), "", EchoFilter(user_message)
        for kind, value in llm.chat_stream(messages, max_tokens=120):
            if kind == "text":
                if shown := echo.feed(value):
                    yield {"type": "text", "text": shown}
            else:
                text = clean_reply(value.get("content", ""), user_message)
        trace.append({"type": "chat", "ms": int((time.perf_counter() - t) * 1000)})
        yield finish(text.strip())
        return

    who = f"The user is {username} (logged in)." if user_id else "The user is not logged in."
    context = build_context(user_message, ctx, trace)
    for t in trace:
        yield {"type": "step", **t}
    system = SYSTEM_PROMPT + "\n" + who + ("\nFacts:\n" + context if context else "")
    messages = [{"role": "system", "content": system}] + history + [{"role": "user", "content": user_message}]

    for step in range(max_steps):
        t, reply, echo = time.perf_counter(), {}, EchoFilter(user_message)
        for kind, value in llm.chat_stream(messages, tools=TOOL_SPECS):
            if kind == "text":
                if shown := echo.feed(value):
                    yield {"type": "text", "text": shown}
            else:
                reply = value
        ms = int((time.perf_counter() - t) * 1000)
        tool_calls = reply.get("tool_calls") or []
        if not tool_calls and (tool_calls := _text_tool_call(reply.get("content")) or []):
            yield {"type": "reset"}
        if not tool_calls and step < max_steps - 1 and _only_echo(reply.get("content") or "", user_message):
            # The model just parroted the question back; nudge it once.
            yield {"type": "reset"}
            trace.append({"type": "think", "step": step + 1, "ms": ms})
            messages.append({"role": "system", "content": "Don't repeat the question. Give your pick now, using the facts above."})
            continue
        if not tool_calls:
            text = clean_reply(reply.get("content") or "", user_message)
            trace.append({"type": "answer", "step": step + 1, "ms": ms})
            yield finish(text or "Sorry, I couldn't come up with a pick. Try telling me your mood?")
            return

        if reply.get("content"):
            yield {"type": "reset"}  # text written alongside a tool call isn't the answer
        trace.append({"type": "think", "step": step + 1, "ms": ms})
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
            entry = {"type": "tool", "step": step + 1, "name": name, "args": args, "ms": tool_ms, "result": result[:300]}
            trace.append(entry)
            yield {"type": "step", **entry}
            messages.append({"role": "tool", "tool_name": name, "content": result})

    trace.append({"type": "limit", "step": max_steps})
    yield finish("I went around in circles there. Could you tell me a bit more about what you're in the mood for?")


def run_agent(history, user_message, user_id=None, username=None, llm=None, max_steps=MAX_STEPS):
    """Run one user turn without streaming. Returns (reply_text, trace)."""
    for event in stream_agent(history, user_message, user_id, username, llm, max_steps):
        if event["type"] == "done":
            return event["reply"], event["trace"]
