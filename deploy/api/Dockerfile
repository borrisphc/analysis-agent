# HTTP 外殼的容器 image。build context 是專案根目錄:
#   docker build -f deploy/api/Dockerfile -t analysis-agent .
#
# 前端在第一階段建好,第二階段只留產物 —— image 裡沒有 node、沒有 node_modules。
# 同一個 image 既能本機 docker run,也能當 Lambda 的容器函式:
# Lambda Web Adapter 是一個 extension,本機跑的時候它不會被啟動,不影響。

# ── 第一階段:建前端 ────────────────────────────────────────────
FROM node:20-slim AS web

WORKDIR /src/shells/web
COPY shells/web/package.json shells/web/package-lock.json ./
RUN npm ci
COPY shells/web/ ./
# vite 的 outDir 指到 ../api/static,所以產物會落在 /src/shells/api/static
RUN npm run build


# ── 第二階段:Python 執行環境 ──────────────────────────────────
FROM python:3.12-slim

# Lambda Web Adapter:讓 uvicorn 原封不動跑在 Lambda 上。
# 只有 Lambda 會啟動它,本機 docker run 時它是死的。
COPY --from=public.ecr.aws/awsguru/aws-lambda-adapter:1.0.1 /lambda-adapter /opt/extensions/lambda-adapter

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=8080 \
    AWS_LWA_PORT=8080 \
    AWS_LWA_READINESS_CHECK_PATH=/api/health \
    AWS_LWA_INVOKE_MODE=response_stream

WORKDIR /app

COPY requirements.txt requirements-api.txt constraints.txt ./
RUN pip install --no-cache-dir -r requirements-api.txt -c constraints.txt

# L1–L4 與 HTTP 外殼。只複製要用到的,不要整包倒進去。
COPY domain/ domain/
COPY compute/ compute/
COPY tools/ tools/
COPY orchestrator/ orchestrator/
# knowledge/ 含 base/:入庫的報告、分析方法與索引整包帶進 image
COPY knowledge/ knowledge/

# 知識庫的向量模型。在建置時抓進 image,執行期只讀本地檔(local_files_only),
# 所以上線後不連外也能檢索,而且模型版本跟 image 綁在一起。
COPY scripts/fetch_model.py scripts/
RUN python -m scripts.fetch_model
# 標準解與預算好的 20 份報告。報告頁讀的就是這些檔案,執行期不重算。
COPY analysis/ analysis/
COPY shells/__init__.py shells/
COPY shells/api/ shells/api/

# 歷程重播的範例。要更新就往 demo_records/ 丟新的 .md,不用改程式。
COPY demo_records/ demo_records/

# 前端產物。放進 shells/api/static/,main.py 偵測到就自己掛上去。
COPY --from=web /src/shells/api/static/ shells/api/static/

EXPOSE 8080

# 一個 worker 就好:共用的那份資料在行程記憶體裡,多開 worker 等於多造幾份。
CMD ["python", "-m", "uvicorn", "shells.api.main:app", \
     "--host", "0.0.0.0", "--port", "8080", "--workers", "1"]
