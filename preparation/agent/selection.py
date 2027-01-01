"""Request-local forecast choice, including child tasks of the multi-source planner."""
from contextvars import ContextVar

selected = ContextVar("selected_forecast", default=None)
versions = {"v5": "cpw-swin-v5", "full82": "cpw-swin-full82-v1"}


def choice():
    return selected.get() or "v5"


def label():
    return "实验 full82" if choice() == "full82" else "正式 v5"
