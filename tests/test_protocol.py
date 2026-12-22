"""驗證第二層 — 協定層。

以真正的 MCP client 起 server、握手、列工具、逐一呼叫。
這證明 MCP 接得起來,但驅動者是這支腳本不是 LLM,沒有任何推論發生。
"""
import asyncio
import json
import sys
from pathlib import Path

import pytest

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from domain.synth import BAD, GOOD_A, GOOD_B

ROOT = Path(__file__).resolve().parent.parent
SERVER = ROOT / "shells" / "mcp_server.py"
EXPECTED_TOOLS = {"load_dataset", "filter_dataset", "describe_columns",
                  "compare_groups", "evaluate_threshold", "time_profile"}


async def _drive():
    params = StdioServerParameters(command=sys.executable, args=[str(SERVER)], cwd=str(ROOT))
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools = {t.name: t for t in (await session.list_tools()).tools}

            async def call(name, **kw):
                res = await session.call_tool(name, kw)
                return json.loads(res.content[0].text)

            root = await call("load_dataset")
            good = await call("load_dataset", lines=[GOOD_A])
            bad = await call("load_dataset", lines=[BAD])
            out = {
                "tools": tools,
                "load_dataset": root,
                "filter_dataset": await call("filter_dataset", handle=root["handle"],
                                             column="sensor_K3", op=">", value=0.0),
                "describe_columns": await call("describe_columns", handle=root["handle"],
                                               columns=["sensor_K3", "sensor_K5"]),
                "compare_groups": await call("compare_groups", handle_good=good["handle"],
                                             handle_bad=bad["handle"], top_n=10),
                "evaluate_threshold": await call("evaluate_threshold", handle=root["handle"],
                                                 column="sensor_K3", direction="upper",
                                                 thresholds=[10.0, 40.0]),
                "time_profile": await call("time_profile", handle=root["handle"],
                                           column="sensor_K3", n_segments=10,
                                           lines=[BAD, GOOD_A, GOOD_B]),
                "bad_call": await call("filter_dataset", handle="ds999",
                                       column="nope", op="~", value=1.0),
            }
            return out


@pytest.fixture(scope="module")
def session_result():
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())
    return asyncio.run(asyncio.wait_for(_drive(), timeout=180))


def test_握手成功且六個工具都註冊(session_result):
    assert set(session_result["tools"]) == EXPECTED_TOOLS


def test_每個工具都有說明文字與參數schema(session_result):
    for name, tool in session_result["tools"].items():
        assert tool.description and len(tool.description) > 20, name
        assert tool.input_schema["type"] == "object", name


def test_六個工具都回得出結果(session_result):
    for name in EXPECTED_TOOLS:
        assert name in session_result, f"{name} 沒有被呼叫到"
        assert "error" not in session_result[name], f"{name}: {session_result[name]}"


def test_壞參數回可讀錯誤而不是協定層炸掉(session_result):
    bad = session_result["bad_call"]
    assert "error" in bad and "hint" in bad


def test_經協定回傳的內容仍塞得進一則訊息(session_result):
    for name in EXPECTED_TOOLS:
        blob = json.dumps(session_result.get(name, {}), ensure_ascii=False)
        assert len(blob) < 20_000, f"{name} 經協定後過大"


# ── §4 L5 硬證據:一組工具、多個外殼 ──────────────────────────────
#
# 「協定外殼與互動外殼驅動同一組工具,相同輸入的運算結果必須一致」
# 這是整個架構主張唯一的硬證據。定義一樣不算數,結果一樣才算。

CALLS = [
    ("load_dataset", {}),
    ("load_dataset", {"lines": [BAD]}),
    ("describe_columns", {"handle": "ds001", "columns": ["sensor_K3", "sensor_K5"]}),
    ("compare_groups", {"handle_good": "ds002", "handle_bad": "ds003", "top_n": 90}),
    ("evaluate_threshold", {"handle": "ds001", "column": "sensor_K3",
                            "direction": "upper", "thresholds": [30.0, 40.0]}),
    ("time_profile", {"handle": "ds001", "column": "sensor_K3",
                      "n_segments": 10, "lines": [BAD, GOOD_A, GOOD_B]}),
    ("filter_dataset", {"handle": "ds001", "column": "sensor_K3", "op": ">", "value": 35.0}),
]


async def _drive_calls():
    params = StdioServerParameters(command=sys.executable, args=[str(SERVER)], cwd=str(ROOT))
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            out = []
            # 先建立兩條對照線的識別碼,讓兩邊的 handle 編號對得上
            for lines in ([GOOD_A], [GOOD_B]):
                await session.call_tool("load_dataset", {"lines": lines})
            for name, args in CALLS:
                res = await session.call_tool(name, args)
                out.append(json.loads(res.content[0].text))
            return out


@pytest.fixture(scope="module")
def via_protocol():
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())
    return asyncio.run(asyncio.wait_for(_drive_calls(), timeout=300))


@pytest.fixture(scope="module")
def via_orchestrator():
    from tools.interface import Analysis
    api = Analysis()
    for lines in ([GOOD_A], [GOOD_B]):
        api.load_dataset(lines=lines)
    return [getattr(api, name)(**args) for name, args in CALLS]


def test_兩個外殼相同輸入的運算結果必須一致(via_protocol, via_orchestrator):
    """一邊走 MCP 協定由外部宿主驅動,一邊由本框架的 L4 直接呼叫。
    同一份 tools/interface.py,結果必須逐欄相同。"""
    assert len(via_protocol) == len(via_orchestrator) == len(CALLS)
    for (name, args), a, b in zip(CALLS, via_protocol, via_orchestrator):
        assert "error" not in a, f"{name} 經協定失敗: {a}"
        assert "error" not in b, f"{name} 直接呼叫失敗: {b}"
        assert json.dumps(a, sort_keys=True, ensure_ascii=False) == \
               json.dumps(b, sort_keys=True, ensure_ascii=False), \
               f"{name} 兩邊結果不一致"
