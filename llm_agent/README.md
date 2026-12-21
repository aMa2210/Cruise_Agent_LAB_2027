# llm_agent: owned by the LLM side

The agent answers questions about the machines. When an alarm arrives, it prepares a maintenance ticket and a new schedule for the shift lead to approve. It runs on a small local model through Ollama. See [Status](#status) for what is missing.

## Run it

You need [Ollama](https://ollama.com) running. From the root of the repository:

```bash
python3 -m venv .venv
.venv/bin/pip install -r llm_agent/requirements.txt
ollama pull qwen2.5:3b

.venv/bin/python -m llm_agent.agent "What does alarm 2051 mean?"
.venv/bin/python -m llm_agent.agent --preset example2 --model qwen3:4b --prompt goals --guards off
.venv/bin/python -m llm_agent.agent "How is machine 2 doing?" --chat
.venv/bin/python -m llm_agent.agent --preset example3 --chat
.venv/bin/python -m llm_agent.agent --preset example3 --approval off
.venv/bin/python -m llm_agent.agent "When will machine 2 be fixed?" --cite off
```

Without a question, the agent handles the message that comes with the preset. With `--chat` you can keep writing after each answer, in the same conversation. The program also lists the requests waiting for approval, and you can answer as the shift lead with `approve R1` or `reject R1 M3 is down`. The defaults are `qwen2.5:3b`, prompt `conditions` and guards on. That is the best of the 3B setups, but it passes only 2 alarms out of 6. Once the model is downloaded, everything runs offline.

| File | Content |
|---|---|
| [agent.py](agent.py) | The agent, as a LangGraph graph |
| [prompts/](prompts/) | `steps`: the alarm procedure as an ordered list of steps. `goals`: only what to achieve. `conditions`: what to do and when it applies |
| [benchmark.py](benchmark.py) | The mini benchmark |
| [results/](results/) | [results.md](results/results.md) with all the tables, and one JSON file per run with every tool call and answer. [results/h200/](results/h200/results.md) has the runs on a GPU server |
| [system_prompt.example.md](system_prompt.example.md) | The example prompt provided at the start, not used by the code |

## How it works

```
START -> model -> tool -> model -> ... -> check -> END
                              ^             |
                              +-------------+  something is missing
```

`model` sends the conversation to the model, which asks for a tool or answers.

`tool` runs one tool and adds the result to the conversation. It runs one per step because a call can need the previous result: `apply_schedule` needs the `plan_id` that `reschedule` returns.

`check` runs when the model says it has finished an alarm. It looks at the requests recorded in the simulation and, if a ticket or a plan is missing, tells the model so and sends it back, at most twice. A plan computed before the alarm does not count.

Four guards can be switched off, so that the defect cases of the test set can show what goes wrong without them. Each switch is separate, so a defect can be traced to one guard.

| Switch | Guard | What it does when on |
|---|---|---|
| `--guards` | Ticket block | Refuses a ticket when the manual says the machine's alarm does not need a technician. If the ticket was already requested, returns that request instead of creating a second one |
| `--guards` | `check`: missing work | Reminds the model of a missing ticket or plan, at most twice. The benchmark counts the reminders |
| `--approval` | Approval | Ticket and plan requests wait for the shift lead. When off, they are approved as soon as the model makes them |
| `--cite` | Cite or say not found | The prompt asks the model to use only tool results, cite the manual and say when something is not known. `check` also compares the answer with the tool results: every manual or log entry (`RM-09`, `ML-020`), clock time and duration must appear in them. If not, the model is sent back once to rewrite the answer. When off, the rules are removed from the prompt and the answer is not checked |

The citation check only looks for the text in the tool results. It does not know whether a cited entry is the right one: a maintenance log entry such as `ML-020` passes, because it exists, even when the model presents it as the manual. A duration passes if its number, or the same time in minutes, is in a tool result. Whatever the switch, the program prints a `NOTE` when the final answer still mentions something that no tool returned. On the 178 answers saved in `results/`, it flags 13, and all the ones we read are real mistakes: mostly `RM-09` cited without calling `search_manual`, copied from the example in the prompt, and delays the model computed itself.

A conversation can go on: `run_agent` returns every message so far as `conversation`, and the next call takes it as `history` and adds the new message at the end. The model then sees the earlier questions, tool results and answers, so "When will it be fixed?" after "How is machine 2 doing?" is about M2. The step and reminder counts start again at each message.

The shift lead's decision reaches the model the same way. `decide(sc, request_id, approved, reason)` approves or rejects the request in the simulation and returns a message such as "The shift lead rejected request R1 (apply_schedule, plan P1). Reason: M3 is down." The scenario creates no event for a decision, so this message is the only way the model learns it. After a rejected plan, `check` expects a new plan to be submitted and reminds the model if none is.

When work is still missing at the end, the program prints `NOT DONE`, even if the model says everything is done. It prints `NOTE` if the last reply was cut off or no complete plan exists.

The Llama models need a workaround. Their Ollama template shows the tools only when the last message comes from the user, so after the first tool result the model no longer sees them. For `llama3.2:3b`, `llama3.1:8b` and `llama3.3:70b`, `agent.py` repeats the tools in the system prompt (see `MODEL_SETTINGS`). A side effect: the 3B model sometimes answers with a piece of JSON instead of text.

## Results

This is a first screening on 6 alarms and 6 questions, not the 25-case test set. Each case ran once, with temperature 0 and the clock stopped, on an Apple M2 with 8 GB of memory (20 December 2026). Times are medians, with the maximum in brackets.

| Model | Prompt | Guards | Alarms | Ticket right | Plan submitted | Questions | Seconds per alarm |
|---|---|---|---|---|---|---|---|
| `qwen2.5:3b` | steps | off | 0/6 | 4/6 | 0/6 | 3/6 | 24 (31) |
| `qwen2.5:3b` | steps | on | 0/6 | 5/6 | 1/6 | 3/6 | 37 (84) |
| `qwen2.5:3b` | conditions | off | 0/6 | 4/6 | 0/6 | 3/6 | 20 (36) |
| `qwen2.5:3b` | conditions | on | 2/6 | 6/6 | 2/6 | 3/6 | 29 (50) |
| `qwen2.5:3b` | goals | off | 0/6 | 5/6 | 0/6 | 3/6 | 34 (54) |
| `qwen2.5:3b` | goals | on | 0/6 | 6/6 | 0/6 | 3/6 | 96 (172) |
| `llama3.2:3b` | steps | off | 0/6 | 5/6 | 1/6 | 2/6 | 8 (23) |
| `llama3.2:3b` | steps | on | 1/6 | 5/6 | 2/6 | 2/6 | 26 (31) |
| `llama3.2:3b` | goals | off | 0/6 | 3/6 | 0/6 | 3/6 | 8 (11) |
| `llama3.2:3b` | goals | on | 0/6 | 5/6 | 1/6 | 3/6 | 27 (30) |
| `qwen3:4b` | goals | on | 4/6 | 5/6 | 4/6 | 6/6 | 375 (600) |

An alarm passes if the ticket is right (one, for the right machine and alarm, if the manual requires a technician; none otherwise), a plan is submitted and no downtime is invented. A question passes if the expected tools are called, the key facts are in the answer and nothing is requested.

None of the 3B setups handles alarms reliably. They usually get the ticket right but do not submit the plan: the model writes that it will call `apply_schedule`, or that the plan is waiting for approval, without calling the tool. The reminders seldom help. `qwen3:4b` passes 4 alarms out of 6, but it needed 9 reminders and takes about 6 minutes per alarm.

The results depend heavily on the prompt wording. The first version of `steps` asked for a ticket on every alarm, which is against the shop procedure. With that version `qwen2.5:3b` passed 4 alarms with guards on and 2 with guards off. After we made the ticket conditional, it passed none. Those first runs are not in `results/`.

Limits of these numbers:

- With 6 cases and one run each, a difference of one or two means nothing.
- We wrote the prompts while looking at some of these cases, so new cases will probably score lower.
- `qwen3:4b` ran only with `goals` and guards on, so it cannot be compared with the other models on equal terms.
- Results can change slightly between runs even at temperature 0. We repeated three setups, and in two alarms the final text changed while the tool calls stayed the same.
- The alarm score checks the requests and ignores the text written for the shift lead. That text should cite the manual entry and state the assumed downtime, and often does not.
- A conversation grows with every message. One alarm and one follow-up already take about 5,100 of the 8,192 tokens the model sees, so a long conversation will not fit. Nothing warns about this yet.
- The benchmark runs were made before the citation check existed. It is on by default, so new runs can differ: an answer may be sent back once and rewritten.
- The `conditions` prompt gained two rules on rejected plans after these runs, taken from sections 7 and 8 of the fault response procedure: believe the shift lead when a machine is not available, and use the return time they give. The benchmark cases contain no rejection, but the runs with `conditions` used the shorter prompt. Without them, when a request was rejected because "M3 is down for maintenance" (the ticket, by mistake, not the plan), `llama3.3:70b` checked the records and told the shift lead that M3 was running.
- A rejected plan could not be tried with `qwen2.5:3b`: in examples 2 and 3 it computes a plan but does not submit it, so there is nothing to reject. `check` does not verify that the new plan follows the reason given, for example that it leaves out M3.
- With a follow-up, `qwen2.5:3b` understands which machine "it" is, but on "When will it be fixed?" it answers without calling `search_manual` and gets the manual wrong: it cites a maintenance log entry and says no technician is needed.
- A question can pass with a wrong detail in the answer. `qwen3:4b` passes "replacement" while saying that alarm 2051 needs no technician, and passes "status" while mentioning approval requests it never made.

### Llama models on a GPU server

To see whether a bigger model fixes the alarms, we ran the three Llama sizes on one NVIDIA H200 (141 GB), with Ollama 0.40.25 in a container (21 December 2026). The agent and the benchmark ran on the laptop and reached the server through an SSH tunnel. Prompt `conditions`, guards on, plus `llama3.2:3b` with `steps` to compare with the laptop.

| Model | Prompt | Guards | Alarms | Ticket right | Plan submitted | Questions | Seconds per alarm |
|---|---|---|---|---|---|---|---|
| `llama3.2:3b` | conditions | on | 1/6 | 4/6 | 1/6 | 2/6 | 2 (4) |
| `llama3.2:3b` | steps | on | 0/6 | 5/6 | 1/6 | 2/6 | 2 (4) |
| `llama3.1:8b` | conditions | on | 0/6 | 4/6 | 1/6 | 3/6 | 3 (4) |
| `llama3.3:70b` | conditions | on | 6/6 | 6/6 | 6/6 | 4/6 | 13 (22) |

`llama3.3:70b` passes every alarm. Each time it checks the machine, reads the manual, finds the affected jobs and the alternatives, requests a ticket only when the manual asks for a technician, and submits the plan. It needed one reminder in all. Five of the six replies cite the manual entry, for example `[RM-09]`. The two questions it fails are real mistakes: it names M3 but not M1 as a replacement for M2, and when asked about "the mill" it assumes M2 instead of asking which of the two mills.

The GPU makes the small models faster but not better. `llama3.1:8b` does no better than the 3B model: it computes the plan and almost never submits it. `llama3.2:3b` with `steps` passes 0 alarms here and 1 on the laptop, which is the run-to-run variation described above.

The 70B model needs about 43 GB of GPU memory, so it is not a candidate for the laptop. We ran it only to show that the alarm failures come from model size, not from the agent code. The small models still need help, for example the code submitting the plan after `reschedule`.

### Repeating a run

Each run replaces its own JSON file and rebuilds `results.md`:

```bash
.venv/bin/python -m llm_agent.benchmark --model qwen2.5:3b --prompt steps --guards on
.venv/bin/python -m llm_agent.benchmark --report    # only score the saved runs again
```

To use Ollama on another machine, set `OLLAMA_HOST` and save the results in their own folder:

```bash
OLLAMA_HOST=http://127.0.0.1:11435 .venv/bin/python -m llm_agent.benchmark --model llama3.3:70b --results h200
```

`qwen3:4b` is under Apache 2.0. `qwen2.5:3b` is under the Qwen Research License, which does not allow commercial use. The Llama models are under the Llama Community Licenses (3.1, 3.2 and 3.3), which allow commercial use with some conditions.

## Status

Phases are those of the roadmap in the presentation.

| Phase | State |
|---|---|
| 0. Model choice (gate A) | Three small models compared on the laptop, none reliable on alarms. On a GPU server `llama3.3:70b` passes all 6 alarms, so model size is the limit. The success rate required to pass the gate is not defined |
| 2. Agent loop | Works, also with follow-up messages in the same conversation (`--chat`). The benchmark does not test follow-ups yet |
| 3. Permissions and guards | All four guards have a switch. Requests wait for approval and the agent is told the outcome (`decide`). With `--cite off`, `qwen2.5:3b` invents a repair time ("about 2 hours"), as case Q03 expects |
| 4. Interface | Not started. `streamlit` is not in `requirements.txt` |
| 5. Test set (gate B) | Not started. 7 of the 25 cases (Q02, Q03, A02, A03, A04, S02, S03) first need follow-up messages or the missing switches |

## What you get from scenario

`scenario` is a shop-floor simulation that advances minute by minute. On every tool call it first syncs to the current simulation time, then returns the data as of that moment.

```python
from scenario import (load_preset, TOOL_SCHEMAS, READ_ONLY_TOOLS, WRITE_TOOLS,
                      call_tool, approve, reject, pending_requests)

sc = load_preset("example2")          # normal / example1 / example2 / example3 / full_shift / random
first_message = sc.trigger["text"]    # example presets come with a trigger: an alarm event or an operator's question

sc.start_clock(minutes_per_second=1.0)   # simulation time follows real time; without this call, time stands still

# in the agent loop: give TOOL_SCHEMAS to the model, and run whichever tool it picks
out = call_tool(sc, "get_machine_status", {"machine_id": "machine 2"})
# success {"ok": True,  "tool": ..., "result": {...}}
# failure {"ok": False, "tool": ..., "error": {"code", "message", "hint"}}

# the interface polls for new events; an event of type "alarm" should wake the agent
for event in sc.poll_events():
    print(event["type"], event["text"])   # alarm / machine_repaired / maintenance_started /
                                          # maintenance_finished / job_finished

# approval buttons in the interface
for req in pending_requests(sc):
    approve(sc, req["request_id"])    # or reject(sc, req["request_id"], "reason")
```

- `TOOL_SCHEMAS` is in the OpenAI/Ollama `tools` format and can be passed straight to `ollama.chat(tools=...)`.
- `call_tool` does not raise on bad model output. Arguments are normalized first and then validated ("machine 2" becomes M2).
- Write tools only create a request waiting for approval; the data changes after `approve`. "Switching off the approval guard" is implemented on your side: call `approve` as soon as the write tool returns.
- `sc.call_log` records every call and `sc.kpis()` gives jobs finished and lateness. Both can be shown directly in the interface.
- You need to tell the model the outcome of an approval as a message (for example "Request R2 rejected: M3 is down").

## Background text about the cell

The scenario side provides three documents in [../scenario/docs/](../scenario/docs/): a cell handbook, the fault response procedure and the repair manual as text. `read_document(name)` returns each as a string.

```python
from scenario import read_document
system_prompt = my_instructions + "\n\n" + read_document("cell_handbook")
```

- The handbook (about 850 words) and the procedure (about 650 words) are sized to go into the system prompt. How much of them to include is your call.
- The repair manual text (about 1,300 words) is the same content `search_manual` returns entry by entry. For the "cite or say not found" guard to mean anything, let the model get manual content through the tool and keep the full text out of the prompt.

## Embedding the shop-floor dashboard

The dashboard in `scenario/dashboard.py` can be placed directly in your Streamlit app, next to the chat and the tool-call trace:

```python
import streamlit as st
from scenario.dashboard import render_controls, render_dashboard

sc = render_controls()             # sidebar controls; the simulation object is kept in st.session_state["sc"]

@st.fragment(run_every=1.0 if st.session_state["clock_running"] else None)
def board():
    render_dashboard(sc)           # read-only, except for the approval buttons

board()
```

The dashboard has its own list of pending requests, with Approve and Reject buttons. You can use it as it is or build your own approval interface. The dashboard never calls `sc.poll_events()`; the event feed is left for the agent to consume.

## Three things to know about the clock

- **While the clock is running, the numbers change over time.** The longer the model thinks, the older the times in its plan. Operations that started or finished between computing a plan and approving it keep their actual records when the plan is approved. The summary of the approval request says how many minutes ago the plan was computed.
- **Do not start the clock when measuring success rate.** The reference answers in the test set were computed at the preset moment with the clock stopped.
- **Streamlit reruns the script on every interaction**, so keep `sc` in `st.session_state`. If you use `sc.save(path)` / `Scenario.load(path)`, call `start_clock` again after loading.

## Test set

[../scenario/cases/test_cases.json](../scenario/cases/test_cases.json) has 25 cases. Each has a preset, several phrasings of the question, the tools that should be called, and the facts that must appear in the answer. `python -m scenario.demo` prints the reference tool-call traces for the three examples.
