# 製程異常根因分析 Agent

[![tests](https://github.com/borrisphc/analysis-agent/actions/workflows/tests.yml/badge.svg)](https://github.com/borrisphc/analysis-agent/actions/workflows/tests.yml)

[線上 Demo](https://rjdkvckicopuzm2dfhvnweqroi0qytvp.lambda-url.us-east-1.on.aws/)｜[Docker Hub](https://hub.docker.com/r/borris/analysis-agent)｜[English](README.en.md)

**資料科學建立檢查，Agent 執行，R&D 決定是否採納。**

![主頁：左側為 Agent 執行過程，右側為分析報告](assets/home.png)

使用技術：LangGraph、RAG（FAISS、Cross-Encoder）、FastAPI、React、Docker、AWS Lambda。資料皆為模擬資料。

## 專案目標

**從 120 項量測參數找出客戶退貨的成因，訂出卡控標準，並評估全廠良率損失。**

退貨品都通過出廠檢驗，且無法追溯到逐件量測紀錄，因此以問題產線與好產線比較。

| 步驟 | 執行 | 內容 |
|---|---|---|
| 1. 比較產線 | Agent | 問題產線分別與兩條好產線比較 |
| 2. 排除雜訊與方向翻轉 | Agent | 排除自身波動過大、兩次比較方向相反的參數 |
| 3. 評估良率損失與時間趨勢 | Agent | 候選經使用者確認後，評估全廠良率損失與時間趨勢 |
| 4. 決定是否採納 | R&D | 判斷物理機制是否成立、良率損失是否可接受 |

## 評估結果

**以已知答案測試 27 次，答對 26 次（96%）。**

| 檢索方法 | 拿到正確的文件 | 答對率 |
|---|---|---|
| Naive RAG | 56%（15/27） | 89%（24/27） |
| Rerank RAG | 78%（21/27） | 85%（23/27） |
| **CRAG** | **100%（27/27）** | **96%（26/27）** |

- **測試方式**：兩組模擬資料共 9 題，每題 3 次；Agent 使用 grok-4.20-0309-reasoning，由另一個模型盲評（LLM-as-a-judge）。
- **Reviewer**：導入後答對率由 81% 提升至 96%。81% 為推算值：27 次中有 5 次，第一次提交的候選不含正解，計為答錯（22/27）。

[完整評估報告](eval_reports/final_seeds_01_06.md)

## 架構與流程

**以「找根因」為例：Reviewer 退回一次候選，使用者確認後才評估門檻。**

```mermaid
sequenceDiagram
    participant R as Retriever
    participant C as CRAG
    participant A as Analyst
    participant T as Tools
    participant V as Reviewer
    participant W as Writer
    actor U as 使用者
    U->>R: 提問
    R->>C: 檢索知識
    C->>A: 交付知識
    A->>T: 呼叫工具
    T-->>A: 回傳數據
    A->>V: 提交候選
    V--xA: 退回候選
    A->>V: 提交候選
    V->>U: 接受候選
    Note over U: 等待確認
    U->>A: 回覆
    A->>T: 呼叫工具
    T-->>A: 回傳數據
    A->>V: 提交結論
    V->>W: 接受結論
    W->>U: 交付答案
```

| 設計 | 作用 | 程式 |
|---|---|---|
| Tool calling | 統計由工具計算，判斷依資料科學訂定的規則 | `tools/interface.py` |
| RAG | 檢索知識庫，將對應的分析方法交給 Analyst | `knowledge/index.py`、`orchestrator/nodes/crag.py` |
| Reviewer | 對照工具回傳，檢查 Analyst 的候選與結論 | `orchestrator/nodes/reviewer.py` |
| Guardrails | 由程式檢查，候選經使用者確認後才執行門檻評估 | `orchestrator/nodes/tools.py` |
| Human-in-the-loop | 由使用者確認方向，補上物理機制等資料以外的知識 | `orchestrator/graph.py` |
| 無伺服器部署 | 執行狀態由瀏覽器保存，閒置零成本 | `orchestrator/checkpoint.py` |

## 檔案結構

依賴方向：`domain ← compute ← tools ← orchestrator ← shells`

| 位置 | 職責 | 主要檔案 |
|---|---|---|
| `domain/` | 領域知識：量測參數、檢驗規則、模擬資料、prompt | `synth.py`、`prompts.py` |
| `compute/` | 統計計算 | `compare.py` |
| `tools/` | Agent 呼叫的 6 個分析工具 | `interface.py` |
| `orchestrator/` | LangGraph 流程與各節點 | `graph.py`、`nodes/` |
| `knowledge/` | 知識庫、向量索引、檢索 | `index.py` |
| `analysis/` | 標準解與模擬資料驗收 | `reference.py` |
| `shells/` | FastAPI 後端、React 前端、MCP 伺服器 | `api/main.py`、`web/src/App.tsx` |
| `scripts/` | 評估、知識庫建置、模型下載 | `eval_agent.py` |
| `tests/` | 自動測試 | `test_orchestrator.py` |
| `demo_records/` | 評估的完整執行紀錄，供網站重播 | `replays.json` |
| `eval_reports/` | 評估報告 | `final_seeds_01_06.md` |
| `deploy/` | Docker image 建置 | `api/Dockerfile` |

## 執行方式

### Docker

```
docker run --rm --memory=6g -p 8099:8080 borris/analysis-agent:latest
```

開啟 <http://localhost:8099>。重播不需要 API 金鑰；即時分析在「設定」輸入金鑰。

### 原始碼

需要 Python 3.12、Node 22.18 以上。

```
python -m pip install -r requirements-dev.txt -c constraints.txt
python -m scripts.fetch_model
npm --prefix shells/web ci
npm --prefix shells/web run build
python -m uvicorn shells.api.main:app --port 8000
```

### 測試

```
python -m pytest -q
```
