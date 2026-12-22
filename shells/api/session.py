"""L5 HTTP 外殼 —— 工作階段的狀態長什麼樣,以及怎麼在請求裡往返。

這一層沒有存放區。伺服器不記得任何事:狀態跟著請求進來、跟著回應出去,
由瀏覽器保管。理由是無狀態環境(例如 Lambda)兩次請求可能落在不同行程,
行程記憶體裡的東西活不過一次請求。

狀態有四塊:
  * seed        —— 這個分頁在看哪一組模擬資料。不在白名單裡就退回預設
  * oplog       —— 產生過識別碼的操作。資料由固定 seed 產生,照著重跑一次
                   就會得到同樣的識別碼,所以不必存遮罩,存「怎麼做的」就好
  * agent_state —— 圖的工作記憶快照。題目做完了只剩對話記憶;題目還沒做完
                   (候選清單在等使用者確認)就連整段分析對話一起帶著
  * record 與累計值 —— 逐字紀錄全文原樣往返,加上開始時間、問題數、token 用量

**不含金鑰。** 金鑰只在單次請求的 header 裡活著。

送上來的東西一律當外部輸入看待:只收得懂的鍵、砍掉超長的內容。
"""
from __future__ import annotations

from domain.seeds import coerce as coerce_seed

# 只有這兩個工具會產生新的識別碼。其餘四個純讀,不必記進 oplog。
HANDLE_MAKERS = ("load_dataset", "filter_dataset")

MAX_OPLOG = 200            # 防呆:操作紀錄不該無限長
MAX_RECORD_CHARS = 400_000


def clean_seed(raw) -> int:
    """種子是使用者送上來的,不認得就用預設那一組。"""
    return coerce_seed(raw)


def clean_oplog(raw: list[dict] | None) -> list[dict]:
    """只收得懂的東西。oplog 是使用者送上來的,不能照單全收。"""
    out: list[dict] = []
    for step in (raw or [])[:MAX_OPLOG]:
        if isinstance(step, dict) and step.get("tool") in HANDLE_MAKERS:
            out.append({k: v for k, v in step.items()})
    return out

