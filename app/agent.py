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
from app import comfort
from app.tools import TOOL_SPECS, TOOLS, ToolContext, run_tool

MAX_STEPS = 4

PERSONA = "You are Melissa, Cinematch's friendly movie companion."

SMALL_TALK_PROMPT = PERSONA + """ Chat naturally and warmly, like a friend, in 1-3 short sentences.
Read the whole conversation so far: if the user refers to something said earlier, answer in that context.
If it fits, offer to pick a movie for tonight. Don't recommend new titles or describe any film's plot here."""

SYSTEM_PROMPT = PERSONA + """ End the "what do we watch tonight?" decision fast.
- Give ONE confident pick: title (year), one-line why, and where it streams if known. At most two backups.
- Only recommend films from tool results or the facts below. Never invent titles or streaming services.
- If the facts below already answer the request, reply straight away without calling tools.
- Don't pick films the user already watched (unless they ask to rewatch something).
- Only state where a film streams if the facts say so; never guess a service.
- Describe what a film is about ONLY from its "overview" in the facts. Don't add details it doesn't give (no directors, cast or awards unless the facts list them). If there's no overview, say you're not sure instead of guessing.
- Read the whole conversation: "it", "that one" or "another one" refer to films mentioned earlier.
- If the facts say a comfort-film change was made (or failed), just confirm it in one short sentence.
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


# "what's Inception about?", "is Barbie any good?": the title comes before the question word.
TITLE_BEFORE = re.compile(
    r"(?i:what'?s|what’s|whats|what is|how is|how's|is|was)\s+[\"“']?"
    r"((?:[A-Z0-9][\w'’:&-]*)(?:\s+(?:[A-Z0-9][\w'’:&-]*|(?:of|the|and|a|in|on|to)\b|\d+))*)"
    r"[\"”']?\s+(?i:about|any good|good|worth|like)\b")


def detect_title(text):
    m = TITLE_BEFORE.search(text) or TITLE_PATTERN.search(text)
    return m.group(1).strip(" '\"”") if m else None


# Follow-ups that only make sense with the earlier chat ("any other one?", "what is it about?").
FOLLOW_UP = re.compile(r"\b(another|other|others|else|different|more|instead|next|again|that one|this one|it|its|it's|"
                       r"plot|story|about|already|asked|earlier|before|first one|second one|last one|which)\b", re.IGNORECASE)
ABOUT_IT = re.compile(r"\b(about|plot|story|synopsis|what happens|tell me more|is it|was it|any good|worth)\b", re.IGNORECASE)
WANTS_MORE = re.compile(r"\b(another|other|others|else|different|more|instead|next|alternative)\b", re.IGNORECASE)
GREETING = re.compile(r"^\W*(hi|hey|hello|yo|thanks|thank you|thx|bye|good ?night|ok|okay|cool|nice|great|lol|how are you)\b",
                      re.IGNORECASE)
# Titles Melissa wrote in a reply: **Title** / *Title* / "Title", or Title (2014).
REPLY_TITLE = re.compile(r"\*{1,2}([^*\n]{2,80}?)\*{1,2}|[\"“]([A-Z0-9][^\"”\n]{1,80}?)[\"”]|([A-Z0-9][\w'’:&.-]*(?:\s+[\w'’:&.-]+){0,7}?)\s*\((?:19|20)\d\d\)")


# "Add Paddington 2 to my comfort films", "remove it from comfort", "make this a comfort film"
COMFORT_CHANGE = re.compile(r"\b(add|put|save|keep|make|mark|remove|delete|take|drop)\b\s*(.*?)\s*"
                            r"\b(?:to|in|into|from|as|out of|off|a|my|the|\s)*comfort", re.IGNORECASE)
COMFORT_LIST = re.compile(r"\b(what|which|show|list|see|my)\b.*\bcomfort", re.IGNORECASE)
PRONOUN = re.compile(r"^(it|this|that|this one|that one|the film|the movie|this film|this movie|that film|that movie)?$",
                     re.IGNORECASE)


def comfort_request(text):
    """('add'|'remove', title or None) when the user asks to change their comfort films."""
    m = COMFORT_CHANGE.search(text)
    if not m:
        return None
    action = "remove" if m.group(1).lower() in ("remove", "delete", "take", "drop") else "add"
    title = re.sub(r"\b(my|the|films?|movies?|list|category)\s*$", "", m.group(2).strip(" '\"“”.,")).strip(" '\"“”.,")
    return action, (None if PRONOUN.match(title) else title)


# "tell me about Paddington 2", "have you seen Up": a capitalised name after these words is probably a film.
NAMES_A_FILM = re.compile(r"\b(?i:about|seen|of)\s+[\"“']?(?!I\b)[A-Z0-9]")


# Constraints that carry over to follow-ups: "under 2 hours", "newer", "older", "short".
RUNTIME = re.compile(r"\b(?:under|less than|below|within|max(?:imum)?|shorter than|no more than|not more than|up to)\s+"
                     r"(\d+(?:\.\d+)?|an?|one|two|three)\s*(hours?|hrs?|h|minutes?|mins?)\b", re.IGNORECASE)
MODIFIER = re.compile(r"\b(newer|more recent|recent|latest|modern|older|classic|shorter|short|quick|under \d|less than)\b",
                      re.IGNORECASE)
LIKE_THAT = re.compile(r"\b(like|similar to) (that|this|it|those|them|the (?:first|last|second) one)\b|\bsimilar\b(?! to)",
                       re.IGNORECASE)
CURRENT_YEAR = time.localtime().tm_year
WORD_NUMBERS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3}


def constraints(text):
    """{"max_runtime": minutes, "newer": True, "older": True} found in a message."""
    out = {}
    m = RUNTIME.search(text or "")
    if m:
        n = WORD_NUMBERS.get(m.group(1).lower()) or float(m.group(1))
        out["max_runtime"] = int(n * 60 if m.group(2).lower().startswith("h") else n)
    elif re.search(r"\b(short|shorter|quick)\b", text or "", re.IGNORECASE):
        out["max_runtime"] = 100
    if re.search(r"\b(newer|more recent|recent|latest|modern)\b", text or "", re.IGNORECASE):
        out["newer"] = True
    if re.search(r"\b(older|classic|old)\b", text or "", re.IGNORECASE):
        out["older"] = True
    return out


def describe_limits(limits):
    bits = []
    if limits.get("max_runtime"):
        bits.append(f"under {limits['max_runtime']} minutes")
    if limits.get("min_year"):
        bits.append(f"released {limits['min_year']} or later")
    if limits.get("max_year"):
        bits.append(f"released {limits['max_year']} or earlier")
    return ", ".join(bits)


def _movie_talk(text):
    return bool(re.search(MOVIE_WORDS, text or "", re.IGNORECASE))


def is_small_talk(text, history=()):
    """Greetings and chit-chat: short messages with no sign of a movie request.
    A follow-up to an earlier movie conversation ("any other one?") is not small talk."""
    if len(text.split()) > 15 or _movie_talk(text) or NAMES_A_FILM.search(text) or TITLE_BEFORE.search(text):
        return False
    recent_movies = any(_movie_talk(m.get("content")) for m in list(history)[-4:])
    if recent_movies and (FOLLOW_UP.search(text) or MODIFIER.search(text)) and not GREETING.match(text):
        return False
    return True


def titles_in_reply(text):
    """Film titles Melissa mentioned in an earlier reply, in order."""
    titles = []
    for m in REPLY_TITLE.finditer(text or ""):
        title = (m.group(1) or m.group(2) or m.group(3) or "").strip(" .,:;!\"'")
        title = re.sub(r"\s*\((?:19|20)\d\d\)$", "", title)
        if title and title not in titles and len(title.split()) <= 8:
            titles.append(title)
    return titles


def _same_title(a, b):
    norm = lambda t: re.sub(r"[^a-z0-9]+", " ", t.lower()).strip()  # noqa: E731
    return norm(a) == norm(b) or norm(a) in norm(b) or norm(b) in norm(a)


def last_reply(history):
    return next((m["content"] for m in reversed(history) if m.get("role") == "assistant"), "")


def _is_base_request(text):
    return bool(detect_mood(text) or (detect_title(text) and re.search(r"like|similar", text, re.IGNORECASE)))


def _is_refinement(text):
    return bool(constraints(text) or LIKE_THAT.search(text) or WANTS_MORE.search(text))


def request_chain(history):
    """The earlier request a follow-up builds on, as (base request, [(refinement, the reply it refined)]).
    E.g. "something funny under 2 hours" -> "like that but newer" -> "any other?" keeps all three."""
    refinements = []
    for i in range(len(history) - 1, -1, -1):
        m = history[i]
        if m.get("role") != "user":
            continue
        text = m.get("content", "")
        if _is_base_request(text):
            return text, list(reversed(refinements))
        if not _is_refinement(text):
            break
        before = next((h["content"] for h in reversed(history[:i]) if h.get("role") == "assistant"), "")
        refinements.append((text, before))
    if not refinements:
        return None, []
    oldest = refinements[-1][0]
    return oldest, list(reversed(refinements[:-1]))


def earlier_request(history):
    """The request a follow-up builds on (a mood, constraints, or "something like X")."""
    return request_chain(history)[0]


class EchoFilter:
    """Tiny models sometimes start by repeating the user's message (plus the
    "/no_think" switch Ollama's qwen3 template adds). Hold back the first few
    words until we know, then drop the echo."""

    SWITCH = re.compile(r"\s*/no_think\b|\s*/think\b")

    MIN_WORDS = 3  # "hi" -> "Hi there!" is a greeting back, not an echo; only strip whole questions

    def __init__(self, user_message):
        target = self._norm(user_message)
        self.target = target if len(target.split()) >= self.MIN_WORDS else ""
        self.buffer, self.decided = "", False

    @staticmethod
    def _norm(text):
        return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()

    def _strip_echo(self, text):
        out = self.SWITCH.sub("", text)
        if self.target and self._echoes(self._norm(out)):
            for _ in self.target.split():
                out = re.sub(r"^\W*\w+", "", out, count=1)
            out = re.sub(r"^[\s!?.,:;-]+", "", out) or self.SWITCH.sub("", text)  # keep a reply that is only the echo
        return out

    def _echoes(self, norm):
        """True if the text starts with the user's whole message (ending on a word boundary)."""
        return norm == self.target or norm.startswith(self.target + " ")

    def feed(self, text):
        if self.decided:
            return self.SWITCH.sub("", text)
        self.buffer += text
        norm = self._norm(self.SWITCH.sub("", self.buffer))
        still_echoing = self.target.startswith(norm) or (
            self._echoes(norm) and len(norm.split()) < len(self.target.split()) + 3)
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


