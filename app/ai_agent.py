import json
import logging
import threading

from flask import Blueprint, Response, jsonify, redirect, render_template, request, session, stream_with_context, url_for
from flask_login import current_user

from app.agent import run_agent, stream_agent
from app.llm import LLMError, OllamaChat

ai_bp = Blueprint("ai", __name__)

HISTORY_LIMIT = 8  # messages kept in the (cookie) session for follow-up questions
MODEL_DOWN = "⚠️ I can't reach my brain (the language model) right now. If Ollama is still downloading the model, give it a minute and try again."


def _who():
    if current_user.is_authenticated:
        return current_user.id, current_user.username
    return None, None


def _remember(user_input, reply, trace):
    history = session.get("chat", []) + [
        {"role": "user", "content": user_input[:1000]},
        {"role": "assistant", "content": reply[:1000]},
    ]
    session["chat"] = history[-HISTORY_LIMIT:]
    session["last_trace"] = [
        {k: (str(v)[:160] if k == "result" else v) for k, v in t.items()} for t in trace
    ][:12]


@ai_bp.route("/ai-agent")
def ai_agent():
    # Load the model in the background while the user is typing.
    threading.Thread(target=OllamaChat().warm_up, daemon=True).start()
    return render_template(
        "ai_agent.html", chat=session.get("chat", []), trace=session.get("last_trace", [])
    )


@ai_bp.route("/ai-chat", methods=["POST"])
def ai_chat():
    """Non-JavaScript fallback: waits for the whole reply, then reloads the page."""
    user_input = request.form.get("user_input", "").strip()
    if not user_input:
        return redirect(url_for("ai.ai_agent"))
    user_id, username = _who()
    try:
        reply, trace = run_agent(session.get("chat", []), user_input, user_id=user_id, username=username)
    except LLMError as e:
        logging.error(e)
        reply, trace = MODEL_DOWN, []
    _remember(user_input, reply, trace)
    return redirect(url_for("ai.ai_agent"))


@ai_bp.route("/ai-chat/stream", methods=["POST"])
def ai_chat_stream():
    """Streams the reply as newline-delimited JSON events (see agent.stream_agent)."""
    user_input = (request.get_json(silent=True) or {}).get("message", "").strip()[:1000]
    if not user_input:
        return jsonify({"error": "empty message"}), 400
    history = session.get("chat", [])
    user_id, username = _who()

    def events():
        try:
            for event in stream_agent(history, user_input, user_id=user_id, username=username):
                yield json.dumps(event, default=str) + "\n"
        except LLMError as e:
            logging.error(e)
            yield json.dumps({"type": "done", "reply": MODEL_DOWN, "trace": [], "error": True}) + "\n"

    return Response(stream_with_context(events()), mimetype="application/x-ndjson",
                    headers={"X-Accel-Buffering": "no", "Cache-Control": "no-cache"})


@ai_bp.route("/ai-chat/save", methods=["POST"])
def ai_chat_save():
    """The cookie session can't change mid-stream, so the page saves the finished turn here."""
    data = request.get_json(silent=True) or {}
    user_input, reply = str(data.get("message", ""))[:1000], str(data.get("reply", ""))[:1000]
    trace = data.get("trace") if isinstance(data.get("trace"), list) else []
    if user_input and reply:
        _remember(user_input, reply, [t for t in trace if isinstance(t, dict)])
    return jsonify({"ok": True})


@ai_bp.route("/ai-chat/reset", methods=["POST"])
def ai_reset():
    session.pop("chat", None)
    session.pop("last_trace", None)
    return redirect(url_for("ai.ai_agent"))
