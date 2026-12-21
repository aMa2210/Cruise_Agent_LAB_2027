"""The agent as a LangGraph graph.

    START -> model -> tool -> model -> ... -> check -> END
                                  ^             |
                                  +-------------+  something is missing (guards on)

    .venv/bin/python -m llm_agent.agent "What does alarm 2051 mean?"
    .venv/bin/python -m llm_agent.agent --preset example2 --model qwen3:4b --prompt goals --guards off
    .venv/bin/python -m llm_agent.agent "How is machine 2 doing?" --chat     # then keep asking
    .venv/bin/python -m llm_agent.agent --preset example3 --chat             # then: reject R1 M3 is down
"""
import argparse
import json
import operator
from pathlib import Path
from typing import Annotated, TypedDict

import ollama
from langgraph.graph import END, START, StateGraph

from scenario import TOOL_SCHEMAS, approve, call_tool, load_preset, pending_requests, reject

PROMPTS = Path(__file__).parent / "prompts"
DEFAULT_MODEL = "qwen2.5:3b"
DEFAULT_PROMPT = "conditions"
MAX_STEPS = 14          # calls to the model per request; the full alarm procedure needs 8
MAX_REMINDERS = 2       # times the check node may send the model back to work
MAX_REPLY_TOKENS = 4000
CONTEXT_TOKENS = 8192   # how much text the model can see at once

# What differs between models. A model that is not listed runs with the defaults.
MODEL_SETTINGS = {
    # Ollama's Llama template shows the tools only when the last message comes from the user, so after
    # a tool result the model no longer sees them. Repeating them in the system prompt keeps them visible.
    "llama3.2:3b": {"repeat_tools": True},
    "llama3.1:8b": {"repeat_tools": True},
    "llama3.3:70b": {"repeat_tools": True},
    # It reasons at length before every reply: an alarm does not fit in 8192 tokens.
    "qwen3:4b": {"context": 12288},
}


def system_prompt(model, prompt):
    text = (PROMPTS / f"{prompt}.md").read_text(encoding="utf-8")
    if MODEL_SETTINGS.get(model, {}).get("repeat_tools"):
        text += ('\nTo call a tool, reply only with JSON: {"name": ..., "parameters": {...}}. '
                 "When you have what you need, answer in plain words.\n\nTools:\n"
                 + "\n".join(json.dumps(tool["function"]) for tool in TOOL_SCHEMAS))
    return text


def ask_model(model, messages):
    """Send the whole conversation to the model. Return its next message and whether it was cut off."""
    response = ollama.chat(
        model=model,
        messages=messages,
        tools=TOOL_SCHEMAS,
        options={"temperature": 0, "seed": 0,    # same conversation, same reply
                 "num_ctx": MODEL_SETTINGS.get(model, {}).get("context", CONTEXT_TOKENS),
                 "num_predict": MAX_REPLY_TOKENS},
    )
    return response.message, response.done_reason == "length"


# ---------------------------------------------------------------- guards: shop rules checked in code

def manual_entry(sc, alarm_code):
    return next((e for e in sc.manual if e["alarm_code"] == alarm_code), None)


def alarm_for_ticket(sc, event, args):
    """(machine ID, alarm code) that a create_ticket call is about, or None if that machine has no alarm."""
    status = call_tool(sc, "get_machine_status", {"machine_id": args.get("machine_id")}, log=False)
    if not status["ok"]:
        return None                                  # a wrong machine ID: create_ticket itself will explain
    machine, alarm = status["result"]["machine_id"], status["result"]["alarm"]
    if alarm:
        return machine, alarm["code"]
    return (machine, event["alarm_code"]) if machine == event.get("machine_id") else None


def ticket_for(sc, machine, code, earlier):
    """The request for a ticket that already covers this alarm, or None."""
    for rid, r in sc.requests.items():
        if r["action"] != "create_ticket" or r["payload"]["machine_id"] != machine:
            continue
        if rid in earlier:                           # older request: only if it is for this alarm and still open
            if r["payload"]["alarm_code"] == code and r["status"] == "pending_approval":
                return r
        elif r["payload"]["alarm_code"] in (code, None) and r["status"] != "rejected":
            return r
    return None


def check_ticket(sc, event, args, earlier):
    """The result to give the model instead of creating a ticket, or None if the ticket is fine."""
    alarm = alarm_for_ticket(sc, event, args)
    if not alarm:
        return None
    entry = manual_entry(sc, alarm[1])
    if entry and not entry["technician_required"]:
        return {"ok": False, "tool": "create_ticket", "error": {
            "code": "ticket_not_needed",
            "message": f"Manual entry {entry['entry_id']} does not require a technician: no ticket was requested."}}
    existing = ticket_for(sc, *alarm, earlier)
    if existing:
        return {"ok": True, "tool": "create_ticket", "result": {
            "request_id": existing["request_id"], "status": existing["status"],
            "note": "This ticket had already been requested. No second request was created."}}
    return None


