"""分析 —— 同一段對話裡解題,模型直接呼叫工具。

這一段刻意不拆成「計畫 / 執行 / 判讀」幾個節點:拆開後每個節點都是全新的模型呼叫,
只看得到程式拼出來的截斷摘要,實跑會忘了給行動、把 u_percent 讀反。
所以推理留在一段連續對話裡,graph 只管外圈(確認點、審核、撰寫)。

每一輪模型回來,這裡分類下一步。分類在節點裡做,不在路由函式裡 ——
路由拿到的是狀態副本,改了傳不回去。
"""
from __future__ import annotations

from domain.prompts import DOMAIN_BRIEF, TOOL_GUIDE, TOOL_SPECS
from orchestrator import record as rec
from orchestrator import roles, state as st
from orchestrator.nodes._ask import Context
from orchestrator.providers import STOP_LENGTH, STOP_REFUSAL

R_TRUNCATED = "回應被截斷(超過單回合生成上限),不是完成"
R_REFUSED = "供應商拒絕回應"
R_BROKEN_ARGS = "工具參數不是合法 JSON(通常是被截斷)"
R_NUDGE_LIMIT = "模型連續只講話、沒有呼叫工具也沒有交出結論"

NUDGE = (f"你剛才沒有呼叫任何工具,也沒有呼叫 {roles.FINISH}。"
         f"還要查就呼叫工具;候選收斂好了就呼叫 {roles.SUBMIT};"
         f"做完了就呼叫 {roles.FINISH},把結論寫在 summary 裡。")

TOOLS = [*TOOL_SPECS, roles.FINISH_TOOL, roles.SUBMIT_TOOL]
SKIPPED = "沒有執行:同一回合已經交出結論或候選。"


def make(ctx: Context):
    def analyze(state: st.State) -> dict:
        ctx.enter("analyst", state, round=int(state.get("tool_turns", 0)))
        ctx.cb.event("status", stage="analyzing", tool_turns=state.get("tool_turns", 0))

        history = list(state.get("history") or [])
        if not history:
            history = [{"role": "user", "content": opening(state)}]

        turn = ctx.provider.stream_turn(system_prompt(state), history, TOOLS,
                                        on_text=ctx.cb.on_text,
                                        on_thinking=ctx.cb.on_thinking)
        ctx._account(turn.usage)
        if not turn.ok:
            # 累到一半失敗的回合不得進入對話
            ctx.cb.event("error", message=turn.error or "")
            return {"history": history, "route": "incomplete",
                    "outcome": rec.INCOMPLETE, "reason": f"供應商呼叫失敗: {turn.error}"}

        if turn.thinking:
            ctx.writer.add(rec.THINKING, turn.thinking)
        if turn.text:
            ctx.writer.add(rec.ASSISTANT, turn.text)
            ctx.cb.event("assistant_done", text=turn.text)

        history.append({"role": "assistant", "text": turn.text,
                        "tool_calls": turn.tool_calls})
        return {"history": history, **_classify(ctx, turn, state, history)}

    return analyze


def system_prompt(state: st.State) -> str:
    """過去案例讀 CRAG 整理過的版本(方法、背景知識全文,範例改寫);CRAG 出錯退回、關閉、
    或舊的 checkpoint 沒有這份時,讀撈到的全文。
    「過去案例怎麼用」依 CRAG 的分流三選一,沒有分流時當成有可執行的方法。"""
    if state.get("cases_brief"):
        cases = ("過去案例(分析方法、背景知識是全文;解題範例是 CRAG 改寫的精簡版。參考做法,不要照抄結論):\n"
                 f"{st.brief_text(state)}")
    else:
        cases = f"過去案例(參考方法,不要照抄結論):\n{st.cases_text(state)}"
    rule = roles.ROUTE_RULES.get(state.get("rag_route") or st.ROUTE_METHOD,
                                 roles.ROUTE_RULES[st.ROUTE_METHOD])
    return "\n\n".join([DOMAIN_BRIEF, roles.ANALYZE, rule, TOOL_GUIDE, cases])


def opening(state: st.State) -> str:
    return "\n\n".join([
        f"使用者的問題:\n{state.get('question', '')}",
        f"這個對話先前做過的事:\n{st.prior_text(state)}",
    ])


def _classify(ctx: Context, turn, state: st.State, history: list[dict]) -> dict:
    """四種「沒有一般工具呼叫」的情況要分得開:截斷、拒絕、交結論/候選、只是過場文字。"""
    if turn.stop_reason == STOP_LENGTH:
        return _incomplete(R_TRUNCATED)
    if turn.stop_reason == STOP_REFUSAL:
        return _incomplete(R_REFUSED)
    if turn.has_broken_tool_call:
        return _incomplete(R_BROKEN_ARGS)

    by_name = {c.name: c for c in turn.tool_calls}
    if roles.FINISH in by_name:
        summary = str((by_name[roles.FINISH].arguments or {}).get("summary") or turn.text)
        if state.get("limit_hit"):
            summary += "\n\n(工具輪數到上限才停,不是分析自然做完。)"
        ctx.writer.add(rec.TOOL_CALL, {"summary": summary}, tool=roles.FINISH)
        _answer_all(history, turn.tool_calls, {roles.FINISH: "已送審核。"}, SKIPPED)
        return {"route": "review", "review_stage": st.REVIEW_CONCLUSION,
                "conclusion": summary, "nudges": 0}

    if roles.SUBMIT in by_name:
        args = by_name[roles.SUBMIT].arguments or {}
        candidates = [str(c) for c in args.get("candidates") or [] if str(c).strip()]
        ctx.writer.add(rec.TOOL_CALL, args, tool=roles.SUBMIT)
        _answer_all(history, turn.tool_calls, {roles.SUBMIT: "已送審核,通過後交給使用者確認。"},
                    SKIPPED)
        return {"route": "review", "review_stage": st.REVIEW_CANDIDATES,
                "candidates": candidates, "nudges": 0}

    if turn.tool_calls:
        if state.get("limit_hit"):
            # 上限到了還要查:不再執行,把目前的內容送審,並講明是跑到上限
            _answer_all(history, turn.tool_calls, {}, "工具輪數已達上限,這次沒有執行。")
            return {"route": "review", "review_stage": st.REVIEW_CONCLUSION,
                    "conclusion": (turn.text or "(沒有給出結論)")
                    + "\n\n(工具輪數到上限才停,不是分析自然做完。)"}
        return {"route": "tools"}

    # 沒有任何工具呼叫,也不是被截斷 —— 只是過場文字,不是完成
    nudges = int(state.get("nudges", 0))
    if nudges >= ctx.runtime.max_nudges:
        return _incomplete(R_NUDGE_LIMIT)
    ctx.cb.event("status", stage="nudge", nudges=nudges + 1)
    history.append({"role": "user", "content": NUDGE})
    return {"route": "analyze", "nudges": nudges + 1}


def _answer_all(history: list[dict], calls, answers: dict[str, str], default: str) -> None:
    """每個 tool_call 後面都要跟一則結果,否則下一次送出的請求格式不合法。
    這裡只負責「沒有真的執行」的那些:finish、submit,以及到上限後不執行的呼叫。"""
    results = [{"id": c.id,
                "content": answers.get(c.name, default)}
               for c in calls]
    history.append({"role": "tool", "results": results})


def _incomplete(reason: str) -> dict:
    return {"route": "incomplete", "outcome": rec.INCOMPLETE, "reason": reason}
