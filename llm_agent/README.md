# llm_agent: owned by the LLM side

This folder belongs to the LLM side: the agent loop, the Ollama calls, the permission layer, the Streamlit interface, and the guard switches.
So far it holds only an example prompt, [system_prompt.example.md](system_prompt.example.md). The rest of the code is still to be written.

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
