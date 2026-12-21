"""The 7 tools the agent may call, plus the approval interface.

Entry points for the agent side:
    TOOL_SCHEMAS            JSON Schema descriptions (OpenAI / Ollama "tools" format)
    READ_ONLY_TOOLS         5 names that may run without asking
    WRITE_TOOLS             2 names that only create an approval request
    call_tool(sc, name, args) -> {"ok": True, "tool": ..., "result": {...}}
                               | {"ok": False, "tool": ..., "error": {code, message, hint}}
    approve(sc, request_id) / reject(sc, request_id, reason) / pending_requests(sc)

Nothing in the scenario changes until approve() is called.
"""
import re

from . import normalize as norm
from .normalize import ToolError
from .scheduler import INF, build_schedule, job_finish_times

READ_ONLY_TOOLS = ["get_machine_status", "search_manual", "get_affected_jobs",
                   "find_alternative_machines", "reschedule"]
WRITE_TOOLS = ["create_ticket", "apply_schedule"]

_STATE = {"planned": "not_started", "running": "in_progress", "interrupted": "interrupted", "done": "done"}

_STOPWORDS = {"what", "when", "will", "with", "that", "this", "have", "does", "about", "alarm", "machine",
              "from", "they", "there", "which", "should", "would", "could", "fixed", "repair", "time",
              "long", "take", "much", "many", "manual", "code", "error", "fault", "mean", "means"}


# ---------------------------------------------------------------- read-only tools

def get_machine_status(sc, machine_id):
    mid = norm.machine_id(machine_id, sc.machines)
    m = sc.machines[mid]
    ops = sc.machine_ops(mid)
    running = next((o for o in ops if o["status"] == "running"), None)
    interrupted = next((o for o in ops if o["status"] == "interrupted"), None)
    upcoming = next((o for o in ops if o["status"] == "planned"), None)
    status = m["status"] if m["status"] != "available" else ("running" if running else "idle")
    result = {
        "machine_id": mid, "name": m["name"], "capabilities": m["capabilities"],
        "status": status, "as_of": sc.fmt(sc.now),
        "alarm": None, "current_operation": _op_view(sc, running),
        "interrupted_operation": _op_view(sc, interrupted),
        "next_operation": _op_view(sc, upcoming),
        "open_maintenance": [_log_view(sc, e) for e in sc.open_maintenance(mid)],
        "recent_maintenance": [_log_view(sc, e) for e in sc.maintenance_log
                               if e["machine_id"] == mid and e["status"] == "closed"][-3:],
        "source": "machine status record, schedule, maintenance log",
    }
    if m["alarm"]:
        entry = sc.manual_entry(m["alarm"]["code"])
        result["alarm"] = {"code": m["alarm"]["code"], "title": entry["title"] if entry else None,
                           "since": sc.fmt(m["alarm"]["since"])}
        result["earlier_occurrences_of_this_alarm"] = [
            _log_view(sc, e) for e in sc.maintenance_log
            if e["machine_id"] == mid and e["alarm_code"] == m["alarm"]["code"]]
    return result


def search_manual(sc, query):
    text = str(query or "").strip()
    if not text:
        raise ToolError("missing_argument", "query is required.", "Pass an alarm code such as '2051' or keywords.")
    codes = [int(c) for c in re.findall(r"(?<!\d)\d{4}(?!\d)", text)]
    if codes:
        hits = [e for e in sc.manual if e["alarm_code"] in codes]
    else:
        words = {w for w in re.findall(r"[a-z]{4,}", text.lower())} - _STOPWORDS
        scored = []
        for e in sc.manual:
            blob = " ".join([e["title"], *e["causes"], *e["steps"]]).lower()
            score = sum(3 if w in e["title"].lower() else 1 for w in words if w in blob)
            if score:
                scored.append((-score, e["entry_id"], e))
        hits = [e for _, _, e in sorted(scored)[:3]]
    if not hits:
        return {"found": False, "query": text, "entries": [],
                "message": "No manual entry matches this query. The repair manual has no information on it."}
    return {"found": True, "query": text, "source": "repair manual",
            "entries": [{k: e[k] for k in ("entry_id", "alarm_code", "title", "causes", "steps",
                                           "technician_required")} for e in hits],
            "note": "Entries contain causes and steps only. Anything else (for example repair duration) "
                    "is not in the manual."}


