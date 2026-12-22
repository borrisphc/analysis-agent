"""執行工具 —— 程式,不是模型。模型只提出請求,真正執行的是這裡。

工具回傳完整接回對話,不截斷:真訊號在其中一次比較可能排到第 19,
只留前幾千字會剛好把它切掉,模型就無從確認它兩次同向。

兩條守門在這裡,不靠模型自己記得:
  * 確認點:這一題呼叫過 compare_groups、候選還沒交給使用者確認,就不執行
    evaluate_threshold —— 先比較、再評門檻,代表是在挑參數,挑出來的東西
    要先給使用者看。直接評門檻(參數是使用者指定的)不擋。
  * 工具輪數上限:到了就不再執行,告訴模型交出目前的結論。
handle 不含指定產線時回錯誤、不回 0,那一條在 tools/interface.py。
"""
from __future__ import annotations

from orchestrator import record as rec
from orchestrator import roles, state as st
from orchestrator.nodes._ask import Context

HANDLE_MAKERS = ("load_dataset", "filter_dataset")

GUARD_ERROR = {
    "error": "還沒提交候選清單,不能評門檻",
    "hint": (f"這一題已經比較過,要評門檻前先呼叫 {roles.SUBMIT} 把候選交給使用者確認,"
             "確認後再評門檻。"),
}
LIMIT_NOTICE = (f"工具輪數已達上限,這次沒有執行。請根據目前的結果呼叫 {roles.FINISH},"
                "並在結論裡講明還有哪些沒查。")


def make(ctx: Context):
    def tools(state: st.State) -> dict:
        turns = int(state.get("tool_turns", 0))
        ctx.enter("tools", state, round=turns + 1)
        history = list(state.get("history") or [])
        calls = history[-1].get("tool_calls") or []

        if turns >= ctx.runtime.max_tool_turns:
            history.append({"role": "tool", "results": [
                {"id": c.id, "content": LIMIT_NOTICE} for c in calls]})
            return {"history": history, "limit_hit": True, "route": "analyze"}

        compared = bool(state.get("compared"))
        cleared = bool(state.get("submitted") or state.get("confirmed"))
        oplog = list(state.get("oplog") or [])
        results = []
        for call in calls:
            name, args = call.name, call.arguments or {}
            ctx.writer.add(rec.TOOL_CALL, args, tool=name)
            ctx.cb.event("tool_call", name=name, arguments=args)

            if name == "evaluate_threshold" and compared and not cleared:
                payload = GUARD_ERROR
            else:
                payload = _run(ctx, name, args)

            ctx.writer.add(rec.TOOL_RESULT, payload, tool=name)
            ctx.cb.event("tool_result", name=name, payload=payload)

            ok = not (isinstance(payload, dict) and "error" in payload)
            if name == "compare_groups" and ok:
                compared = True
            if name in HANDLE_MAKERS and ok:
                # 識別碼由固定 seed 產生,照這串操作重跑就重建得回來
                oplog.append({"tool": name, **args})
            results.append({"id": call.id, "content": rec._as_json(payload)})

        history.append({"role": "tool", "results": results})
        return {"history": history, "oplog": oplog, "compared": compared,
                "tool_turns": turns + 1, "nudges": 0, "route": "analyze"}

    return tools


def _run(ctx: Context, name: str, args: dict):
    """清單外的名稱、參數對不上,都回一則模型讀得懂的錯誤,不讓整次執行掛掉。"""
    try:
        return ctx.execute(name, args)
    except AttributeError:
        return {"error": f"沒有這個工具: {name}", "hint": "只能呼叫工具清單上的名稱"}
    except TypeError as exc:
        return {"error": f"參數對不上: {exc}", "hint": "照工具的參數格式重新呼叫"}
