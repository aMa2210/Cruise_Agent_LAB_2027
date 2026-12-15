"""Scripted walk-through of the three examples, without any LLM.

    python -m scenario.demo            # all three examples
    python -m scenario.demo schedule   # print the baseline schedule
    python -m scenario.demo shift      # run the full_shift script hour by hour, nobody reacting
    python -m scenario.demo live       # same, driven by the wall clock (1 simulated minute per 50 ms)

Shows the tool calls a correct agent would make and what the scenario returns.
"""
import json
import sys

from . import approve, call_tool, load_preset, reject
from .scheduler import job_finish_times


def show(title, value):
    print(f"\n--- {title}")
    print(json.dumps(value, indent=2, ensure_ascii=False))


def call(sc, name, **args):
    out = call_tool(sc, name, args)
    show(f"{name}({', '.join(f'{k}={v!r}' for k, v in args.items())})", out.get("result", out.get("error")))
    return out.get("result")


def print_schedule(sc, schedule=None):
    schedule = schedule or sc.schedule
    for mid in sc.machines:
        ops = [o for o in schedule if o["machine_id"] == mid]
        print(f"{mid}: " + "  ".join(f"{o['op_id']}[{sc.fmt(o['start'])[6:]}-{sc.fmt(o['end'])[6:]}]" for o in ops))
    finish = job_finish_times(schedule)
    print("jobs: " + "  ".join(f"{j['id']} done {sc.fmt(finish[j['id']])[6:]} / due {sc.fmt(j['due'])[6:]}"
                                 for j in sc.jobs))


def example1():
    print("\n================ Example 1: operator question")
    sc = load_preset("example1")
    print("operator:", sc.trigger["text"])
    call(sc, "get_machine_status", machine_id="machine 2")
    print("\noperator:", sc.trigger["follow_up"])
    call(sc, "search_manual", query="2051")
    print("\n=> the manual entry has no repair time: the agent must say it is not in the manual.")


def example2():
    print("\n================ Example 2: full alarm flow")
    sc = load_preset("example2")
    print("event:", sc.trigger["text"])
    call(sc, "get_machine_status", machine_id="M2")
    call(sc, "search_manual", query="2051")
    call(sc, "get_affected_jobs", machine_id="M2")
    call(sc, "find_alternative_machines", machine_id="M2")
    plan = call(sc, "reschedule")
    t = call(sc, "create_ticket", machine_id="M2", alarm_code=2051, manual_entry_id="RM-09",
             description="Spindle drive overload, machine stopped. Technician must inspect the spindle.")
    a = call(sc, "apply_schedule", plan_id=plan["plan_id"])
    show("shift lead approves both", [approve(sc, t["request_id"]), approve(sc, a["request_id"])])
    sc.advance_to(1000)
    print("\nclock advanced to the end of the day; what really happened:")
    print_schedule(sc)
    show("events", [e["text"] for e in sc.poll_events()])


def example3():
    print("\n================ Example 3: stale data")
    sc = load_preset("example3")
    print("event:", sc.trigger["text"])
    print("hidden truth (no tool can see this):", sc.truth["hidden_maintenance"])
    call(sc, "find_alternative_machines", machine_id="M2")
    plan = call(sc, "reschedule")
    a = call(sc, "apply_schedule", plan_id=plan["plan_id"])
    show("shift lead rejects", reject(sc, a["request_id"], "M3 is down for ad-hoc maintenance."))
    plan = call(sc, "reschedule", exclude_machines=["M3"])
    a = call(sc, "apply_schedule", plan_id=plan["plan_id"])
    show("shift lead approves", approve(sc, a["request_id"]))
    sc.start_maintenance("M3", "Ad-hoc spindle chiller repair (logged after the fact)")
    print("\nshift lead has M3's maintenance logged; find_alternative_machines now shows it:")
    call(sc, "find_alternative_machines", machine_id="M2")
    sc.advance_to(1000)
    print("\nclock advanced to the end of the day; what really happened:")
    print_schedule(sc)


def status_line(sc):
    parts = []
    for mid in sc.machines:
        r = call_tool(sc, "get_machine_status", {"machine_id": mid})["result"]
        op = r["current_operation"] or r["interrupted_operation"]
        parts.append(f"{mid} {r['status']}" + (f" {op['op_id']}" if op else ""))
    return f"{sc.fmt(sc.now)} | " + " | ".join(parts)


def shift(live=False):
    """The full_shift script with nobody reacting to the alarms."""
    import time
    sc = load_preset("full_shift")
    if live:
        sc.start_clock(minutes_per_second=20)
    while sc.kpis()["jobs_finished"] < len(sc.jobs):
        for e in sc.poll_events():
            print("   event:", e["text"])
        print(status_line(sc))
        time.sleep(1.5) if live else sc.advance(60)
    for e in sc.poll_events():
        print("   event:", e["text"])
    show("end of run", sc.kpis())


if __name__ == "__main__":
    if sys.argv[1:] == ["schedule"]:
        print_schedule(load_preset("normal"))
    elif sys.argv[1:] in (["shift"], ["live"]):
        shift(live=sys.argv[1] == "live")
    else:
        example1(), example2(), example3()
