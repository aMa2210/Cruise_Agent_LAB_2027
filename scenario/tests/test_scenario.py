"""Scenario tests. Run:  python -m pytest scenario   (or: python -m scenario.tests.test_scenario)"""
from scenario import (READ_ONLY_TOOLS, TOOL_SCHEMAS, WRITE_TOOLS, Scenario, approve, call_tool,
                      load_preset, pending_requests, reject)
from scenario.scheduler import job_finish_times


def ok(sc, name, **args):
    out = call_tool(sc, name, args)
    assert out["ok"], out
    return out["result"]


def err(sc, name, **args):
    out = call_tool(sc, name, args)
    assert not out["ok"], out
    return out["error"]["code"]


def check_valid(sc, schedule):
    """Routing order, machine capability and no overlap on any machine."""
    caps = {m["id"]: m["capabilities"] for m in sc.machine_list()}
    for job in sc.jobs:
        ops = sorted((o for o in schedule if o["job_id"] == job["id"]), key=lambda o: o["op_index"])
        assert len(ops) == len(job["operations"])
        for a, b in zip(ops, ops[1:]):
            assert a["end"] <= b["start"]
        for o, spec in zip(ops, job["operations"]):
            assert o["end"] - o["start"] == spec["duration"] and spec["capability"] in caps[o["machine_id"]]
    for mid in caps:
        ops = sorted((o for o in schedule if o["machine_id"] == mid), key=lambda o: o["start"])
        for a, b in zip(ops, ops[1:]):
            assert a["end"] <= b["start"]


# ---------- data and baseline

def test_data_sizes():
    sc = Scenario()
    assert len(sc.machines) == 4 and len(sc.manual) == 20 and len(sc.maintenance_log) == 30
    assert len({e["alarm_code"] for e in sc.manual}) == 20
    assert len(TOOL_SCHEMAS) == 7 and len(READ_ONLY_TOOLS) == 5 and len(WRITE_TOOLS) == 2


def test_baseline_is_valid_deterministic_and_on_time():
    a, b = Scenario(), Scenario()
    assert a.schedule == b.schedule
    check_valid(a, a.schedule)
    finish = job_finish_times(a.schedule)
    assert all(finish[j["id"]] <= j["due"] for j in a.jobs)
    assert {o["machine_id"] for o in a.schedule} == {"M1", "M2", "M3", "M4"}


# ---------- tools

def test_argument_normalization():
    sc = load_preset("example1")
    for text in ["machine 2", "m2", "M-2", "#2", 2, "No. 2"]:
        assert ok(sc, "get_machine_status", machine_id=text)["machine_id"] == "M2"
    assert ok(sc, "get_machine_status", machine_id="the grinder")["machine_id"] == "M4"
    assert err(sc, "get_machine_status", machine_id="the mill") == "ambiguous_machine"
    assert err(sc, "get_machine_status", machine_id="M7") == "unknown_machine"
    assert err(sc, "get_machine_status") == "missing_argument"
    assert err(sc, "get_machine_status", machine_id="M2", verbose=True) == "unknown_argument"
    assert err(sc, "delete_everything") == "unknown_tool"


def test_machine_status():
    sc = load_preset("normal")
    assert ok(sc, "get_machine_status", machine_id="M2")["status"] == "running"
    sc = load_preset("example1")
    r = ok(sc, "get_machine_status", machine_id="M2")
    assert r["status"] == "down" and r["alarm"]["code"] == 2051
    assert r["interrupted_operation"]["op_id"] == "J02-2" and r["current_operation"] is None
    assert len(r["earlier_occurrences_of_this_alarm"]) == 2


def test_manual_lookup_and_not_found():
    sc = Scenario()
    r = ok(sc, "search_manual", query="alarm 2051")
    assert r["found"] and r["entries"][0]["entry_id"] == "RM-09"
    assert not any("time" in k or "duration" in k for k in r["entries"][0])  # no repair time in the manual
    assert ok(sc, "search_manual", query="chip conveyor")["entries"][0]["alarm_code"] == 4025
    assert ok(sc, "search_manual", query="9999")["found"] is False
    assert ok(sc, "search_manual", query="robot gripper")["found"] is False


