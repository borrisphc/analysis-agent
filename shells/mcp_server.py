"""L5 協定外殼 — 直接接 L3,繞過 L4。

驅動者是對方的宿主(Claude Code),本檔不跑 agent 迴圈,不需要任何金鑰。
工具說明文字全部向 L1 取,本檔不知道領域是什麼。
"""
from __future__ import annotations
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from mcp.server import MCPServer                              # noqa: E402

from domain.prompts import SYSTEM_INSTRUCTION, TOOL_SPECS     # noqa: E402
from tools.interface import Analysis                          # noqa: E402

server = MCPServer("portable-analysis-agent", instructions=SYSTEM_INSTRUCTION)
_DESC = {s["name"]: s["description"] for s in TOOL_SPECS}
_analysis: Analysis | None = None


def _api() -> Analysis:
    global _analysis
    if _analysis is None:
        _analysis = Analysis()
    return _analysis


@server.tool(name="load_dataset", description=_DESC["load_dataset"])
def load_dataset(lines: list[str] | None = None) -> dict:
    return _api().load_dataset(lines=lines)


@server.tool(name="filter_dataset", description=_DESC["filter_dataset"])
def filter_dataset(handle: str, column: str, op: str, value: float) -> dict:
    return _api().filter_dataset(handle=handle, column=column, op=op, value=value)


@server.tool(name="describe_columns", description=_DESC["describe_columns"])
def describe_columns(handle: str, columns: list[str] | None = None,
                     limit: int = 30) -> dict:
    return _api().describe_columns(handle=handle, columns=columns, limit=limit)


@server.tool(name="compare_groups", description=_DESC["compare_groups"])
def compare_groups(handle_good: str, handle_bad: str, top_n: int = 90) -> dict:
    return _api().compare_groups(handle_good=handle_good, handle_bad=handle_bad,
                                 top_n=top_n)


@server.tool(name="evaluate_threshold", description=_DESC["evaluate_threshold"])
def evaluate_threshold(handle: str, column: str, direction: str,
                       thresholds: list[float],
                       lines: list[str] | None = None) -> dict:
    return _api().evaluate_threshold(handle=handle, column=column, direction=direction,
                                     thresholds=thresholds, lines=lines)


@server.tool(name="time_profile", description=_DESC["time_profile"])
def time_profile(handle: str, column: str, n_segments: int = 10,
                 baseline: str = "plant",
                 lines: list[str] | None = None) -> dict:
    return _api().time_profile(handle=handle, column=column, n_segments=n_segments,
                               baseline=baseline, lines=lines)


@server.prompt(name="analysis_discipline",
               description="這個領域的系統指令")
def analysis_discipline() -> str:
    return SYSTEM_INSTRUCTION


if __name__ == "__main__":
    server.run()