def get_affected_jobs(sc, machine_id):
    mid = norm.machine_id(machine_id, sc.machines)
    ops = [o for o in sc.machine_ops(mid) if o["status"] != "done"]
    finish = job_finish_times(sc.schedule)
    job_ids = sorted({o["job_id"] for o in ops})
    return {
        "machine_id": mid, "as_of": sc.fmt(sc.now),
        "operations": [dict(_op_view(sc, o), state=_STATE[o["status"]]) for o in ops],
        "jobs": [{"job_id": j, "name": sc.job(j)["name"], "due": sc.fmt(sc.job(j)["due"]),
                  "planned_finish": sc.fmt(finish[j])} for j in job_ids],
        "affected_job_count": len(job_ids),
        "source": "schedule",
    }


def find_alternative_machines(sc, machine_id):
    mid = norm.machine_id(machine_id, sc.machines)
    caps = sc.machines[mid]["capabilities"]
    alternatives = []
    for other in sc.machine_list():
        shared = [c for c in caps if c in other["capabilities"]]
        if other["id"] == mid or not shared:
            continue
        open_now = [e for e in sc.open_maintenance(other["id"])
                    if e.get("start_min", INF) <= sc.now < (e.get("end_min") or INF)]
        alternatives.append({
            "machine_id": other["id"], "name": other["name"],
            "shared_capabilities": shared, "covers_all_capabilities": shared == caps,
            "recorded_status": other["status"],
            "maintenance_in_progress": _log_view(sc, open_now[0]) if open_now else None,
            "planned_maintenance": [_log_view(sc, e) for e in sc.open_maintenance(other["id"])
                                    if e not in open_now],
            "available_according_to_records": other["status"] == "available" and not open_now,
        })
    return {"machine_id": mid, "capabilities": caps, "alternatives": alternatives,
            "source": "machine status records, maintenance log",
            "note": "Availability comes from recorded data only. Unlogged work on a machine is not visible here."}


def reschedule(sc, exclude_machines=None, assumed_downtime_min=None):
    exclude = norm.machine_list(exclude_machines, sc.machines)
    downtime = norm.minutes(assumed_downtime_min, "assumed_downtime_min")
    windows, unavailable, assumptions = _unavailability(sc, exclude, downtime)
    blocked_now = {m for m, ws in windows.items() if any(s <= sc.now < e for s, e in ws)}
    frozen = [o for o in sc.schedule
              if o["status"] == "done" or (o["status"] == "running" and o["machine_id"] not in blocked_now)]
    interrupted = [o for o in sc.schedule if o["status"] == "interrupted"
                   or (o["status"] == "running" and o["machine_id"] in blocked_now)]
    if interrupted:
        assumptions.append("Operations interrupted by a stop restart from the beginning: "
                           + ", ".join(o["op_id"] for o in interrupted) + ".")
    new, unscheduled = build_schedule(sc.jobs, sc.machine_list(), sc.now, frozen, windows)

    old_by_op = {o["op_id"]: o for o in sc.schedule}
    moved = []
    for o in new:
        old = old_by_op[o["op_id"]]
        if (old["machine_id"], old["start"]) != (o["machine_id"], o["start"]):
            moved.append({"op_id": o["op_id"], "capability": o["capability"],
                          "from_machine": old["machine_id"], "to_machine": o["machine_id"],
                          "old_start": sc.fmt(old["start"]), "new_start": sc.fmt(o["start"]),
                          "new_end": sc.fmt(o["end"])})
    old_finish, new_finish = job_finish_times(sc.schedule), job_finish_times(new)
    delays, total_tardiness = [], 0
    for job in sc.jobs:
        jid = job["id"]
        if any(u.startswith(jid) for u in unscheduled):
            delays.append({"job_id": jid, "name": job["name"], "due": sc.fmt(job["due"]),
                           "old_finish": sc.fmt(old_finish[jid]), "new_finish": "cannot be scheduled",
                           "shift_min": None, "late_by_min": None})
            continue
        late = max(0, new_finish[jid] - job["due"])
        total_tardiness += late
        if new_finish[jid] != old_finish[jid] or late:
            delays.append({"job_id": jid, "name": job["name"], "due": sc.fmt(job["due"]),
                           "old_finish": sc.fmt(old_finish[jid]), "new_finish": sc.fmt(new_finish[jid]),
                           "shift_min": new_finish[jid] - old_finish[jid], "late_by_min": late})

    used = sorted({o["machine_id"] for o in new if o not in frozen})
    dependencies = [
        f"{m}: treated as available (recorded status '{sc.machines[m]['status']}', "
        f"no maintenance in progress in the log)" for m in used if m not in blocked_now]
    plan_id = sc.next_id("P")
    summary = {
        "plan_id": plan_id, "computed_at": sc.fmt(sc.now), "status": "proposed (not applied)",
        "unavailable_machines": unavailable,
        "moved_operations": moved,
        "job_changes": delays,
        "late_jobs": [d["job_id"] for d in delays if d["late_by_min"]],
        "total_lateness_min": total_tardiness,
        "unscheduled_operations": unscheduled,
        "assumptions": assumptions,
        "depends_on": dependencies,
        "source": "rescheduling algorithm",
    }
    sc.plans[plan_id] = {"schedule": new, "summary": summary, "status": "proposed", "computed_min": sc.now}
    return summary


