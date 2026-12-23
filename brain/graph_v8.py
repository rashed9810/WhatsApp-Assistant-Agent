"""
graph_v8.py — STEPS 6 + 7 plugged into the Step 5 flowchart.

The draft and ground boxes are reused from graph.py unchanged. New: understand reads voice
notes and photos, analyse finds out what the person needs, decide has a few extra rules.

    START -> understand -> identify -> analyse -> draft -> ground -> decide -> END
                 │                        │         │                   ▲
                 └── can't read it ───────┼─────────┴── AI error ───────┤
                                          └── just "ok 👍", no reply ────┘
"""

import os
from datetime import datetime
from typing import Optional

from langgraph.graph import END, START, StateGraph

import graph as v5
import grounding
import intent
import media

# A voice note can be misheard and a photo description can be wrong, so replies to them wait
# for you. Set VOICE_AUTO_SEND=1 in .env to treat voice notes like text. Photos always wait.
VOICE_AUTO_SEND = os.getenv("VOICE_AUTO_SEND", "0") == "1"


class AgentState(v5.AgentState, total=False):
    media_base64: Optional[str]    # input: the voice note or photo
    media_error: Optional[str]     # understand
    analysis: Optional[dict]       # analyse
    analysis_error: Optional[str]  # analyse


# ---------- nodes ----------

def understand(state: AgentState) -> dict:
    msg_type, text = state.get("msg_type", "chat"), (state.get("text") or "").strip()
    if msg_type == "chat" and text:
        return {"understood_text": text, "trace": ["understand: text message"]}
    try:
        words = media.to_text(msg_type, state.get("media_base64"), caption=text)
    except media.MediaError as err:
        return {"understood_text": None, "media_error": str(err), "trace": [f"understand: {err}"]}
    return {"understood_text": words, "trace": [f"understand: {words[:150]}"]}


def analyse(state: AgentState) -> dict:
    try:
        conversation = grounding.conversation_block(state["contact"], state["understood_text"],
                                                    state.get("message_id"))
        a = intent.analyse(state["contact"], conversation)
    except Exception as err:
        return {"analysis": None, "analysis_error": f"{type(err).__name__}: {err}"[:200],
                "trace": [f"analyse: AI error ({type(err).__name__})"]}
    return {"analysis": a, "analysis_error": None,
            "trace": [f"analyse: {a['intent']}, urgency {a['urgency']}"
                      f"{', sensitive' if a['sensitive'] else ''} - {a['summary']}"]}


def decide(state: AgentState) -> dict:
    if state.get("media_error"):
        result = {"action": "hold", "reply_text": None, "reason": state["media_error"]}
    elif intent.no_reply_needed(state.get("analysis")):
        result = {"action": "ignore", "reply_text": None, "reason": "no reply needed"}
    else:
        result = v5.decide_rules(state)  # all the Step 5 rules still apply
        extra = []
        a = state.get("analysis")
        if state.get("analysis_error"):
            extra.append(f"intent check could not run ({state['analysis_error'][:120]})")
        if a and a["urgency"] == "high":
            extra.append("URGENT")
        if a and a["sensitive"]:
            extra.append("sensitive topic")
        if state.get("msg_type") in media.IMAGE_TYPES:
            extra.append("replies to photos always wait for you")
        elif state.get("msg_type") in media.VOICE_TYPES and not VOICE_AUTO_SEND:
            extra.append("replies to voice notes wait for you")
        if extra:
            result["reason"] = "; ".join(extra) + "; " + result["reason"].replace("all checks passed", "other checks passed")
            result["action"] = "hold"
    word = {"reply": "SEND", "hold": "HOLD", "ignore": "NO REPLY"}[result["action"]]
    return {**result, "trace": [f"decide: {word} ({result['reason'][:150]})"]}


# ---------- wiring the flowchart ----------

def after_understand(state: AgentState) -> str:
    return "identify" if state.get("understood_text") else "decide"


def after_analyse(state: AgentState) -> str:
    return "decide" if intent.no_reply_needed(state.get("analysis")) else "draft"


def build_graph():
    g = StateGraph(AgentState)
    for name, node in (("understand", understand), ("identify", v5.identify), ("analyse", analyse),
                       ("draft", v5.draft), ("ground", v5.ground), ("decide", decide)):
        g.add_node(name, node)
    g.add_edge(START, "understand")
    g.add_conditional_edges("understand", after_understand, {"identify": "identify", "decide": "decide"})
    g.add_edge("identify", "analyse")
    g.add_conditional_edges("analyse", after_analyse, {"draft": "draft", "decide": "decide"})
    g.add_conditional_edges("draft", v5.after_draft, {"ground": "ground", "decide": "decide"})
    g.add_edge("ground", "decide")
    g.add_edge("decide", END)
    return g.compile()


GRAPH = build_graph()


def run(number: str, sender_name: str, text: str, msg_type: str = "chat",
        message_id: str | None = None, media_base64: str | None = None) -> dict:
    """Push one message through the graph and return the final state."""
    started = datetime.now()
    final = GRAPH.invoke({
        "message_id": message_id, "number": number, "sender_name": sender_name,
        "msg_type": msg_type, "text": text, "media_base64": media_base64, "trace": [],
    })
    final["seconds"] = round((datetime.now() - started).total_seconds(), 2)
    return final


def mermaid() -> str:
    return GRAPH.get_graph().draw_mermaid()
