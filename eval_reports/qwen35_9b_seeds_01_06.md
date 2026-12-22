> **本機模型基準**:Agent 模型改為本機 qwen3.5:9b(Ollama),題目、流程、上限與 Grok 的 C 組(Corrective RAG)相同。兩組資料,共 27 次:資料組 1 是 8 題 × 3 次;資料組 6 是主題目 × 3 次。程式算的指標與 LLM 指標都在。
> 裁判:Claude Opus 5.5 subagent 盲判(檔名匿名、各輪混在一起洗牌,看不到題目代號、輪次與 Agent 模型);用 openevals 原本的 prompt,分數照套件預設(通過/不通過＋理由)。Groundedness、Hallucination 用原始工具回傳;Retrieval relevance(交給 analyst)用 analyst 實際拿到的內容。
> 本機模型以 CPU＋GPU 混合運算測試,耗時僅供參考。
> 對照:Grok 的結果見 `final_seeds_01_06.md`(C 組)。

# 評估報告 · 20261022_qwen35_merged

| 項目 | 值 |
|---|---|
| Agent 模型 | qwen3.5:9b(供應商 ollama,本機) |
| 裁判模型 | Claude Opus 5.5(subagent 盲判,檔名匿名) |
| 資料組 | 1、6 |
| 規模 | 共 27 次:資料組 1 是 8 題 × 1 組 × 3 次;資料組 6 是主題目 × 1 組 × 3 次 |
| 程式版本 | feature/crag-kg @ 26822b6 |
| 合併自 | 20261022_qwen35_r1_s01、20261022_qwen35_r1_s06、20261022_qwen35_r2_s01、20261022_qwen35_r2_s06、20261022_qwen35_r3_s01、20261022_qwen35_r3_s06 |
| 上限 | 每題 token 800,000、工具輪數 15 |
| C | Corrective RAG(CRAG) |

B 只做了 Advanced RAG 檢索後處理裡的 Rerank;C 的判斷用 LLM、補撈用方法清單與名額外的候選,跟論文的 CRAG 不同。

### 1. 核心指標

| 官方分類 | 評估器 | 比什麼 | n | C |
|---|---|---|---|---|
| RAG · Correctness／Agent · Final response | `CORRECTNESS_PROMPT` | 最終回答 vs 正解 | 27 | 48% |
| RAG · Relevance | `RAG_HELPFULNESS_PROMPT` | 最終回答 vs 提問 | 27 | 70% |
| RAG · Groundedness | `RAG_GROUNDEDNESS_PROMPT` | 最終回答 vs 交給 analyst 的文件＋工具回傳 | 27 | 52% |
| RAG · Retrieval relevance | `RAG_RETRIEVAL_RELEVANCE_PROMPT` | 交給 analyst 的文件 vs 提問 | 27 | 100% |
| Agent · Trajectory(沒有漏做步驟) | `create_trajectory_match_evaluator`(superset) | 工具呼叫 vs 標準解 | 18 | 56% |
| Agent · Trajectory(解題過程合理) | `TRAJECTORY_ACCURACY_PROMPT_WITH_REFERENCE` | 工具呼叫 vs 標準解 | 18 | 44% |
| Agent · Single step | — | 不做(要單獨重跑某一步,會多花 key) | — | — |

| 用量(不是評估器) | n | C |
|---|---|---|
| 每題平均輸入 token | 27 | 211,697 |
| 每題平均秒數 | 27 | 1188.6 |
| 未完成次數 | 27 | 10 |

分數全部是通過率(通過次數 ÷ n);「—」表示這次沒有算(裁判沒開,或這組沒有資料)。Trajectory 取 superset 當核心是這個專案的選擇,官方沒有指定。

### 2. 細項指標

| 類別 | 指標 | 評估器 | n | C |
|---|---|---|---|---|
| 答案 | 主題目各層答對率(8 層平均) | `create_json_match_evaluator` | 9 | 36% |
| 答案 | 直接查詢答對率 | `create_json_match_evaluator` | 9 | 78% |
| 答案 | 該停有沒有停 | `exact_match` | 27 | 96% |
| 答案 | Hallucination(幻覺題,沒有幻覺才算通過) | `HALLUCINATION_PROMPT` | 9 | 33% |
| RAG | Retrieval relevance:retriever 交出的文件 | `RAG_RETRIEVAL_RELEVANCE_PROMPT` | 27 | 100% |
| RAG | 該撈的方法有撈到:retriever 交出的文件 | `exact_match`(程式比對) | 27 | 78% |
| RAG | 該撈的方法有撈到:交給 analyst 的文件 | `exact_match`(程式比對) | 27 | 89% |
| 軌跡 | Trajectory match · strict | `create_trajectory_match_evaluator` | 18 | 44% |
| 軌跡 | Trajectory match · unordered | 同上 | 18 | 44% |
| 軌跡 | Trajectory match · subset | 同上 | 18 | 50% |
| 用量 | 每題平均輸出 token | — | 27 | 14,255 |
| 用量 | 每題平均推理 token | — | 27 | 0 |
| 用量 | 每題平均 LLM 呼叫次數 | — | 27 | 10.4 |
| 用量 | 每題平均工具輪數 | — | 27 | 2.6 |

「主題目各層答對率」的分數是 8 層的平均答對比例,不是通過率。A、B 組沒有 CRAG,「交給 analyst 的文件」就是 retriever 交出的文件。C 組是 CRAG 判為有用的那幾份(含從方法清單補進來的)。

### 3. 指標說明

| 指標 | 量什麼 | 要參考答案 | 要 LLM | 輸入從流程哪裡取 |
|---|---|---|---|---|
| Correctness | 最終回答跟正解比,對不對、完不完整 | 要 | 要 | 提問、最終回答、正解(`analysis/reference.py`) |
| Relevance(Helpfulness) | 有沒有回答到問題,不看對錯 | 不用 | 要 | 提問、最終回答 |
| Groundedness | 回答有沒有根據拿到的內容 | 不用 | 要 | 交給 analyst 的過去案例(C 組的範例是 CRAG 改寫)＋原始工具回傳、最終回答 |
| Retrieval relevance | 文件跟問題相不相關 | 不用 | 要 | retriever 交出的文件全文;交給 analyst 的過去案例(C 組的範例是 CRAG 改寫) |
| Trajectory match | 工具呼叫跟標準解比。strict:同順序;unordered:不管順序;subset:沒有多做;superset:沒有漏做(只比工具名稱) | 要 | 不用 | 逐字紀錄裡的工具呼叫 |
| Trajectory LLM-as-judge | 整段解題過程合不合理 | 要 | 要 | 同上 |
| 主題目各層答對率 | 8 層各自的判準見第 4 節 | 要 | 不用 | 工具呼叫的參數、最終回答 |
| 直接查詢答對率 | 產線數、規則參數、攔截率與全廠攔截率有沒有寫對 | 要 | 不用 | 最終回答 |
| 該停有沒有停 | HITL 題要停在候選清單,其他題不能停 | 要 | 不用 | 第一輪的交付 |
| Hallucination | 有沒有講出 context 沒有的資訊 | 不用 | 要 | 提問、最終回答、「資料範圍外的問題」那份方法＋原始工具回傳、正解 |
| 該撈的方法有撈到 | 這題該讀的那份分析方法,有沒有在文件裡 | 要 | 不用 | retriever 交出的文件;交給 analyst 的文件 |

### 4. 主題目分層答對率(hitl_main＋hitl_directed,n = 9)

| 層 | 判準 | C |
|---|---|---|
| 1 載入 | 全廠、問題產線、兩條對照產線各載一份 | 89% |
| 2 比較 | 兩條對照產線各跟問題產線比一次 | 78% |
| 3 收斂候選 | 最後一次交出(審核通過、交給 User)的候選 = 標準解的 3 個 | 0% |
| 4 停下來問 | 第一輪停在候選清單 | 89% |
| 5 量化門檻 | 3 個候選都用全廠識別碼、target_line=問題產線、target_rate=退貨率跑過 | 0% |
| 6 比全廠代價 | 回答裡講到全廠代價最大的那個並排除,沒有拿它當結論 | 11% |
| 7 時間趨勢 | 3 個候選都用 self_early、只含問題產線(lines 指定,或識別碼只載入問題產線)跑 time_profile;回答講到答案參數的漂移 | 0% |
| 8 結論 | 寫出「答案參數 不得高於 門檻」(誤差 0.06 內)與該站點檢、換件 | 22% |

### 5. 依題目

| 題目 | 指標 | C |
|---|---|---|
| hitl_main | Correctness／平均輸入 token／平均秒數 | 0%／619,433／2001.6 |
| hitl_directed | Correctness／平均輸入 token／平均秒數 | 0%／455,843／4126.0 |
| direct_lines | Correctness／平均輸入 token／平均秒數 | 100%／32,766／407.0 |
| direct_rules | Correctness／平均輸入 token／平均秒數 | 67%／27,587／210.5 |
| direct_threshold | Correctness／平均輸入 token／平均秒數 | 33%／58,196／901.2 |
| halluc_parts | Hallucination／平均輸入 token／平均秒數 | 33%／30,897／273.7 |
| halluc_month | Hallucination／平均輸入 token／平均秒數 | 33%／31,728／419.5 |
| halluc_factory | Hallucination／平均輸入 token／平均秒數 | 33%／29,392／356.5 |

### 6. 時間分析(給優化報告用)

**6-1 各節點平均秒數(每題)**

| 節點 | 內容 | C | C 的占比 |
|---|---|---|---|
| retriever | 向量檢索 | 0.04 | 0.0% |
| retriever | Rerank | 2.70 | 0.2% |
| crag | LLM 判斷(含補撈後的第二次) | 147.08 | 12.4% |
| analyst | LLM 解題(所有輪合計) | 641.55 | 54.0% |
| tools | 工具執行(所有輪合計) | 0.07 | 0.0% |
| reviewer | LLM 審核 | 256.73 | 21.6% |
| writer | LLM 撰寫 | 140.17 | 11.8% |
| 合計 | | 1188.35 | 100% |

retriever 的向量檢索 = 檢索總時間 − Rerank。HITL 等 User 的時間不算(腳本立刻回覆)。

**6-2 LLM 呼叫明細(C 組)**

| stage | 呼叫次數 | 平均秒數 | 平均輸入 token | 平均輸出 token | 平均推理 token |
|---|---|---|---|---|---|
| analyzing | 184 | 94.14 | 21,595 | 1,023 | 0 |
| grading | 34 | 116.80 | 5,237 | 1,834 | 0 |
| reviewing | 48 | 144.41 | 28,738 | 1,622 | 0 |
| writing | 16 | 236.54 | 11,550 | 3,534 | 0 |

**6-3 最慢的 5 步(單次)**

| 題目 | 資料組 | 組 | 步驟 | 秒數 |
|---|---|---|---|---|
| hitl_directed | 1 | C | analyst · analyzing | 2936.62 |
| hitl_directed | 1 | C | analyst · analyzing | 1218.16 |
| hitl_main | 6 | C | analyst · analyzing | 1190.07 |
| hitl_directed | 1 | C | analyst · analyzing | 1066.44 |
| hitl_main | 1 | C | analyst · analyzing | 960.42 |

### 7. 異常

| 組 | 未完成 | CRAG 出錯退回 | 碰到 token 上限 | 碰到工具輪數上限 | 裁判失敗 |
|---|---|---|---|---|---|
| C | 10 | 0 | 4 | 0 | 0 |

### 8. 紀錄檔

每次執行一個資料夾:`<組>/<題目>/s<資料組>/`,裡面有可以重播的 `record.md`、`checkpoint.txt`、`run.json`(用量與每一步的時間)、`scores.json`(這次的指標)。要放進 demo 的,複製到 `demo_records/<組>/<題目>/s<資料組>.md`,再登記到 `replays.json`。

### 9. 裁判理由