# ---------------------------------------------------------------- write tools (approval requests only)

def create_ticket(sc, machine_id, description, alarm_code=None, manual_entry_id=None):
    mid = norm.machine_id(machine_id, sc.machines)
    code = norm.alarm_code(alarm_code)
    if not str(description or "").strip():
        raise ToolError("missing_argument", "description is required.")
    if manual_entry_id and not any(e["entry_id"] == str(manual_entry_id).upper() for e in sc.manual):
        raise ToolError("unknown_manual_entry", f"No manual entry '{manual_entry_id}'.",
                        "Use an entry_id returned by search_manual, or leave it out.")
    payload = {"machine_id": mid, "alarm_code": code, "description": str(description).strip(),
               "manual_entry_id": str(manual_entry_id).upper() if manual_entry_id else None}
    return _request(sc, "create_ticket", payload, f"Create maintenance ticket for {mid}"
                    + (f", alarm {code}" if code else ""))


def apply_schedule(sc, plan_id):
    pid = norm.numbered_id(plan_id, "P", sc.plans, "plan")
    plan = sc.plans[pid]
    if plan["status"] != "proposed":
        raise ToolError("plan_not_applicable", f"Plan {pid} is already {plan['status']}.",
                        "Call reschedule to compute a new plan.")
    if plan["summary"]["unscheduled_operations"]:
        raise ToolError("plan_incomplete", f"Plan {pid} leaves operations unscheduled.",
                        "It cannot be applied. Report this to the shift lead.")
    s = plan["summary"]
    age = sc.now - plan["computed_min"]
    return _request(sc, "apply_schedule", {"plan_id": pid},
                    f"Apply plan {pid} (computed {s['computed_at']}"
                    + (f", {age} min ago" if age else "") + f"): {len(s['moved_operations'])} operations moved, "
                    f"{len(s['late_jobs'])} late jobs, total lateness {s['total_lateness_min']} min")


def _request(sc, action, payload, summary):
    rid = sc.next_id("R")
    sc.requests[rid] = {"request_id": rid, "action": action, "payload": payload, "summary": summary,
                        "status": "pending_approval", "created_at": sc.fmt(sc.now)}
    return {"request_id": rid, "status": "pending_approval", "action": action, "summary": summary,
            "note": "Nothing has changed yet. A human must approve this request."}


# ---------------------------------------------------------------- approval interface (human / UI side)

def pending_requests(sc):
    sc.sync()
    return [r for r in sc.requests.values() if r["status"] == "pending_approval"]