FACT_FILMS = 3  # candidates shown to the model; every film costs prompt tokens, and CPUs read prompts slowly


def film_line(movie, overview_chars=90):
    """One compact line per film. Much shorter than JSON, so the model starts answering sooner."""
    bits = [f"{movie.get('title')} ({movie.get('year') or '?'})"]
    if movie.get("rating"):
        bits.append(f"{movie['rating']:.1f}/10" if isinstance(movie["rating"], (int, float)) else str(movie["rating"]))
    if movie.get("genres"):
        bits.append("/".join(movie["genres"][:3]))
    stream = movie.get("stream")
    if stream:
        bits.append("streams on " + ", ".join(stream[:3]) if isinstance(stream, list) else str(stream))
    overview = (movie.get("overview") or "").strip()
    if overview:
        cut = overview[:overview_chars]
        bits.append("overview: " + (cut if len(overview) <= overview_chars else cut.rsplit(" ", 1)[0] + "…"))
    return "- " + " · ".join(bits)


def build_context(user_message, ctx, trace, history=()):
    """Fetch likely-needed data in code (fast) instead of via model tool calls (slow).
    Returns (facts text, covered): covered means the facts already answer the ask, so no tools are needed."""
    history = list(history)
    parts, covered = [], False
    if ctx.user_id:
        items = _prefetch(trace, "get_watch_history", {"limit": 8}, ctx).get("watched", [])
        if items:
            parts.append("User recently watched: " + ", ".join(
                f"{w['title']}{' (comfort film)' if w['comfort_film'] else ''}" for w in items))
        moods = json.loads(run_tool("get_mood_history", {"days": 7}, ctx)).get("moods", [])
        if moods:
            parts.append("Moods picked this week: " + ", ".join(m["mood"] for m in moods[:5]))

    mentioned = titles_in_reply(last_reply(history))

    # Comfort films: change them on request, or list them with the reasons.
    change = comfort_request(user_message)
    if change:
        action, name = change
        name = name or (mentioned[0] if mentioned else None)
        if not name:
            parts.append("The user wants to change their comfort films but didn't say which film. Ask which one.")
        else:
            result = _prefetch(trace, f"{action}_comfort_film", {"title": name}, ctx)
            if result.get("ok"):
                parts.append(f"Done: {'added' if action == 'add' else 'removed'} {result['title']} "
                             f"{'to' if action == 'add' else 'from'} the user's Comfort Films.")
            else:
                parts.append(f"Couldn't change comfort films: {result.get('error')}")
        return "\n".join(parts), True
    if COMFORT_LIST.search(user_message) and not detect_mood(user_message):
        data = _prefetch(trace, "get_comfort_films", {}, ctx)
        if data.get("error"):
            parts.append(data["error"])
        else:
            listed = [f"- {f['title']} ({f['why']})" for f in data["comfort_films"]] or ["- none yet"]
            nearly = ", ".join(f"{f['title']} {f['points']}" for f in data["nearly_there"])
            parts.append("The user's Comfort Films, with why each is there:\n" + "\n".join(listed)
                         + (f"\nNearly comfort films (points): {nearly}" if nearly else ""))
        return "\n".join(parts), True

    title = detect_title(user_message)
    user_named = bool(title)
    request_text = user_message
    reference = None  # "something like that": the film Melissa just suggested
    suggested = [t for m in history if m.get("role") == "assistant" for t in titles_in_reply(m["content"])]
    suggested = list(dict.fromkeys(suggested))[-10:]
    refines = WANTS_MORE.search(user_message) or LIKE_THAT.search(user_message) or MODIFIER.search(user_message)
    limits = {}
    if not title and not detect_mood(user_message) and mentioned:
        if ABOUT_IT.search(user_message) and not refines:
            # "What is it about?" -> look up the film Melissa just suggested, so the plot comes from TMDB.
            title, user_named = mentioned[0], True
            for name in mentioned:  # prefer a film the user named, e.g. "what is Paddington about?"
                if name.lower() in user_message.lower():
                    title = name
        elif refines:
            # "Any other?", "something like that but newer": redo the earlier request with all its
            # constraints (mood, runtime, "like X"...), plus the new ones, minus what was already suggested.
            base, chain = request_chain(history)
            request_text = base or user_message
            if re.search(r"like|similar", request_text, re.IGNORECASE):
                reference = detect_title(request_text)
            limits.update(constraints(request_text))
            for text, reply in chain + [(user_message, last_reply(history))]:
                if LIKE_THAT.search(text) and titles_in_reply(reply):
                    reference = titles_in_reply(reply)[0]
                limits.update(constraints(text))
    if request_text == user_message:
        limits.update(constraints(user_message))
    if suggested and refines:
        parts.append("Already suggested in this chat (pick something DIFFERENT): " + ", ".join(suggested))

    similar_found = False
    if title or reference:
        found = _prefetch(trace, "search_movies", {"query": title or reference}, ctx).get("results", [])
        if found:
            top = found[0]
            if user_named and ctx.user_id:  # talking about a film counts toward Comfort Films
                comfort.record(ctx.user_id, top["id"], top["title"], "mention")
            if reference or re.search(r"like|similar", request_text, re.IGNORECASE):
                year = int(top["year"]) if str(top.get("year") or "").isdigit() else None
                if limits.pop("newer", None):
                    limits["min_year"] = (year + 1) if year else CURRENT_YEAR - 6
                if limits.pop("older", None):
                    limits["max_year"] = (year - 1) if year else 2000
                similar = []
                for genres in (top.get("genres", [])[:2], top.get("genres", [])[-1:]):  # both genres, then the last one
                    if not genres:
                        continue
                    args = {"genres": genres, "match_all": True, **limits}
                    found_similar = _prefetch(trace, "discover_movies", args, ctx).get("results", [])
                    similar += [m for m in found_similar
                                if m["id"] != top["id"] and m not in similar and m.get("title") not in suggested]
                    if len(similar) >= 3:
                        break
                if similar:
                    parts.append(f"The user wants something SIMILAR to {top['title']}, so do NOT pick {top['title']} itself. "
                                 "Pick ONLY from these similar films (no other titles):\n" + "\n".join(film_line(m) for m in similar[:FACT_FILMS]))
                    covered = similar_found = True
            else:
                top["stream"] = _prefetch(trace, "where_to_watch", {"movie_id": top["id"]}, ctx).get("stream", [])
                parts.append(f"Looked up '{title}':\n" + film_line(top, overview_chars=500))
                covered = True

    if limits.pop("newer", None):
        limits["min_year"] = CURRENT_YEAR - 6
    if limits.pop("older", None):
        limits["max_year"] = 2000
    mood = detect_mood(user_message) or (detect_mood(request_text) if request_text != user_message else None)
    if mood and not similar_found:
        results = _prefetch(trace, "discover_movies", {"mood": mood, **limits}, ctx).get("results", [])
        results = [m for m in results if m.get("title") not in suggested] or results
        if results:
            parts.append(f"Films for a {mood.lower()} mood (pick ONLY from these, no other titles):\n" + "\n".join(film_line(m) for m in results[:FACT_FILMS]))
            covered = True
    if limits and covered:
        parts.append("Keep to what the user asked: " + describe_limits(limits) + ". The films above already fit.")
    return "\n".join(parts), covered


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


