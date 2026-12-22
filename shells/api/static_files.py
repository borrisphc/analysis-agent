"""前端靜態檔:建置時已經預先壓好 .br / .gz(shells/web/compress-assets.mjs),這裡依瀏覽器的
Accept-Encoding 直接送壓好的檔。

不用 GZipMiddleware:它每個請求都重壓一次,在 Lambda 上每次都要花計費的 CPU 時間。
壓縮檔不存在、或瀏覽器兩種都不收,就照常送原檔。
"""
from __future__ import annotations

import os

from starlette.datastructures import Headers
from starlette.responses import FileResponse, Response
from starlette.staticfiles import StaticFiles
from starlette.types import Scope

# 依偏好順序:brotli 比 gzip 小,瀏覽器兩種都收就送 brotli
ENCODINGS = (("br", ".br"), ("gzip", ".gz"))


def accepted_encodings(header: str) -> set[str]:
    """Accept-Encoding 裡瀏覽器願意收的編碼。q=0 表示明確不收。"""
    out = set()
    for part in (header or "").split(","):
        name, _, params = part.strip().partition(";")
        q = params.strip()
        if q.startswith("q="):
            try:
                if float(q[2:]) == 0:
                    continue
            except ValueError:
                continue
        if name.strip():
            out.add(name.strip().lower())
    return out


class PrecompressedStaticFiles(StaticFiles):
    async def get_response(self, path: str, scope: Scope) -> Response:
        response = await super().get_response(path, scope)
        if not isinstance(response, FileResponse) or response.status_code != 200:
            return response
        accepted = accepted_encodings(Headers(scope=scope).get("accept-encoding", ""))
        for name, suffix in ENCODINGS:
            compressed = f"{response.path}{suffix}"
            if name in accepted and os.path.isfile(compressed):
                return FileResponse(compressed, media_type=response.media_type,
                                    headers={"Content-Encoding": name, "Vary": "Accept-Encoding"})
        response.headers["Vary"] = "Accept-Encoding"
        return response
