"""撰寫 —— 把審核通過的結論寫給使用者看。兩種形式由審核決定:簡單的問題一句話回完,
不要為了「看起來專業」把查一個數字寫成一份報告。

收尾(寫進逐字紀錄、送事件、標記怎麼結束)不在這裡,在 graph.py 的 Runner。
"""
from __future__ import annotations

from domain.prompts import DOMAIN_BRIEF
from orchestrator import roles, state as st
from orchestrator.nodes._ask import Context


def make(ctx: Context):
    def write(state: st.State) -> dict:
        ctx.enter("writer", state)
        kind = state.get("delivery_kind") or st.REPORT
        role = roles.WRITER_SHORT if kind == st.SHORT else roles.WRITER_REPORT

        parts = [f"使用者的問題:\n{state.get('question', '')}",
                 f"分析者交出的結論:\n{state.get('conclusion', '')}"]
        if kind == st.REPORT:
            # 分析方法可能指定了報告格式(例如分析報告頁那三大段),撰寫要看得到它
            parts.append("過去案例(若有適用的分析方法且寫了報告格式,照它寫):\n"
                         f"{st.cases_text(state)}")
            parts.append(f"完整分析過程(數字以這裡為準):\n{st.transcript_text(state)}")
        if state.get("review"):
            parts.append(f"審核還沒被滿足的地方,要在文中誠實說明:\n{state['review']}")

        text = ctx.ask_text("writing", "\n\n".join([DOMAIN_BRIEF, role]), "\n\n".join(parts))
        return {"delivery": text}

    return write

