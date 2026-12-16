import logging
import threading

from flask import Blueprint, redirect, render_template, request, session, url_for
from flask_login import current_user

from app.agent import run_agent
from app.llm import LLMError, OllamaChat

ai_bp = Blueprint("ai", __name__)

HISTORY_LIMIT = 8  # messages kept in the (cookie) session for follow-up questions


@ai_bp.route("/ai-agent")
def ai_agent():
    # Load the model in the background while the user is typing.
    threading.Thread(target=OllamaChat().warm_up, daemon=True).start()
    return render_template(
        "ai_agent.html", chat=session.get("chat", []), trace=session.get("last_trace", [])
    )


@ai_bp.route("/ai-chat", methods=["POST"])
def ai_chat():
    user_input = request.form.get("user_input", "").strip()
    if not user_input:
        return redirect(url_for("ai.ai_agent"))

    history = session.get("chat", [])
    if current_user.is_authenticated:
        user_id, username = current_user.id, current_user.username
    else:
        user_id, username = None, None

    try:
        reply, trace = run_agent(history, user_input, user_id=user_id, username=username)
    except LLMError as e:
        logging.error(e)
        reply, trace = "⚠️ I can't reach my brain (the language model) right now. Please try again in a minute.", []

    history = history + [
        {"role": "user", "content": user_input[:1000]},
        {"role": "assistant", "content": reply[:1000]},
    ]
    session["chat"] = history[-HISTORY_LIMIT:]
    session["last_trace"] = [
        {k: (str(v)[:160] if k == "result" else v) for k, v in t.items()} for t in trace
    ]
    return redirect(url_for("ai.ai_agent"))


@ai_bp.route("/ai-chat/reset", methods=["POST"])
def ai_reset():
    session.pop("chat", None)
    session.pop("last_trace", None)
    return redirect(url_for("ai.ai_agent"))