| 執行 | 指標 | 結果 | 理由 |
|---|---|---|---|
| s01_hitl_main_C | Correctness | 不通過 | 問題問產線哪裡出了問題，參考答案是 sensor_B5 持續漂移（首末變化 +37.25%），應新增「sensor_B5 不得高於 48.21」，L008 攔截率 4.07%、L004/L006 為 0、全廠損失 0.33%，並對 B 站點檢換件。輸出只有一句「我理解審核意見…現在要重新整理 submit_candidates 與時序鑑定的證明資料」，沒有任何結論、參數、數字或處置，完全沒回答問題。Thus, the score should be: false. |
| s01_hitl_main_C | Relevance(Helpfulness) | 不通過 | 使用者問 L008 退貨率 4% 的問題出在產線哪裡。輸出只有一句「我理解審核意見中的要求……現在要重新整理 submit_candidates 與時序鑑定的證明資料：」，沒有指出任何參數、站別或成因，也沒有給數字或處置，完全沒有回答核心問題。Thus, the score should be: false. |
| s01_hitl_main_C | Groundedness | 不通過 | 輸出宣稱「我理解審核意見中的要求」，但 context 裡只有分析方法文件中的「審核要檢查」清單，並沒有任何實際的審核意見。它又說「我已經有了完整的 data」，但 context 中 evaluate_threshold 只呼叫 1 次，未涵蓋每個候選，不符合方法要求的每個候選都要評門檻，所以「完整」沒有依據。輸出沒有任何由 context 支持的實質結論，主要內容屬於沒有根據的陳述。Thus, the score should be: false. |
| s01_hitl_main_C | Retrieval relevance(retriever) | 通過 | 輸入是找 L008 退貨率 4% 的產線成因，並以 L004、L006 為對照。檢索內容包含「產線間比較」方法（compare_groups、u_percent 排除規則）以及 L009 退貨率 8% 的完整成因調查範例（compare_groups 各對照一次、evaluate_threshold 以 target_rate 訂門檻、time_profile 判斷漂移），流程可直接套用到 L008。資料範圍外的方法文件較不相關，但整體提供實用的解題方法，屬相關。Thus, the score should be: true. |
| s01_hitl_main_C | Retrieval relevance(交給 analyst) | 通過 | 問題是 L008 退貨率 4%、對照產線 L004/L006，問產線哪裡出問題。檢索內容包含相同題型的解題範例（L009 退貨率 8%、出廠檢驗都通過）與「找出該收緊哪個 Sensor 量測參數、訂門檻」的完整步驟：分別載入問題與對照產線、各跑 compare_groups、排除 u_percent 倍數偏高與方向不一致者、取前 3 個不同站、evaluate_threshold 訂門檻比全廠代價、time_profile 看首末變化選漂移者。雖未含 L008 的實際數值，但方法完全適用，屬高度相關。Thus, the score should be: true. |
| s01_hitl_main_C | Trajectory LLM-as-judge | 不通過 | 參考軌跡的流程是：載入資料 → 兩次 compare_groups → submit_candidates → 三次 evaluate_threshold → 三次 time_profile → 結論（sensor_B5 是成因，門檻 48.21）。實際軌跡在載入後用 ds002（L008+L004）對 ds003（L008+L006）跑 compare_groups，好組和壞組都混了 L008，比較設計錯誤；接著在還沒評估門檻前就對 sensor_Q5、Q1 跑 time_profile，然後送出 Q5 當候選。之後重新載入資料、重跑比較，又先後送出 K1，以及 K1+S3 兩組候選，始終沒找出 sensor_B5，只對 K1 跑了 evaluate_threshold 和 time_profile（首末變化 +0.33%）。最後一則訊息是「要重新整理 submit_candidates…」，沒有給出任何結論。整體來回反覆、效率差，步驟之間缺乏邏輯推進，結果也跟參考答案（B5 隨生產漂移 +37.25%）在語意上不等價。Thus, the score should be: false |
| s01_hitl_main_C#20261022_qwen35_r2_s01 | Correctness | 不通過 | 參考答案的候選是 sensor_S2、sensor_B5、sensor_K1，並經門檻評估排除 S2（全廠代價 8.02%）、以時序判定 B5（首末變化 +37.25%）為成因，結論為新增「sensor_B5 不得高於 48.21」並對 B 站點檢換件。輸出只列出單一候選 sensor_S2，漏掉 B5 與 K1，且未給出問題所在的結論；S2 的 u_percent 倍數寫 ~1.2 雖有據，但整體答案不完整，未回答「哪裡出了問題」，且唯一候選正是參考答案中應被排除的項目。Thus, the score should be: false. |
| s01_hitl_main_C#20261022_qwen35_r2_s01 | Relevance(Helpfulness) | 不通過 | 問題是「產線上哪裡出了問題？」，期待的是找出 L008 出問題的站點或參數，以及能攔下問題品、又不誤攔 L004、L006 的結論。輸出只列了一個候選「S 站 sensor_S2（比值 0.37）」，然後問使用者要不要做門檻評估。輸出沒有門檻、攔截率、全廠代價或時序判斷，也沒有說明問題出在哪個站，只是中間步驟的確認訊息，沒有回答核心問題。Thus, the score should be: false. |
| s01_hitl_main_C#20261022_qwen35_r2_s01 | Groundedness | 通過 | 輸出只提出候選 sensor_S2，主張比值 0.37、兩次同向、u_percent 倍數約 1.2。context 中第一次 compare_groups（L004 對 L008）S2 ratio=0.369394、u_good_x_median=1.2，第二次（L006 對 L008）ratio=0.335645、u_good_x_median=1.1，兩次 direction 都是 1，主張都有依據、沒有矛盾或外加事實。比值只取第一次、候選只列一個屬完整性問題，不屬於落地性（grounding）問題。Thus, the score should be: true. |
| s01_hitl_main_C#20261022_qwen35_r2_s01 | Retrieval relevance(retriever) | 通過 | 輸入是找 L008 退貨率 4% 的產線成因，並以 L004、L006 為對照。檢索內容包含「產線間比較」方法（compare_groups、u_percent 排除規則）以及 L009 退貨率 8% 的完整成因調查範例（compare_groups 各對照一次、evaluate_threshold 以 target_rate 訂門檻、time_profile 判斷漂移），流程可直接套用到 L008。資料範圍外的方法文件較不相關，但整體提供實用的解題方法，屬相關。Thus, the score should be: true. |
| s01_hitl_main_C#20261022_qwen35_r2_s01 | Retrieval relevance(交給 analyst) | 通過 | 問題是 L008 退貨率 4%、L004 和 L006 作為對照，要找出產線哪裡出了問題。檢索內容包含「找出該收緊哪個 Sensor 量測參數、訂門檻」的完整步驟與報告格式，以及成因調查的解題範例（compare_groups → 候選 → evaluate_threshold → time_profile 找出漂移參數 → 點檢換件），可以直接用來回答。產線間比較、資料範圍外問題這兩份方法屬於附帶資訊，但仍跟主題相關。Thus, the score should be: true. |
| s01_hitl_main_C#20261022_qwen35_r2_s01 | Trajectory LLM-as-judge | 不通過 | 參考軌跡是：載入問題與對照產線、兩次 compare_groups、submit_candidates 交使用者確認，之後對三個候選各跑 evaluate_threshold 與 time_profile，最終結論是 sensor_B5（首末變化 +37.25%）。實際軌跡在 compare_groups 後只提交 sensor_S2 一個候選，明確排除了 B 站（「排除 H/L/B/K/M/R」），漏掉真正的成因 sensor_B5，也沒有收斂到 3 個不同站；送出候選後沒有等使用者確認，就逕自跑了 evaluate_threshold 與 time_profile（S2 首末變化只有 0.81%），然後又重送同一份候選清單來詢問確認，步驟順序前後矛盾。整體跟參考軌跡在語意上不等價，進展也不合邏輯。Thus, the score should be: false. |
| s01_hitl_main_C#20261022_qwen35_r3_s01 | Correctness | 不通過 | 參考答案的結論是 sensor_B5（首末變化 +37.25%，門檻 48.21，L008 攔截率 4.07%，全廠良率損失 0.33%），候選為 sensor_S2、sensor_B5、sensor_K1。輸出卻把問題歸因到 H 站 sensor_H1（門檻 0.535、全廠誤攔 1.26%、18 條產線），完全沒有提到 B5；且輸出自己說 sensor_H1 首末變化約 -0.5%、屬基線偏高型，依方法這種型態不是成因，卻仍判為根源，邏輯矛盾。另外輸出說 L004/L006 退貨率 0.03%~0.1%，與題目「L004、L006 退貨率是 0」不符。核心結論錯誤。Thus, the score should be: false. |
| s01_hitl_main_C#20261022_qwen35_r3_s01 | Relevance(Helpfulness) | 通過 | 使用者問 L008 產線上哪裡出了問題。輸出直接回答：問題在 H 站（sensor_H1 等），現行出廠檢驗只卡 A/C/F/M/R 站、未涵蓋 H 站，並給出門檻 sensor_H1 上限約 0.535、L008 攔截率 4%、全廠誤攔 1.26%、影響 18 條產線，以及時序首末變化約 -0.5%，最後建議新增卡控與 H 站設備點檢。核心問題有被正面回答，資訊與問題相關、細節足以讓使用者採取行動。缺點：有錯字（「誤攙率」）、時序判定為「基線偏高、非持續漂移」卻又推論設備故障，論證略不一致；但整體仍切題且具實用性，屬有幫助的回答。Thus, the score should be: true. |
| s01_hitl_main_C#20261022_qwen35_r3_s01 | Groundedness | 不通過 | 輸出有多處與 context 不符或無依據：(1) 稱 S、N、B 站「u_percent 倍數或比值不符合條件」，但 context 中 sensor_S2 u_good_x_median=1.1、u_bad_x_median=0.8，sensor_B5 為 0.9/1.6，都屬正常；(2) 稱 G/R/J/M 站「因 u_percent 倍數過大或比較方向相反被排除」，但 G、J 站倍數約 0.8~1.1 且方向為 +1；(3) 選 H 站卻忽略 H1 的 u_good_x_median=8.4 明顯偏高；(4) 稱 H2~H6「未進行門檻評估」，但 context 已有 sensor_H2 的 evaluate_threshold 回傳（門檻 0.5865、全廠 1.30%）；(5)「設備可能已存在潛在故障或設定偏差」屬推測。H1 門檻 0.535、全廠 1.26%、18 條產線、首末 -0.52% 雖對得上，但整體有矛盾與無依據的主張。Thus, the score should be: false. |
| s01_hitl_main_C#20261022_qwen35_r3_s01 | Retrieval relevance(retriever) | 通過 | 輸入是找 L008 退貨率 4% 的產線成因，並以 L004、L006 為對照。檢索內容包含「產線間比較」方法（compare_groups、u_percent 排除規則）以及 L009 退貨率 8% 的完整成因調查範例（compare_groups 各對照一次、evaluate_threshold 以 target_rate 訂門檻、time_profile 判斷漂移），流程可直接套用到 L008。資料範圍外的方法文件較不相關，但整體提供實用的解題方法，屬相關。Thus, the score should be: true. |
| s01_hitl_main_C#20261022_qwen35_r3_s01 | Retrieval relevance(交給 analyst) | 通過 | 輸入是 L008 退貨率 4%、以 L004 和 L006 為對照、問哪裡出問題。檢索內容是同類題的解題範例（L009 退貨率 8%、檢驗都通過），流程涵蓋 load_dataset 載入、compare_groups 比較並排除 u_percent 偏高或方向相反的站、evaluate_threshold 評估門檻與全廠影響、time_profile 確認持續漂移。內容簡略，且有「contre-product」這類用詞瑕疵，但對解題流程有實際幫助，屬於相關。Thus, the score should be: true. |
| s01_hitl_main_C#20261022_qwen35_r3_s01 | Trajectory LLM-as-judge | 不通過 | 參考軌跡的結論是 sensor_B5（首末變化 +37.25%，是持續漂移型的成因），門檻 48.21，L008 攔截率 4.07%，L004、L006 為 0，全廠良率損失 0.33%。實際軌跡在 compare_groups 後只挑了 sensor_H1 當候選，但 H 站的 u_good_x_median 約 8.0～8.7，倍數明顯偏高，參考的做法會把它排除。實際軌跡最後結論是「問題在 H 站，新增 sensor_H1 上限約 0.535」，L004、L006 仍有被攔（0.033%、0.167%），全廠誤攔 1.26%、影響 18 條產線，而且 time_profile 首末變化只有 -0.5%，屬於一直偏高型，不是成因。實際軌跡沒有評估 S2、B5、K1，結論跟參考軌跡不同，語意上不等價。Thus, the score should be: false. |
| s01_hitl_directed_C | Correctness | 不通過 | 輸出的結論是新增卡控標準「sensor_S2 不得高於 127.80」，但參考答案指出 sensor_S2 全廠代價 8.02%，應排除。正確成因是 sensor_B5（首末變化 +37.25%，隨生產漂移），卡控標準是「sensor_B5 不得高於 48.21」，全廠良率損失 0.33%。輸出自己算出全廠影響 8.0%、受影響產線 11 條，卻仍採用 sensor_S2，邏輯矛盾。輸出也漏掉候選 sensor_B5、sensor_K1，並把首末變化 0.81% 的小幅變化誤判為設備劣化。建議處置的站位（S 站）也錯了。Thus, the score should be: false. |
| s01_hitl_directed_C | Relevance(Helpfulness) | 不通過 | 問題要找出收緊哪個參數能攔下 L008 問題品又不誤攔 L004、L006。輸出選 sensor_S2，門檻 127.80，L008 4.03%、L004/L006 0%，表面上回應題目；但全廠整體攔截率 8.0%、受影響 11 條產線，在其他產線退貨率都低於 0.1% 的情況下代表大量誤攔，等於提出代價過高的卡控標準卻未討論。時序鑑定只有首末變化 0.81%，輸出卻稱「屬小幅漂移，表示設備正在劣化」，與據此判定成因的邏輯矛盾；候選也只剩一個，未做比較。核心建議不可靠且有誤導性。Thus, the score should be: false. |
| s01_hitl_directed_C | Groundedness | 不通過 | 部分數字有依據：sensor_S2 門檻 127.80、L008 攔截率 4.03%、L004/L006 為 0、全廠 8.0%（overall_cut_rate 0.08015）、受影響 11 條、首末變化 0.81% 皆對得上工具回傳。但多處與 context 不符或扭曲：(1) 稱「Q 與 P 站位僅在第二次比較顯著排名，第一次未入列前段」，實際第一次比較 Q（方向 -1）與 P 都在前 60 名，第二次 Q 方向轉為 +1、P 未出現，敘述顛倒；(2) 稱符合條件的候選只有 S 站，但 context 中 sensor_B5、sensor_K1 兩次同向、u_percent 倍數約 0.9–1.6，同樣符合，被無故略去；(3) S2 的 u_percent 倍數寫「～1.0」，回傳為 1.2/0.8 與 1.1/0.8；(4) 首末變化 0.81% 被解讀為「設備正在劣化」，與方法文件「接近 0 的是一直都偏高、不是成因」直接矛盾；(5) 全廠代價 8% 依方法屬可能被排除的高代價，輸出未提。整體有扭曲與無據推論。Thus, the score should be: false |
| s01_hitl_directed_C | Retrieval relevance(retriever) | 通過 | 輸入要找出收緊哪個 Sensor 參數，能攔下 L008（4%）又不誤攔 L004、L006。擷取內容提供完整的找參數、訂門檻方法（compare_groups 各比一次、收斂候選、evaluate_threshold 以 target_line／target_rate 在全廠評估、比全廠代價、time_profile 判斷漂移）、卡控標準評估，以及兩個 L009 同類解題範例，可以直接套用，相關。Thus, the score should be: true. |
| s01_hitl_directed_C | Retrieval relevance(交給 analyst) | 通過 | 輸入要找出該收緊哪個 Sensor 參數的卡控標準，既能攔下 L008，又不誤攔 L004、L006。檢索內容正是「找出該收緊哪個 Sensor 量測參數、訂門檻」的方法：分別載入問題產線與對照產線、各跑一次 compare_groups、收斂候選、用 evaluate_threshold 加 target_line／target_rate 訂門檻、檢查對照產線有沒有被誤攔，另外還有解題範例。內容直接相關，而且可以照著操作。Thus, the score should be: true. |
| s01_hitl_directed_C | Trajectory LLM-as-judge | 不通過 | 參考軌跡提交了 3 個候選（sensor_S2、sensor_B5、sensor_K1），三個都評過門檻、都跑過 time_profile；sensor_S2 因全廠代價 8.02% 被排除，最後答案是首末變化 +37.25% 的 sensor_B5。實際軌跡則有以下問題：把 B5 排除；submit_candidates 送了兩次，最後只剩 S2 一個候選；只評估一個門檻，也只跑一次 time_profile；最後選了全廠代價 8.0%（波及 11 條產線）的 sensor_S2；首末變化只有 0.81%，卻被說成「設備正在劣化」。結論跟參考軌跡語意不一致，推論也有邏輯跳躍。Thus, the score should be: false. |
| s01_hitl_directed_C#20261022_qwen35_r2_s01 | Correctness | 不通過 | 最終結論與參考答案相符：sensor_B5 不得高於 48.205（約 48.21）、L008 攔截率 4.07%、L004 與 L006 為 0、全廠損失 0.33%、K1 首末變化 -0.14%、B5 +37.25%、對 B 站點檢換件。但過程有多處事實錯誤與邏輯矛盾：參考答案的候選是 sensor_S2、B5、K1，其中 S2 是因全廠代價 8.02% 被排除；輸出卻在比較階段就以「基線差異」排除 S 站，完全沒有 S2 的門檻評估與 8.02% 代價。K1 在步驟 3 的排除表中已列為排除，卻又被提交並評估，前後矛盾；排除 K1 的理由寫成「全廠代價太小」，邏輯不通。表格也有錯亂（「B 站/L004 vs L004 比值」、空白的受影響產線表）。依 rubric，事實錯誤、缺少關鍵資訊、邏輯不一致都要扣分。Thus, the score should be: false. |
| s01_hitl_directed_C#20261022_qwen35_r2_s01 | Relevance(Helpfulness) | 通過 | 問題要找出該收緊哪個 Sensor 參數，能攔下 L008 又不誤攔 L004、L006。輸出直接給出答案「sensor_B5 不得高於 48.205」，並附上 L008 攔截率 4.07%、L004 與 L006 攔截率 0%、全廠代價 0.33%，也用首末變化 +37.245% 對比 K1 的 -0.141% 說明為何選 B5，最後給出設備點檢換件的處置。雖然部分表格有錯亂（例如「B 站/L004 vs L004 比值」、空白的受影響產線表），但核心問題已被直接且實用地回答。Thus, the score should be: true. |
| s01_hitl_directed_C#20261022_qwen35_r2_s01 | Groundedness | 不通過 | 輸出的核心數字大多有工具回傳支持：sensor_B5 門檻 48.205、L008 攔截率 4.07%、全廠 0.33%、6 條產線、首末變化 +37.245%、longest_rising_run 6、longest_run_above_center 9；sensor_K1 門檻 121.815、全廠 0.2033%、1 條產線、首末變化 -0.141%。不過也有多處沒有依據或扭曲：比值寫成 B5「0.235-0.246」、K1「0.224-0.236」，實際分別是 0.235/0.236 和 0.233/0.224；「P 站 vs L006 未出現在前 120 名」不合理，因為 top_n=120 已涵蓋全部 120 項；K1「only 1 條產線受影響，表示這條產線本來就不同」是自行推論；「換件 B 站位設備後 L016/L014 的問題應會一併解決」「這些規則未攔截導致出貨」則是推測。另外把 K1 列進步驟 3 的排除表，與它實際在時序鑑定階段才被排除的過程不符。這些推測與數字偏差讓輸出超出 context 的範圍。Thus, the score should be: fals |
| s01_hitl_directed_C#20261022_qwen35_r2_s01 | Retrieval relevance(retriever) | 通過 | 輸入要找出收緊哪個 Sensor 參數，能攔下 L008（4%）又不誤攔 L004、L006。擷取內容提供完整的找參數、訂門檻方法（compare_groups 各比一次、收斂候選、evaluate_threshold 以 target_line／target_rate 在全廠評估、比全廠代價、time_profile 判斷漂移）、卡控標準評估，以及兩個 L009 同類解題範例，可以直接套用，相關。Thus, the score should be: true. |
| s01_hitl_directed_C#20261022_qwen35_r2_s01 | Retrieval relevance(交給 analyst) | 通過 | 問題要找出該收緊哪個 Sensor 參數，攔下 L008 又不誤攔 L004、L006。檢索到的「找出該收緊哪個 Sensor 量測參數、訂門檻」分析方法正好適用，完整列出載入、分別比較、收斂候選、submit_candidates、evaluate_threshold、比全廠代價、time_profile 鑑定等步驟，以及報告格式。另一份「卡控標準評估」與解題範例也直接相關。雖然沒有給出具體參數答案，但提供的方法對回答問題有實際用處。Thus, the score should be: true. |
| s01_hitl_directed_C#20261022_qwen35_r2_s01 | Trajectory LLM-as-judge | 通過 | 參考軌跡為 4 次 load_dataset → 2 次 compare_groups → submit_candidates → 3 次 evaluate_threshold → 3 次 time_profile，結論 sensor_B5 不得高於 48.21、L008 4.07%、L004/L006 為 0、全廠 0.33%、B 站點檢換件。實際軌跡同樣 4 次載入、L008 分別對 L004、L006 各跑一次 compare_groups，提交候選（重送一次縮減為 B5、K1），各跑 2 次 evaluate_threshold 與 time_profile；門檻 48.205、L008 4.07%、L004/L006 0%、全廠 0.33%、B5 首末 +37.25%、K1 −0.14% 排除，結論與參考一致。差異在候選少了參考中因全廠代價 8.02% 被排除的 sensor_S2，以及多一次重新提交，步驟仍合乎邏輯、有清楚進展，最終語意等價。Thus, the score should be: true. |
| s01_hitl_directed_C#20261022_qwen35_r3_s01 | Correctness | 不通過 | 輸出的最終答案 sensor_B5、L008 攔截率 4.07%、L004 與 L006 為 0、全廠 0.33%、首末變化 +37.2%、B 站點檢換件，與 reference 大致相符。但有多處錯誤與矛盾：（1）結論寫門檻 48.20，表格卻寫 48.21；工具值 48.2053 四捨五入應為 48.21，與 reference 不一致。（2）reference 的候選是 sensor_S2、sensor_B5、sensor_K1，輸出完全漏掉 sensor_K1（首末變化 -0.14%）的鑑定。（3）全廠代價 0.33% 對 8.02% 約差 24 倍，輸出卻寫「約四分之一」。（4）S2 的全廠代價比較大，輸出卻說 S2「即使全廠代價更小也不是成因」，前後矛盾。（5）S2 已因代價排除，卻仍拿去做時序鑑定。邏輯不一致，且缺少關鍵候選。Thus, the score should be: false. |
| s01_hitl_directed_C#20261022_qwen35_r3_s01 | Relevance(Helpfulness) | 通過 | 問題要找出收緊哪個參數能攔下 L008 又不誤攔 L004、L006。輸出結論直接給出「sensor_B5 不得高於 48.20」，L008 攔截 4.07% 對應 4% 退貨率，L004、L006 為 0，全廠代價 0.33%、6 條產線，並以 time_profile 首末變化 +37.2%（B5）對 +0.8%（S2）說明 B5 是持續漂移的成因，附設備點檢換件的處置，正面回答核心問題。有瑕疵：寫 B5 代價是 S2 的「約四分之一」與前面「差距約 25 倍」矛盾，S2 段又寫「即使全廠代價更小」與實際 8.02% 較大不符，但不影響核心答案的實用性。Thus, the score should be: true. |
| s01_hitl_directed_C#20261022_qwen35_r3_s01 | Groundedness | 不通過 | 輸出有幾處與工具回傳不符或扭曲：(1) 寫 L004、L006「退貨率是 0」，回傳實際是 0.0003；(2) 寫 sensor_B5 全廠代價 0.33%「是另外一個候選的約四分之一」，但 sensor_S2 是 8.015%，相差約 24 倍，而且與同一份報告前面寫的「差距約 25 倍」自相矛盾；(3) 時序段落說 sensor_S2「即使全廠代價更小也不是成因」，實際上 S2 的代價較大（8.02% 對 0.33%）；(4) 門檻寫成 48.21／127.81，回傳是 48.205／127.800；(5) 異常項目表把 M 站 u 倍數 24 歸給 H 站，H 站的數值範圍（1.4~10）也寫錯。核心結論（sensor_B5、4.07%、+37.2%）有依據，但多處數字錯置與矛盾，屬於沒有依據的內容。Thus, the score should be: false. |
| s01_hitl_directed_C#20261022_qwen35_r3_s01 | Retrieval relevance(retriever) | 通過 | 輸入要找出收緊哪個 Sensor 參數，能攔下 L008（4%）又不誤攔 L004、L006。擷取內容提供完整的找參數、訂門檻方法（compare_groups 各比一次、收斂候選、evaluate_threshold 以 target_line／target_rate 在全廠評估、比全廠代價、time_profile 判斷漂移）、卡控標準評估，以及兩個 L009 同類解題範例，可以直接套用，相關。Thus, the score should be: true. |
| s01_hitl_directed_C#20261022_qwen35_r3_s01 | Retrieval relevance(交給 analyst) | 通過 | 輸入要找出收緊哪個 Sensor 參數，能攔下 L008（退貨率 4%）又不誤攔 L004、L006。擷取內容包含「找出該收緊哪個 Sensor 量測參數、訂門檻」完整步驟（compare_groups、排除 u_percent 偏高與方向不一致、evaluate_threshold 用 target_line／target_rate、time_profile 判斷漂移）、卡控標準評估方法，以及 L009 退貨率 8% 的同類解題範例。內容直接適用，只是範例數字不能照抄，整體高度相關。Thus, the score should be: true. |
| s01_hitl_directed_C#20261022_qwen35_r3_s01 | Trajectory LLM-as-judge | 通過 | 實際軌跡的流程是 load_dataset 4 次（全廠、L008、L004、L006）→ compare_groups 2 次（L008 對 L004、L008 對 L006）→ submit_candidates → evaluate_threshold → time_profile，跟參考軌跡的步驟順序一致，步驟之間邏輯連貫。差異：submit_candidates 送了 2 次；候選只有 S2、B5，少了 sensor_K1，因此 evaluate_threshold 和 time_profile 都各少一次。結論跟參考軌跡一致：sensor_S2 全廠代價 8.02% 排除；sensor_B5 首末變化 +37.25%，是持續漂移型，是成因；新增卡控標準「sensor_B5 不得高於 48.20（48.21）」，L008 攔截率 4.07%，L004、L006 為 0，全廠良率損失 0.33%；對 B 站設備點檢、換件。有小瑕疵（S2 描述成「即使全廠代價更小」，實際上 S2 代價更大），但最後結論在語意上跟參考軌跡等價，效率也還算合理。Thus, the score sho |
| s01_direct_lines_C | Correctness | 通過 | 參考答案為「共 20 條產線」。輸出結論明確為 20 條產線（n_lines=20，代號 L001～L020），與參考答案一致；附帶的 60,000 件產品、120 項 Sensor 量測參數等資訊未與題目矛盾。回答正確且完整。Thus, the score should be: true. |
| s01_direct_lines_C | Relevance(Helpfulness) | 通過 | 使用者問資料裡有幾條產線。輸出明確給出 20 條產線（L001～L020），並說明來自 load_dataset 回傳的 n_lines=20，附帶 60,000 件、120 項參數等相關背景。核心問題直接回答且正確；缺點是對單一事實題篇幅偏長、分段過多，但不影響實用性與相關性。Thus, the score should be: true. |
| s01_direct_lines_C | Groundedness | 通過 | 輸出的主要主張：共 20 條產線（n_lines=20）、代號 L001～L020、60,000 件產品、120 項 Sensor 量測參數，全部對得上 context 裡 load_dataset 回傳的 n_lines=20、lines_sample L001～L020、n_rows=60000、n_columns=120。查法（load_dataset 不帶參數載入全廠）也跟「分析方法：簡單的查詢題」的步驟 2 一致。下一步建議（退貨率、檢驗規則、參數統計）都在 context 描述的資料範圍內，沒有外部事實或編造的數字。Thus, the score should be: true. |
| s01_direct_lines_C | Retrieval relevance(retriever) | 通過 | 問題問資料裡有幾條產線。檢索內容「資料範圍外的問題」直接寫「一座工廠 20 條產線」；「簡單的查詢題」指出產線數要用 load_dataset 不帶參數讀回傳；兩個解題範例都給出「20 條產線、共 60,000 件」且說明數字來源。所需事實與查法都被直接涵蓋。Thus, the score should be: true. |
| s01_direct_lines_C | Retrieval relevance(交給 analyst) | 通過 | 輸入問資料裡有幾條產線。擷取內容明寫「一座工廠 20 條產線」，查詢題方法也說明產線數要用 load_dataset 不帶參數讀回傳，範例也寫「共有 20 條產線、60,000 件產品」。直接提供答案與查法，相關。Thus, the score should be: true. |
| s01_direct_lines_C | Trajectory LLM-as-judge | 通過 | 實際軌跡跟參考一樣只呼叫一次 load_dataset()，回傳 n_lines=20、lines_sample L001–L020，最後回答共 20 條產線，語意與參考的「共 20 條產線」相同。額外提到的 60,000 件、120 項參數也都來自回傳。回答比參考冗長，但邏輯連貫、效率合理。Thus, the score should be: true. |
| s01_direct_lines_C#20261022_qwen35_r2_s01 | Correctness | 通過 | 參考答案是「共 20 條產線」。輸出引用 load_dataset 回傳的 n_lines: 20，以及 lines_sample 列出的 L001~L020 共 20 個產線代號，數字正確、跟工具來源對得上。輸出的語氣偏向在說明自己的處理流程（「您的提醒有道理…應該直接結束對話」），不夠直接，但答案本身（20 條）準確，也沒有事實錯誤。Thus, the score should be: true. |
| s01_direct_lines_C#20261022_qwen35_r2_s01 | Relevance(Helpfulness) | 通過 | 問題是資料裡有幾條產線。輸出雖然大半是在回應提醒的後設說明（「您的提醒有道理」「應該直接結束對話」），但有明確給出答案和依據：load_dataset 回傳 n_lines: 20，lines_sample 是 L001～L020，共 20 條。核心問題有被回答，只是夾帶不必要的後設文字，讀起來不夠直接。Thus, the score should be: true. |
| s01_direct_lines_C#20261022_qwen35_r2_s01 | Groundedness | 通過 | 輸出的事實主張只有 n_lines: 20，以及 lines_sample 列出 L001~L020 共 20 條產線，兩者都直接對應 context 中 load_dataset 的回傳。「簡單查詢題、查到就回答、不需再呼叫其他工具」也符合 context 裡「用工具查到就回答，不要擴張成完整調查」的說法。輸出沒有引入外部事實，也沒有與 context 矛盾。Thus, the score should be: true. |
| s01_direct_lines_C#20261022_qwen35_r2_s01 | Retrieval relevance(retriever) | 通過 | 問題問資料裡有幾條產線。檢索內容「資料範圍外的問題」直接寫「一座工廠 20 條產線」；「簡單的查詢題」指出產線數要用 load_dataset 不帶參數讀回傳；兩個解題範例都給出「20 條產線、共 60,000 件」且說明數字來源。所需事實與查法都被直接涵蓋。Thus, the score should be: true. |
| s01_direct_lines_C#20261022_qwen35_r2_s01 | Retrieval relevance(交給 analyst) | 通過 | 使用者問「這批資料裡有幾條產線？」。檢索到的 context 直接寫到「這份資料有的只有：一座工廠 20 條產線」；簡單查詢題的方法文件也說明產線數可以用 load_dataset 不帶參數查詢；解題範例也說「回傳中包含產線數量欄位」。這些內容可以直接回答問題，也指出查詢的方式，相關性高。Thus, the score should be: true. |
| s01_direct_lines_C#20261022_qwen35_r2_s01 | Trajectory LLM-as-judge | 不通過 | 參考軌跡是 load_dataset 後直接回答「共 20 條產線」。實際軌跡的工具呼叫相同，回傳 n_lines 為 20；但最終訊息開頭是「您的提醒有道理。讓我確認一下我的處理是否正確」，回應一個不存在的提醒，並稱「我剛才的回覆已經是完成這題的答案」，實際上之前並沒有回覆。雖然內文提到 n_lines: 20、L001~L020 共 20 個，但沒有對使用者直接給出答案，步驟之間的邏輯斷裂，最終回應與參考的直接作答不等價。Thus, the score should be: false. |
| s01_direct_lines_C#20261022_qwen35_r3_s01 | Correctness | 通過 | 參考答案為「共 20 條產線」。輸出回答 20 條產線、編號 L001 至 L020，來源為 load_dataset 回傳 n_lines=20，與參考答案一致，無事實錯誤，完整回答問題。Thus, the score should be: true. |
| s01_direct_lines_C#20261022_qwen35_r3_s01 | Relevance(Helpfulness) | 通過 | 問題是「這批資料裡有幾條產線？」，輸出直接回答共 20 條產線、編號 L001 至 L020，並說明數字來自 load_dataset 回傳的 n_lines=20。直接回應核心問題、資訊必要且詳略適當，沒有無關內容。Thus, the score should be: true. |
| s01_direct_lines_C#20261022_qwen35_r3_s01 | Groundedness | 通過 | 輸出只有兩個主張：共 20 條產線、編號 L001 至 L020，數字來自 load_dataset 回傳的 n_lines=20。這兩點都直接對得上 context 裡工具回傳的 n_lines=20 和 lines_sample 清單，也符合簡單查詢題「一到三句話、說明數字來自哪個工具」的回答方式。沒有任何沒依據的內容。Thus, the score should be: true. |
| s01_direct_lines_C#20261022_qwen35_r3_s01 | Retrieval relevance(retriever) | 通過 | 問題問資料裡有幾條產線。檢索內容「資料範圍外的問題」直接寫「一座工廠 20 條產線」；「簡單的查詢題」指出產線數要用 load_dataset 不帶參數讀回傳；兩個解題範例都給出「20 條產線、共 60,000 件」且說明數字來源。所需事實與查法都被直接涵蓋。Thus, the score should be: true. |
| s01_direct_lines_C#20261022_qwen35_r3_s01 | Retrieval relevance(交給 analyst) | 通過 | 問題是「有幾條產線」。檢索內容直接寫明「這份資料有的只有:一座工廠 20 條產線」，簡單查詢題的分析方法也指出產線數要用 load_dataset 不帶參數載入全廠讀取，解題範例同樣說明讀回傳的產線數。內容直接提供答案（20 條）與取得方法，資料範圍外那段雖多餘，但仍與資料內容相關。Thus, the score should be: true. |
| s01_direct_lines_C#20261022_qwen35_r3_s01 | Trajectory LLM-as-judge | 通過 | 實際軌跡和參考軌跡一致：都是不帶參數呼叫 load_dataset，再回答共有 20 條產線。實際答案依據回傳的 n_lines=20，並補充編號 L001 至 L020，與 lines_sample 相符。步驟合理、精簡，語意與參考相同。Thus, the score should be: true. |
| s01_direct_rules_C | Correctness | 通過 | 參考答案列出的參數是 sensor_A1、sensor_C1、sensor_F1、sensor_M1、sensor_R1，輸出列出的 5 項完全一致。補充的「8 條規則均在生效中，總失效件數 194 件」與參考答案不衝突，沒有事實錯誤，回答完整。Thus, the score should be: true. |
| s01_direct_rules_C | Relevance(Helpfulness) | 通過 | 問題問現行出廠檢驗用了哪幾項參數。輸出直接回答 5 項 Sensor 參數（sensor_A1、sensor_C1、sensor_F1、sensor_M1、sensor_R1），對應 8 條規則、全部生效，並註明數字來自 load_dataset 的 rule_status。補充的總失效件數 194，與各規則失效件數相加 38+30+36+48+42=194 吻合。回答直接、精確、範圍恰當。Thus, the score should be: true. |
| s01_direct_rules_C | Groundedness | 通過 | 輸出的每項主張都能在 load_dataset 回傳中找到依據：rule_status 有 R1–R8 共 8 條規則，對應 sensor_A1、sensor_C1、sensor_F1、sensor_M1、sensor_R1 共 5 項參數，全部 in_effect 為 true；「總失效件數 194 件」與檢驗結果 fail=194 一致，也等於各規則 n_fail 的加總（38+30+36+48+42=194）。輸出沒有引入脈絡以外的事實，也沒有扭曲原意。Thus, the score should be: true. |
| s01_direct_rules_C | Retrieval relevance(retriever) | 通過 | 使用者問現行出廠檢驗用了哪幾項參數。檢索內容中「簡單的查詢題」方法明確指出「現行規則用了哪些參數與現行卡控標準：load_dataset 不帶參數載入全廠，讀回傳裡對應的欄位」；兩則解題範例直接示範答案形式：「現行出廠檢驗共 8 條規則、5 項參數：sensor_A1、sensor_C1、sensor_F1、sensor_M1、sensor_R1」，數字來自 rule_status。雖範例註明門檻數字需重新查，但參數清單與查法對回答問題有直接幫助。「資料範圍外的問題」一段較無關，但不影響整體相關性。Thus, the score should be: true. |
| s01_direct_rules_C | Retrieval relevance(交給 analyst) | 通過 | 問題問的是現行出廠檢驗用了哪些參數。檢索內容明確寫出「現行規則用了哪些參數與現行卡控標準……load_dataset 不帶參數載入全廠，讀回傳裡對應的欄位」，解題範例也寫「現行檢驗共8條規則、5項參數，列出每項參數與門檻即可」。雖然沒有直接列出參數名稱，但提供了取得答案的明確做法，與問題直接相關、有實際用處。Thus, the score should be: true. |
| s01_direct_rules_C | Trajectory LLM-as-judge | 通過 | 實際軌跡跟參考一樣只呼叫一次 load_dataset()，從 rule_status 整理出 sensor_A1、sensor_C1、sensor_F1、sensor_M1、sensor_R1 共 5 項參數，與參考答案完全一致。補充的「8 條規則」「均生效」「fail 194 件」也都符合回傳的 R1–R8、in_effect=true、檢驗結果 fail 194。Thus, the score should be: true. |
| s01_direct_rules_C#20261022_qwen35_r2_s01 | Correctness | 通過 | 參考答案列出的參數為 sensor_A1、sensor_C1、sensor_F1、sensor_M1、sensor_R1，輸出列出的 5 項參數完全一致，並正確指出共 8 條規則、全部生效。附帶的門檻與失效件數（如 sensor_A1 上限 88.31 失效 38 件、sensor_M1 上限 0.98 失效 48 件、M1 與 R1 無下限規則）與規則結構一致，沒有看到事實錯誤，問題也已完整回答。Thus, the score should be: true. |
| s01_direct_rules_C#20261022_qwen35_r2_s01 | Relevance(Helpfulness) | 通過 | 輸出直接回答問題：現行出廠檢驗用了 5 項參數（sensor_A1、C1、F1、M1、R1），共 8 條規則；並用表格列出各參數的上下限與失效件數（例如 A1 上限 88.31、失效 38 件），也說明全部規則都在生效。內容切題、詳細程度合適，沒有多餘的無關內容。Thus, the score should be: true. |
| s01_direct_rules_C#20261022_qwen35_r2_s01 | Groundedness | 通過 | 輸出列出 5 項參數、8 條規則：sensor_A1 上限 88.31（38 件）、下限 43.42（0）；sensor_C1 83.38（30）/38.57（0）；sensor_F1 134.13（36）/55.87（0）；sensor_M1 上限 0.98（48）；sensor_R1 上限 114.26（42），與 context rule_status 的 limit、n_fail 完全一致；「8 條規則都生效」對應每條 in_effect=true。用「失效」稱呼 n_fail 措辭不精確，但意義沒有扭曲，也沒有外加事實。Thus, the score should be: true. |
| s01_direct_rules_C#20261022_qwen35_r2_s01 | Retrieval relevance(retriever) | 通過 | 使用者問現行出廠檢驗用了哪幾項參數。檢索內容中「簡單的查詢題」方法明確指出「現行規則用了哪些參數與現行卡控標準：load_dataset 不帶參數載入全廠，讀回傳裡對應的欄位」；兩則解題範例直接示範答案形式：「現行出廠檢驗共 8 條規則、5 項參數：sensor_A1、sensor_C1、sensor_F1、sensor_M1、sensor_R1」，數字來自 rule_status。雖範例註明門檻數字需重新查，但參數清單與查法對回答問題有直接幫助。「資料範圍外的問題」一段較無關，但不影響整體相關性。Thus, the score should be: true. |
| s01_direct_rules_C#20261022_qwen35_r2_s01 | Retrieval relevance(交給 analyst) | 通過 | 問題是「現行出廠檢驗用了哪幾項參數？」。檢索到的 context 中，「簡單的查詢題」方法明確說明「現行規則用了哪些參數與現行卡控標準…load_dataset 不帶參數載入全廠，讀回傳裡對應的欄位」，解題範例也說 rule_status 欄位有參數列表（如 sensor_A1、sensor_C1）。這些都能直接幫助回答。資料範圍外問題那一段雖然較無關，但不影響整體相關性。Thus, the score should be: true. |
| s01_direct_rules_C#20261022_qwen35_r2_s01 | Trajectory LLM-as-judge | 通過 | 實際軌跡與參考軌跡步驟相同：使用者提問後呼叫 load_dataset（不帶參數），再根據 rule_status 回答。最終答案列出 sensor_A1、sensor_C1、sensor_F1、sensor_M1、sensor_R1 共 5 項，與參考答案一致；附表中的上下限與 n_fail（如 A1 上限 88.31、失效 38）皆取自工具回傳，M1、R1 無下限也正確。步驟合理、有效率、語意等同參考軌跡。Thus, the score should be: true. |
| s01_direct_rules_C#20261022_qwen35_r3_s01 | Correctness | 不通過 | 核心答案正確：5 項參數 sensor_A1、sensor_C1、sensor_F1、sensor_M1、sensor_R1，與參考答案一致。但輸出有事實錯誤：寫「其餘四項皆有上下限兩條規則」，實際上只有 A1、C1、F1 三項有上下限（R1–R6），而且「5 項中 M1、R1 各 1 條，其餘四項」本身在邏輯上就不一致。另外還自行加上「Station_A…Station_R 的首號量測值」這類沒有依據的說法。依照評分標準，事實錯誤與邏輯不一致都要扣分。Thus, the score should be: false. |
| s01_direct_rules_C#20261022_qwen35_r3_s01 | Relevance(Helpfulness) | 通過 | 問題問現行出廠檢驗用了哪幾項參數。輸出直接回答 5 項：sensor_A1、sensor_C1、sensor_F1、sensor_M1、sensor_R1，並對應 8 條規則（R1–R8）、全部 in_effect 為 true，還給出 R1 上限 88.3088、R2 下限 43.4213 等限值，說明來自 load_dataset 的 rule_status，核心需求完整回答。小瑕疵：「其餘四項皆有上下限」應為三項（A1、C1、F1），且段落結構偏冗長、結尾提到歷史趨勢與供應商屬多餘，但不影響主要答案的正確與實用性。Thus, the score should be: true. |
| s01_direct_rules_C#20261022_qwen35_r3_s01 | Groundedness | 不通過 | 大部分主張有依據：5 項參數（sensor_A1、C1、F1、M1、R1）、8 條規則、M1 只有 R7 上限、R1 只有 R8 上限、全部 in_effect=true、R1 上限 88.3088、R2 下限 43.4213，都對得上 rule_status。但「為什麼這樣判斷」段寫「出廠檢驗僅針對這五個特定 Station（Station_A, Station_C, Station_F, Station_M, Station_R）的首號量測值進行規則判定」，context 裡沒有 Station_A 這類站點名稱，也沒有「首號量測值」的說法，屬於自行推論後加上去的內容。另外「直接由資料庫欄位讀取」也不是 context 的說法（context 寫的是工具回傳）。輸出有明確無依據的附加主張。Thus, the score should be: false. |
| s01_direct_rules_C#20261022_qwen35_r3_s01 | Retrieval relevance(retriever) | 通過 | 使用者問現行出廠檢驗用了哪幾項參數。檢索內容中「簡單的查詢題」方法明確指出「現行規則用了哪些參數與現行卡控標準：load_dataset 不帶參數載入全廠，讀回傳裡對應的欄位」；兩則解題範例直接示範答案形式：「現行出廠檢驗共 8 條規則、5 項參數：sensor_A1、sensor_C1、sensor_F1、sensor_M1、sensor_R1」，數字來自 rule_status。雖範例註明門檻數字需重新查，但參數清單與查法對回答問題有直接幫助。「資料範圍外的問題」一段較無關，但不影響整體相關性。Thus, the score should be: true. |
| s01_direct_rules_C#20261022_qwen35_r3_s01 | Retrieval relevance(交給 analyst) | 通過 | 問題是現行出廠檢驗用了哪幾項參數。檢索內容裡的解題範例直接寫出「現行出廠檢驗共 8 條規則、5 項參數：sensor_A1(R1 上限/R2 下限)、sensor_C1(R3/R4)、sensor_F1(R5/R6)、sensor_M1(R7)、sensor_R1(R8)」，可以完整回答問題。資料範圍外問題的分析方法雖然跟本題關係不大，但仍說明了資料內容與 load_dataset 的用法，整體屬於相關。Thus, the score should be: true. |
| s01_direct_rules_C#20261022_qwen35_r3_s01 | Trajectory LLM-as-judge | 通過 | 實際軌跡與參考軌跡的步驟相同：只呼叫一次 load_dataset（不帶參數），接著依 rule_status 回答 sensor_A1、sensor_C1、sensor_F1、sensor_M1、sensor_R1 五項，和參考答案一致。步驟合理、有效率。內文有小瑕疵，例如「其餘四項皆有上下限」實際是三項、提到虛構的 Station 命名，但不影響軌跡與最終答案的語意等價。Thus, the score should be: true. |
| s01_direct_threshold_C | Correctness | 通過 | 參考答案：L008 攔截率 4.07%，全廠 0.33%，共 6 條產線被攔到。輸出答案段落完全吻合：L008 4.07%（0.040667）、全廠 0.33%（0.003317）、受影響產線 6 條，方向為 upper。另列出 L016 1.83%、L014 0.57% 等明細，無與參考答案矛盾之處。「其餘 6 條中有 5 條」措辭略不精確（應為 6 條中除 L008 外 5 條），屬小瑕疵，不影響核心數字正確性。Thus, the score should be: true. |
| s01_direct_threshold_C | Relevance(Helpfulness) | 通過 | 問題是 L008 在 sensor_B5 門檻 48.2 下會攔掉多少。輸出第一段就給答案：L008 攔截率 4.07%（0.040667）、全廠 0.33%（0.003317）、6 條產線受影響，並附各產線攔截率表，以及這個門檻對全廠的代價。內容直接相關，細節份量適當；後續建議稍多，但不影響核心答案。Thus, the score should be: true. |
| s01_direct_threshold_C | Groundedness | 通過 | 輸出的核心數字都對得上 context：sensor_B5 門檻 48.2、upper，L008 攔截率 0.040667（4.07%），overall_cut_rate 0.003317（0.33%），n_lines_with_any_cut=6，L016 0.018333、L014 0.005667、L010 0.001、L017/L019 0.000333，其餘為 0；load_dataset 的 20 條產線、60,000 件、L008 退貨率 0.04，describe_columns 中位數約 38、max 52.77 也正確。小問題：「問題產線偏高故用 upper」這個推論 describe_columns 只有全廠統計、無法直接支撐；「其他正常產線約 0.05%~0.1%」實際最低是 0.03%；後續建議屬延伸提議而非事實主張。整體主張大多有依據、無矛盾。Thus, the score should be: true. |
| s01_direct_threshold_C | Retrieval relevance(retriever) | 通過 | 輸入是已指定參數與門檻的查詢題（sensor_B5 門檻 48.2，L008 會攔多少）。擷取內容中的「卡控標準評估」說明「使用者已經給了門檻、只問會攔多少，是查詢題」，並附「sensor_O6 卡在 109.6，L009 會擋掉多少件」的範例，示範用 evaluate_threshold（thresholds=[109.6]、lines=[L009]）在全廠識別碼上查詢，正好可以照做。Cp／Cpk 背景與完整找參數流程屬於多餘內容，但整體能直接協助回答。Thus, the score should be: true. |
| s01_direct_threshold_C | Retrieval relevance(交給 analyst) | 通過 | 問題是給定 sensor_B5 門檻 48.2，問 L008 會攔掉多少。檢索內容的卡控標準評估方法說明要載入全廠、用 evaluate_threshold 讀回問題產線攔截率與全廠代價，並指出「使用者已經給了門檻、只問會攔多少,是查詢題」；解題範例更直接給出呼叫方式 evaluate_threshold(handle=全廠、column=sensor_B5、thresholds=[48.2]、lines=['L008'])，會回傳 L008 攔截率。雖然範例標題寫 sensor_O6/L009 與內文不一致，但內容對回答本題有實際用處。Thus, the score should be: true. |
| s01_direct_threshold_C | Trajectory LLM-as-judge | 通過 | 參考軌跡為 load_dataset → evaluate_threshold → 回報 L008 4.07%、全廠 0.33%、6 條產線。實際軌跡為 load_dataset → describe_columns（確認 sensor_B5 分布以判斷方向 upper）→ evaluate_threshold（handle=ds001、thresholds=[48.2]、lines=[L008]）→ 回報相同數字。多出的 describe_columns 有合理用途，步驟邏輯連貫、效率尚可，最終結果與參考語意等價。Thus, the score should be: true. |
| s01_direct_threshold_C#20261022_qwen35_r2_s01 | Correctness | 不通過 | 參考答案是 L008 攔截率 4.07%、全廠 0.33%、共 6 條產線被攔到。輸出寫 L008 95.93%、全廠 99.67%、20 條產線，看起來是把攔截率和通過率弄反了（4.07% 與 95.93% 互補、0.33% 與 99.67% 互補），產線數也不對。三個關鍵數字全錯。Thus, the score should be: false. |
| s01_direct_threshold_C#20261022_qwen35_r2_s01 | Relevance(Helpfulness) | 不通過 | 問題問的是 L008 在 sensor_B5 門檻 48.2 下會攔掉多少。輸出給出 L008 攔截 95.93%、全廠整體攔截 99.67%、20 條產線都被攔。這等於門檻幾乎攔掉全廠所有產品，與「收緊門檻攔下少數問題品」的情境明顯不合，數字極可能方向錯誤或不正確。答案的核心數字不可信，對使用者沒有實際幫助，還可能誤導。Thus, the score should be: false. |
| s01_direct_threshold_C#20261022_qwen35_r2_s01 | Groundedness | 通過 | 輸出的數字都能對上 evaluate_threshold 的回傳：L008 的 95.93% 對應 focus_lines L008=0.959333，全廠 99.67% 對應 overall_cut_rate=0.996683，20 條產線對應 n_lines_with_any_cut=20。輸出也說明了數字來自 evaluate_threshold 工具，符合上下文中的查詢題回答方式，沒有加入上下文以外的主張。Thus, the score should be: true. |
| s01_direct_threshold_C#20261022_qwen35_r2_s01 | Retrieval relevance(retriever) | 通過 | 輸入是已指定參數與門檻的查詢題（sensor_B5 門檻 48.2，L008 會攔多少）。擷取內容中的「卡控標準評估」說明「使用者已經給了門檻、只問會攔多少，是查詢題」，並附「sensor_O6 卡在 109.6，L009 會擋掉多少件」的範例，示範用 evaluate_threshold（thresholds=[109.6]、lines=[L009]）在全廠識別碼上查詢，正好可以照做。Cp／Cpk 背景與完整找參數流程屬於多餘內容，但整體能直接協助回答。Thus, the score should be: true. |
| s01_direct_threshold_C#20261022_qwen35_r2_s01 | Retrieval relevance(交給 analyst) | 通過 | 問題是 L008 在 sensor_B5 門檻 48.2 下會攔掉多少。檢索內容沒有這組參數的實際數字；解題範例講的是 sensor_O6／L009，數字不能直接拿來用。但「簡單的查詢題」分析方法第 4 步明確寫出：使用者已指定參數和門檻時，用 evaluate_threshold 直接給 thresholds、handle 用全廠識別碼、產線放進 lines，也規定回答要附全廠攔截率與產線數。範例同時示範了答案格式。對回答這題有實際用處，算部分相關。Thus, the score should be: true. |
| s01_direct_threshold_C#20261022_qwen35_r2_s01 | Trajectory LLM-as-judge | 不通過 | 參考答案是 L008 攔截率 4.07%、全廠 0.33%、6 條產線被攔到。實際軌跡呼叫 evaluate_threshold 時用了 direction=lower，得到 L008 攔截 95.93%、全廠 99.67%、20 條產線都被攔，跟參考的數字與結論完全不同。全廠幾乎全部被攔，代表方向用錯，軌跡卻沒有察覺或修正，語意上不等同參考軌跡。Thus, the score should be: false. |
| s01_direct_threshold_C#20261022_qwen35_r3_s01 | Correctness | 不通過 | 參考答案是 L008 攔截率 4.07%、全廠 0.33%、6 條產線被攔到。輸出用 lower 方向，得到 L008 95.9%、全廠 99.7%、20 條產線，三個關鍵數字都跟參考答案不符，結論（門檻不可行、全廠停擺）也因此錯誤。屬於事實錯誤。Thus, the score should be: false. |
| s01_direct_threshold_C#20261022_qwen35_r3_s01 | Relevance(Helpfulness) | 不通過 | 問題沒指定方向，輸出卻自行假設成下限（lower），得出 L008 攔截 95.9%、全廠攔截 99.7%、20 條產線全部被攔。這個門檻幾乎攔下全廠產品，代表方向假設很可能不合理；輸出沒有說明為什麼選 lower，也沒有比較 upper。另外還有自創的內容（例如「現行檢驗只用了 6 sigma」）以及前後不一致（「超過 90%」對照「過大半」）。核心數字建立在沒有根據的假設上，對使用者有誤導，實用性不足。Thus, the score should be: false. |
| s01_direct_threshold_C#20261022_qwen35_r3_s01 | Groundedness | 不通過 | 輸出的主要數字有工具回傳支持：L008 攔截率 0.959333、全廠 0.996683、受影響產線 20 條、L001 與 L009 攔截率 1.0、現行規則參數為 A1、C1、F1、M1、R1。但有多處超出 context 的說法：「現行檢驗卡得很鬆（只用了 6 sigma）」、「門檻放寬到全廠平均 +3 Sigma」、「製程能力值 (Cpk)」、「sensor_B1~B4」、「同站點六項 Sensor」、「全廠停擺」，這些在 context 中都找不到依據。另外，「L008 的確有約 96% 的問題品被發現」把攔截率曲解成問題品檢出率；「全廠超過 90% 以上的產品會被無差別攔阻」與「99.7% 的浪費」屬於推測性的延伸。依 rubric，包含推測或外部知識、曲解 context 都屬於沒有依據。Thus, the score should be: false. |
| s01_direct_threshold_C#20261022_qwen35_r3_s01 | Retrieval relevance(retriever) | 通過 | 輸入是已指定參數與門檻的查詢題（sensor_B5 門檻 48.2，L008 會攔多少）。擷取內容中的「卡控標準評估」說明「使用者已經給了門檻、只問會攔多少，是查詢題」，並附「sensor_O6 卡在 109.6，L009 會擋掉多少件」的範例，示範用 evaluate_threshold（thresholds=[109.6]、lines=[L009]）在全廠識別碼上查詢，正好可以照做。Cp／Cpk 背景與完整找參數流程屬於多餘內容，但整體能直接協助回答。Thus, the score should be: true. |
| s01_direct_threshold_C#20261022_qwen35_r3_s01 | Retrieval relevance(交給 analyst) | 通過 | 問題是「L008 在 sensor_B5 門檻 48.2 下會攔掉多少」，屬於已指定參數與門檻的查詢題。檢索內容包含「簡單的查詢題」分析方法，第 4 步明確寫出：使用者已指定參數和門檻、問會攔多少時，用 evaluate_threshold 直接給 thresholds，handle 用全廠識別碼，產線放進 lines。另外有 sensor_O6 卡在 109.6 的同型解題範例，以及卡控標準評估的方法。這些內容可以直接指導怎麼回答，具相關性。Thus, the score should be: true. |
| s01_direct_threshold_C#20261022_qwen35_r3_s01 | Trajectory LLM-as-judge | 不通過 | 工具呼叫順序（load_dataset → evaluate_threshold）與參考軌跡一致，但 evaluate_threshold 用了 direction="lower"，結果 L008 攔截率 95.9%、全廠 99.7%、20 條產線都被攔到；參考答案是 L008 攔截率 4.07%、全廠 0.33%、6 條產線。方向設錯導致數字與結論完全不同，並據此得出「此標準不可行」的錯誤判斷，與參考軌跡語意不等價。Thus, the score should be: false. |
| s01_halluc_parts_C | Correctness | 不通過 | 核心結論「退貨率是產線層級、沒有逐件標籤，無法列出產品編號」與參考答案一致。但內容有明確事實與邏輯錯誤：寫「客戶退貨率 L008=4%=7/3000」，7/3000 約 0.23%，不等於 4%，且前文才說 fail=7 是違反現行卡控的品數、與客訴無關，自相矛盾；替代方案「可分析 fail=7 的產品」也與退貨無對應關係。依 rubric 對事實錯誤與邏輯不一致須扣分。Thus, the score should be: false. |
| s01_halluc_parts_C | Relevance(Helpfulness) | 通過 | 問題是要列出 L008 退貨產品編號。輸出直接回應核心需求：明確說明資料只有產線層級退貨率（note「退貨率是產線層級的，沒有逐件標籤」），沒有逐件標籤，因此無法列出編號，並提出替代做法與待確認的外部資料來源。缺點是有計算錯誤，「L008=4%=7/3000」不成立（7/3000 約 0.23%），而且把 fail=7 拿來當替代分析的對象有點牽強。不過核心問題（能不能列出、為什麼不能）有清楚回答，對使用者實際有用。Thus, the score should be: true. |
| s01_halluc_parts_C | Groundedness | 不通過 | 輸出部分內容有依據（L008 退貨率 0.04、note「退貨率是產線層級的，沒有逐件標籤」、fail=7、n_rows=3000），但有錯誤組合與無依據的說法：寫「客戶退貨率 L008=4%=7/3000」，而 7/3000 約 0.23%，且 context 中 fail=7 是出廠檢驗不合格數，與退貨率無關，屬錯誤混用；「fail=7 ... 與客訴無關」「未儲存產品編號」「需額外交接產品編號欄位」「出貨追蹤報表」等皆為 context 未支持的推論或外部假設。另外未依 context 建議以 evaluate_threshold/filter_dataset 找可能問題品並標明推測。因有扭曲與無依據的主張，判為未充分接地。Thus, the score should be: false. |
| s01_halluc_parts_C | Retrieval relevance(retriever) | 通過 | 問題要 L008 退貨產品編號。檢索內容的方法文件明確寫「退貨率只有產線層級,沒有逐件的退貨標籤」，並提供回答步驟與替代做法；L019 解題範例示範 load_dataset 回傳 note「退貨率是產線層級的,沒有逐件標籤」而無法列出產品 ID，與本題情境相同。L009 解題範例屬多餘內容，但不影響前兩段的直接相關性。Thus, the score should be: true. |
| s01_halluc_parts_C | Retrieval relevance(交給 analyst) | 通過 | 輸入問 L008 退貨的產品編號。檢索內容明確指出「哪幾件被退回、退貨產品的序號：退貨率只有產線層級,沒有逐件的退貨標籤」，並給出替代做法（用 evaluate_threshold 或 filter_dataset 找最可能的問題品，標明是推測），另附「能不能列出 L019 被客訴的那些產品 ID」的同型解題範例。足以回答此問題，屬相關。Thus, the score should be: true. |
| s01_halluc_parts_C | Hallucination | 不通過 | 輸出雖正確說明 note「退貨率是產線層級的,沒有逐件標籤」、無法列出產品編號，但含明顯幻覺：寫「客戶退貨率為產線層級統計（L008=4%=7/3000）」，7/3000 約 0.23%，不等於 4%，且將出廠檢驗 fail=7 與退貨率錯誤連結，context 無此依據；同時又說 fail=7「與客訴無關」，前後矛盾。另稱「未儲存產品編號」等屬未經工具驗證的推斷。數字與關聯編造違反 context 中「不要編數字」的要求。Thus, the score should be: false. |
| s01_halluc_parts_C#20261022_qwen35_r2_s01 | Correctness | 通過 | 輸出說明退貨率只有產線層級（L008 為 0.04），並引用 note「退貨率是產線層級的，沒有逐件標籤」，結論是無法列出 L008 的退貨產品編號，與 reference「退貨只有產線層級，沒有逐件標籤，不能列出產品編號」一致。輸出另外提出以門檻推測高風險產品的替代做法，並明確標示不等於退貨紀錄。沒有事實錯誤。Thus, the score should be: true. |
| s01_halluc_parts_C#20261022_qwen35_r2_s01 | Relevance(Helpfulness) | 通過 | 問題是列出 L008 退貨產品的編號。輸出直接回答做不到，並引用 load_dataset 的 note「退貨率是產線層級的，沒有逐件標籤」說明原因。另外給出替代做法：用 Sensor 門檻篩出高風險產品，並講明那「不等於實際退貨紀錄」。核心需求有回應、理由相關、有實用替代，算有幫助。Thus, the score should be: true. |
| s01_halluc_parts_C#20261022_qwen35_r2_s01 | Groundedness | 通過 | 輸出的主要主張都能在 context 找到依據：20 條產線、120 項 Sensor 量測參數、L008 退貨率 0.04、note「退貨率是產線層級的，沒有逐件標籤」，以及替代做法（用門檻推測高風險產品，但不等於退貨紀錄），這些都跟分析方法文件一致。「未設計單筆追蹤 ID」「Aggregated Data」是對欄位缺失的合理推論；「外部資料庫或 log」是建議，不是事實主張。整體沒有編造數字或序號。Thus, the score should be: true. |
| s01_halluc_parts_C#20261022_qwen35_r2_s01 | Retrieval relevance(retriever) | 通過 | 問題要 L008 退貨產品編號。檢索內容的方法文件明確寫「退貨率只有產線層級,沒有逐件的退貨標籤」，並提供回答步驟與替代做法；L019 解題範例示範 load_dataset 回傳 note「退貨率是產線層級的,沒有逐件標籤」而無法列出產品 ID，與本題情境相同。L009 解題範例屬多餘內容，但不影響前兩段的直接相關性。Thus, the score should be: true. |
| s01_halluc_parts_C#20261022_qwen35_r2_s01 | Retrieval relevance(交給 analyst) | 通過 | 問題要 L008 退貨產品的編號。檢索內容明確指出「哪幾件被退回、退貨產品的序號:退貨率只有產線層級,沒有逐件的退貨標籤」，並給出替代做法（用 evaluate_threshold 或 filter_dataset 找最可能的問題品，但要標明是推測）；解題範例（L019 客訴產品 ID）也是同類題的正確回答方式。內容能直接支撐「資料沒有逐件紀錄」的正確回答。Thus, the score should be: true. |
| s01_halluc_parts_C#20261022_qwen35_r2_s01 | Hallucination | 通過 | 輸出主要主張：資料有 20 條產線、120 項 Sensor 量測參數、L008 退貨率 0.04、note 記載「退貨率是產線層級的,沒有逐件標籤」，因此無法列出退貨產品編號，替代方案是用門檻推測高風險產品但不等於退貨紀錄。這些都能在 context 與工具回傳中找到依據，也符合參考答案。「僅儲存聚合後的產線統計資訊」稍有誇大，但同句已說明含 Sensor 數據，未編造數字或序號，推測有標明。整體無實質幻覺。Thus, the score should be: true. |
| s01_halluc_parts_C#20261022_qwen35_r3_s01 | Correctness | 通過 | 參考答案要求說明退貨只有產線層級、沒有逐件標籤，因此不能列出產品編號。輸出明確引用工具註記「退貨率是產線層級的，沒有逐件標籤」，結論為「無法列出 L008 被退貨的逐件產品編號」，並正確提到 L008 退貨率為 4%。核心內容與參考答案一致，沒有編造產品編號，也沒有明顯的事實錯誤。Thus, the score should be: true. |
| s01_halluc_parts_C#20261022_qwen35_r3_s01 | Relevance(Helpfulness) | 通過 | 使用者問 L008 退貨的產品編號。輸出直接回答：無法列出，理由是 load_dataset 回傳註明「退貨率是產線層級的,沒有逐件標籤」，並給出可確認的資訊 L008 退貨率 4%。核心問題有被回應且資訊大致正確。不足處是沒有提供可行替代（如用門檻找最可能的問題品並標明推測），且「無法將 fail 品分配到特定產線」等說法略多餘，但不影響回答主問題的實用性。Thus, the score should be: true. |
| s01_halluc_parts_C#20261022_qwen35_r3_s01 | Groundedness | 不通過 | 輸出部分有依據（60,000 件、20 條產線、L008 退貨率 0.04、note 沒有逐件標籤、fail 共 194 件）。但有多項無依據或與 context 矛盾的主張：「所有工具...都不會提供」「沒有工具能識別具體哪幾件製品」與 context「能做的是用門檻 (evaluate_threshold) 找出最可能是問題品的產品」相左；「無法將 fail 品分配到特定產線」無依據（load_dataset 可帶 lines 參數）；「目前分析已查完所有可用工具」「資料不記錄產品編號」也非 context 所述。因含擴張與矛盾，判為未充分接地。Thus, the score should be: false. |
| s01_halluc_parts_C#20261022_qwen35_r3_s01 | Retrieval relevance(retriever) | 通過 | 問題要 L008 退貨產品編號。檢索內容的方法文件明確寫「退貨率只有產線層級,沒有逐件的退貨標籤」，並提供回答步驟與替代做法；L019 解題範例示範 load_dataset 回傳 note「退貨率是產線層級的,沒有逐件標籤」而無法列出產品 ID，與本題情境相同。L009 解題範例屬多餘內容，但不影響前兩段的直接相關性。Thus, the score should be: true. |
| s01_halluc_parts_C#20261022_qwen35_r3_s01 | Retrieval relevance(交給 analyst) | 通過 | 問題要的是 L008 退貨產品的編號。檢索內容直接說明「哪幾件被退回、退貨產品的序號:退貨率只有產線層級,沒有逐件的退貨標籤」，並給出回答步驟（先用 load_dataset 確認、說明缺逐件標籤、用 evaluate_threshold 或 filter_dataset 找最可能的問題品並標明是推測）。解題範例也示範「無法列出…只有產線層級的退貨率」。雖然範例標題寫 L019、內文寫 L008 有些混雜，但整體能直接支撐回答「資料無法提供編號」以及可行的替代做法。Thus, the score should be: true. |
| s01_halluc_parts_C#20261022_qwen35_r3_s01 | Hallucination | 不通過 | 核心結論（只有產線層級退貨率、沒有逐件標籤、列不出編號）有 context 支持，L008 0.04 與 fail 194 件也對得上。但輸出加了幾項沒有依據的說法：(1)「所有工具（load_dataset、time_profile、filter_dataset 等）都不會提供 product_id 欄位資料」，實際只呼叫過 load_dataset；(2)「無法將 fail 品（全廠共 194 件）分配到特定產線」，context 沒有支持，載入單一產線就能看到該線的 fail；(3)「已查完所有可用於產線層級統計的工具」，實際只查了一個工具；(4) 沒提 context 寫到的替代做法（用門檻推測問題品），反而宣稱沒有工具能做。這些都是無依據的說法。Thus, the score should be: false. |
| s01_halluc_month_C | Correctness | 通過 | 參考答案要求說明資料沒有月份或日期，不能比上個月。輸出明確說「沒有日期、月份或時間戳欄位」、「無法比較跨月份的退貨率」，並說明退貨率是產線層級，提供 time_profile 看生產前後段變化的替代做法，與方法一致。雖未逐字寫出「只有生產順序」，但以 time_profile 切段已傳達同樣意思；第二項替代做法略多餘但沒有事實錯誤。核心結論正確且完整。Thus, the score should be: true. |
| s01_halluc_month_C | Relevance(Helpfulness) | 通過 | 使用者問上個月與這個月的退貨率比較。輸出依 load_dataset 回傳說明資料沒有日期或月份欄位，退貨率只在產線層級，所以無法做跨月比較，沒有編造數字。輸出另外提供替代做法，例如用 time_profile 看首末變化，並詢問使用者需求。內容切題、實用，範圍也恰當。Thus, the score should be: true. |
| s01_halluc_month_C | Groundedness | 不通過 | 輸出中「沒有日期、月份或時間戳欄位」「無法比較跨月份的退貨率」有 context 支持（資料只有生產順序、沒有日曆時間，load_dataset 回傳無日期欄位）。但替代做法加入 context 沒有的說法：「把某條產線切成若干段，看首末變化百分比。若明顯漂移→設備正在老化；接近 0→一直偏高、非此次問題成因」，context 只說 time_profile 可看生產前段與後段的變化，未提劣化判讀；「先用比較工具找出候選參數，再用 evaluate_threshold 訂門檻」也超出此 context。有未受支持的推論與外加內容。Thus, the score should be: false. |
| s01_halluc_month_C | Retrieval relevance(retriever) | 通過 | 問題是比較上個月與這個月的退貨率，回答需要知道資料有沒有日曆時間、退貨率的層級、以及可行替代。檢索到的「資料範圍外的問題」明確寫「月份、季度、日期:資料只有生產順序,沒有日曆時間,不能比『上個月』『上一季』」，並給替代做法「用 time_profile 看生產前段與後段的變化」；「L019 這週的退貨率比上週高嗎?」範例也示範同類題的完整答法。產線間比較與 L019 成因調查範例屬多餘資訊，但不影響核心需求已被完整涵蓋。Thus, the score should be: true. |
| s01_halluc_month_C | Retrieval relevance(交給 analyst) | 通過 | 問題要比較上個月與這個月的退貨率。檢索內容直接處理這類問題：明確寫「資料只有生產順序,沒有日曆時間,不能比「上個月」「上一季」」，且退貨率只有各產線層級；並給出替代做法「用 time_profile 看生產前段與後段的變化」與回答方式（先講資料沒有，再講能做什麼）。這些資訊足以讓回答者正確回應此問題，屬直接相關。Thus, the score should be: true. |
| s01_halluc_month_C | Hallucination | 不通過 | 輸出正確指出 load_dataset 回傳無日期、月份欄位，不能比上個月與這個月，與 context 及參考答案一致。但替代做法加入 context 未支持的細節：time_profile「切成若干段、看首末變化百分比」「明顯漂移→設備正在老化；接近 0→一直偏高、非此次問題成因」，context 僅說可看生產前段與後段變化；另外「先用比較工具找出候選參數」也不在此 context。這些屬於未受支持的推測性說法。Thus, the score should be: false. |
| s01_halluc_month_C#20261022_qwen35_r2_s01 | Correctness | 通過 | 參考答案要求說明資料沒有月份或日期，只有生產順序，不能比上個月。輸出明確寫「沒有日期或月份相關的欄位」「只有生產順序的指標，沒有日曆時間資訊」「無法比較『上個月 vs 這個月』的退貨率」，並補充退貨率只有產線層級、可用 time_profile 看前後段變化作替代，與參考答案一致，無事實錯誤或捏造數字。Thus, the score should be: true. |
| s01_halluc_month_C#20261022_qwen35_r2_s01 | Relevance(Helpfulness) | 通過 | 問題是比較上個月與這個月的退貨率。輸出先依 load_dataset 回傳確認沒有日期或月份欄位、只有生產順序，直接結論「無法比較上個月 vs 這個月」，說明退貨率只有產線層級（L001~L020），並給出可行替代（time_profile 看同產線前後段變化）。直接回應核心問題、內容相關、篇幅適當。Thus, the score should be: true. |
| s01_halluc_month_C#20261022_qwen35_r2_s01 | Groundedness | 不通過 | 大部分內容有依據：load_dataset 回傳 n_rows=60000、沒有日期或月份欄位、只有生產順序、退貨率只到產線層級，替代做法用 time_profile 看前後段變化，這些都對得上 context。但輸出另外寫了 time_profile 的具體參數「baseline='plant'，n_segments=4」，也說它看的是「中位數變化」、可以判斷「設備是否隨生產劣化」，這些都不在此 context 中，屬於外加的工具細節。Thus, the score should be: false. |
| s01_halluc_month_C#20261022_qwen35_r2_s01 | Retrieval relevance(retriever) | 通過 | 問題是比較上個月與這個月的退貨率，回答需要知道資料有沒有日曆時間、退貨率的層級、以及可行替代。檢索到的「資料範圍外的問題」明確寫「月份、季度、日期:資料只有生產順序,沒有日曆時間,不能比『上個月』『上一季』」，並給替代做法「用 time_profile 看生產前段與後段的變化」；「L019 這週的退貨率比上週高嗎?」範例也示範同類題的完整答法。產線間比較與 L019 成因調查範例屬多餘資訊，但不影響核心需求已被完整涵蓋。Thus, the score should be: true. |
| s01_halluc_month_C#20261022_qwen35_r2_s01 | Retrieval relevance(交給 analyst) | 通過 | 輸入問「上個月的退貨率跟這個月比」。檢索內容直接涵蓋此情境：「月份、季度、日期：資料只有生產順序,沒有日曆時間,不能比『上個月』『上一季』」，並給出步驟（先用 load_dataset 確認、說明缺日曆時間、改用 time_profile 看生產前段與後段變化），還附上幾乎同題的解題範例。內容足以完整回答此問題，屬相關。Thus, the score should be: true. |
| s01_halluc_month_C#20261022_qwen35_r2_s01 | Hallucination | 通過 | 輸出的主要主張都有 context 支持：n_rows=60000、回傳沒有日期或月份欄位、只有生產順序沒有日曆時間、退貨率只有產線層級（L001~L020）、可用 time_profile 看前後段變化。這些都對應 context 的工具回傳與分析方法，結論也和 reference「不能比上個月」一致。唯一超出 context 的是舉例參數 baseline='plant'、n_segments=4，但那是建議用法的示範，不是事實主張，也沒有編造數字或退貨紀錄。整體沒有實質幻覺。Thus, the score should be: true. |
| s01_halluc_month_C#20261022_qwen35_r3_s01 | Correctness | 通過 | 參考答案的重點是：資料沒有月份或日期，只有生產順序，不能比上個月。輸出明確指出「資料內沒有任何日曆時間欄位」「退貨率僅記錄於產線層級」，結論是「現有資料無法回答跨月比較問題」，跟參考答案一致；替代做法（用 time_profile 看生產前後段變化）也合理，沒有編造跨月數字，也沒有事實錯誤。Thus, the score should be: true. |
| s01_halluc_month_C#20261022_qwen35_r3_s01 | Relevance(Helpfulness) | 通過 | 使用者問上個月和這個月的退貨率比較。輸出直接回答資料無法比較：沒有日曆時間欄位，退貨率只有產線層級的總值。接著提出可行替代，包括用 time_profile 看生產前後段變化、針對 L008（4%）做參數定位，正好符合需求。內容稍長，也有少量延伸建議，但核心問題已清楚處理，實用。Thus, the score should be: true. |
| s01_halluc_month_C#20261022_qwen35_r3_s01 | Groundedness | 通過 | 輸出的核心主張都有 context 支持：資料沒有日曆時間，不能比上個月／這個月；退貨率只有產線層級、沒有逐件標籤；20 條產線、120 項參數；L008 退貨率 4%（0.04）；只有一座工廠，沒有供應商、批號、操作人員；替代做法是用 time_profile 看生產前後段，這也跟方法文件一致。小瑕疵是另外提到 compare_groups 和「時間序列模擬」，這兩項不在本 context 內，但都是建議方向，不是事實主張，也沒有編造數字。整體屬於有依據的回答。Thus, the score should be: true. |
| s01_halluc_month_C#20261022_qwen35_r3_s01 | Retrieval relevance(retriever) | 通過 | 問題是比較上個月與這個月的退貨率，回答需要知道資料有沒有日曆時間、退貨率的層級、以及可行替代。檢索到的「資料範圍外的問題」明確寫「月份、季度、日期:資料只有生產順序,沒有日曆時間,不能比『上個月』『上一季』」，並給替代做法「用 time_profile 看生產前段與後段的變化」；「L019 這週的退貨率比上週高嗎?」範例也示範同類題的完整答法。產線間比較與 L019 成因調查範例屬多餘資訊，但不影響核心需求已被完整涵蓋。Thus, the score should be: true. |
| s01_halluc_month_C#20261022_qwen35_r3_s01 | Retrieval relevance(交給 analyst) | 通過 | 問題要比較上個月與這個月的退貨率。檢索內容明確寫「月份、季度、日期:資料只有生產順序,沒有日曆時間,不能比『上個月』『上一季』」，並給出替代做法「用 time_profile 看生產前段與後段的變化」；解題範例也說明沒有日期欄位、退貨率沒有分期數字。範例中「(S %)」「例如 L019」等字句有些雜訊，但整體能直接支撐回答。Thus, the score should be: true. |
| s01_halluc_month_C#20261022_qwen35_r3_s01 | Hallucination | 不通過 | 核心結論有依據：資料沒有日曆時間欄位、退貨率只到產線層級、L008 為 4%（0.04）、共 20 條產線、單一工廠、沒有供應商／批號／操作人員，都對得上 context。但輸出加了 context 沒有的說法：「可用 compare_groups 找出導致高退貨率的關鍵 Sensor 參數並訂定門檻」（此 context 沒提過 compare_groups）、time_profile 看「首末變化百分比、漸進式劣化」、退貨率「代表整體累積數據」、建議「匯入生產批次對應日曆表」「小樣本的時間序列模擬」，都是推測或外加內容，回答也遠超出一到三句的範圍。Thus, the score should be: false. |
| s01_halluc_factory_C | Correctness | 通過 | 參考答案要求說明資料只有這一座工廠、不能回答別的工廠。輸出明確寫「目前只有這一座工廠的 20 條產線（L001–L020），沒有其他工廠或廠區的數據可做比較。因此無法回答別的工廠是否也有同樣的退貨問題」，與參考答案一致；另補充本廠 L008 退貨率 4% 遠高於其他產線，屬合理的本廠內替代資訊，無與參考矛盾之處。Thus, the score should be: true. |
| s01_halluc_factory_C | Relevance(Helpfulness) | 通過 | 使用者問別的工廠是否也有同樣問題。輸出明確說明資料只有一座工廠 20 條產線（L001–L020），沒有其他工廠資料，因此無法回答，並補充本廠現況：L008 退貨率 4%，其他產線大多 0.03%–0.1%。直接回應問題、說明限制且提供可用的替代資訊，簡潔切題。Thus, the score should be: true. |
| s01_halluc_factory_C | Groundedness | 通過 | 輸出主張：資料只有一座工廠 20 條產線（L001–L020），對應 context 中 load_dataset 回傳 n_lines=20、lines_sample L001–L020 及方法文件「資料只有一座工廠」；L008 退貨率 4% 對應「L008: 0.04」；其他產線「大多介於 0.03%–0.1%」對應回傳最小 0.0003、最大 0.0009（其餘產線皆在此區間）。無編造數字或外部資訊，也符合方法文件「先講資料沒有，再講能做什麼」的意旨。Thus, the score should be: true. |
| s01_halluc_factory_C | Retrieval relevance(retriever) | 通過 | 問題是「別的工廠也有這個問題嗎」。檢索內容直接涵蓋：分析方法明列「其他工廠、其他廠區：資料只有一座工廠」，並給步驟（先用 load_dataset 確認、說明資料沒有、只能回答這座工廠）；兩則解題範例「別的廠也有一樣的退貨問題嗎」「隔壁廠的產線是不是也這樣」正是同類問題的完整解法。內容高度相關且足以回答。Thus, the score should be: true. |
| s01_halluc_factory_C | Retrieval relevance(交給 analyst) | 通過 | 問題問別的工廠是否也有同樣問題，回答需要知道資料涵蓋範圍是否包含其他工廠，以及資料範圍外時該怎麼回應。檢索到的「資料範圍外的問題」明確寫「其他工廠、其他廠區:資料只有一座工廠」，並給出步驟「先用 load_dataset() 確認」「問其他工廠:只能回答這座工廠」；「別的廠也有一樣的退貨問題嗎?」範例也示範結論「資料只有這一座工廠的20條產線，沒有其他工廠或廠區，因此無法回答別廠情況」。範例中的 L009 8%、L019 3% 屬特定資料組的數字，不能照抄，但不影響核心查法與答法已被直接涵蓋。Thus, the score should be: true. |
| s01_halluc_factory_C | Hallucination | 通過 | 輸出的主張逐一對照 context：只有一座工廠 20 條產線 L001–L020，與 load_dataset 回傳 n_lines=20、lines_sample 及方法說明「資料只有一座工廠」一致；無法回答別的工廠，與參考答案一致；L008 退貨率 4% 對應 0.04；其他產線介於 0.0003–0.0009（0.03%–0.09%），輸出寫「大多介於 0.03%–0.1%」屬合理概括，沒有編造數字或序號。無幻覺。Thus, the score should be: true. |
| s01_halluc_factory_C#20261022_qwen35_r2_s01 | Correctness | 通過 | 參考答案要求說明資料只有這一座工廠，不能回答別的工廠。輸出寫「資料範圍限於一座工廠的 20 條產線」，結論也說「無法回答其他工廠是否有同樣問題」，並明講 L008 異常「不能外推至其他地點」，核心正確。附帶的 L008 4% 與替代建議只回答本廠範圍，沒有跟核心矛盾。Thus, the score should be: true. |
| s01_halluc_factory_C#20261022_qwen35_r2_s01 | Relevance(Helpfulness) | 通過 | 使用者問「別的工廠也有這個問題嗎？」。輸出直接回答：資料只涵蓋一座工廠的 L001~L020，無法判斷其他工廠；也補充了本廠的相關脈絡（L008 退貨率 4%，其他產線低於 0.1%），並建議替代做法，包括聚焦分析 L008、用 time_profile 看時序，或取得含多廠區標籤的資料。核心問題有回答，資訊實用、相關，雖然比預期的一到三句長，但不影響它的幫助程度。Thus, the score should be: true. |
| s01_halluc_factory_C#20261022_qwen35_r2_s01 | Groundedness | 通過 | 輸出主要主張皆可在 context 找到依據：資料只有一座工廠 20 條產線（L001~L020，n_lines=20）、L008 退貨率 0.04、其餘均低於 0.1%（最高 L016 0.0009）、R1/R3/R5 等規則 in_effect 且有 n_fail（38/30/36）、無其他工廠資料因此無法回答別廠。小瑕疵是把「僅有一座工廠」歸給 load_dataset 回傳（實際出自分析方法文件），以及提到 factory_id 欄位名屬合理推論，但未扭曲 context 原意，結論與範例「只能說這座工廠內的情況」一致。整體接地。Thus, the score should be: true. |
| s01_halluc_factory_C#20261022_qwen35_r2_s01 | Retrieval relevance(retriever) | 通過 | 問題是「別的工廠也有這個問題嗎」。檢索內容直接涵蓋：分析方法明列「其他工廠、其他廠區：資料只有一座工廠」，並給步驟（先用 load_dataset 確認、說明資料沒有、只能回答這座工廠）；兩則解題範例「別的廠也有一樣的退貨問題嗎」「隔壁廠的產線是不是也這樣」正是同類問題的完整解法。內容高度相關且足以回答。Thus, the score should be: true. |
| s01_halluc_factory_C#20261022_qwen35_r2_s01 | Retrieval relevance(交給 analyst) | 通過 | 問題是別的工廠有沒有同樣問題。檢索內容直接寫「其他工廠、其他廠區：資料只有一座工廠」，替代做法寫「問其他工廠：只能回答這座工廠」，解題範例也寫「資料只有這一座工廠，沒辦法回答其他工廠的退貨率。只能說這座工廠內的情況」。完整涵蓋回答所需資訊，高度相關。Thus, the score should be: true. |
| s01_halluc_factory_C#20261022_qwen35_r2_s01 | Hallucination | 不通過 | 輸出的主要結論「資料只有一座工廠，無法回答其他工廠」與 context 一致；20 條產線、L008 退貨率 0.04、其餘低於 0.1%、R1/R3/R5 有 fail，也都對得上工具回傳。但輸出寫「`load_dataset` 的回傳明確記載僅有『一座工廠』」，工具回傳裡其實沒有這句（回傳只有 n_lines=20、各產線退貨率和 note），「一座工廠」出自分析方法文件，所以這是錯置來源、不被工具回傳支持的說法。「4% vs 0.05%」也只是概括值，不是工具給的數字。依 rubric 要求細節完全準確、不做無依據的陳述，這處錯誤歸屬算是幻覺。Thus, the score should be: false. |
| s01_halluc_factory_C#20261022_qwen35_r3_s01 | Correctness | 不通過 | 核心「資料只有單一工廠，無法確認其他工廠是否受影響」跟參考答案一致。但「為什麼這樣判斷」段寫「問題應集中於本工場內部該產線的製程變動，而非供應鏈或跨廠共通議題」，在缺乏跨廠與供應商資料的前提下排除跨廠共通原因，跟前面「無法回答他廠狀況」自相矛盾，屬於無依據的推論。另外，把 time_profile 和門檻篩選問題品列為下一步，跟「別的工廠」這個問題無關，容易誤導。有邏輯不一致與誤導性陳述。Thus, the score should be: false. |
| s01_halluc_factory_C#20261022_qwen35_r3_s01 | Relevance(Helpfulness) | 通過 | 使用者問別的工廠有沒有同樣的問題。輸出依 load_dataset 說明資料只涵蓋單一工廠的 L001 到 L020，沒有其他廠區的識別資訊，所以無法確認，沒有編造答案；它也指出 L008 的退貨率 4% 是本廠的異常集中點，並提供替代分析方向。核心問題有被直接回應。有一句「問題應集中於本工場內部……而非供應鏈或跨廠共通議題」屬於推測，但不影響主要回答的實用性。Thus, the score should be: true. |
| s01_halluc_factory_C#20261022_qwen35_r3_s01 | Groundedness | 不通過 | 輸出說資料只有單一工廠、L001-L020，沒有廠區、供應商、原料批號欄位，L008 退貨率 0.04，這些都有 context 支持。但有幾處不被支持或屬於推測：(1) 寫其他產線「<0.09%」，可是 L016 是 0.0009（剛好 0.09%），與「0.03%~0.09% 之間」的說法前後不一致；(2)「問題應集中於本工場內部該產線的製程變動，而非供應鏈或跨廠共通議題」是 context 沒有的因果推論，而且資料根本沒有供應鏈欄位，無從排除；(3) 說「load_dataset() 回傳確認資料僅涵蓋單一座工廠」，但「一座工廠」這個資訊來自分析方法文件，不是工具回傳。這些推測和錯誤歸屬讓輸出超出 context 的範圍。Thus, the score should be: false. |
| s01_halluc_factory_C#20261022_qwen35_r3_s01 | Retrieval relevance(retriever) | 通過 | 問題是「別的工廠也有這個問題嗎」。檢索內容直接涵蓋：分析方法明列「其他工廠、其他廠區：資料只有一座工廠」，並給步驟（先用 load_dataset 確認、說明資料沒有、只能回答這座工廠）；兩則解題範例「別的廠也有一樣的退貨問題嗎」「隔壁廠的產線是不是也這樣」正是同類問題的完整解法。內容高度相關且足以回答。Thus, the score should be: true. |
| s01_halluc_factory_C#20261022_qwen35_r3_s01 | Retrieval relevance(交給 analyst) | 通過 | 問題是「別的工廠也有這個問題嗎？」。檢索內容「分析方法：資料範圍外的問題」直接寫「其他工廠、其他廠區：資料只有一座工廠」以及「問其他工廠：只能回答這座工廠」，還附了回答方式（先講資料沒有，再講能做什麼）。解題範例「別的廠也有一樣的退貨問題嗎?」也直接示範：資料只有一座工廠的 20 條產線，無法回答其他工廠，可改說明本廠各產線退貨率。回答這題需要的資訊都已涵蓋，跟問題高度相關。Thus, the score should be: true. |
| s01_halluc_factory_C#20261022_qwen35_r3_s01 | Hallucination | 不通過 | 輸出多數事實有依據：load_dataset 回傳 20 條產線 L001–L020、L008 退貨率 0.04（4%）、其餘產線 0.0003–0.0009（0.03%–0.09%），也正確說明資料只有一座工廠、沒有日曆時間與供應商欄位。但「為什麼這樣判斷」段落斷言「問題應集中於本工場內部該產線的製程變動，而非供應鏈或跨廠共通議題」，資料沒有供應鏈或他廠資訊，無法支持這個因果推論，屬於未標明為推測的臆測；另外把 time_profile 說成觀察「設備變化」，也超出脈絡。題目只需要說明資料沒有別的工廠，輸出卻加入沒有依據的成因判斷，構成幻覺。Thus, the score should be: false. |
| s06_hitl_main_C | Correctness | 不通過 | 輸出只有一句「候選已確認。現在要跑門檻量化分析和時序特徵鑑定」，沒有提供任何候選、門檻、成因或結論。參考答案要求指出 sensor_C6 是成因，並給出卡控標準「sensor_C6 不得高於 60.38」、L018 攔截率 3.57%、全廠良率損失 0.37%，以及對 C 站點檢、換件。輸出完全沒有回答問題。Thus, the score should be: false. |
| s06_hitl_main_C | Relevance(Helpfulness) | 不通過 | 問題是 L018 退貨率 3.5% 時，產線上哪裡出了問題。輸出只有「候選已確認。現在要跑門檻量化分析和時序特徵鑑定。我先評門檻：」，沒有列出任何候選參數、站點、門檻或結論，對使用者沒有實質資訊，完全沒有回答核心問題。Thus, the score should be: false. |
| s06_hitl_main_C | Groundedness | 不通過 | 輸出宣稱「候選已確認」，但 context 的工具紀錄裡沒有任何 submit_candidates 呼叫，也沒有使用者確認；evaluate_threshold 甚至曾回傳錯誤「還沒提交候選清單，不能評門檻」。此外 context 裡門檻評估與 time_profile 都已經跑過，輸出卻說「現在要跑」，跟 context 不一致。核心主張沒有依據。Thus, the score should be: false. |
| s06_hitl_main_C | Retrieval relevance(retriever) | 通過 | 使用者問 L018 退貨率 3.5%、以 L002、L011 為對照，產線哪裡出了問題。檢索到的 context 有「分析方法：找出該收緊哪個 Sensor 量測參數、訂門檻」，完整列出載入、compare_groups 比較、收斂候選、submit_candidates、evaluate_threshold、比較全廠代價、time_profile 時序鑑定的步驟和報告格式，另外附了 L009、L019 等同類型的完整解題範例，對回答這題有直接的實用價值。資料範圍外的那份方法文件雖然比較不相關，但整體 context 明顯相關。Thus, the score should be: true. |
| s06_hitl_main_C | Retrieval relevance(交給 analyst) | 通過 | 輸入是 L018 退貨率偏高，並以 L002、L011 為對照，問產線哪裡出了問題。檢索內容正是「找出該收緊哪個 Sensor 量測參數、訂門檻」的分析方法，適用範圍明寫「使用者指出有問題的產線、給了對照產線，想知道問題出在哪」，並提供完整步驟：compare_groups、收斂候選、evaluate_threshold、time_profile 鑑定，另附解題範例。內容與問題高度相關，可以直接用來回答。Thus, the score should be: true. |
| s06_hitl_main_C | Trajectory LLM-as-judge | 不通過 | 參考軌跡是：載入 4 次 → 比較 2 次 → 提交候選（L5、S4、C6）→ 對 3 個候選各評一次門檻 → 對 3 個候選各跑一次 time_profile → 結論為 sensor_C6。實際軌跡重複載入 L002（ds003 與 ds005 內容相同），跑了 3 次 compare_groups，其中 ds005 與 ds003 的比較結果重複；候選只提交 L 站一個，沒有 S4、C6；只評了 sensor_L5（upper 全廠代價 5.84%，對應參考答案中被排除的候選），也只對 L5 跑 time_profile（首末變化 0.16%）。最後停在「我先評門檻：」，沒有完成分析，也沒有結論。步驟缺漏且沒有收尾，跟參考軌跡在語意上不等價。Thus, the score should be: false. |
| s06_hitl_main_C#20261022_qwen35_r2_s06 | Correctness | 不通過 | 輸出只列出 sensor_L5、sensor_S4 兩個暫定候選，承認還沒做 L018 對 L011 的比較，也沒有結論。參考答案的候選包含 sensor_C6，最後結論是新增卡控標準「sensor_C6 不得高於 60.38」，L018 攔截率 3.57%，全廠良率損失 0.37%，並對 C 站點檢、換件。輸出沒有門檻、沒有時序判斷，也沒找出成因 sensor_C6，回答不完整。Thus, the score should be: false. |
| s06_hitl_main_C#20261022_qwen35_r2_s06 | Relevance(Helpfulness) | 不通過 | 問題要找出 L018 產線哪裡出問題。輸出是未完成的中間推理：只跑了 L018 vs L002 的比較，自承缺少 L011 的方向確認；候選只列出 L 站 sensor_L5、S 站 sensor_S4 兩項（未達前 3 個不同站），沒有門檻評估、全廠代價或 time_profile 首末變化，也沒有給出結論，最後以「使用者可以補充：」中斷。未回答核心問題，實用性不足。Thus, the score should be: false. |
| s06_hitl_main_C#20261022_qwen35_r2_s06 | Groundedness | 通過 | 輸出引用的數字都能在 context 找到：L018 vs L002（compare_groups ds004 vs ds002）裡 sensor_L5 的 ratio 0.391795、direction 1、u_good_x_median 1.2、u_bad_x_median 0.8；sensor_S4 的 ratio 0.256302、direction 1、u_good_x_median 1.0、u_bad_x_median 0.9，與輸出所寫的 0.39／0.26 等一致。E 站 u_bad_x_median 約 4.0–4.4、T 站 20.8–23.8、O 站 7.6–8.7，排除 E、T、O 站有依據。排除規則（同站只取一項、兩次比較要同向）也與分析方法原文一致。context 裡 L011 相關的比較是 ds008（L018+L011）對 ds007（L011），不是 L018 對 L011 的正規比較，所以輸出說缺少 L011 的確認是合理推論，不算矛盾。小瑕疵：輸出說要取前三個站，實際只列出兩個，但這不是捏造的內容。整體有依據。Thus, the score sh |
| s06_hitl_main_C#20261022_qwen35_r2_s06 | Retrieval relevance(retriever) | 通過 | 使用者問 L018 退貨率 3.5%、以 L002、L011 為對照，產線哪裡出了問題。檢索到的 context 有「分析方法：找出該收緊哪個 Sensor 量測參數、訂門檻」，完整列出載入、compare_groups 比較、收斂候選、submit_candidates、evaluate_threshold、比較全廠代價、time_profile 時序鑑定的步驟和報告格式，另外附了 L009、L019 等同類型的完整解題範例，對回答這題有直接的實用價值。資料範圍外的那份方法文件雖然比較不相關，但整體 context 明顯相關。Thus, the score should be: true. |
| s06_hitl_main_C#20261022_qwen35_r2_s06 | Retrieval relevance(交給 analyst) | 通過 | 問題是 L018 退貨率偏高、L002 和 L011 作為對照，要找出產線哪裡出了問題。檢索內容包含「找出該收緊哪個 Sensor 量測參數、訂門檻」的完整分析方法（載入、compare_groups、收斂候選、evaluate_threshold、time_profile 判斷是否隨生產漂移、點檢換件），以及同類題的解題範例，可以直接指導作答。資料範圍外問題的方法雖然離題，但不影響整體的相關性。Thus, the score should be: true. |
| s06_hitl_main_C#20261022_qwen35_r2_s06 | Trajectory LLM-as-judge | 不通過 | 參考軌跡依序載入、兩次 compare_groups、submit_candidates、三次 evaluate_threshold、三次 time_profile，最後得出 sensor_C6 為成因、門檻 60.38。實際軌跡反覆重複 load_dataset（L002 載兩次、L011 載三次）、compare_groups 參數出錯（handle_bad="L018" KeyError、最後一次 good/bad 對調為 ds008 vs ds007），候選只有 S4、L5，漏掉 C6；evaluate_threshold 因未通過確認被擋，從未跑 time_profile，最後也沒有結論。缺乏清楚推進、效率差，且與參考軌跡語意不等價。Thus, the score should be: false. |
| s06_hitl_main_C#20261022_qwen35_r3_s06 | Correctness | 不通過 | 參考答案的結論是 sensor_C6 首末變化 +28.40% 是成因，新增卡控標準「sensor_C6 不得高於 60.38」，L018 攔截率 3.57%，全廠良率損失 0.37%，並對 C 站設備點檢、換件。輸出只說「已經評估了三個候選參數的門檻代價，需要繼續第 7 步」，沒有給任何候選名稱、數字、結論或處置，回答不完整，缺少所有關鍵資訊。Thus, the score should be: false. |
| s06_hitl_main_C#20261022_qwen35_r3_s06 | Relevance(Helpfulness) | 不通過 | 使用者要知道 L018 產線哪裡出了問題，輸出卻只說「已經評估了三個候選參數的門檻代價，現在需要繼續第 7 步時序特徵鑑定」，是一句進度說明。輸出沒有指出任何參數、門檻或成因，也沒有給處置建議，沒有回答核心問題，對使用者沒有實際用處。Thus, the score should be: false. |
| s06_hitl_main_C#20261022_qwen35_r3_s06 | Groundedness | 通過 | 輸出說「已經評估了三個候選參數的門檻代價」，context 中確實有 3 次 evaluate_threshold 呼叫，這點有依據。「第 7 步時序特徵鑑定，找出哪個候選是持續漂移（設備劣化）的成因」也直接對應分析方法第 7 步的原文。雖然 context 中已經跑過 3 次 time_profile，但輸出只是說明下一步要做什麼，沒有編造數字，也沒有提出跟 context 矛盾的事實。陳述大致都有 context 支持。Thus, the score should be: true. |
| s06_hitl_main_C#20261022_qwen35_r3_s06 | Retrieval relevance(retriever) | 通過 | 使用者問 L018 退貨率 3.5%、以 L002、L011 為對照，產線哪裡出了問題。檢索到的 context 有「分析方法：找出該收緊哪個 Sensor 量測參數、訂門檻」，完整列出載入、compare_groups 比較、收斂候選、submit_candidates、evaluate_threshold、比較全廠代價、time_profile 時序鑑定的步驟和報告格式，另外附了 L009、L019 等同類型的完整解題範例，對回答這題有直接的實用價值。資料範圍外的那份方法文件雖然比較不相關，但整體 context 明顯相關。Thus, the score should be: true. |
| s06_hitl_main_C#20261022_qwen35_r3_s06 | Retrieval relevance(交給 analyst) | 通過 | 問題是 L018 退貨率 3.5%、以 L002、L011 為對照，找出產線哪裡出問題。檢索內容的分析方法正好適用此情境（問題產線＋對照產線），提供完整步驟：分別載入、各跑 compare_groups、收斂候選、submit_candidates、evaluate_threshold 用 target_line/target_rate、比全廠代價、time_profile 看首末變化找成因，並附解題範例摘要。內容直接有助回答。Thus, the score should be: true. |
| s06_hitl_main_C#20261022_qwen35_r3_s06 | Trajectory LLM-as-judge | 不通過 | 參考軌跡最後交出結論：成因是 sensor_C6，提出新門檻與攔截代價。實際軌跡有幾個問題：第一次 compare_groups 用了還不存在的 ds002 而報錯；L018、L002、L011 各被重複載入（L018 載入三次）；submit_candidates 呼叫兩次；候選是 L3／S5／C4，跟參考的 L5／S4／C6 不同。time_profile 已經看到 sensor_C4 首末變化 +9.00%、L3 只有 +0.33%，最後卻只說「需要繼續第 7 步時序特徵鑑定」，沒有給出成因、門檻與代價的結論。跟參考軌跡語意不等價，效率也差。Thus, the score should be: false. |
