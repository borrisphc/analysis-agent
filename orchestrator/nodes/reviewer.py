"""審核 —— 監視者。分析迴圈有兩個出口,各審一次:交給使用者確認的候選清單、最後的結論。

它看得到完整的分析過程(每一次工具呼叫與完整回傳)。只給它看報告文字的話,
報告裡一個假的「對照產線誤攔率 0」就會被放過去 —— 看不到證據,就不可能
判斷結論和證據有沒有矛盾。

它不補內容也不改寫:一旦審核者可以順手把缺的補一補,這道關卡就失效了。
沒過就把意見接進分析對話,讓分析者自己補。
"""
from __future__ import annotations

from domain.prompts import DOMAIN_BRIEF
from orchestrator import roles, state as st
from orchestrator.nodes._ask import Context

PURPOSE = "回報審核結果"
MAX_REVIEWS = 2      # 每個出口的退回上限。到了還沒過就照現況交付並附上意見,不無限來回


def make(ctx: Context):
    def reviewer(state: st.State) -> dict:
        stage = state.get("review_stage") or st.REVIEW_CONCLUSION
        ctx.enter("reviewer", state, review_stage=stage)
        reviews = int(state.get("reviews", 0))

        payload = ctx.ask_json("reviewing", "\n\n".join([DOMAIN_BRIEF, roles.REVIEWER]),
                               _material(state, stage), roles.REVIEWER_SCHEMA, PURPOSE)
        passed = bool(payload.get("pass"))
        comment = str(payload.get("comment") or "交代得不夠完整,請補上依據。")
        forced = not passed and reviews + 1 >= MAX_REVIEWS
        ctx.cb.event("review", stage=stage, passed=passed, forced=forced,
                     comment="" if passed else comment)

        if not passed and not forced:
            history = [*(state.get("history") or []),
                       {"role": "user", "content": f"審核沒有通過({_label(stage)}):\n{comment}"}]
            return {"route": "analyze", "history": history,
                    "review": comment, "reviews": reviews + 1}

        note = "" if passed else comment    # 被迫放行:意見照實交給使用者,不假裝通過
        if stage == st.REVIEW_CANDIDATES:
            return {"route": "deliver", "delivery_kind": st.PLAN_CONFIRM,
                    "delivery": _candidates_text(state, note),
                    "submitted": True, "review": note, "reviews": 0}

        kind = str(payload.get("delivery_kind") or st.REPORT)
        if kind not in (st.SHORT, st.REPORT):
            kind = st.REPORT
        return {"route": "write", "delivery_kind": kind, "review": note,
                "reviews": reviews + (0 if passed else 1)}

    return reviewer


def _material(state: st.State, stage: str) -> str:
    target = (_candidates_list(state) if stage == st.REVIEW_CANDIDATES
              else state.get("conclusion", ""))
    return "\n\n".join([
        f"使用者的問題:\n{state.get('question', '')}",
        f"過去案例(若有適用的分析方法,照它的「審核要檢查」逐項檢查):\n{st.cases_text(state)}",
        f"完整分析過程:\n{st.transcript_text(state)}",
        f"這次要審的是「{_label(stage)}」:\n{target}",
    ])


def _label(stage: str) -> str:
    return "候選清單" if stage == st.REVIEW_CANDIDATES else "結論"


def _candidates_list(state: st.State) -> str:
    return "\n".join(f"- {c}" for c in state.get("candidates") or []) or "(空的)"


def _candidates_text(state: st.State, note: str) -> str:
    parts = ["候選:", _candidates_list(state)]
    if note:
        parts += ["", f"審核還有意見,沒有完全通過:{note}"]
    parts += ["", roles.CONFIRM_ASK]
    return "\n".join(parts)
