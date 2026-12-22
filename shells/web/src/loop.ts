// Agent Loop 的通用規則:事件 → 動作 → 時序圖上的一行。
//
// 只看「進到哪一站」「審核過不過」「呼叫了哪個工具」,不看題目、不讀內文。
// 重播的逐字紀錄先轉成跟即時執行一樣的事件(eventsFromRecord),再走同一套規則,
// 所以兩種畫面不會不同。tests/test_loop.py 用全部的重播紀錄守住這件事。
import type { RecordDetail, StreamEvent } from "./types";

export type Station = "retriever" | "crag" | "analyst" | "tools" | "reviewer" | "writer" | "user";
export const STATIONS: Station[] = ["retriever", "crag", "analyst", "tools", "reviewer", "writer", "user"];

export type Action =
  | "search" | "deliver" | "call" | "back" | "block"
  | "submit_candidates" | "reject_candidates" | "accept_candidates" | "force_candidates"
  | "submit_conclusion" | "reject_conclusion" | "accept_conclusion" | "force_conclusion"
  | "wait" | "reply" | "write" | "answer";

/** 顏色:ok 正常(藍)、no 退回(橘)、human 輪到人(深色) */
export type Tone = "ok" | "no" | "human";

export type Said =
  | { who: "user" | "agent"; text: string; seconds?: number }
  | { who: "problem"; kind: "incomplete" | "error" | "annotation"; text: string };

export interface Step {
  action: Action | null;      // null:只在對話出現(使用者的話、出錯、評估註解),不畫在時序圖上
  from: Station;
  to: Station;
  tone: Tone;
  tools?: string[];           // 呼叫工具:這一輪呼叫了哪些
  comment?: string;           // 退回、附意見放行:審核當下寫的原文;護欄攔下:程式的回覆
  said: Said[];
}

// 節點自己的結構化回報,不是分析工具
const STAGE_CALLS = new Set(["reviewing", "grading", "finish", "submit_candidates",
                             "gating", "planning", "solving", "resuming"]);
const CRAG_OFF = "CRAG 已關閉";
/** 護欄:候選還沒經使用者確認就要評門檻,程式不執行,回這一句(orchestrator/nodes/tools.py 的 GUARD_ERROR) */
export const GUARD = "還沒提交候選清單,不能評門檻";

/** 逐字紀錄 → 即時執行時伺服器會送的那些事件。 */
export function eventsFromRecord(detail: Pick<RecordDetail, "entries" | "notes">): StreamEvent[] {
  const read = (text: string): Record<string, any> => { try { return JSON.parse(text); } catch { return {}; } };
  const entries = detail.entries;
  const nodeName = (i: number) => String(read(entries[i].text).name ?? entries[i].tool ?? "");
  const out: StreamEvent[] = [];
  let node = "";
  entries.forEach((e, i) => {
    if (e.kind === "user") out.push({ kind: "user", data: { text: e.text } });
    else if (e.kind === "node") { node = nodeName(i); out.push({ kind: "node", data: { ...read(e.text), name: node } }); }
    else if (e.kind === "crag") out.push({ kind: "crag", data: read(e.text) });
    else if (e.kind === "tool_call" && e.tool === "reviewing") {
      // 沒通過、但下一站不是退回 analyst:退回到達上限,附上意見照現況交付
      const d = read(e.text);
      const next = entries.findIndex((x, j) => j > i && x.kind === "node");
      const forced = !d.pass && next >= 0 && nodeName(next) !== "analyst";
      out.push({ kind: "review", data: { passed: !!d.pass, forced, comment: String(d.comment ?? "") } });
    }
    else if (e.kind === "tool_call" && !STAGE_CALLS.has(e.tool ?? "")) out.push({ kind: "tool_call", data: { name: e.tool } });
    else if (e.kind === "tool_result") out.push({ kind: "tool_result", data: { name: e.tool, payload: read(e.text) } });
    // 收尾的站之後寫的是交付內容;其餘是分析過程中模型講的話,不顯示
    else if (e.kind === "assistant" && (node === "deliver" || node === "awaiting")) out.push({ kind: "final", data: { text: e.text } });
    else if (e.kind === "delivery") {
      const d = read(e.text);
      if (d.outcome !== "完成") out.push({ kind: "incomplete", data: { reason: d.reason } });
      out.push({ kind: "done", data: d });
    }
    for (const n of detail.notes ?? []) if (n.after === e.index) out.push({ kind: "annotation", data: { text: n.text } });
  });
  return out;
}

