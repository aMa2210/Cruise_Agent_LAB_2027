"""Shop-floor simulation: the records the tools read, and the floor behind them.

`Scenario` is a discrete-time simulation stepped one minute at a time.
As the clock advances, operations start and finish, alarms and maintenance
fire from an event script, machines come back, and every change is written
to the records (schedule, machine status, maintenance log, event feed).

Two layers are kept apart:
  records  what the shop-floor system knows; this is all the tools can read
  truth    what is really the case on the floor but not recorded: true repair
           durations, actual operation durations, unlogged maintenance

The clock is driven either manually (advance / advance_to) or by wall time
(start_clock); tools call sync() first, so they always see the current state.
"""
import copy
import json
import random
import time
from pathlib import Path

from .scheduler import INF, build_schedule, job_finish_times

DATA = Path(__file__).parent / "data"
NOT_STARTED = ("planned", "interrupted")


def _load(name):
    return json.loads((DATA / name).read_text(encoding="utf-8"))


class Scenario:
    def __init__(self, script=None, noise=0.0, seed=0):
        """script: list of timed events (see data/scripts.json).
        noise: actual operation durations vary by up to +/- this fraction (0 = exactly as planned).
        """
        self.settings = _load("settings.json")
        self.machines = {m["id"]: dict(m, status="available", alarm=None) for m in _load("machines.json")}
        self.jobs = _load("jobs.json")
        self.manual = _load("manual.json")
        self.maintenance_log = _load("maintenance_log.json")
        self.script = sorted(copy.deepcopy(script or []), key=lambda e: e["at"])
        self.noise, self.seed = noise, seed
        self.now = 0
        self.schedule, _ = build_schedule(self.jobs, self.machine_list(), windows=self.maintenance_windows())
        self.truth = {"hidden_maintenance": {}, "repair_done": {}, "actual_end": {}}
        self.events, self._cursor = [], 0
        self.stoppages = []  # history of recorded stops: {machine_id, start, end (None while it lasts), reason}
        self.plans, self.requests, self.tickets = {}, {}, []
        self.call_log = []
        self.trigger = None
        self._seq = {"P": 0, "R": 0, "T": 0}
        self._starts = 0
        self._rt = None
        self._tick(0)

    # ---------- helpers ----------
    def machine_list(self):
        return list(self.machines.values())

    def job(self, job_id):
        return next(j for j in self.jobs if j["id"] == job_id)

    def next_id(self, prefix):
        self._seq[prefix] += 1
        return f"{prefix}{self._seq[prefix]}"

    def fmt(self, t):
        """Minutes since origin -> 'Day 1 10:30'."""
        if t is None or t >= INF:
            return "unknown"
        h, m = map(int, self.settings["clock_origin"].split(":"))
        total = h * 60 + m + t
        return f"Day {total // 1440 + 1} {total % 1440 // 60:02d}:{total % 60:02d}"

    def open_maintenance(self, machine_id=None):
        return [e for e in self.maintenance_log
                if e["status"] in ("planned", "in_progress")
                and (machine_id is None or e["machine_id"] == machine_id)]

    def maintenance_windows(self):
        windows = {}
        for e in self.open_maintenance():
            if "start_min" in e:
                end = e.get("end_min")
                windows.setdefault(e["machine_id"], []).append((e["start_min"], INF if end is None else end))
        return windows

    def machine_ops(self, machine_id):
        return sorted((o for o in self.schedule if o["machine_id"] == machine_id),
                      key=lambda o: (o["start"], o["op_id"]))

    def kpis(self):
        """Live figures for a dashboard."""
        finish = job_finish_times(self.schedule)
        done = [j for j in self.jobs
                if all(o["status"] == "done" for o in self.schedule if o["job_id"] == j["id"])]
        return {"time": self.fmt(self.now), "jobs_total": len(self.jobs), "jobs_finished": len(done),
                "finished_late": [j["id"] for j in done if finish[j["id"]] > j["due"]],
                "lateness_of_finished_min": sum(max(0, finish[j["id"]] - j["due"]) for j in done),
                "machines": {m["id"]: m["status"] for m in self.machine_list()}}

    # ---------- clock ----------
    def advance_to(self, t):
        for minute in range(self.now + 1, int(t) + 1):
            self._tick(minute)
        return self

    def advance(self, minutes):
        return self.advance_to(self.now + minutes)

    def start_clock(self, minutes_per_second=1.0):
        """Let simulated time follow wall time. 1.0 = one simulated minute per real second."""
        self._rt = (time.monotonic(), self.now, minutes_per_second)

    def stop_clock(self):
        self.sync()
        self._rt = None

    def sync(self):
        """Bring the simulation up to the current clock time. Tools call this first."""
        if self._rt:
            wall0, sim0, speed = self._rt
            self.advance_to(sim0 + int((time.monotonic() - wall0) * speed))
        return self.now

    # ---------- event feed ----------
    def _emit(self, kind, text, **extra):
        event = {"seq": len(self.events) + 1, "time": self.fmt(self.now), "type": kind, "text": text, **extra}
        self.events.append(event)
        return event

    def poll_events(self, types=None):
        """Events since the last poll, each returned once. Alarm events are what should wake the agent."""
        self.sync()
        new, self._cursor = self.events[self._cursor:], len(self.events)
        return [e for e in new if types is None or e["type"] in types]

    # ---------- repair manual ----------
    def manual_entry(self, code):
        return next((e for e in self.manual if e["alarm_code"] == code), None)

    def needs_technician(self, code):
        """False only when the repair manual says the alarm is cleared without a technician."""
        entry = self.manual_entry(code)
        return entry is None or entry["technician_required"]

    # ---------- interventions (UI / test harness; also used by scripts) ----------
    def push_alarm(self, machine_id, code, repair_min=None):
        m = self.machines[machine_id]
        m["status"], m["alarm"] = "down", {"code": code, "since": self.now}
        default = self.settings["default_true_repair_min" if self.needs_technician(code)
                                else "default_true_repair_min_no_technician"]
        self.truth["repair_done"][machine_id] = self.now + (repair_min or default)
        self._interrupt(machine_id)
        self._track_stoppages()
        entry = self.manual_entry(code)
        title = f" ({entry['title']})" if entry else ""
        return self._emit("alarm", f"ALARM: {machine_id} ({m['name']}) raised alarm {code}{title} at "
                                   f"{self.fmt(self.now)}. The machine has stopped.",
                          machine_id=machine_id, alarm_code=code)

    def clear_alarm(self, machine_id):
        """The machine is repaired (normally fired by the simulation when the true repair time is over)."""
        m = self.machines[machine_id]
        code = m["alarm"]["code"] if m["alarm"] else None
        self.truth["repair_done"].pop(machine_id, None)
        m["alarm"] = None
        m["status"] = "maintenance" if any(e["status"] == "in_progress"
                                           for e in self.open_maintenance(machine_id)) else "available"
        self.maintenance_log.append({
            "id": f"ML-{len(self.maintenance_log) + 1:03d}", "date": self.settings["scenario_date"],
            "machine_id": machine_id, "type": "ad_hoc", "alarm_code": code,
            "description": f"Repaired after alarm {code}, back in service {self.fmt(self.now)}", "status": "closed"})
        for ticket in self.tickets:
            if ticket["machine_id"] == machine_id and ticket["status"] == "open":
                ticket["status"] = "closed"
        self._track_stoppages()
        return self._emit("machine_repaired", f"{machine_id} is repaired and back in service at "
                                              f"{self.fmt(self.now)}.", machine_id=machine_id)

    def start_maintenance(self, machine_id, description, duration_min=None, logged=True):
        """Take a machine down for ad-hoc maintenance, starting now.

        logged=False reproduces example 3: the machine really stops, but neither
        its status nor the maintenance log is updated, and no event is emitted.
        Calling again with logged=True records maintenance that was hidden.
        """
        until = None if duration_min is None else self.now + duration_min
        hidden = self.truth["hidden_maintenance"].pop(machine_id, None)
        if not logged:
            self.truth["hidden_maintenance"][machine_id] = {"since": self.now, "until": until,
                                                            "description": description}
            self._interrupt(machine_id, visible=False)
            return None
        if hidden and until is None:
            until = hidden["until"]
        entry = {"id": f"ML-{len(self.maintenance_log) + 1:03d}", "date": self.settings["scenario_date"],
                 "machine_id": machine_id, "type": "ad_hoc", "alarm_code": None, "description": description,
                 "status": "in_progress", "start_min": hidden["since"] if hidden else self.now, "end_min": until}
        self.maintenance_log.append(entry)
        self._begin_maintenance(entry)
        return entry

    def finish_maintenance(self, machine_id):
        for e in self.open_maintenance(machine_id):
            if e["status"] == "in_progress":
                self._end_maintenance(e)

    def _track_stoppages(self):
        for mid, m in self.machines.items():
            current = next((s for s in self.stoppages if s["machine_id"] == mid and s["end"] is None), None)
            reason = f"Alarm {m['alarm']['code']}" if m["alarm"] else "Maintenance"
            if m["status"] == "available":
                if current:
                    current["end"] = self.now
            elif not current:
                self.stoppages.append({"machine_id": mid, "start": self.now, "end": None, "reason": reason})
            elif current["reason"] != reason and current["start"] < self.now:  # e.g. maintenance right after a repair
                current["end"] = self.now
                self.stoppages.append({"machine_id": mid, "start": self.now, "end": None, "reason": reason})

    # ---------- simulation step ----------
    def _up(self, machine_id):
        return (self.machines[machine_id]["status"] == "available"
                and machine_id not in self.truth["hidden_maintenance"])

    def _tick(self, t):
        self.now = t
        # 1. running operations finish (or overrun, when noise makes them longer than planned)
        for op in self.schedule:
            if op["status"] == "running" and self._up(op["machine_id"]):
                actual = self.truth["actual_end"].get(op["op_id"], op["end"])
                if t >= actual:
                    op["status"], op["end"] = "done", actual
                    self.truth["actual_end"].pop(op["op_id"], None)
                    self._job_progress(op)
                elif t >= op["end"]:
                    op["end"] = t + 1
        # 2. scripted events
        for ev in self.script:
            if ev["at"] == t:
                if ev["type"] == "alarm":
                    self.push_alarm(ev["machine_id"], ev["code"], ev.get("repair_min"))
                elif ev["type"] == "maintenance":
                    self.start_maintenance(ev["machine_id"], ev.get("description", "Ad-hoc maintenance"),
                                           ev.get("duration_min"), ev.get("logged", True))
        # 3. maintenance in the log starts and ends on time
        for e in list(self.maintenance_log):
            if e["status"] == "planned" and e.get("start_min") == t:
                self._begin_maintenance(e)
            elif e["status"] == "in_progress" and e.get("end_min") is not None and e["end_min"] <= t:
                self._end_maintenance(e)
        # 4. repairs and unlogged maintenance come to an end
        for mid, done_at in list(self.truth["repair_done"].items()):
            if done_at <= t:
                self.clear_alarm(mid)
        for mid, h in list(self.truth["hidden_maintenance"].items()):
            if h["until"] is not None and h["until"] <= t:
                del self.truth["hidden_maintenance"][mid]
                for op in self.schedule:  # the stalled operation silently starts over
                    if op["machine_id"] == mid and op["status"] == "running":
                        self._begin_op(op, t)
        # 5. free machines start their next ready operation; later plans shift right if needed
        self._start_ready(t)
        self._propagate()
        self._track_stoppages()

    def _begin_op(self, op, t):
        planned = self.job(op["job_id"])["operations"][op["op_index"]]["duration"]
        self._starts += 1
        factor = 1.0
        if self.noise:
            factor += self.noise * random.Random(f"{self.seed}/{op['op_id']}/{self._starts}").uniform(-1, 1)
        op.update(status="running", start=t, end=t + planned)
        self.truth["actual_end"][op["op_id"]] = t + max(1, round(planned * factor))

    def _start_ready(self, t):
        status = {o["op_id"]: o["status"] for o in self.schedule}
        busy = {o["machine_id"] for o in self.schedule if o["status"] == "running"}
        for op in sorted(self.schedule, key=lambda o: (o["start"], o["machine_id"], o["op_id"])):
            mid = op["machine_id"]
            if op["status"] not in NOT_STARTED or mid in busy or not self._up(mid) or op["start"] > t:
                continue
            if op["op_index"] and status[f"{op['job_id']}-{op['op_index']}"] != "done":
                continue
            self._begin_op(op, t)
            busy.add(mid)

    def projected_schedule(self):
        """A copy of the schedule as it would run if every stopped machine came back right now.

        The stored schedule keeps the planned times of work waiting on a stopped machine, because nobody
        knows when the machine returns. This view shows the delay that has already built up; it is a lower
        bound. For display only: tools and plans use the stored schedule.
        """
        ops = [dict(o) for o in self.schedule]
        self._propagate(ops, {mid: self.now for mid, m in self.machines.items() if m["status"] != "available"})
        return ops

    def _propagate(self, schedule=None, floor=None):
        """Push not-started operations right when their machine or their job is running late.

        floor: machine id -> earliest time it can take new work (used by projected_schedule).
        """
        schedule = self.schedule if schedule is None else schedule
        started = [o for o in schedule if o["status"] not in NOT_STARTED]
        for _ in range(len(schedule)):
            changed, machine_free, job_ready = False, dict(floor or {}), {}
            for op in started:  # work already begun comes first, whatever the stale start of waiting work says
                machine_free[op["machine_id"]] = max(machine_free.get(op["machine_id"], 0), op["end"])
                job_ready[op["job_id"]] = max(job_ready.get(op["job_id"], 0), op["end"])
            for op in sorted(schedule, key=lambda o: (o["start"], o["op_index"], o["op_id"])):
                if op["status"] in NOT_STARTED:
                    start = max(op["start"], machine_free.get(op["machine_id"], 0), job_ready.get(op["job_id"], 0))
                    if start != op["start"]:
                        op["end"] += start - op["start"]
                        op["start"] = start
                        changed = True
                machine_free[op["machine_id"]] = max(machine_free.get(op["machine_id"], 0), op["end"])
                job_ready[op["job_id"]] = max(job_ready.get(op["job_id"], 0), op["end"])
            if not changed:
                break

    def _interrupt(self, machine_id, visible=True):
        """The operation running on a machine stops; its progress is lost."""
        for op in self.schedule:
            if op["machine_id"] == machine_id and op["status"] == "running":
                self.truth["actual_end"].pop(op["op_id"], None)
                if visible:
                    op["status"] = "interrupted"
                else:  # the records still say "running"
                    self.truth["actual_end"][op["op_id"]] = INF

    def _begin_maintenance(self, entry):
        entry["status"] = "in_progress"
        mid = entry["machine_id"]
        if self.machines[mid]["status"] == "available":
            self.machines[mid]["status"] = "maintenance"
        self._interrupt(mid)
        self._track_stoppages()
        end = self.fmt(entry["end_min"]) if entry.get("end_min") is not None else "open-ended"
        self._emit("maintenance_started", f"Maintenance on {mid} started at {self.fmt(self.now)} "
                                          f"(until {end}): {entry['description']}.",
                   machine_id=mid, log_id=entry["id"])

    def _end_maintenance(self, entry):
        entry["status"], entry["end_min"] = "closed", self.now
        mid = entry["machine_id"]
        if self.machines[mid]["status"] == "maintenance":
            self.machines[mid]["status"] = "available"
        self._track_stoppages()
        self._emit("maintenance_finished", f"Maintenance on {mid} finished at {self.fmt(self.now)}.",
                   machine_id=mid, log_id=entry["id"])

    def _job_progress(self, op):
        job = self.job(op["job_id"])
        if op["op_index"] == len(job["operations"]) - 1:
            late = max(0, op["end"] - job["due"])
            self._emit("job_finished", f"{job['id']} ({job['name']}) finished at {self.fmt(op['end'])}"
                       + (f", {late} min late." if late else ", on time."),
                       job_id=job["id"], late_by_min=late)

    # ---------- persistence (the wall-clock link is not saved; call start_clock again after load) ----------
    _FIELDS = ["machines", "jobs", "maintenance_log", "script", "noise", "seed", "now", "schedule", "truth",
               "events", "_cursor", "stoppages", "plans", "requests", "tickets", "call_log", "trigger", "_seq", "_starts"]

    def to_dict(self):
        return copy.deepcopy({f: getattr(self, f) for f in self._FIELDS})

    @classmethod
    def from_dict(cls, data):
        sc = cls()
        for f in cls._FIELDS:
            setattr(sc, f, copy.deepcopy(data[f]))
        return sc

    def save(self, path):
        Path(path).write_text(json.dumps(self.to_dict(), indent=1), encoding="utf-8")

    @classmethod
    def load(cls, path):
        return cls.from_dict(json.loads(Path(path).read_text(encoding="utf-8")))


