# Local small-LLM agent for shop-floor fault response

The design is in `Local Small-LLM Agent Shop-Floor Context and Technical Roadmap.pptx`. The work is split into two folders by owner:

| Folder | Owner | Contents |
|---|---|---|
| [scenario/](scenario/) | Scenario side | Shop-floor simulation, data, rescheduling algorithm, 7 tools, approval interface, presets, tests, and test cases with reference answers. Does not depend on any LLM |
| [llm_agent/](llm_agent/) | LLM side | Agent loop, prompt, permission layer, interface. So far it holds only an example prompt and integration notes |

The boundary between the two is the set of names exported by `scenario/__init__.py`. See [llm_agent/README.md](llm_agent/README.md) for how to use them.

## Structure of scenario

```
scenario/
  docs/            the cell's written documents: handbook, fault response procedure, repair manual
  documents.py     reads the documents; generates the repair manual text from data/manual.json
  data/            machines / jobs / manual (20 entries) / maintenance_log (30 entries) / scripts (event scripts) / settings
  state.py         simulation engine: clock, operation execution, events, presets
  scheduler.py     deterministic greedy rescheduler
  normalize.py     argument normalization
  tools.py         7 tools, JSON Schema, call_tool, approve / reject
  dashboard.py     shop-floor dashboard (Streamlit)
  demo.py          command-line demo without an LLM
  cases/           25 test cases with reference answers
  tests/           unit tests
```

The shop-floor dashboard (run `pip install streamlit` first), then open http://localhost:8501 in a browser:

```powershell
streamlit run scenario/dashboard.py
```

The reference tool-call traces for the three examples, and what actually happens when each plan runs to the end of the day:

```powershell
python -m scenario.demo
```

A whole shift, advanced hour by hour, with nobody responding to the alarms:

```powershell
python -m scenario.demo shift
```

The same, driven by real time (1 simulated minute every 50 milliseconds):

```powershell
python -m scenario.demo live
```

The unit tests:

```powershell
python -m pytest scenario -q
```

## Written documents about the cell

[scenario/docs/](scenario/docs/) holds what a shop would hand to anyone working with the cell. They are plain Markdown, for people and for the agent's context.

| Document | Contents | Source |
|---|---|---|
| [cell_handbook.md](scenario/docs/cell_handbook.md) | Machines and how people refer to them, parts and routings, time conventions, roles, which records exist and what they do not hold, alarm code groups | Written by hand; a test checks the machine and job tables against the data |
| [fault_response_procedure.md](scenario/docs/fault_response_procedure.md) | What the shop expects when a machine stops: steps, who approves what, what to do when records and floor disagree | Written by hand |
| [repair_manual.md](scenario/docs/repair_manual.md) | All 20 alarm codes with causes and steps | Generated from `data/manual.json`, the same data `search_manual` reads |

```python
from scenario import DOCUMENTS, read_document
read_document("cell_handbook")     # the text; DOCUMENTS lists the names with one line on each
```

After editing `data/manual.json`, rebuild the manual text (a test fails if it is out of date):

```powershell
python -c "from scenario.documents import build; build()"
```

None of the documents states a repair time, in line with assumption 1 below.

## Shop-floor dashboard

The dashboard shows the live state of the simulation. The whole flow can be demonstrated on it without an LLM.

- **Main area**: simulation time and metrics, a status card for each of the four machines, a Gantt chart (colored by operation state, with a line at the current time), the event feed, requests waiting for approval (approve or reject), the job table, the tool-call log, and the maintenance log.
- **Sidebar**: choose a preset, start and pause the clock, set the speed with a slider (from real time up to 60 simulated minutes per second), step forward by hand, inject an alarm or ad-hoc maintenance (logged or not).
- **"Without the agent"**: "Propose a new schedule" calls `reschedule` and `apply_schedule` the way the agent would, which creates a request waiting for approval.
- **While a machine is stopped**: an alarm does not trigger rescheduling by itself. Someone (the agent or a person) has to propose a new schedule and have it approved. During the stop, the Gantt chart shows a red block on that machine, from the start of the stop to now. The block stays on the chart after the repair and is labeled with the reason; the data is in `sc.stoppages`. Operations waiting on the machine slide right with the current-time line, and "Scheduled lateness" assumes the machine comes back right now, so it grows every minute. This shift is display only (`sc.projected_schedule()`); the schedule the tools read does not change.
- **"Presenter view"**: shows what the tools cannot read (unlogged maintenance, the true repair time). Use it when presenting example 3.

`.streamlit/config.toml` restricts the server to the local machine.

## How the simulation runs

The simulation advances one minute at a time. Each minute it does five things in order:

