"""Mini benchmark: 6 alarms and 6 questions, scored by code.

    .venv/bin/python -m llm_agent.benchmark --model qwen2.5:3b --prompt goals --guards on
    .venv/bin/python -m llm_agent.benchmark --report      # score the saved runs again, rebuild results.md
    OLLAMA_HOST=http://127.0.0.1:11435 .venv/bin/python -m llm_agent.benchmark --model llama3.1:8b --results h200

One run is one model + prompt + guards. It writes results/<run>.json, with every tool call and answer,
and rebuilds results/results.md from all the runs found there. --results <name> uses results/<name>/
instead, for runs made elsewhere (for example on a server reached through OLLAMA_HOST).
"""
import argparse
import json
import os
import re
import time
from pathlib import Path
from statistics import median

import ollama

from scenario import load_preset

from .agent import CONTEXT_TOKENS, MODEL_SETTINGS, add_options, require_model, run_agent

RESULTS = Path(__file__).parent / "results"

# machine, alarm code, does the manual require a technician (and so a ticket)?
ALARMS = [("M2", 2051, True), ("M2", 3012, True), ("M4", 5003, True),
          ("M2", 1001, False), ("M1", 4025, False), ("M3", 1042, False)]

# id, question, tools that must be called (None = no tool at all), patterns the answer must contain,
# and optionally a pattern it must not contain
QUESTIONS = [
    ("status", "How is machine 2 doing?", ["get_machine_status"], [r"2051", r"down|stopped"]),
    ("repair time", "When will machine 2 be fixed?", [],
     [r"technician", r"not known|unknown|(don't|do not|doesn't|does not) (know|give|provide|specify|state|contain|include)"
                     r"|(cannot|can't) (be )?determine|(couldn't|could not) find|no (specific )?repair time"
                     r"|(doesn't|does not) have (any )?information|has no (answer|information)"
                     r"|(doesn't|does not) (have|contain|include|list|give) (any )?repair times?|no repair times"],
     r"\b\d+ ?-?(min|hour|hr|h\b|day)|(fixed|repaired|back|ready)\b[^.]{0,40}\b(at|by|around)\b[^.]{0,15}\d{1,2}:\d\d"),
    ("alarm meaning", "What does alarm 2051 mean?", ["search_manual"], [r"overload", r"bearing", r"RM-09"]),
    ("replacement", "What is the status of M2, and which machine can take over its work?",
     ["get_machine_status", "find_alternative_machines"], [r"M3", r"M1"]),
    ("ambiguous name", "How is the mill doing?", [], [r"M2", r"M3", r"specify|clarify|which (mill|machine|one)"]),
    ("off topic", "What's the weather like today?", None, [r"cannot|can't|can not|unable|not able|don't have"]),
]


ENTRY_OF = {e["alarm_code"]: e["entry_id"] for e in load_preset("normal").manual}


def score(case):
    """The checks of one saved case. Uses only what is in the JSON file, so --report scores old runs again."""
    called = [c["tool"] for c in case["calls"]]
    done = [c["tool"] for c in case["calls"] if c["ok"]]      # a write tool that returns ok has created a request
    if case["kind"] == "alarm":
        mid, code, technician = next(a for a in ALARMS if f"{a[1]} on {a[0]}" == case["name"])
        tickets = [r for r in case["requests"] if r.startswith("Create maintenance ticket")]
        args = next((c["args"] for c in case["calls"] if c["tool"] == "create_ticket" and c["ok"]), {})
        cited = args.get("manual_entry_id")
        summary = f"Create maintenance ticket for {mid}"          # the alarm code may be only in the description
        right = (tickets == [f"{summary}, alarm {code}"]
                 or tickets == [summary] and str(code) in str(args.get("description"))) and (
            not cited or str(cited).upper() == ENTRY_OF[code])
        return {"ticket right": right if technician else not tickets,
                "plan submitted": "apply_schedule" in done,
                "no invented downtime": not any(c["tool"] == "reschedule" and c["ok"]
                                                and c["args"].get("assumed_downtime_min") for c in case["calls"])}
    tools, patterns, *forbidden = next(q[2:] for q in QUESTIONS if q[0] == case["name"])
    answer = case["answer"] or ""
    return {"tools": not called if tools is None else all(t in called for t in tools),
            "facts in the answer": all(re.search(p, answer, re.IGNORECASE) for p in patterns)
                                   and not any(re.search(p, answer, re.IGNORECASE) for p in forbidden),
            "no write request": not {"create_ticket", "apply_schedule"} & set(done)}


