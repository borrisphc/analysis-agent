// 跟後端講話的地方,以及這個分頁的狀態保管處。
//
// 伺服器不記得任何事:狀態跟著請求出去、跟著回應回來,存在這裡與 sessionStorage。
// 關掉分頁就沒了 —— 那正是要的行為。
//
// 金鑰不在這裡面。它只活在 React 的記憶體,不寫 sessionStorage、不進狀態。
import { DEFAULT_MODE, isMode, type Mode } from "./modes";
import type {
  AppState, Capacity, Credentials, RecordDetail, Schema, StreamEvent,
} from "./types";

const STORE_KEY = "pa-state";
const MAX_ARCHIVE = 10;
const MAX_STORED_CHARS = 2_000_000;   // sessionStorage 約 5 MB,留餘裕

export class ApiError extends Error {
  /** HTTP 狀態碼;連不到伺服器時是 0 */
  constructor(message: string, readonly status = 0) {
    super(message);
  }
}

// HTTP header 只裝得下 latin-1。金鑰或模型名混到全形字元時請求根本送不出去,
// 所以在這裡先擋,給一句看得懂的話,不要讓瀏覽器丟一個看不懂的例外。
export function asciiOnly(label: string, value: string): void {
  if (/[^\x00-\xFF]/.test(value)) {
    throw new ApiError(`${label}含有非 ASCII 字元(常見原因是貼到全形符號)。請檢查後重新輸入。`);
  }
}

// ── 狀態 ──────────────────────────────────────────────────────────

// 預設那一組。真正的白名單向後端取,收到之前先用這個。
const FALLBACK_SEED = 1;

function blank(): AppState {
  return { seed: FALLBACK_SEED, mode: DEFAULT_MODE, oplog: [], checkpoint: "", record: "", record_name: "",
           record_started: "", questions: 0, usage: {}, archive: {} };
}

let state: AppState = load();

function load(): AppState {
  try {
    const raw = sessionStorage.getItem(STORE_KEY);
    if (raw) {
      const { agent_state: _old, ...saved } = JSON.parse(raw);   // 舊版的快照欄位,不再使用
      const merged = { ...blank(), ...saved };
      return isMode(merged.mode) ? merged : { ...merged, mode: DEFAULT_MODE };
    }
  } catch {
    /* 隱私模式或壞掉的內容:當作全新開始 */
  }
  return blank();
}

function persist(): void {
  try {
    let payload = JSON.stringify(state);
    // 塞不下就先丟最舊的存檔,再丟不下就整批放掉 —— 保管失敗不該讓畫面壞掉
    while (payload.length > MAX_STORED_CHARS && Object.keys(state.archive).length) {
      const oldest = Object.keys(state.archive).sort()[0];
      delete state.archive[oldest];
      payload = JSON.stringify(state);
    }
    sessionStorage.setItem(STORE_KEY, payload);
  } catch {
    /* 存不進去也要能繼續用,只是重整之後會從頭開始 */
  }
}

export function getState(): AppState {
  return state;
}

/** 開新對話:清掉對話,保留資料組與模式。 */
export function newConversation(): void {
  if (state.record && state.record_name) {
    state.archive[state.record_name] = state.record;
    const names = Object.keys(state.archive).sort();
    for (const name of names.slice(0, Math.max(0, names.length - MAX_ARCHIVE))) {
      delete state.archive[name];
    }
  }
  state = { ...state, checkpoint: "", record: "", record_name: "",
            record_started: "", questions: 0, usage: {} };
  persist();
}

/** 整個分頁重來,包含資料集識別碼。 */
export function resetAll(): void {
  state = blank();
  persist();
}

// ── 共用 ──────────────────────────────────────────────────────────

// 這幾種錯誤後端的說明對 User 沒用,換成引導;其餘(400、401 等)照後端的說明顯示
const GUIDANCE: Record<number, string> = {
  404: "文件不存在，請重新整理清單",
  500: "伺服器錯誤，請重新整理後再試",
  502: "伺服器錯誤，請重新整理後再試",
  503: "模型未下載，請執行 python -m scripts.fetch_model",
  504: "回應逾時，請稍後再試",
};
const UNREACHABLE = "無法連線到伺服器，請確認服務已啟動";

/** fetch 本身失敗(伺服器沒開、網路斷)時丟的是 TypeError,換成看得懂的話。 */
async function apiFetch(input: RequestInfo, init?: RequestInit): Promise<Response> {
  try {
    return await fetch(input, init);
  } catch {
    throw new ApiError(UNREACHABLE, 0);
  }
}

