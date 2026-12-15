"""Argument normalization: turn what a small model writes into system IDs."""
import re


class ToolError(Exception):
    def __init__(self, code, message, hint=None):
        super().__init__(message)
        self.code, self.message, self.hint = code, message, hint

    def to_dict(self):
        d = {"code": self.code, "message": self.message}
        if self.hint:
            d["hint"] = self.hint
        return d


_NAME_TO_ID = {"lathe": "M1", "grinder": "M4"}


def machine_id(value, machines):
    """'machine 2', 'm2', 'M-2', '#2', 2, 'the grinder' -> 'M2' / 'M4'."""
    if value is None or str(value).strip() == "":
        raise ToolError("missing_argument", "machine_id is required.", f"Valid IDs: {', '.join(machines)}")
    text = str(value).strip().lower()
    for name, mid in _NAME_TO_ID.items():
        if name in text:
            return mid
    if "mill" in text and not re.search(r"\d", text):
        raise ToolError("ambiguous_machine", "There are two mills: M2 and M3.", "Ask which one is meant.")
    m = re.search(r"\d+", text)
    mid = f"M{int(m.group())}" if m else text.upper()
    if mid not in machines:
        raise ToolError("unknown_machine", f"No machine '{value}'.", f"Valid IDs: {', '.join(machines)}")
    return mid


def machine_list(value, machines):
    if value is None or value == "":
        return []
    if isinstance(value, (str, int)):
        value = re.split(r"[,;\s]+and\s+|[,;]", str(value))
    return sorted({machine_id(v, machines) for v in value if str(v).strip()})


def numbered_id(value, prefix, known, what):
    """'p1', 'plan 1', 1 -> 'P1'."""
    m = re.search(r"\d+", str(value or ""))
    key = f"{prefix}{int(m.group())}" if m else None
    if key not in known:
        hint = f"Known: {', '.join(known)}" if known else f"There is no {what} yet."
        raise ToolError(f"unknown_{what}", f"No {what} '{value}'.", hint)
    return key


def alarm_code(value):
    if value is None or str(value).strip() == "":
        return None
    m = re.search(r"\d{4}", str(value))
    if not m:
        raise ToolError("invalid_alarm_code", f"'{value}' is not a 4-digit alarm code.")
    return int(m.group())


def minutes(value, name):
    if value is None or value == "":
        return None
    try:
        v = int(float(value))
    except (TypeError, ValueError):
        raise ToolError("invalid_argument", f"{name} must be a number of minutes.")
    if v <= 0 or v > 7 * 1440:
        raise ToolError("invalid_argument", f"{name} must be between 1 and 10080 minutes.")
    return v
