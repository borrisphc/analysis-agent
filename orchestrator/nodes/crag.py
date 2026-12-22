"""檢索與 CRAG —— 每一題開始時查一次 RAG 知識庫,再由 LLM 檢查撈到的東西。

retriever:程式節點。向量檢索 → Rerank → 依類別取名額(knowledge/index.py),
交出去的放 cases,名額外的候選放 extra。

crag:LLM 節點。CRAG 只做兩件事:
  1. 補撈:除了撈到的文件全文,再給 LLM 一份方法清單 —— 知識庫裡所有分析方法的
     「標題、適用、不適用」三行。向量檢索撈不到的方法(例如最該讀的那份方法 Rerank 分數
     剛好輸給別份),LLM 看清單就選得到。補撈由程式做:
       - 清單裡選到、但沒撈到的方法,程式取全文補進來;
       - LLM 判斷不夠時,再加上名額外排名較後的候選。
     有補任何文件,就連同原本的文件再判斷一次。補撈最多一次。
  2. Refinement:把有用的解題範例改寫成精簡版給 analyst —— 保留做法與判斷依據,
     刪掉只屬於那組資料的內容;做法相同的範例合併成一份。analyst 每一輪呼叫工具都要再讀
     一次過去案例,範例是字數的大宗,壓縮一次,後面每一輪都省。分析方法與背景知識本來就短,
     給全文 —— 步驟被摘掉一半,analyst 就照不了。範例沒有改寫的,給全文。

review、write 讀的是有用的那幾份全文:它們是安全網,改寫漏掉或改歪的細節要看得到。
分流由程式依有用文件的類別決定,不讓 LLM 自己填:分流錯了會整題帶偏,
規則寫在程式裡才看得見、測得到。

HITL 回覆後是從 awaiting 回到分析,不會再經過這兩個節點 —— 同一題只檢索、判斷一次。
reviewer 退回也是回 analyze,不回 CRAG。
"""
from __future__ import annotations

from orchestrator import record as rec
from orchestrator import roles
from orchestrator import state as st
from orchestrator.nodes._ask import Context, NodeError

EXTRA_K = 3          # 往下撈時,名額外的候選最多拿幾份(scripts/eval_retrieval 用同一個數)
PURPOSE = "回報檢索結果的判斷與範例改寫"


def make_retrieve(ctx: Context):
    def retrieve(state: st.State) -> dict:
        ctx.enter("retriever", state)
        found = ctx.retrieve(state.get("question", "")) or {}
        hits = list(found.get("hits") or [])
        items = [c.get("source", "") for c in hits]
        ctx.cb.event("cases", items=items)
        ctx.writer.add(rec.CASES, {"items": items})
        return {"cases": hits, "extra": list(found.get("extra") or [])}

    return retrieve


def make(ctx: Context):
    def crag(state: st.State) -> dict:
        ctx.enter("crag", state)
        question = state.get("question", "")
        retrieved = list(state.get("cases") or [])
        docs = list(retrieved)
        log: dict = {"rounds": [], "methods": [], "added": [], "route": "",
                     "rewrites": [], "unrewritten": [],
                     "chars_before": _chars(retrieved), "chars_after": 0, "fallback": ""}
        if not ctx.runtime.crag:
            return _fallback(ctx, log, retrieved, "CRAG 已關閉")
        catalog = _catalog(ctx)
        try:
            verdict = _judge(ctx, question, docs, catalog) if docs or catalog else None
            if verdict is not None:
                log["rounds"].append(_summary(docs, verdict))
                log["methods"] = [catalog[i]["source"] for i in verdict["methods"]]
            picked = [catalog[i] for i in verdict["methods"]] if verdict else []
            enough = bool(verdict and verdict["enough"])
            more = _more(docs, picked, [] if enough else list(state.get("extra") or []), log)
            if more:
                docs = docs + more
                verdict = _judge(ctx, question, docs, None)
                log["rounds"].append(_summary(docs, verdict))
        except NodeError as exc:
            # CRAG 掛了不讓整題掛掉:退回沒有 CRAG 的做法
            return _fallback(ctx, log, retrieved, str(exc))

        relevant = [docs[i] for i in (verdict["relevant"] if verdict else [])]
        brief, rewrites, unrewritten = _brief(docs, verdict)
        route = _route(relevant)
        log.update(route=route, rewrites=rewrites, unrewritten=unrewritten,
                   chars_after=len(st.brief_text({"cases_brief": brief})) if brief else 0)
        _report(ctx, log)
        return {"cases": relevant, "extra": [], "cases_brief": brief,
                "rag_route": route, "crag": log}

    return crag


# ── 判斷 ──────────────────────────────────────────────────────────────

def _catalog(ctx: Context) -> list[dict]:
    """方法清單。拿不到就當沒有清單,CRAG 照樣只看撈到的文件。"""
    try:
        return [m for m in (ctx.methods() or []) if isinstance(m, dict) and m.get("source")]
    except Exception:   # noqa: BLE001 —— 清單壞了不讓整題掛掉
        return []