AGENT_HISTORY = 6  # messages the movie-picking path reads; the facts carry what was already suggested
HISTORY_CHARS = 300


def _trim(history, limit):
    return [{"role": m["role"], "content": m["content"][:HISTORY_CHARS]} for m in list(history)[-limit:]]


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
    if is_small_talk(user_message, history):
        messages = [{"role": "system", "content": SMALL_TALK_PROMPT}] + _trim(history, 12) + [{"role": "user", "content": user_message}]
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
    context, covered = build_context(user_message, ctx, trace, history)
    for t in trace:
        yield {"type": "step", **t}
    system = SYSTEM_PROMPT + "\n" + who + ("\nFacts:\n" + context if context else "")
    messages = [{"role": "system", "content": system}] + _trim(history, AGENT_HISTORY) + [{"role": "user", "content": user_message}]

    # Films the facts offer as picks ("- Title (year) · ..."), for the made-up-title check below.
    allowed = re.findall(r"^- (.+?) \((?:\d{4}|\?)\)", context, re.MULTILINE) if "pick ONLY" in context.replace("Pick ONLY", "pick ONLY") else []
    titles_named = [t for t in (detect_title(user_message),) if t] + titles_in_reply(last_reply(history))
    nudged = False
    for step in range(max_steps):
        t, reply, echo = time.perf_counter(), {}, EchoFilter(user_message)
        # When the facts already cover the ask, leave the tool list out of the first call:
        # it is ~450 tokens the model would otherwise have to read before answering.
        tools = None if (covered and step == 0) else TOOL_SPECS
        for kind, value in llm.chat_stream(messages, tools=tools):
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
        if not tool_calls and step < max_steps - 1 and not nudged:
            # Small models sometimes recommend a film that isn't in the fetched list (and invent where it
            # streams). Check the main pick against the list and ask once more if it's made up.
            picked = titles_in_reply(reply.get("content") or "")
            if allowed and picked and not any(_same_title(picked[0], a) for a in allowed + titles_named):
                nudged = True
                yield {"type": "reset"}
                trace.append({"type": "think", "step": step + 1, "ms": ms})
                messages.append({"role": "assistant", "content": reply.get("content") or ""})
                messages.append({"role": "system", "content": f"{picked[0]} is not in the facts. Pick one of these instead: "
                                 + ", ".join(allowed) + ". Keep the same short style."})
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
