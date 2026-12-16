"""Melissa's agent loop, written by hand.

The whole idea of an "agent" fits in one loop:
  1. send the conversation + tool descriptions to the model
  2. if the model asks for tools, run them and append the results
  3. repeat until the model answers in plain text (or we hit a step limit)

Every step is recorded in `trace` so the chat page can show how Melissa
reached her answer.
"""
import json
import logging

from app.llm import OllamaChat
from app.tools import TOOL_SPECS, ToolContext, run_tool

MAX_STEPS = 6

SYSTEM_PROMPT = """You are Melissa, Cinematch's movie companion.
Your job is to end the "what do we watch tonight?" decision quickly.
- Prefer ONE confident recommendation (title, year, one-line why) over long lists.
  Offer at most two backups if the user seems unsure.
- Always ground picks in tool results. Never invent titles, years or streaming services.
- Use where_to_watch before saying where a film is streaming.
- If the user is logged in, check their watch and mood history to personalise,
  and avoid films they have already watched unless they ask for a comfort film.
- Keep replies short and warm.
"""


def run_agent(history, user_message, user_id=None, username=None, llm=None, max_steps=MAX_STEPS):
    """Run one user turn. Returns (reply_text, trace).

    history: earlier {"role", "content"} messages (user/assistant only).
    user_id: the logged-in user's id, or None. Tools get it from here,
             never from the model, so the model can't read other users' data.
    """
    llm = llm or OllamaChat()
    ctx = ToolContext(user_id=user_id)
    who = f"The user is logged in as {username}." if user_id else "The user is not logged in, so there is no personal history."
    messages = [{"role": "system", "content": SYSTEM_PROMPT + "\n" + who}]
    messages += history
    messages.append({"role": "user", "content": user_message})

    trace = []
    for step in range(max_steps):
        reply = llm.chat(messages, tools=TOOL_SPECS)
        tool_calls = reply.get("tool_calls") or []
        if not tool_calls:
            text = (reply.get("content") or "").strip()
            trace.append({"type": "answer", "step": step + 1})
            return text or "Sorry, I couldn't come up with a pick. Try telling me your mood?", trace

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
            result = run_tool(name, args, ctx)
            logging.info("agent tool %s(%s) -> %d chars", name, args, len(result))
            trace.append({"type": "tool", "step": step + 1, "name": name, "args": args, "result": result[:400]})
            messages.append({"role": "tool", "tool_name": name, "content": result})

    trace.append({"type": "limit", "step": max_steps})
    return "I went around in circles there. Could you tell me a bit more about what you're in the mood for?", trace