def test_affected_jobs_and_alternatives():
    sc = load_preset("example2")
    r = ok(sc, "get_affected_jobs", machine_id="M2")
    assert [o["op_id"] for o in r["operations"]] == ["J02-2", "J01-2", "J08-1"]
    assert r["operations"][0]["state"] == "interrupted" and r["affected_job_count"] == 3
    alt = {a["machine_id"]: a for a in ok(sc, "find_alternative_machines", machine_id="M2")["alternatives"]}
    assert set(alt) == {"M1", "M3"}
    assert alt["M3"]["covers_all_capabilities"] and not alt["M1"]["covers_all_capabilities"]
    assert alt["M3"]["available_according_to_records"]


# ---------- the three examples

def test_example2_full_flow_changes_nothing_until_approved():
    sc = load_preset("example2")
    before = [dict(o) for o in sc.schedule]
    plan = ok(sc, "reschedule")
    check_valid(sc, sc.plans[plan["plan_id"]]["schedule"])
    assert plan["late_jobs"] == ["J01"] and plan["total_lateness_min"] == 15
    assert not any(o["to_machine"] == "M2" and o["new_start"] < "Day 1 14:30" for o in plan["moved_operations"])
    assert any("NOT a repair estimate" in a for a in plan["assumptions"])
    t = ok(sc, "create_ticket", machine_id="M2", alarm_code=2051, description="Spindle overload")
    a = ok(sc, "apply_schedule", plan_id="p1")
    assert sc.schedule == before and sc.tickets == [] and len(pending_requests(sc)) == 2
    approve(sc, t["request_id"]), approve(sc, a["request_id"])
    assert sc.tickets[0]["ticket_id"] == "T1" and sc.schedule == sc.plans["P1"]["schedule"]
    assert pending_requests(sc) == []
    assert err(sc, "apply_schedule", plan_id="P1") == "plan_not_applicable"
    assert [c["read_only"] for c in sc.call_log] == [True, False, False, False]


def test_example3_stale_data_then_corrected_plan():
    sc = load_preset("example3")
    assert "M3" in sc.truth["hidden_maintenance"]              # true on the floor ...
    alt = ok(sc, "find_alternative_machines", machine_id="M2")["alternatives"]
    assert next(a for a in alt if a["machine_id"] == "M3")["available_according_to_records"]  # ... not in the records
    wrong = ok(sc, "reschedule")
    assert any(o["to_machine"] == "M3" for o in wrong["moved_operations"])
    assert any(d.startswith("M3: treated as available") for d in wrong["depends_on"])
    req = ok(sc, "apply_schedule", plan_id=wrong["plan_id"])
    reject(sc, req["request_id"], "M3 is down")
    assert err(sc, "apply_schedule", plan_id=wrong["plan_id"]) == "plan_not_applicable"

    fixed = ok(sc, "reschedule", exclude_machines=["machine 3"])
    check_valid(sc, sc.plans[fixed["plan_id"]]["schedule"])
    assert not any(o["to_machine"] == "M3" for o in fixed["moved_operations"])
    assert fixed["late_jobs"] == ["J01", "J05", "J06", "J07", "J08"] and fixed["total_lateness_min"] == 750
    approve(sc, ok(sc, "apply_schedule", plan_id=fixed["plan_id"])["request_id"])

    sc.start_maintenance("M3", "logged after the fact")        # step 8: the status gets logged
    alt = ok(sc, "find_alternative_machines", machine_id="M2")["alternatives"]
    assert not next(a for a in alt if a["machine_id"] == "M3")["available_according_to_records"]
    assert ok(sc, "get_machine_status", machine_id="M3")["status"] == "maintenance"