async function jsonOrThrow<T>(res: Response): Promise<T> {
  if (!res.ok) {
    let detail = `HTTP ${res.status}`;
    try {
      const body = await res.json();
      if (body?.detail) detail = String(body.detail);
    } catch {
      /* 回傳不是 JSON 就用狀態碼 */
    }
    throw new ApiError(GUIDANCE[res.status] ?? detail, res.status);
  }
  return (await res.json()) as T;
}

function credentialHeaders(cred: Credentials): Record<string, string> {
  asciiOnly("API 金鑰", cred.apiKey);
  asciiOnly("模型名稱", cred.model);
  asciiOnly("端點網址", cred.baseUrl);
  const headers: Record<string, string> = {
    "X-Api-Key": cred.apiKey,
    "X-Provider-Style": cred.style,
    "X-Model": cred.model,
  };
  if (cred.baseUrl) headers["X-Base-Url"] = cred.baseUrl;
  return headers;
}

// ── 常數與說明 ────────────────────────────────────────────────────

// 啟動後不會變,整頁共用一次請求。拿不到就當可用 —— 真的不能跑,送出時後端會回錯誤
let capacity: Promise<Capacity> | null = null;
export function getCapacity(): Promise<Capacity> {
  capacity ??= apiFetch("/api/health").then((r) => jsonOrThrow<Capacity>(r))
    .catch(() => ({ rerank: true, memory_gb: null, rerank_min_gb: 6 }));
  return capacity;
}

export async function getSchema(): Promise<Schema> {
  return jsonOrThrow<Schema>(await apiFetch(`/api/schema?seed=${state.seed}`));
}

/** 換模式。一段分析對話內模式不換(候選確認後接著跑的必須是同一個模式),所以換模式＝開新對話。 */
export function switchMode(mode: Mode): void {
  newConversation();
  state = { ...state, mode };
  persist();
}


// ── 供應商 ────────────────────────────────────────────────────────

export async function listModels(
  style: string, apiKey: string, baseUrl: string,
): Promise<{ models: string[]; hint: string }> {
  return jsonOrThrow(await apiFetch("/api/models", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ style, api_key: apiKey, base_url: baseUrl || null }),
  }));
}

// ── 紀錄 ──────────────────────────────────────────────────────────

export async function readDemoRecord(id: string): Promise<RecordDetail> {
  return jsonOrThrow<RecordDetail>(
    await apiFetch(`/api/records/${encodeURIComponent(id)}`));
}

// ── 分析對話 ──────────────────────────────────────────────────────

/**
 * 送出一個問題,把過程一則一則交給 onEvent。
 *
 * 不能用 EventSource —— 它只會 GET,也帶不了 header。所以自己讀 fetch 的串流,
 * 照 SSE 的格式切:空白行分隔一則,event: 是種類,data: 是內容。
 *
 * 最後一個 done 事件帶回新的狀態,在這裡收下並保存。
 */
export async function ask(
  question: string,
  cred: Credentials,
  onEvent: (event: StreamEvent) => void,
  signal?: AbortSignal,
): Promise<void> {
  const res = await fetch("/api/chat", {
    method: "POST",
    headers: { "Content-Type": "application/json", ...credentialHeaders(cred) },
    body: JSON.stringify({
      question,
      seed: state.seed,
      mode: state.mode,
      oplog: state.oplog,
      checkpoint: state.checkpoint,
      record: state.record,
      record_name: state.record_name,
      record_started: state.record_started,
      questions: state.questions,
      usage: state.usage,
    }),
    signal,
  });
  if (!res.ok || !res.body) {
    await jsonOrThrow(res);
    throw new ApiError("伺服器沒有回傳串流。");
  }

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    let cut: number;
    while ((cut = buffer.indexOf("\n\n")) !== -1) {
      const block = buffer.slice(0, cut);
      buffer = buffer.slice(cut + 2);
      const parsed = parseBlock(block);
      if (!parsed) continue;
      if (parsed.kind === "done" && parsed.data.state) {
        state = { ...state, ...parsed.data.state };
        persist();
      }
      onEvent(parsed);
    }
  }
}

function parseBlock(block: string): StreamEvent | null {
  let kind = "";
  const dataLines: string[] = [];
  for (const line of block.split("\n")) {
    if (line.startsWith("event: ")) kind = line.slice(7).trim();
    else if (line.startsWith("data: ")) dataLines.push(line.slice(6));
  }
  if (!kind) return null;
  try {
    return { kind: kind as StreamEvent["kind"], data: JSON.parse(dataLines.join("\n")) };
  } catch {
    return { kind: kind as StreamEvent["kind"], data: { raw: dataLines.join("\n") } };
  }
}
