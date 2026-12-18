import json
import logging
import threading
import uuid

from flask import Blueprint, Response, jsonify, redirect, render_template, request, session, stream_with_context, url_for
from flask_login import current_user

from app.agent import run_agent, stream_agent
from app.llm import Cancelled, LLMError, OllamaChat, cancel_event

ai_bp = Blueprint("ai", __name__)

HISTORY_LIMIT = 12  # messages (6 turns) Melissa reads on every request
MESSAGE_CHARS = 600  # per message; keeps the prompt short and the session cookie under 4 KB
MODEL_DOWN = "⚠️ I can't reach my brain (the language model) right now. If Ollama is still downloading the model, give it a minute and try again."


# One running reply per chat. A newer message or Start over cancels the old one.
_running = {}
_running_lock = threading.Lock()


def _chat_id():
    if "cid" not in session:
        session["cid"] = uuid.uuid4().hex
    return session["cid"]


def _cancel(cid):
    with _running_lock:
        ev = _running.pop(cid, None)
    if ev is not None:
        ev.set()


def _who():
    if current_user.is_authenticated:
        return current_user.id, current_user.username
    return None, None


def _remember(user_input, reply, trace):
    history = session.get("chat", []) + [
        {"role": "user", "content": user_input[:MESSAGE_CHARS]},
        {"role": "assistant", "content": reply[:MESSAGE_CHARS]},
    ]
    session["chat"] = history[-HISTORY_LIMIT:]
    # Tool results are left out: they made the cookie big enough for browsers to drop it.
    session["last_trace"] = [{k: v for k, v in t.items() if k != "result"} for t in trace][:12]


def _clean_history(raw):
    """History the page sends: the chat exactly as the user sees it. Only plain user/assistant text."""
    if not isinstance(raw, list):
        return None
    history = []
    for m in raw[-HISTORY_LIMIT:]:
        if isinstance(m, dict) and m.get("role") in ("user", "assistant") and str(m.get("content", "")).strip():
            history.append({"role": m["role"], "content": str(m["content"])[:MESSAGE_CHARS]})
    return history


@ai_bp.route("/ai-agent")
def ai_agent():
    # Load the model in the background while the user is typing.
    threading.Thread(target=OllamaChat().warm_up, daemon=True).start()
    _chat_id()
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
    data = request.get_json(silent=True) or {}
    user_input = str(data.get("message", "")).strip()[:1000]
    if not user_input:
        return jsonify({"error": "empty message"}), 400
    # Prefer the chat the page shows; it can't miss a turn whose save hasn't landed yet.
    history = _clean_history(data.get("history"))
    if history is None:
        history = session.get("chat", [])[-HISTORY_LIMIT:]
    user_id, username = _who()
    cid = _chat_id()
    _cancel(cid)  # the page only sends one at a time, but a second tab or a retry might not
    cancel = threading.Event()
    with _running_lock:
        _running[cid] = cancel

    def events():
        cancel_event.set(cancel)
        try:
            for event in stream_agent(history, user_input, user_id=user_id, username=username):
                yield json.dumps(event, default=str) + "\n"
        except (Cancelled, GeneratorExit):
            cancel.set()  # also stops the model if the browser went away
            return
        except LLMError as e:
            logging.error(e)
            yield json.dumps({"type": "done", "reply": MODEL_DOWN, "trace": [], "error": True}) + "\n"
        finally:
            with _running_lock:
                if _running.get(cid) is cancel:
                    del _running[cid]

    return Response(stream_with_context(events()), mimetype="application/x-ndjson",
                    headers={"X-Accel-Buffering": "no", "Cache-Control": "no-cache"})


@ai_bp.route("/ai-chat/save", methods=["POST"])
def ai_chat_save():
    """The cookie session can't change mid-stream, so the page saves the finished turn here."""
    data = request.get_json(silent=True) or {}
    user_input, reply = str(data.get("message", "")), str(data.get("reply", ""))
    trace = data.get("trace") if isinstance(data.get("trace"), list) else []
    if user_input and reply:
        _remember(user_input, reply, [t for t in trace if isinstance(t, dict)])
    return jsonify({"ok": True})


@ai_bp.route("/ai-chat/reset", methods=["POST"])
def ai_reset():
    _cancel(session.get("cid"))
    session.pop("chat", None)
    session.pop("last_trace", None)
    return redirect(url_for("ai.ai_agent"))
