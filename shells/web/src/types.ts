import type { Mode } from "./modes";

// 後端回傳的形狀。

export type Style = "anthropic" | "openai_compatible";

export interface Credentials {
  style: Style;
  apiKey: string;
  model: string;
  baseUrl: string;
}

export interface Schema {
  columns: string[];
  families: string[];
  family_columns: Record<string, string[]>;
  lines: string[];
  focus_lines: string[];
  line_col: string;
  order_col: string;
  operators: string[];
  styles: { value: Style; label: string; needs_base_url: boolean }[];
  limits: {
    time_profile_max_lines: number;
    compare_groups_max_top_n: number;
    max_rows_listed: number;
  };
}

// ── 紀錄 ──────────────────────────────────────────────────────────

export type EntryKind = "user" | "assistant" | "thinking" | "tool_call" | "tool_result"
  | "node" | "cases" | "crag" | "delivery";   // 後四種是重播用的:節點、檢索、CRAG、交付

export interface Entry {
  index: number;
  kind: EntryKind;
  text: string;
  tool: string | null;
}

export interface RecordSummary {
  id: string;
  name: string;
  source: "demo" | "session";
  label: string;
  meta: Record<string, string>;
}

export interface RecordDetail extends RecordSummary {
  entries: Entry[];
  notes?: { after: number; text: string }[];   // 紅字註解:評估判為答錯的紀錄才有,播到第 after 則之後出現
}

// ── 對話串流 ──────────────────────────────────────────────────────

export type StreamKind =
  | "user" | "status" | "thinking" | "text" | "assistant_done"
  | "tool_call" | "tool_result" | "final" | "incomplete" | "error"
  | "finished" | "done"
  | "node" | "cases" | "crag" | "review"    // node:進入哪個節點,附 State 摘要(流程圖與 State 檢視用)
  | "annotation";                          // 重播專用:評估答錯處的紅字註解

export interface StreamEvent {
  kind: StreamKind;
  data: Record<string, any>;
}

// ── 這個分頁保管的狀態 ─────────────────────────────────────────────
//
// 伺服器不記得任何事,所以這些東西跟著請求往返。金鑰不在裡面。

/** 一個會產生資料集識別碼的操作。重跑它就會得到同一個識別碼。 */
export interface OpStep {
  tool: "load_dataset" | "filter_dataset";
  [key: string]: unknown;
}

export interface AppState {
  seed: number;            // 這個分頁在看哪一組模擬資料
  mode: Mode;              // RAG 模式(Naive / Rerank / Corrective)。一段分析對話內不換
  oplog: OpStep[];
  checkpoint: string;      // 圖的 checkpoint(LangGraph 原生格式,編碼成字串)。停在候選時從這裡接著跑
  record: string;          // 目前這個對話的逐字稿(markdown 全文)
  record_name: string;
  record_started: string;
  questions: number;
  usage: Record<string, number>;
  archive: Record<string, string>;   // 先前對話的逐字稿。只在瀏覽器,不送伺服器
}

/** /api/health:此執行環境開不開 Rerank(後端 knowledge/capacity.py)。 */
export interface Capacity {
  rerank: boolean;
  memory_gb: number | null;
  rerank_min_gb: number;
}
