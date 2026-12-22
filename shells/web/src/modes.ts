// 三種 RAG 模式,以及主頁的答對率。
//
// 代號對應後端 shells/api/routes/chat.py 的 MODES,以及評估的 A/B/C(scripts/eval_agent.py 的 GROUPS)。
import numbers from "./data/docs_numbers.json";

export type Mode = "naive" | "rerank" | "crag";

export interface ModeInfo {
  id: Mode;
  name: string;        // 畫面上的正式名稱
}

export const MODES: ModeInfo[] = [
  { id: "naive", name: "Naive RAG" },
  { id: "rerank", name: "Rerank RAG" },
  { id: "crag", name: "Corrective RAG (CRAG)" },
];

export const DEFAULT_MODE: Mode = "crag";

export const modeInfo = (id: Mode): ModeInfo => MODES.find((m) => m.id === id) ?? MODES[2];

export const isMode = (x: unknown): x is Mode => MODES.some((m) => m.id === x);

/** Rerank RAG 與 CRAG 要 Rerank 模型;記憶體不足的執行環境只能重播。 */
export const needsRerank = (id: Mode): boolean => id !== "naive";

// ── 答對率 ──────────────────────────────────────────────────────────

/** CRAG 的答對率。主頁與技術說明用同一份(scripts/export_docs_numbers.py) */
export const ACCURACY = numbers.accuracy;
export const pct = (r: { pass: number; n: number }): string => `${Math.round((r.pass / r.n) * 100)}%`;
