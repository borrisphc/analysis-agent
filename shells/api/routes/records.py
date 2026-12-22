"""範例的逐字紀錄:列出、讀取、下載。

只服務進 image 的那些(唯讀)。使用者自己跑出來的紀錄不經過這裡 ——
伺服器不保管狀態,那份紀錄在跑完時就交給瀏覽器了,由它自己顯示與下載。

後端用 record.parse() 解好再給,前端不寫 markdown 解析器。
"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel

from orchestrator import record as rec
from shells.api.deps import DEMO_RECORDS_DIR

router = APIRouter(prefix="/records")

DEMO = "demo"


def _demo_files() -> dict[str, str]:
    """名稱是相對於 demo_records/ 的路徑。評估的紀錄依「組/題目/資料組」放在子資料夾,
    例如 C/hitl_main/s01.md;一般的範例直接放最上層。"""
    if not DEMO_RECORDS_DIR.is_dir():
        return {}
    return {p.relative_to(DEMO_RECORDS_DIR).as_posix(): p.read_text(encoding="utf-8")
            for p in sorted(DEMO_RECORDS_DIR.rglob("*.md"))}


def _resolve(record_id: str) -> tuple[str, str]:
    """record_id 形如 'demo:檔名'。回 (名稱, 內容)。"""
    source, _, name = record_id.partition(":")
    if not name:
        raise HTTPException(status_code=400,
                            detail="識別碼格式是 demo:名稱,例如 demo:analysis_x.md")
    if source != DEMO:
        raise HTTPException(status_code=400,
                            detail=f"不認得的來源: {source!r}。這裡只有範例紀錄。")
    text = _demo_files().get(name)
    if text is None:
        raise HTTPException(status_code=404, detail=f"找不到紀錄 {record_id}")
    return name, text


@router.get("")
def list_records() -> dict:
    return {"records": [
        {"id": f"{DEMO}:{name}", "name": name, "source": DEMO,
         "label": "範例", "meta": rec.parse(text).meta}
        for name, text in _demo_files().items()]}


class RawRecord(BaseModel):
    text: str
    name: str = ""


@router.post("/parse")
def parse_record(body: RawRecord) -> dict:
    """把一份 markdown 解成一則一則。

    給瀏覽器自己保管的那些紀錄用 —— 它有內容但沒有解析器。
    格式的 render 與 parse 只有 orchestrator/record.py 這一份實作,
    不能為了前端再寫一套 TypeScript 版,那兩份一定會飄移。

    這個端點不存任何東西:進來一段文字,出去一份結構。
    """
    parsed = rec.parse(body.text or "")
    return {
        "id": f"local:{body.name}", "name": body.name, "source": "session",
        "meta": parsed.meta,
        "entries": [{"index": e.index, "kind": e.kind, "text": e.text, "tool": e.tool}
                    for e in parsed.entries],
    }


REPLAYS_NAME = "replays.json"
ANNOTATIONS_NAME = "annotations.json"


def _annotations() -> dict:
    """demo_records/annotations.json:評估判為答錯的紀錄才有,{紀錄路徑: {reason, notes}}。
    沒有對照表或格式不對就回空,不讓重播掛掉。"""
    import json
    try:
        items = json.loads((DEMO_RECORDS_DIR / ANNOTATIONS_NAME).read_text(encoding="utf-8")).get("items", {})
        return items if isinstance(items, dict) else {}
    except (OSError, ValueError, AttributeError):
        return {}


def _notes(name: str) -> list[dict]:
    """這份紀錄的紅字註解。每則 {after, text}:播到第 after 則之後出現。"""
    try:
        return [{"after": int(n["after"]), "text": str(n["text"])} for n in _annotations().get(name, {}).get("notes", [])]
    except (KeyError, TypeError, ValueError, AttributeError):
        return []


@router.get("/replays")
def list_replays() -> dict:
    """哪一組資料的哪一題,有錄好的重播紀錄。

    對照表 demo_records/replays.json 是人手寫的:{"items": [{"seed", "key", "file", "group"?}]}。
    group 是評估的組別(A/B/C),同一題三組各一份;沒寫就是一般的重播,回空字串。
    round 是第幾輪(同一題同一組跑了好幾次時用),沒寫回 0。
    correct 是那一次評估的判分(Correctness;幻覺題看 Hallucination),由 scripts/export_performance.py 寫入;沒有回 None。
    reason 是答錯的錯因標籤(annotations.json);答對或沒有標籤回 None。
    key 對到畫面「提問建議」裡的題目;seed 讓重播按鈕只在同一組資料出現 ——
    別組資料的答案不一樣,拿來播會跟答案卡對不上。檔案不存在的就不列,不讓按鈕按了才 404。
    """
    import json
    path = DEMO_RECORDS_DIR / REPLAYS_NAME
    try:
        items = json.loads(path.read_text(encoding="utf-8")).get("items", [])
    except (OSError, ValueError):
        return {"replays": []}
    files = _demo_files()
    notes = _annotations()
    return {"replays": [
        {"seed": int(it["seed"]), "key": str(it["key"]), "id": f"{DEMO}:{it['file']}",
         "group": str(it.get("group") or ""), "round": int(it.get("round") or 0),
         "correct": it["correct"] if isinstance(it.get("correct"), bool) else None,
         "reason": (notes.get(it["file"]) or {}).get("reason") if it.get("correct") is False else None}
        for it in items
        if isinstance(it, dict) and {"seed", "key", "file"} <= set(it) and it["file"] in files]}


# 名稱裡可能有「/」(子資料夾),路徑參數要用 path;下載那條要寫在前面,不然會被讀取那條吃掉
@router.get("/{record_id:path}/download", response_class=PlainTextResponse)
def download_record(record_id: str) -> PlainTextResponse:
    name, text = _resolve(record_id)
    return PlainTextResponse(
        text, media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{name.replace("/", "_")}"'})


@router.get("/{record_id:path}")
def read_record(record_id: str) -> dict:
    name, text = _resolve(record_id)
    parsed = rec.parse(text)
    return {
        "id": record_id, "name": name, "source": DEMO, "meta": parsed.meta,
        "entries": [{"index": e.index, "kind": e.kind, "text": e.text, "tool": e.tool}
                    for e in parsed.entries],
        "notes": _notes(name),
    }