def _judge(ctx: Context, question: str, docs: list[dict], catalog: list[dict] | None) -> dict:
    """問 LLM 一次。回 {"enough", "relevant": [文件位置], "missing", "methods": [清單位置],
    "examples": [{"docs": [文件位置], "text"}]}。catalog 是 None 就不附方法清單(補撈之後的第二次判斷)。
    改寫只認「判為有用、而且是解題範例」的文件;一個都對不上、或內容是空的,整筆不算。"""
    listing = "\n\n".join(
        f"[D{i + 1}][{st.KIND_LABELS.get(d.get('kind', ''), '參考資料')}] {d.get('source', '')}\n"
        f"{d.get('text', '')}" for i, d in enumerate(docs)) or "(沒有撈到文件)"
    parts = [f"使用者的問題:\n{question}", f"撈到的文件:\n{listing}"]
    if catalog:
        parts.append("方法清單(只有標題、適用、不適用三行):\n" + "\n\n".join(
            f"[M{i + 1}] {m['source']}\n{m.get('applies') or '適用:(沒有寫)'}\n"
            f"{m.get('not_applies') or '不適用:(沒有寫)'}" for i, m in enumerate(catalog)))
    payload = ctx.ask_json("grading", roles.CRAG, "\n\n".join(parts), roles.CRAG_SCHEMA, PURPOSE)
    pos = {f"D{i + 1}": i for i in range(len(docs))}
    relevant = sorted({pos[str(x).strip()] for x in payload.get("relevant") or []
                       if str(x).strip() in pos})
    mpos = {f"M{i + 1}": i for i in range(len(catalog or []))}
    methods = sorted({mpos[str(x).strip()] for x in payload.get("methods") or []
                      if str(x).strip() in mpos})
    useful = {i for i in relevant if docs[i].get("kind") == "example"}
    examples = []
    for item in payload.get("examples") or []:
        if not isinstance(item, dict):
            continue
        text = str(item.get("text") or "").strip()
        own = sorted({pos[str(x).strip()] for x in item.get("docs") or []
                      if str(x).strip() in pos and pos[str(x).strip()] in useful})
        if text and own:
            examples.append({"docs": own, "text": text})
    return {"enough": bool(payload.get("enough")), "relevant": relevant, "methods": methods,
            "missing": str(payload.get("missing") or ""), "examples": examples}


def _more(docs: list[dict], picked: list[dict], extra: list[dict], log: dict) -> list[dict]:
    """補撈:方法清單選到、但沒撈到的方法(全文);不夠時再加名額外的候選前 EXTRA_K 份。
    已經有的不重複。"""
    have = {_key(d) for d in docs}
    more: list[dict] = []
    for via, items in (("method", picked), ("extra", extra[:EXTRA_K])):
        for d in items:
            if _key(d) not in have:
                more.append({"source": d.get("source", ""), "text": d.get("text", ""),
                             "entry_id": d.get("entry_id", ""), "kind": d.get("kind", ""),
                             "via": via})
                have.add(_key(d))
    log["added"] = [{"source": d["source"], "via": d["via"]} for d in more]
    return more


def _brief(docs: list[dict], verdict: dict | None) -> tuple[list[dict], list[dict], list[str]]:
    """有用的文件 → 交給 analyst 的過去案例,照 relevant 的順序。
    分析方法、背景知識給全文;有改寫的範例給改寫(合併的只出現一次,帶著所有標題);
    沒有改寫的範例給全文。回 (過去案例, 改寫紀錄, 沒有改寫的範例標題)。"""
    if verdict is None:
        return [], [], []
    owner: dict[int, int] = {}            # 範例位置 → 第幾筆改寫(同一份只認第一筆)
    for n, ex in enumerate(verdict["examples"]):
        for i in ex["docs"]:
            owner.setdefault(i, n)
    brief: list[dict] = []
    rewrites: list[dict] = []
    unrewritten: list[str] = []
    done: set[int] = set()
    for i in verdict["relevant"]:
        doc = docs[i]
        n = owner.get(i)
        if doc.get("kind") != "example" or n is None:
            if doc.get("kind") == "example":
                unrewritten.append(doc.get("source", ""))
            brief.append({"kind": doc.get("kind", ""), "sources": [doc.get("source", "")],
                          "text": doc.get("text", ""), "form": "全文"})
            continue
        if n in done:
            continue
        done.add(n)
        own = [j for j in verdict["examples"][n]["docs"] if owner.get(j) == n]
        sources = [docs[j].get("source", "") for j in own]
        text = verdict["examples"][n]["text"]
        brief.append({"kind": "example", "sources": sources, "text": text, "form": "改寫"})
        rewrites.append({"sources": sources, "before": sum(len(docs[j].get("text", "")) for j in own),
                         "after": len(text), "text": text})
    return brief, rewrites, unrewritten


def _route(relevant: list[dict]) -> str:
    kinds = {d.get("kind", "") for d in relevant}
    if kinds & {"method", "example"}:
        return st.ROUTE_METHOD
    if "background" in kinds:
        return st.ROUTE_BACKGROUND
    return st.ROUTE_NONE


def _fallback(ctx: Context, log: dict, retrieved: list[dict], reason: str) -> dict:
    """沒有 CRAG 的做法:撈到的全文都交給 analyst、分流 method。CRAG 出錯或關閉時用。"""
    log.update(fallback=reason, route=st.ROUTE_METHOD, chars_after=log["chars_before"])
    _report(ctx, log)
    return {"cases": retrieved, "extra": [], "cases_brief": [],
            "rag_route": st.ROUTE_METHOD, "crag": log}


# ── 紀錄 ──────────────────────────────────────────────────────────────

def _summary(docs: list[dict], verdict: dict) -> dict:
    return {"docs": [d.get("source", "") for d in docs],
            "relevant": [docs[i].get("source", "") for i in verdict["relevant"]],
            "enough": verdict["enough"], "missing": verdict["missing"]}


def _report(ctx: Context, log: dict) -> None:
    ctx.cb.event("crag", **log)
    ctx.writer.add(rec.CRAG, log)


def _key(doc: dict) -> str:
    return doc.get("entry_id") or doc.get("source", "")


def _chars(docs: list[dict]) -> int:
    return sum(len(d.get("text", "")) for d in docs)