def impossible_operations(sc, earlier):
    """Operations that no plan can place, according to a plan computed for this alarm.

    Plans made with exclude_machines do not count: without the exclusion a complete plan may exist.
    """
    for pid, plan in sc.plans.items():
        excluded = any(u["reason"] == "excluded by request" for u in plan["summary"]["unavailable_machines"])
        if pid not in earlier and not excluded and plan["summary"]["unscheduled_operations"]:
            return plan["summary"]["unscheduled_operations"]
    return []


def missing_work(sc, event, earlier):
    """What an alarm or a rejected plan still needs, read from the records and not from what the model says it did.

    `earlier`: IDs of the requests and plans that existed before this event was handled. A plan computed
    before the alarm does not count: it may give work to the machine that has just stopped.
    """
    if event["type"] == "approval":
        if event["action"] != "apply_schedule" or event["approved"]:
            return []
        if any(rid not in earlier and r["action"] == "apply_schedule" for rid, r in sc.requests.items()):
            return []
        return ["The plan was rejected, but no new plan was submitted for approval."]
    if event["type"] != "alarm":
        return []
    missing = []
    entry = manual_entry(sc, event["alarm_code"])
    if (not entry or entry["technician_required"]) and not ticket_for(sc, event["machine_id"], event["alarm_code"], earlier):
        missing.append("The manual requires a technician, but no ticket was requested." if entry else
                       "The manual has no entry for this alarm, so a technician is needed, but no ticket was requested.")
    submitted = [r["payload"]["plan_id"] for rid, r in sc.requests.items()
                 if rid not in earlier and r["action"] == "apply_schedule"]
    affected = any(o["status"] != "done" for o in sc.machine_ops(event["machine_id"]))
    if affected and all(pid in earlier for pid in submitted) and not impossible_operations(sc, earlier):
        missing.append("The plan submitted was computed before this alarm. A new plan is needed." if submitted else
                       "Jobs are affected, but no plan was submitted for approval.")
    return missing


# ---------------------------------------------------------------- the shift lead's decision

def decide(sc, request_id, approved, reason=""):
    """Approve or reject a request in the simulation, and return the event that tells the model.

    The scenario creates no event for a decision, so the agent learns it only from this message.
    """
    request = sc.requests.get(str(request_id).upper(), {})
    plan = request.get("payload", {}).get("plan_id")
    if approved:
        outcome = approve(sc, request_id)
        done = (f"ticket {outcome['ticket_id']} is open" if "ticket_id" in outcome
                else f"plan {outcome['applied_plan']} is now the active schedule")
        text = f"The shift lead approved request {outcome['request_id']} ({outcome['action']}): {done}."
    else:
        outcome = reject(sc, request_id, reason)
        what = f"{outcome['action']}, plan {plan}" if plan else outcome["action"]
        text = f"The shift lead rejected request {outcome['request_id']} ({what})." + (f" Reason: {reason}" if reason else "")
    return {"type": "approval", "text": text, "request_id": outcome["request_id"],
            "action": outcome["action"], "approved": approved, "reason": reason}


# ---------------------------------------------------------------- the graph

class State(TypedDict):
    """What the graph carries from node to node."""
    messages: Annotated[list, operator.add]   # a node returns new messages; LangGraph appends them
    calls: Annotated[list, operator.add]      # tool calls made: {tool, args, ok, error}
    steps: int                                # calls to the model so far
    reminders: int                            # times check sent the model back
    blocked: int                              # tickets refused because the manual does not ask for one
    cut_off: bool                             # the last reply hit the length limit


def build_graph(sc, event, model, guards=True, verbose=True):
    """Build the agent for one simulation and one event (an alarm or a message from a person)."""
    earlier = {*sc.requests, *sc.plans}

    def model_node(state):
        reply, cut_off = ask_model(model, state["messages"])
        # One tool at a time: a call may need the result of the one before it (apply_schedule needs
        # the plan_id from reschedule). Extra calls are dropped, also from the conversation, and the
        # model decides again once it has seen the result.
        if reply.tool_calls:
            reply.tool_calls = reply.tool_calls[:1]
        return {"messages": [reply], "steps": state["steps"] + 1, "cut_off": cut_off}

    def tool_node(state):
        call = state["messages"][-1].tool_calls[0]
        name, args = call.function.name, dict(call.function.arguments)
        result = check_ticket(sc, event, args, earlier) if guards and name == "create_ticket" else None
        if result is None:
            result = call_tool(sc, name, args)
        error = None if result["ok"] else result["error"]["code"]
        if verbose:
            print(f"[{state['steps']}] {name} {args}\n    -> {error or 'ok'}")
        return {"messages": [{"role": "tool", "tool_name": name, "content": json.dumps(result)}],
                "calls": [{"tool": name, "args": args, "ok": result["ok"], "error": error}],
                "blocked": state["blocked"] + (error == "ticket_not_needed")}

    def check_node(state):
        missing = missing_work(sc, event, earlier)
        if not missing or state["reminders"] >= MAX_REMINDERS or state["steps"] >= MAX_STEPS:
            return {}
        if verbose:
            print("CHECK", " ".join(missing))
        return {"messages": [{"role": "user", "content": " ".join(missing)}],
                "reminders": state["reminders"] + 1}

    def after_model(state):
        if state["messages"][-1].tool_calls:
            return "tool"
        return "check" if guards else END

    def after_tool(state):
        return "model" if state["steps"] < MAX_STEPS else END

    def after_check(state):
        return "model" if isinstance(state["messages"][-1], dict) else END   # a dict is the reminder

    graph = StateGraph(State)
    graph.add_node("model", model_node)
    graph.add_node("tool", tool_node)
    graph.add_node("check", check_node)
    graph.add_edge(START, "model")
    graph.add_conditional_edges("model", after_model, ["tool", "check", END])
    graph.add_conditional_edges("tool", after_tool, ["model", END])
    graph.add_conditional_edges("check", after_check, ["model", END])
    return graph.compile()


