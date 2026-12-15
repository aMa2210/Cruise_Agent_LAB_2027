"""Shop-floor simulation for the local small-LLM agent demo. No LLM dependency."""
from .documents import DOCUMENTS, read_document
from .normalize import ToolError
from .state import PRESETS, Scenario, load_preset, random_script
from .tools import (READ_ONLY_TOOLS, TOOL_SCHEMAS, WRITE_TOOLS, approve, call_tool,
                    pending_requests, reject)

__all__ = ["Scenario", "load_preset", "random_script", "PRESETS", "TOOL_SCHEMAS", "READ_ONLY_TOOLS", "WRITE_TOOLS",
           "call_tool", "approve", "reject", "pending_requests", "ToolError", "DOCUMENTS", "read_document"]