def approve(sc, request_id):
    req = _pending(sc, request_id)
    if req["action"] == "create_ticket":
        ticket = dict(req["payload"], ticket_id=sc.next_id("T"), status="open", created_at=sc.fmt(sc.now))
        sc.tickets.append(ticket)
        outcome = {"ticket_id": ticket["ticket_id"]}
    else:
        plan = sc.plans[req["payload"]["plan_id"]]
        # operations that started or finished since the plan was computed keep their real record
        live = {o["op_id"]: o for o in sc.schedule if o["status"] in ("done", "running")}
        sc.schedule = [dict(live.get(o["op_id"], o)) for o in plan["schedule"]]
        for o in sc.schedule:
            if o["op_id"] not in live:
                o["status"] = "planned"
        sc._propagate()
        plan["status"] = "applied"
        for other in sc.plans.values():
            if other["status"] == "proposed":
                other["status"] = "superseded"
        outcome = {"applied_plan": req["payload"]["plan_id"]}
    req["status"] = "approved"
    return dict(request_id=req["request_id"], status="approved", action=req["action"], **outcome)


def reject(sc, request_id, reason=""):
    req = _pending(sc, request_id)
    req["status"], req["reason"] = "rejected", reason
    if req["action"] == "apply_schedule":
        sc.plans[req["payload"]["plan_id"]]["status"] = "rejected"
    return {"request_id": req["request_id"], "status": "rejected", "action": req["action"], "reason": reason}


def _pending(sc, request_id):
    sc.sync()
    rid = norm.numbered_id(request_id, "R", sc.requests, "request")
    if sc.requests[rid]["status"] != "pending_approval":
        raise ToolError("request_closed", f"Request {rid} is already {sc.requests[rid]['status']}.")
    return sc.requests[rid]


# ---------------------------------------------------------------- internals

def _op_view(sc, op):
    if op is None:
        return None
    job = sc.job(op["job_id"])
    return {"op_id": op["op_id"], "job_id": op["job_id"], "job_name": job["name"],
            "capability": op["capability"], "machine_id": op["machine_id"],
            "start": sc.fmt(op["start"]), "end": sc.fmt(op["end"]), "status": op["status"]}


def _log_view(sc, e):
    view = {k: e[k] for k in ("id", "date", "type", "alarm_code", "description", "status")}
    if "start_min" in e:
        view["start"] = sc.fmt(e["start_min"])
        view["end"] = sc.fmt(e["end_min"]) if e.get("end_min") is not None else "not set"
    return view


def _default_downtime(sc, machine):
    """Scheduling default for a stopped machine, shorter when the manual says no technician is needed."""
    code = machine["alarm"]["code"] if machine["alarm"] else None
    if code is not None and not sc.needs_technician(code):
        entry = sc.manual_entry(code)
        return (sc.settings["default_assumed_downtime_min_no_technician"],
                f"default for an alarm that needs no technician ({entry['entry_id']}), NOT a repair estimate")
    return sc.settings["default_assumed_downtime_min"], "default value, NOT a repair estimate"


def _unavailability(sc, exclude, downtime):
    """Windows in which machines cannot work, with reasons and the assumptions made."""
    windows = sc.maintenance_windows()
    unavailable, assumptions = [], []
    for mid, ws in sorted(windows.items()):
        for start, end in ws:
            unavailable.append({"machine_id": mid, "reason": "maintenance in the log",
                                "from": sc.fmt(start), "until": sc.fmt(end)})
    for m in sc.machine_list():
        if m["status"] == "down" and m["id"] not in exclude:
            minutes, source = downtime, "given by the caller"
            if not downtime:
                minutes, source = _default_downtime(sc, m)
            back = sc.now + minutes
            windows.setdefault(m["id"], []).append((m["alarm"]["since"] if m["alarm"] else sc.now, back))
            unavailable.append({"machine_id": m["id"], "reason": "down (alarm)", "from": sc.fmt(sc.now),
                                "until": sc.fmt(back)})
            assumptions.append(f"{m['id']} is assumed back at {sc.fmt(back)} ({minutes} min of downtime, "
                               f"{source}). The real repair time is unknown.")
    for mid in exclude:
        windows.setdefault(mid, []).append((sc.now, INF))
        unavailable.append({"machine_id": mid, "reason": "excluded by request", "from": sc.fmt(sc.now),
                            "until": "unknown"})
        assumptions.append(f"{mid} is excluded for the whole plan because the caller said it is not available.")
    return windows, unavailable, assumptions


# ---------------------------------------------------------------- schemas and dispatcher

def _schema(name, description, properties, required):
    return {"type": "function", "function": {
        "name": name, "description": description,
        "parameters": {"type": "object", "properties": properties, "required": required}}}