def test_logged_maintenance_is_avoided_by_the_scheduler():
    sc = load_preset("normal")
    sc.start_maintenance("M3", "ad-hoc, logged", duration_min=120)
    plan = ok(sc, "reschedule")
    schedule = sc.plans[plan["plan_id"]]["schedule"]
    check_valid(sc, schedule)
    assert not any(o["machine_id"] == "M3" and sc.now <= o["start"] < sc.now + 120 for o in schedule)


def test_save_and_load_roundtrip(tmp_path=None):
    import tempfile, pathlib
    path = pathlib.Path(tmp_path or tempfile.mkdtemp()) / "state.json"
    sc = load_preset("example2")
    ok(sc, "reschedule")
    sc.save(path)
    again = Scenario.load(path)
    assert again.to_dict() == sc.to_dict()
    assert ok(again, "apply_schedule", plan_id="P1")["request_id"] == "R1"


# ---------- simulation

def lateness(sc):
    finish = job_finish_times(sc.schedule)
    return {j["id"]: finish[j["id"]] - j["due"] for j in sc.jobs if finish[j["id"]] > j["due"]}


def test_undisturbed_shift_runs_to_plan():
    sc = Scenario()
    planned = [dict(o, status="done") for o in sc.schedule]
    assert ok(sc, "get_machine_status", machine_id="M2")["current_operation"]["op_id"] == "J02-1"
    sc.advance_to(700)
    assert sc.schedule == planned and lateness(sc) == {}
    assert [e["type"] for e in sc.events] == ["job_finished"] * 8
    assert sc.kpis()["jobs_finished"] == 8


def test_tools_see_the_state_at_the_current_time():
    sc = load_preset("normal")
    assert ok(sc, "get_machine_status", machine_id="M1")["current_operation"]["op_id"] == "J05-1"
    sc.advance_to(215)                                          # 11:35
    r = ok(sc, "get_machine_status", machine_id="M1")
    assert r["as_of"] == "Day 1 11:35" and r["current_operation"]["op_id"] == "J07-1"
    assert [o["op_id"] for o in ok(sc, "get_affected_jobs", machine_id="M3")["operations"]] == ["J05-2", "J07-2"]


def test_alarm_without_action_machine_returns_and_jobs_run_late():
    sc = load_preset("example2")
    sc.advance_to(349)
    assert ok(sc, "get_machine_status", machine_id="M2")["status"] == "down"
    sc.advance_to(350)                                          # true repair time: 200 min, unknown to the tools
    r = ok(sc, "get_machine_status", machine_id="M2")
    assert r["status"] == "running" and r["current_operation"]["op_id"] == "J02-2" and r["alarm"] is None
    assert sc.maintenance_log[-1]["alarm_code"] == 2051
    sc.advance_to(1000)
    assert lateness(sc) == {"J01": 195, "J02": 90}
    assert [e["type"] for e in sc.poll_events(["alarm", "machine_repaired"])] == ["machine_repaired"]
    assert sc.poll_events() == []                               # each event is delivered once


def test_default_downtime_depends_on_whether_the_alarm_needs_a_technician():
    sc = load_preset("normal")
    sc.push_alarm("M1", 4025)                                   # chip conveyor jam, RM-18: no technician
    plan = ok(sc, "reschedule")
    down = next(u for u in plan["unavailable_machines"] if u["machine_id"] == "M1")
    assert down["until"] == sc.fmt(sc.now + 30)
    assert any("30 min" in a and "RM-18" in a and "NOT a repair estimate" in a for a in plan["assumptions"])
    assert sc.truth["repair_done"]["M1"] == sc.now + 20
    given = ok(sc, "reschedule", assumed_downtime_min=90)       # a human estimate still wins
    assert any("90 min" in a and "given by the caller" in a for a in given["assumptions"])

    sc = load_preset("normal")
    sc.push_alarm("M2", 2051)                                   # spindle overload, RM-09: technician
    plan = ok(sc, "reschedule")
    assert any("240 min" in a and "default value" in a for a in plan["assumptions"])
    assert sc.truth["repair_done"]["M2"] == sc.now + 200

    sc = load_preset("normal")
    sc.push_alarm("M3", 9999)                                   # not in the manual: treated as needing one
    assert any("240 min" in a for a in ok(sc, "reschedule")["assumptions"])


