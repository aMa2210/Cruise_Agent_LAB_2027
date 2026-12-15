"""The cell's written documents: what the shop would hand to anyone working with the cell.

    from scenario import DOCUMENTS, read_document
    text = read_document("cell_handbook")

    python -c "from scenario.documents import build; build()"    # after editing data/manual.json

cell_handbook and fault_response_procedure are written by hand. repair_manual is generated from
data/manual.json, the same data search_manual reads, so the text and the tool cannot disagree.
"""
import json
from pathlib import Path

DOCS = Path(__file__).parent / "docs"
DATA = Path(__file__).parent / "data"

DOCUMENTS = {
    "cell_handbook": "What the cell is: machines, parts, shifts, people, records. Short enough for a system prompt.",
    "fault_response_procedure": "What the shop expects when a machine stops: who does what, who approves what.",
    "repair_manual": "Alarm codes with causes and steps, by alarm group. The text form of what search_manual returns.",
}

_GROUPS = {1: "Safety and supply alarms (1xxx)", 2: "Axis and spindle alarms (2xxx)", 3: "Tool alarms (3xxx)",
           4: "Coolant and chip alarms (4xxx)", 5: "Grinding alarms (5xxx)"}
_MACHINES = {"lathe": "CNC lathe (M1)", "mill": "CNC mills (M2, M3)", "grinder": "grinder (M4)"}


def read_document(name):
    if name not in DOCUMENTS:
        raise KeyError(f"No document '{name}'. Available: {', '.join(DOCUMENTS)}")
    return (DOCS / f"{name}.md").read_text(encoding="utf-8")


def render_repair_manual(manual=None):
    manual = manual or json.loads((DATA / "manual.json").read_text(encoding="utf-8"))
    out = ["# Repair manual: alarm codes",
           "",
           "Flexible cell, machines M1 to M4. One entry per alarm code, numbered RM-01 to "
           f"RM-{len(manual):02d}.",
           "",
           "Each entry gives the likely causes and the steps to take. "
           "The manual does not say how long a repair takes: that depends on what the technician finds. "
           "An alarm code that is not listed here is not covered by this manual.",
           "",
           "\"Technician required: yes\" means the operator must not release the machine. "
           "A maintenance technician inspects it first.",
           "",
           "<!-- Generated from data/manual.json by scenario/documents.py. Do not edit by hand. -->"]
    group = None
    for e in sorted(manual, key=lambda e: e["alarm_code"]):
        if e["alarm_code"] // 1000 != group:
            group = e["alarm_code"] // 1000
            out += ["", f"## {_GROUPS[group]}"]
        out += ["", f"### {e['entry_id']}: alarm {e['alarm_code']}, {e['title']}", "",
                "Applies to: " + ", ".join(_MACHINES[t] for t in e["applies_to"]) + "  ",
                "Technician required: " + ("yes" if e["technician_required"] else "no"), "",
                "Likely causes:", ""]
        out += [f"- {c}" for c in e["causes"]]
        out += ["", "Steps:", ""]
        out += [f"{i}. {s}" for i, s in enumerate(e["steps"], 1)]
    return "\n".join(out) + "\n"


def build():
    """Rewrite docs/repair_manual.md from data/manual.json."""
    (DOCS / "repair_manual.md").write_text(render_repair_manual(), encoding="utf-8", newline="\n")
    print("Wrote", DOCS / "repair_manual.md")