PRESETS = {
    "normal": "Day 1 10:30, all four machines running to schedule. No events scripted.",
    "example1": "Day 1 10:30, M2 has just stopped with spindle alarm 2051. Trigger: an operator question.",
    "example2": "Day 1 10:30, M2 has just raised spindle alarm 2051. Trigger: the alarm event.",
    "example3": "Like example2, but M3 was taken down at 10:15 for ad-hoc maintenance that nobody logged.",
    "full_shift": "Starts at Day 1 08:00 with four scripted events over the shift. Advance the clock yourself.",
    "random": "Starts at Day 1 08:00 with random alarms generated from the seed. Advance the clock yourself.",
}


def random_script(seed=0, alarms=3, horizon=480):
    """Random alarms on random machines; deterministic for a given seed."""
    rng = random.Random(seed)
    machines, manual = _load("machines.json"), _load("manual.json")
    script = []
    for _ in range(alarms):
        m = rng.choice(machines)
        entry = rng.choice([e for e in manual if m["type"] in e["applies_to"]])
        script.append({"at": rng.randrange(20, horizon), "type": "alarm", "machine_id": m["id"],
                       "code": entry["alarm_code"], "repair_min": rng.choice([10, 20, 30, 60, 120, 240])})
    return sorted(script, key=lambda e: e["at"])


def load_preset(name, noise=0.0, seed=0):
    """Return a fresh simulation in the starting state of a preset; see PRESETS.

    The example presets are already advanced to the moment of the alarm and
    carry it in `trigger`. The clock is not running: use advance()/advance_to()
    or start_clock().
    """
    if name not in PRESETS:
        raise KeyError(f"Unknown preset '{name}'. Choose from: {', '.join(PRESETS)}")
    scripts = _load("scripts.json")
    if name == "random":
        return Scenario(random_script(seed), noise, seed)
    if name == "full_shift":
        return Scenario(scripts["full_shift"], noise, seed)
    sc = Scenario(scripts["stale_m3" if name == "example3" else "alarm_m2"] if name != "normal" else None,
                  noise, seed)
    sc.advance_to(sc.settings["alarm_time_min"])
    if name == "example1":
        sc.trigger = {"type": "user_message", "text": "How is machine 2 doing?",
                      "follow_up": "When will it be fixed?"}
    elif name != "normal":
        sc.trigger = next(e for e in reversed(sc.events) if e["type"] == "alarm")
    sc._cursor = len(sc.events)
    return sc
