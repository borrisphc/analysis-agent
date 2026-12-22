"""L5 協定外殼 —— HTTP。前後端分離的後半。

這裡不持有畫面狀態。
每次請求把工作階段的狀態撈回來、做完存回去,所以它可以跑在
「來一個請求、做完就消失」的環境裡 —— 沒人用的時候不佔資源。

這一層只做三件事:翻譯 HTTP、管工作階段、把事件推出去。
"""
from __future__ import annotations

import os
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from contextlib import asynccontextmanager                         # noqa: E402

from fastapi import FastAPI                                        # noqa: E402
from fastapi.middleware.cors import CORSMiddleware                 # noqa: E402
from fastapi.responses import FileResponse                         # noqa: E402

from shells.api.deps import dataset                                # noqa: E402
from shells.api.static_files import PrecompressedStaticFiles     # noqa: E402
from shells.api.routes import (chat, knowledge, meta, provider,  # noqa: E402
                               records, report)

STATIC_DIR = Path(__file__).resolve().parent / "static"

@asynccontextmanager
async def lifespan(_: FastAPI):
    """在服務起來時就把預設那一組資料造好。

    放這裡而不是第一次請求時 —— 冷啟動的成本要落在初始化階段,
    不要落在第一個使用者的等待時間裡。換組之後的那一份等有人要才造,
    造一次 0.1 秒,不值得先猜。
    """
    dataset()
    threading.Thread(target=_warm_knowledge, daemon=True).start()
    yield


def _warm_knowledge() -> None:
    """知識庫的兩個模型在背景先載入、各跑一次。

    載入要好幾秒,放到第一次查詢才做的話,經過 devtunnels 或 API Gateway 會逾時(504)。
    放背景不擋服務啟動;模型沒抓也只是查詢時退回,不影響啟動。
    """
    from knowledge.embed import default_embedder
    from knowledge.rerank import default_reranker
    try:
        default_embedder().encode(["暖機"])
        reranker = default_reranker()
        if reranker is not None:
            reranker.score("暖機", ["暖機"])
    except Exception:   # noqa: BLE001 —— 暖機失敗不影響服務,查詢時會照常處理
        pass


app = FastAPI(title="可攜式分析 Agent", lifespan=lifespan,
              docs_url="/api/docs", openapi_url="/api/openapi.json")

# 開發時前端跑在 Vite 的 port 上,跟後端不同源。上線後同源,這裡就沒作用。
app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in
                   os.getenv("ALLOWED_ORIGINS",
                             "http://localhost:5173,http://127.0.0.1:5173").split(",")
                   if o.strip()],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

for router in (meta.router, provider.router, chat.router,
               records.router, report.router, knowledge.router):
    app.include_router(router, prefix="/api")


# 前端的靜態檔由容器建置時放進 static/。本機開發時不存在,交給 Vite。
if STATIC_DIR.is_dir():
    # js、css 有建置時預先壓好的 .br / .gz,依瀏覽器的 Accept-Encoding 直接送(shells/api/static_files.py)
    app.mount("/assets", PrecompressedStaticFiles(directory=STATIC_DIR / "assets"), name="assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    def spa(full_path: str) -> FileResponse:
        """單頁應用的退路:不是 /api 的路徑一律回 index.html。"""
        candidate = STATIC_DIR / full_path
        if full_path and candidate.is_file():
            return FileResponse(candidate)
        return FileResponse(STATIC_DIR / "index.html")