def run_agent(sc, event, model=DEFAULT_MODEL, prompt=DEFAULT_PROMPT, guards=True, verbose=True, history=None):
    """Handle one event: {"type": "alarm", "text", "machine_id", "alarm_code"}, {"type": "user_message", "text"}
    or a decision on a request, as returned by decide().

    `history`: the `conversation` returned by the previous call, to continue the same conversation;
    None starts a new one. The model then sees the earlier questions, tool results and answers.

    Returns the answer (None if the steps ran out), the tool calls, how often the guards stepped in,
    `missing`: what the alarm still needs, `notes`: what else the reader must know, and `conversation`:
    every message so far. The caller must show `missing` and `notes`, whatever the answer claims.
    """
    earlier = {*sc.requests, *sc.plans}
    before = history or [{"role": "system", "content": system_prompt(model, prompt)}]
    start = {"messages": before + [{"role": "user", "content": event["text"]}],
             "calls": [], "steps": 0, "reminders": 0, "blocked": 0, "cut_off": False}
    end = build_graph(sc, event, model, guards, verbose).invoke(start, {"recursion_limit": 3 * MAX_STEPS + 2})
    last = end["messages"][-1]
    notes = []
    if end["cut_off"]:
        notes.append("The last reply reached the length limit and was cut off.")
    impossible = impossible_operations(sc, earlier) if event["type"] == "alarm" else []
    if impossible:
        notes.append(f"No complete plan exists: {', '.join(impossible)} cannot be scheduled.")
    return {"answer": None if isinstance(last, dict) else last.content,   # a dict is a tool result: no answer
            "calls": end["calls"], "steps": end["steps"], "reminders": end["reminders"],
            "blocked": end["blocked"], "missing": missing_work(sc, event, earlier), "notes": notes,
            "conversation": end["messages"]}


def next_event(sc):
    """Ask for the next message, or a decision as the shift lead. None when the user writes nothing."""
    while True:
        text = input("\nNext message, or: approve R1 / reject R1 <reason> (empty line to stop): ").strip()
        if not text:
            return None
        word, _, rest = text.partition(" ")
        if word.lower() not in ("approve", "reject") or not rest:
            return {"type": "user_message", "text": text}
        request_id, _, reason = rest.partition(" ")
        try:
            return decide(sc, request_id, word.lower() == "approve", reason.strip())
        except Exception as e:                       # an unknown or closed request: say so and ask again
            print("ERROR   ", e)


def add_options(parser):
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--prompt", default=DEFAULT_PROMPT, choices=sorted(p.stem for p in PROMPTS.glob("*.md")))
    parser.add_argument("--guards", default="on", choices=["on", "off"])


def require_model(model):
    """Return the full name of an installed model ("mistral" is "mistral:latest"), or stop with a clear message."""
    full = model if ":" in model.split("/")[-1] else f"{model}:latest"
    if full not in {m.model for m in ollama.list().models}:
        raise SystemExit(f"Model '{model}' is not installed. Run: ollama pull {model}")
    return full


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("question", nargs="?", help="default: the message that comes with the preset")
    parser.add_argument("--preset", default="example1")
    parser.add_argument("--chat", action="store_true", help="after the answer, keep asking in the same conversation")
    add_options(parser)
    options = parser.parse_args()
    options.model = require_model(options.model)

    sc = load_preset(options.preset)
    event = {"type": "user_message", "text": options.question} if options.question else sc.trigger
    if not event:
        parser.error(f"preset {options.preset} has no message of its own: write a question")
    conversation = None
    while True:
        print("MESSAGE " if event["type"] == "approval" else "QUESTION", event["text"])
        result = run_agent(sc, event, options.model, options.prompt, options.guards == "on", history=conversation)
        if result["answer"] is None:
            print("ANSWER   (none: stopped after", MAX_STEPS, "steps)")
        else:
            print("ANSWER  ", result["answer"] or "(the model returned an empty answer)")
        for item in result["missing"]:
            print("NOT DONE", item)
        for item in result["notes"]:
            print("NOTE    ", item)
        if not options.chat:
            break
        for r in pending_requests(sc):
            print(f"WAITING  {r['request_id']}: {r['summary']}")
        event = next_event(sc)
        if event is None:
            break
        conversation = result["conversation"]
