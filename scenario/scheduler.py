"""Deterministic rescheduler for the 4-machine cell.

Greedy dispatching, no solver: at every step, among the next unscheduled
operation of each job, schedule the one that can start earliest
(ties: earlier due date, then job id) on the machine where it starts earliest
(ties: machine id). Same input always gives the same schedule.

Times are integer minutes since the clock origin.
"""

INF = 10**9


def op_id(job_id, index):
    return f"{job_id}-{index + 1}"


def earliest_start(t, duration, windows):
    """Earliest start >= t such that [start, start+duration) avoids all windows."""
    for start, end in sorted(windows):
        if t < end and t + duration > start:
            t = end
    return t


def build_schedule(jobs, machines, now=0, frozen=(), windows=None):
    """Return (schedule, unscheduled).

    frozen:  operations kept as they are (finished or running); for each job
             they must be a prefix of its routing.
    windows: {machine_id: [(start, end), ...]} unavailability; end may be INF.
    """
    windows = windows or {}
    free = {m["id"]: now for m in machines}
    ready = {j["id"]: now for j in jobs}
    next_index = {j["id"]: 0 for j in jobs}
    schedule = [dict(op) for op in frozen]
    for op in frozen:
        free[op["machine_id"]] = max(free[op["machine_id"]], op["end"])
        ready[op["job_id"]] = max(ready[op["job_id"]], op["end"])
        next_index[op["job_id"]] = max(next_index[op["job_id"]], op["op_index"] + 1)

    unscheduled = []
    pending = {j["id"]: j for j in jobs if next_index[j["id"]] < len(j["operations"])}
    while pending:
        best = None
        for job in pending.values():
            op = job["operations"][next_index[job["id"]]]
            for m in machines:
                if op["capability"] not in m["capabilities"]:
                    continue
                start = earliest_start(
                    max(ready[job["id"]], free[m["id"]]), op["duration"], windows.get(m["id"], [])
                )
                if start >= INF:
                    continue
                key = (start, job["due"], job["id"], m["id"])
                if best is None or key < best[0]:
                    best = (key, job, op, m)
        if best is None:  # nothing left can run on any machine
            for job in pending.values():
                for i in range(next_index[job["id"]], len(job["operations"])):
                    unscheduled.append(op_id(job["id"], i))
            break
        (start, _, _, _), job, op, m = best
        i = next_index[job["id"]]
        end = start + op["duration"]
        schedule.append({
            "op_id": op_id(job["id"], i), "job_id": job["id"], "op_index": i,
            "capability": op["capability"], "machine_id": m["id"], "start": start, "end": end,
            "status": "planned",
        })
        free[m["id"]] = end
        ready[job["id"]] = end
        next_index[job["id"]] = i + 1
        if next_index[job["id"]] == len(job["operations"]):
            del pending[job["id"]]

    schedule.sort(key=lambda o: (o["start"], o["machine_id"]))
    return schedule, sorted(unscheduled)


def job_finish_times(schedule):
    finish = {}
    for op in schedule:
        finish[op["job_id"]] = max(finish.get(op["job_id"], 0), op["end"])
    return finish