1. Running operations finish when their time is up.
2. Events scripted for this minute fire (alarms, ad-hoc maintenance).
3. Maintenance in the log starts or ends on time.
4. Machines whose repair time is over come back into service.
5. Machines that are free and available start their next ready operation. If earlier work is late, later planned times shift right.

Every change is written to the records. Each operation in the schedule has a state (`planned` / `running` / `interrupted` / `done`) and actual start and end times. Machine status, the maintenance log, tickets and the event feed are updated along with it.

**Every tool call first syncs the simulation to the current time and then reads the data**, so the agent always gets the live state. The clock can be driven in two ways:

| Mode | Usage | Good for |
|---|---|---|
| Manual | `sc.advance(30)`, `sc.advance_to(350)` | Tests, reproducible demos |
| Follow real time | `sc.start_clock(minutes_per_second=1.0)`; `sc.stop_clock()` pauses | Live demos in the interface |

### Records and truth are kept apart

- **Records** are what the shop-floor systems know. Tools can read only this layer.
- **Truth** is kept in `Scenario.truth` and no tool can read it: the true repair time, the actual duration of each operation, and maintenance that was not logged.

Machines behave according to the truth. In example 3, M3 is really under maintenance, so the operations assigned to it do not start, but the records still show M3 as running.

### Event scripts and presets

Event scripts are in [scenario/data/scripts.json](scenario/data/scripts.json). Each event gives its time, machine, alarm code and **true** repair time.

| Preset | Starts at | Contents |
|---|---|---|
| `normal` | 10:30 | All four machines running normally, no events |
| `example1` | 10:30 | M2 has just stopped with alarm 2051; the trigger is an operator's question |
| `example2` | 10:30 | M2 has just raised alarm 2051; the trigger is the alarm event |
| `example3` | 10:30 | Same as example2, and M3 was taken down for ad-hoc maintenance at 10:15 without being logged |
| `full_shift` | 08:00 | Four events in one shift: chip jam on M1, spindle alarm on M2, wheel dressing on M4, ad-hoc maintenance on M3 |
| `random` | 08:00 | Alarms generated from a random seed; the same seed gives the same result |

The example presets are already advanced to the moment the alarm fires, with the clock stopped. `full_shift` and `random` start at 08:00, so advance them yourself or start the clock.

`load_preset(name, noise=0.2, seed=1)` makes actual operation durations vary by up to 20% around the planned values. The default is no variation.

### Events can also be injected by hand at any time

```python
sc.push_alarm("M4", 5003, repair_min=45)                                # alarm; the true repair takes 45 minutes
sc.start_maintenance("M3", "Replace coolant filter", duration_min=60)   # logged ad-hoc maintenance
sc.start_maintenance("M3", "Repair arranged verbally", logged=False)    # not logged; the records do not change
sc.clear_alarm("M2")                                                    # repaired immediately
sc.poll_events()                                                        # fetch new events; each is returned only once
sc.kpis()                                                               # live figures: jobs finished, lateness, etc.
```

## What actually happens under each response

There are 8 jobs, and the baseline schedule finishes all of them on time. At 10:30 M2 raises alarm 2051. The true repair takes 200 minutes (back at 13:50); the tools do not know this number.

| Case | Total lateness at the end of the day |
|---|---|
| No events | 0 |
| example2, nobody responds | 285 minutes (J01 195 late, J02 90 late) |
| example2, the agent's plan is approved | 15 minutes (J01), as the plan predicted |
| example3, the wrong plan goes straight into effect | 1325 minutes |
| example3, the corrected plan after a rejection | 750 minutes |

## Simplifying assumptions

1. **The repair time is unknown to the tools.** `reschedule` assumes by default that a stopped machine returns after 240 minutes, or after 30 minutes when the manual entry for its alarm says no technician is needed (an alarm missing from the manual counts as needing one). It states in its result which default it used and that this is not a repair estimate. When someone gives an estimate, pass it as `assumed_downtime_min`. The true repair time is set by the event script.
2. **An interrupted operation starts over from the beginning.**
3. **Operations never start earlier than planned.** If a machine is repaired early, the operations scheduled on it still start at the times in the plan.
4. **When a person says a machine is unavailable**, `exclude_machines` removes it from the whole plan. No estimate is made of when it returns.
5. **Repair does not depend on a ticket.** A machine comes back when its true repair time is over, whether or not a ticket was approved.
6. **Rescheduling is a greedy heuristic and is not guaranteed to be optimal.** For example, in example2, changing the assumed downtime of M2 from 240 to 60 minutes raises total lateness from 15 to 35 minutes.

## Open points

- Historical entries in the maintenance log have a date but no duration. This is deliberate, so that the model cannot infer repair times from the history.
- None of the 7 tools is a separate "query the maintenance log" tool. Log contents come back through the results of `get_machine_status` and `find_alternative_machines`.