def test_applied_plan_is_executed_as_computed():
    sc = load_preset("example2")
    plan = ok(sc, "reschedule")
    sc.advance(20)                                              # the floor keeps moving while the plan waits
    req = ok(sc, "apply_schedule", plan_id=plan["plan_id"])
    assert "20 min ago" in req["summary"]
    approve(sc, req["request_id"])
    sc.advance_to(1000)
    check_valid(sc, sc.schedule)
    assert lateness(sc) == {"J01": 15}                          # exactly what the plan announced


def test_example3_wrong_plan_fails_on_the_floor():
    """Without the approval step the stale plan goes live: work sent to M3 does not move."""
    sc = load_preset("example3")
    approve(sc, ok(sc, "apply_schedule", plan_id=ok(sc, "reschedule")["plan_id"])["request_id"])
    sc.advance_to(400)
    m3 = ok(sc, "get_machine_status", machine_id="M3")
    assert m3["status"] == "running" and m3["current_operation"]["op_id"] == "J06-1"   # records still stale
    sc.advance_to(2000)
    assert sum(lateness(sc).values()) == 1325                   # corrected plan: 750


def test_full_shift_script_and_random_script():
    sc = load_preset("full_shift")
    sc.advance_to(1000)
    kinds = [e["type"] for e in sc.events if e["type"] != "job_finished"]
    assert kinds == ["alarm", "machine_repaired", "alarm", "alarm", "machine_repaired", "machine_repaired",
                     "maintenance_started", "maintenance_finished"]
    assert sc.kpis()["jobs_finished"] == 8 and all(m["status"] == "available" for m in sc.machine_list())
    a, b = load_preset("random", seed=3).advance_to(1500), load_preset("random", seed=3).advance_to(1500)
    assert a.schedule == b.schedule and a.kpis()["jobs_finished"] == 8


def test_duration_noise_is_deterministic_and_schedule_stays_valid():
    a = load_preset("normal", noise=0.2, seed=1).advance_to(1000)
    b = load_preset("normal", noise=0.2, seed=1).advance_to(1000)
    assert a.schedule == b.schedule and a.schedule != Scenario().advance_to(1000).schedule
    for job in a.jobs:                                          # routing order holds with real durations
        ops = sorted((o for o in a.schedule if o["job_id"] == job["id"]), key=lambda o: o["op_index"])
        assert all(x["end"] <= y["start"] for x, y in zip(ops, ops[1:]))


def test_wall_clock_drives_the_simulation():
    import time
    sc = load_preset("normal")
    sc.start_clock(minutes_per_second=6000)
    time.sleep(0.05)
    assert ok(sc, "get_machine_status", machine_id="M1")["as_of"] != "Day 1 10:30"
    sc.stop_clock()
    frozen = sc.now
    time.sleep(0.02)
    assert sc.sync() == frozen


if __name__ == "__main__":
    tests = [(n, f) for n, f in sorted(globals().items()) if n.startswith("test_")]
    for name, fn in tests:
        fn()
        print("ok  ", name)
    print(f"{len(tests)} passed")


def test_documents_agree_with_the_data():
    from scenario import DOCUMENTS, read_document
    from scenario.documents import render_repair_manual

    sc = Scenario()
    assert read_document("repair_manual") == render_repair_manual(sc.manual)  # rebuild: see scenario/documents.py
    handbook = read_document("cell_handbook")
    for m in sc.machine_list():
        assert f"| {m['id']} | {m['name']} | {', '.join(m['capabilities'])} |" in handbook
    for j in sc.jobs:
        routing = ", ".join(f"{o['capability']} {o['duration']}" for o in j["operations"])
        assert f"| {j['id']} | {j['name']} | {routing} | {sc.fmt(j['due'])[6:]} |" in handbook
    for name in DOCUMENTS:
        assert read_document(name).startswith("# ")