/** cragOff:選的模式沒有 CRAG。執行前就知道,時序圖才不會先畫到 crag 再改口。 */
export function toSteps(events: StreamEvent[], cragOff = events.some((e) => e.kind === "crag" && e.data.fallback === CRAG_OFF)): Step[] {
  const steps: Step[] = [];
  let node = "";
  let target: "candidates" | "conclusion" = "conclusion";
  let blocked = false;
  const add = (from: Station, to: Station, action: Action | null, tone: Tone = "ok", more: Partial<Step> = {}) => {
    steps.push({ from, to, action, tone, said: [], ...more });
  };
  const say = (said: Said) => {
    if (!steps.length) add("user", "user", null);
    steps[steps.length - 1].said.push(said);
  };
  for (const { kind, data } of events) {
    if (kind === "user") { add("user", "user", null); say({ who: "user", text: String(data.text ?? "") }); }
    else if (kind === "crag") add(cragOff ? "retriever" : "crag", "analyst", "deliver");
    else if (kind === "tool_call") steps[steps.length - 1]?.tools?.push(String(data.name));
    else if (kind === "tool_result") blocked ||= data.payload?.error === GUARD;
    else if (kind === "review") {
      const to: Station = target === "candidates" ? "user" : "writer";
      if (data.passed) add("reviewer", to, `accept_${target}`);
      else if (data.forced) add("reviewer", to, `force_${target}`, "no", { comment: String(data.comment ?? "") });
      else add("reviewer", "analyst", `reject_${target}`, "no", { comment: String(data.comment ?? "") });
    }
    else if (kind === "final") say({ who: "agent", text: String(data.text ?? "") });
    else if (kind === "annotation") say({ who: "problem", kind, text: String(data.text ?? "") });
    else if (kind === "error") say({ who: "problem", kind, text: String(data.message ?? "") });
    else if (kind === "incomplete") {
      const reason = String(data.reason ?? "");
      // 出錯時後端先送 error、再送收尾原因,內容重複就只留收尾原因
      const said = steps[steps.length - 1]?.said;
      const last = said?.[said.length - 1];
      if (last?.who === "problem" && last.kind === "error" && reason.includes(last.text)) said!.pop();
      say({ who: "problem", kind, text: reason });
    }
    else if (kind === "done") {
      const answer = steps.flatMap((s) => s.said).reverse().find((s) => s.who !== "problem");
      if (answer?.who === "agent") answer.seconds = Number(data.seconds ?? 0);
    }
    else if (kind === "node") {
      const name = String(data.name ?? "");
      if (name === "entry" && data.resuming) add("user", "analyst", "reply", "human");
      else if (name === "retriever") add("retriever", cragOff ? "retriever" : "crag", "search");
      else if (name === "tools") add("analyst", "tools", "call", "ok", { tools: [] });
      else if (name === "analyst" && node === "tools") {
        if (blocked) add("tools", "analyst", "block", "no", { comment: GUARD });
        else add("tools", "analyst", "back");
        blocked = false;
      }
      else if (name === "reviewer") {
        target = data.review_stage === "candidates" ? "candidates" : "conclusion";
        add("analyst", "reviewer", `submit_${target}`);
      }
      else if (name === "writer") add("writer", "writer", "write");
      else if (name === "awaiting") add("user", "user", "wait", "human");
      else if (name === "deliver") add("writer", "user", "answer");
      node = name;
    }
  }
  return steps;
}

/** 時序圖上的一行。連續的「呼叫工具、回傳數據」併成一行,tools 是實際呼叫的每一次;被護欄攔下的那次自成一行。 */
export interface Row { action: Action; from: Station; to: Station; tone: Tone; tools?: string[]; returned?: boolean; comment?: string }

export function toRows(steps: Step[]): Row[] {
  const rows: Row[] = [];
  const drawn = steps.filter((s) => s.action);
  drawn.forEach((s, i) => {
    const last = rows[rows.length - 1];
    if (s.action === "back" && last?.tools) last.returned = true;
    else if (s.action === "call" && last?.tools && drawn[i + 1]?.action !== "block") { last.tools = [...last.tools, ...(s.tools ?? [])]; last.returned = false; }
    else rows.push({ action: s.action!, from: s.from, to: s.to, tone: s.tone, comment: s.comment,
                     ...(s.tools ? { tools: [...s.tools], returned: false } : {}) });
  });
  return rows;
}

/** 可以展開看內容的行:呼叫了哪些工具、審核的意見,或護欄的回覆。 */
export const hasDetail = (r: Row) => !!r.tools?.length || !!r.comment;

/** 金鑰存好或清掉時,即時分析要做什麼。
 *  ask 開新對話、切到能跑的模式,可以直接提問(正在看重播也一樣);replay 回到重播;keep 不動自己的對話。 */
export function onKeyChange(s: { hasKey: boolean; replaying: boolean; running: boolean; talked: boolean }): "ask" | "replay" | "keep" {
  if (s.talked || (s.running && !s.replaying)) return "keep";
  if (s.hasKey) return "ask";
  return s.replaying ? "keep" : "replay";
}

export const isWaiting = (steps: Step[]) => steps[steps.length - 1]?.action === "wait";

export function reviewCounts(steps: Step[]) {
  const count = (word: string) => steps.filter((s) => s.action?.startsWith(word)).length;
  return { rejected: count("reject_"), accepted: count("accept_"), forced: count("force_") };
}