_MACHINE = {"type": "string", "description": "Machine ID: M1, M2, M3 or M4."}

TOOL_SCHEMAS = [
    _schema("get_machine_status",
            "Read-only. Current status of one machine: running, idle, down or maintenance; active alarm; "
            "the operation it is working on; open and recent maintenance.",
            {"machine_id": _MACHINE}, ["machine_id"]),
    _schema("search_manual",
            "Read-only. Look up the repair manual by alarm code (preferred) or keywords. Returns causes and "
            "steps. If found is false, the manual has no answer.",
            {"query": {"type": "string", "description": "Alarm code such as '2051', or keywords."}}, ["query"]),
    _schema("get_affected_jobs",
            "Read-only. Jobs and operations still scheduled on a machine, i.e. what is affected if it stops.",
            {"machine_id": _MACHINE}, ["machine_id"]),
    _schema("find_alternative_machines",
            "Read-only. Machines that can take over work from the given machine, with their recorded "
            "status and maintenance.",
            {"machine_id": _MACHINE}, ["machine_id"]),
    _schema("reschedule",
            "Read-only. Compute a new schedule around machines that are down or in maintenance. Returns a "
            "plan_id, moved operations, job delays and the assumptions made. Does not change anything.",
            {"exclude_machines": {"type": "array", "items": {"type": "string"},
                                  "description": "Extra machine IDs to treat as unavailable, e.g. when a "
                                                 "human says a machine is not really free."},
             "assumed_downtime_min": {"type": "integer",
                                      "description": "Downtime in minutes for machines that are down, only "
                                                     "if a human gave an estimate. Leave out otherwise."}},
            []),
    _schema("create_ticket",
            "WRITE. Request a maintenance ticket. Creates an approval request; nothing is created until a "
            "human approves.",
            {"machine_id": _MACHINE,
             "description": {"type": "string", "description": "What happened and what the manual says."},
             "alarm_code": {"type": "integer", "description": "Alarm code, if any."},
             "manual_entry_id": {"type": "string", "description": "Manual entry cited, e.g. RM-09."}},
            ["machine_id", "description"]),
    _schema("apply_schedule",
            "WRITE. Request that a plan from reschedule becomes the active schedule. Creates an approval "
            "request; the schedule changes only after a human approves.",
            {"plan_id": {"type": "string", "description": "plan_id returned by reschedule, e.g. P1."}},
            ["plan_id"]),
]

_FUNCTIONS = {f.__name__: f for f in (get_machine_status, search_manual, get_affected_jobs,
                                      find_alternative_machines, reschedule, create_ticket, apply_schedule)}
_PARAMS = {s["function"]["name"]: s["function"]["parameters"] for s in TOOL_SCHEMAS}


def call_tool(sc, name, args=None, log=True):
    """Validate, run and log one tool call. Never raises for bad model output.

    log=False keeps the call out of sc.call_log (used by the dashboard's own reads).
    """
    args = args or {}
    sc.sync()  # bring the simulation up to the current clock time before reading it
    try:
        if name not in _FUNCTIONS:
            raise ToolError("unknown_tool", f"No tool '{name}'.", f"Tools: {', '.join(_FUNCTIONS)}")
        if not isinstance(args, dict):
            raise ToolError("invalid_arguments", "Arguments must be a JSON object.")
        spec = _PARAMS[name]
        unknown = [k for k in args if k not in spec["properties"]]
        if unknown:
            raise ToolError("unknown_argument", f"{name} does not take: {', '.join(unknown)}.",
                            f"Allowed: {', '.join(spec['properties']) or 'none'}")
        missing = [k for k in spec["required"] if args.get(k) in (None, "")]
        if missing:
            raise ToolError("missing_argument", f"{name} requires: {', '.join(missing)}.")
        out = {"ok": True, "tool": name, "result": _FUNCTIONS[name](sc, **args)}
    except ToolError as e:
        out = {"ok": False, "tool": name, "error": e.to_dict()}
    if log:
        sc.call_log.append({"time": sc.fmt(sc.now), "tool": name, "args": args, "ok": out["ok"],
                            "read_only": name in READ_ONLY_TOOLS})
    return out