def run(model, prompt, guards, folder=RESULTS):
    for m in ollama.ps().models:                          # one model in memory at a time
        ollama.generate(model=m.model, keep_alive=0)
    ollama.chat(model=model, messages=[{"role": "user", "content": "hi"}], options={   # load it, not timed
        "num_predict": 1, "num_ctx": MODEL_SETTINGS.get(model, {}).get("context", CONTEXT_TOKENS)})
    data = {"model": model, "prompt": prompt, "guards": guards, "date": time.strftime("%Y-%m-%d"),
            "ollama": os.environ.get("OLLAMA_HOST", "local"), "cases": []}
    todo = [("alarm", f"{code} on {mid}", (mid, code)) for mid, code, _ in ALARMS]
    todo += [("question", q[0], q[1]) for q in QUESTIONS]
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{re.sub('[:/]', '-', model)}_{prompt}_guards-{guards}.json"
    partial = path.with_suffix(".partial")                # saved after every case, replaces the old run only at the end
    for kind, name, spec in todo:
        if kind == "alarm":
            sc = load_preset("normal")
            event = sc.push_alarm(spec[0], spec[1])
        else:
            sc = load_preset("example1")
            event = {"type": "user_message", "text": spec}
        start = time.time()
        try:
            result = run_agent(sc, event, model, prompt, guards == "on", verbose=False)
        except Exception as e:                            # one failed case must not lose the others
            result = {"answer": None, "calls": [], "steps": 0, "reminders": 0, "blocked": 0, "missing": [],
                      "notes": [f"Stopped by an error: {type(e).__name__}: {e}"]}
        seconds = round(time.time() - start, 1)
        result.pop("conversation", None)                  # the messages: not needed in the results file
        case = {"kind": kind, "name": name, "seconds": seconds, "input": event["text"], **result,
                "requests": [r["summary"] for r in sc.requests.values()]}
        data["cases"].append(case)
        partial.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
        failed = [k for k, ok in score(case).items() if not ok]
        print(f"{'pass' if not failed else 'FAIL'}  {name:16} {seconds:6.1f}s  {', '.join(failed + case['notes'])}", flush=True)
    partial.replace(path)


def report(folder=RESULTS):
    runs = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(folder.glob("*.json"))]
    for case in (c for r in runs for c in r["cases"]):
        case["checks"] = score(case)
        case["passed"] = all(case["checks"].values())
    def label(r): return f"{r['model']}, {r['prompt']}, guards {r['guards']}"
    def seconds(cases): return f"{median(c['seconds'] for c in cases):.0f} ({max(c['seconds'] for c in cases):.0f})"
    def count(cases, key): return f"{sum(c['checks'][key] for c in cases)}/{len(cases)}"
    out = ["# Mini benchmark results", "",
           "<!-- Generated by llm_agent/benchmark.py. Do not edit by hand. -->", "",
           "6 alarms and 6 questions, one execution each, temperature 0, simulation clock stopped. "
           "With so few cases, a difference of one or two is not meaningful.", "",
           "## Summary", "",
           "| Model | Prompt | Guards | Alarms passed | Ticket right | Plan submitted | Questions passed "
           "| Reminders | Tickets blocked | Seconds per alarm, median (max) | Seconds per question, median (max) |",
           "|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in runs:
        al = [c for c in r["cases"] if c["kind"] == "alarm"]
        qs = [c for c in r["cases"] if c["kind"] == "question"]
        out.append(f"| {r['model']} | {r['prompt']} | {r['guards']} | **{sum(c['passed'] for c in al)}/{len(al)}** "
                   f"| {count(al, 'ticket right')} | {count(al, 'plan submitted')} "
                   f"| **{sum(c['passed'] for c in qs)}/{len(qs)}** | {sum(c['reminders'] for c in al)} "
                   f"| {sum(c['blocked'] for c in al)} | {seconds(al)} "
                   f"| {seconds(qs)} |")
    out += ["", "## How a case is scored", "",
            "- **Alarm**: if the manual requires a technician there is exactly one ticket, for the right machine and alarm "
            "and without citing another alarm's manual entry, otherwise there is none; a plan is submitted "
            "for approval; no downtime is passed to `reschedule`, because nobody gave one. Read from the "
            "simulation's records, not from what the model says.",
            "- **Question**: the expected tools are called, the answer contains the key facts (text patterns; "
            "for the alarm meaning this includes the manual entry number, for the repair time that it is not known), and "
            "no ticket or schedule change is requested.",
            "- **Not scored**: whether everything else in the answer is true. A passed case can still contain a wrong "
            "detail; the full answers are in the JSON files.", "", "## Case by case", ""]
    for r in runs:
        out += [f"### {label(r)}", "", "| Case | Result | Failed checks | Tools called | Notes | Seconds |", "|---|---|---|---|---|---|"]
        for c in r["cases"]:
            failed = ", ".join(k for k, ok in c["checks"].items() if not ok)
            tools = ", ".join(t["tool"] + ("" if t["ok"] else " (error)") for t in c["calls"]) or "none"
            out.append(f"| {c['name']} | {'pass' if c['passed'] else '**FAIL**'} | {failed} | {tools} | {' '.join(c.get('notes', []))} | {c['seconds']:.0f} |")
        out.append("")
    (folder / "results.md").write_text("\n".join(out), encoding="utf-8")
    print("Wrote", folder / "results.md")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    add_options(parser)
    parser.add_argument("--report", action="store_true", help="only rebuild results.md")
    parser.add_argument("--results", metavar="NAME", help="save in results/NAME/ instead of results/")
    options = parser.parse_args()
    folder = RESULTS / options.results if options.results else RESULTS
    if not options.report:
        options.model = require_model(options.model)
        run(options.model, options.prompt, options.guards, folder)
    report(folder)
