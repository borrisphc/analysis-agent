// 即時分析:左邊是 Agent Loop 的時序圖,右邊是一般的對話框。
//
// 重播與即時執行是同一個畫面:兩邊都變成同一種事件,走 loop.ts 的同一套規則。
// 重播一步一步放出來;即時執行是伺服器送到哪就畫到哪。
// 送出鍵只在輪到使用者按的時候發光。
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { ask, getCapacity, newConversation, readDemoRecord, resetAll, switchMode } from "../api";
import CARDS from "../data/live_cards.json";
import { STATIONS, eventsFromRecord, hasDetail, isWaiting, reviewCounts, toRows, toSteps,
         type Row, type Said, type Step } from "../loop";
import { MODES, modeInfo, needsRerank, type Mode } from "../modes";
import { DOCS_PATH, HOME_PATH, LIVE_PATH, type Lang } from "../route";
import type { Capacity, Credentials, RecordDetail, StreamEvent } from "../types";
import Link from "./Link";
import { ACTION_NAMES, Icon as StationIcon, stationName, type IconName } from "./stations";
import "../live.css";

/** 技術說明按下的重播:切到這一頁播放。nonce 讓同一份可以連按兩次。 */
export interface ReplayRequest { id: string; nonce: number }

interface Words {
  brand: string; docs: string; live: string; noKey: string; settings: string; other: string;
  chat: string; chatNote: string; cards: string[];
  placeholder: string; send: string; count: (left: number) => string; fresh: string;
  replay: string; running: string; needKey: string; needMemory: string; seconds: (s: number) => string;
  reviews: (total: number) => string; rejected: (n: number) => string; accepted: (n: number) => string; forced: (n: number) => string;
  comma: string; problem: Record<"incomplete" | "error" | "annotation", string>;
  tool: Record<string, string>;
}
const T: Record<Lang, Words> = {
  zh: {
    brand: "製程異常根因分析 Agent", docs: "技術說明", live: "即時分析", noKey: "未設定金鑰", settings: "設定", other: "English",
    chat: "對話", chatNote: "", cards: ["找根因", "查詢事實", "資料範圍外"],
    placeholder: "輸入訊息", send: "送出", count: (n) => `送出（${n}）`, fresh: "開新對話",
    replay: "重播", running: "即時", needKey: "（未設定金鑰）", needMemory: "（記憶體不足）", seconds: (s) => `${s} 秒`,
    reviews: (n) => `審核 ${n} 次：`, rejected: (n) => `退回 ${n}`, accepted: (n) => `接受 ${n}`, forced: (n) => `附意見放行 ${n}`,
    comma: "、", problem: { incomplete: "未完成", error: "執行錯誤", annotation: "評估註解" },
    tool: {
      load_dataset: "載入全廠或指定產線",
      filter_dataset: "依條件篩出一部分資料",
      describe_columns: "列出各參數的統計",
      compare_groups: "兩組資料逐項比較",
      evaluate_threshold: "套一個門檻，看各產線被攔掉多少",
      time_profile: "依生產順序，看參數隨時間的變化",
    },
  },
  en: {
    brand: "Process-Anomaly Root-Cause Analysis Agent", docs: "Technical notes", live: "Live analysis",
    noKey: "No API key", settings: "Settings", other: "中文",
    chat: "Conversation", chatNote: "in Chinese", cards: ["Find root cause", "Look up a fact", "Out of scope"],
    placeholder: "Type a message", send: "Send", count: (n) => `Send (${n})`, fresh: "New conversation",
    replay: "Replay", running: "Live", needKey: " (no API key)", needMemory: " (not enough memory)", seconds: (s) => `${s} s`,
    reviews: (n) => `${n} review${n > 1 ? "s" : ""}: `, rejected: (n) => `${n} rejected`, accepted: (n) => `${n} accepted`,
    forced: (n) => `${n} passed with comments`,
    comma: ", ", problem: { incomplete: "Incomplete", error: "Run failed", annotation: "Evaluation note" },
    tool: {
      load_dataset: "Load the plant or selected lines",
      filter_dataset: "Filter a subset by condition",
      describe_columns: "Summarize each parameter",
      compare_groups: "Compare two groups by parameter",
      evaluate_threshold: "Apply a limit, see the share cut per line",
      time_profile: "Show change over production order",
    },
  },
};

const Icon = ({ name }: { name: IconName }) => <StationIcon name={name} className="lv-icon" />;

// ── 時序圖 ──────────────────────────────────────────────────────────

const center = (station: number) => ((station + 0.5) / STATIONS.length) * 100;

function Sequence({ rows, current, lang, selected, onSelect }: {
  rows: Row[]; current: Step | undefined; lang: Lang; selected: number; onSelect: (i: number) => void;
}) {
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => { if (box.current) box.current.scrollTop = box.current.scrollHeight; }, [rows.length]);
  return (
    <>
      <div className="lv-lanes">
        {STATIONS.map((s) => (
          <span key={s} className={current?.to === s ? `cur ${current.tone}` : ""}><Icon name={s} />{stationName(s, lang)}</span>
        ))}
      </div>
      <div className="lv-rows" ref={box}>
        {rows.map((r, i) => {
          const a = STATIONS.indexOf(r.from), b = STATIONS.indexOf(r.to);
          const label = <>{ACTION_NAMES[lang][r.action]}{!!r.tools?.length && <span className="times">×{r.tools.length}</span>}</>;
          return (
            <div key={i} className={`lv-row ${r.tone} ${a === b ? "self" : ""} ${i === rows.length - 1 ? "last" : ""}`}>
              {a !== b && (
                <i className={`${b > a ? "right" : "left"} ${r.returned ? "both" : ""}`}
                   style={{ left: `calc(${center(Math.min(a, b))}% + 4px)`, width: `calc(${(Math.abs(b - a) / STATIONS.length) * 100}% - 8px)` }} />
              )}
              <span className={`label ${a + b < 2 ? "first" : ""}`} style={a === b && b === STATIONS.length - 1 ? { right: 6, transform: "none" } : { left: `${(center(a) + center(b)) / 2}%` }}>
                {hasDetail(r)
                  ? <button type="button" aria-pressed={selected === i} onClick={() => onSelect(i)}>{label}</button>
                  : label}
              </span>
            </div>
          );
        })}
      </div>
    </>
  );
}

/** 時序圖下方:只顯示一項,用了哪些工具、審核的意見,或護欄的回覆。 */
function Detail({ row, t, lang }: { row: Row; t: Words; lang: Lang }) {
  const counts = new Map<string, number>();
  for (const name of row.tools ?? []) counts.set(name, (counts.get(name) ?? 0) + 1);
  return (
    <div className={`lv-detail ${row.tone}`}>
      <h3>{ACTION_NAMES[lang][row.action]}{!!row.tools?.length && <span className="times">×{row.tools.length}</span>}</h3>
      {row.comment ? <p>{row.comment}</p> : (
        <table><tbody>
          {[...counts].map(([name, n]) => <tr key={name}><td><code>{name}</code></td><td>{t.tool[name] ?? ""}</td><td>×{n}</td></tr>)}
        </tbody></table>
      )}
    </div>
  );
}

// ── 對話 ────────────────────────────────────────────────────────────

/** 回答。報告依「## 標題」分段:結論直接顯示,題目不重複,其餘收合。
 *  markdown 轉成 React 元素,不吃原始 HTML —— 內容是模型寫的,不能讓它塞 HTML 進頁面。 */
function Answer({ text }: { text: string }) {
  const md = (s: string) => <ReactMarkdown remarkPlugins={[remarkGfm]}>{s}</ReactMarkdown>;
  const parts = text.split(/^## +(.+)$/m);          // [前言, 標題1, 內容1, 標題2, 內容2, ...]
  if (parts.length < 3) return <p>{text}</p>;
  const sections: [string, string][] = [];
  for (let i = 1; i < parts.length; i += 2) sections.push([parts[i].trim(), (parts[i + 1] ?? "").trim()]);
  const plain = sections.some(([title]) => title === "結論");
  return (
    <>
      {parts[0].trim() && md(parts[0].trim())}
      {sections.filter(([title]) => title !== "問題").map(([title, body], i) => title === "結論"
        ? <div key={i}>{md(body)}</div>
        : <details key={i} open={!plain && title.startsWith("結論")}><summary>{title}</summary>{md(body)}</details>)}
    </>
  );
}

interface Playing { events: StreamEvent[]; mode: string; model: string }

/** 重播停在等待確認時,幾秒沒有動作就自動送出 */
const COUNTDOWN = 8;

/** 重播每一步之後停多久(毫秒):審核的結果多停一下。 */
const pause = (s: Step) => !s.action ? 350 : s.comment ? 1900 : s.action.startsWith("accept_") ? 1200 : s.action === "back" ? 650 : 850;

export default function Live({ lang, go, hidden, credentials, onOpenSettings, request }: {
  lang: Lang; go: (path: string) => void; hidden: boolean;
  credentials: Credentials | null; onOpenSettings: () => void; request: ReplayRequest | null;
}) {
  const t = T[lang];
  const [capacity, setCapacity] = useState<Capacity | null>(null);
  const [source, setSource] = useState<"replay" | Mode>("replay");
  const [text, setText] = useState("");
  const [card, setCard] = useState<number | null>(null);
  const [replay, setReplay] = useState<Playing | null>(null);
  const [pos, setPos] = useState(0);                              // 重播放到第幾步
  const [live, setLive] = useState<StreamEvent[]>([]);
  const [running, setRunning] = useState(false);
  const [selected, setSelected] = useState<number | null>(null);  // null:跟著最新的進度
  const records = useRef(new Map<string, Promise<RecordDetail>>());
  const turn = useRef(0);                                          // 中途改播別的,舊的就作廢
  const replied = useRef(false);                                   // 重播:等待確認之後按過送出

  const rerankOff = !!capacity && !capacity.rerank;
  const unavailable = (m: Mode) => (rerankOff && needsRerank(m) ? t.needMemory : credentials ? "" : t.needKey);

  const load = useCallback((id: string) => {
    const kept = records.current.get(id);
    if (kept) return kept;
    const got = readDemoRecord(id);
    got.catch(() => records.current.delete(id));
    records.current.set(id, got);
    return got;
  }, []);

  useEffect(() => {
    resetAll();                                                    // 畫面從空白開始,保管的狀態也要一起
    void getCapacity().then(setCapacity);
    for (const c of CARDS) void load(c.id).catch(() => {});        // 先載好,按下去就能播
  }, [load]);

  // 設定好金鑰就切到能跑的模式;清掉金鑰就回到重播。進行中的不動
  const started = !!replay || live.length > 0;
  useEffect(() => {
    if (started || running || !capacity) return;
    if (!credentials) { setSource("replay"); return; }
    const next: Mode = rerankOff ? "naive" : "crag";
    switchMode(next);
    setSource(next);
  }, [credentials, capacity]);   // eslint-disable-line react-hooks/exhaustive-deps

  const all = useMemo(() => (replay ? toSteps(replay.events) : toSteps(live, source !== "replay" && source !== "crag")),
                      [replay, live, source]);
  const steps = useMemo(() => (replay ? all.slice(0, pos) : all), [all, replay, pos]);
  const rows = useMemo(() => toRows(steps), [steps]);
  const over = !!replay && pos >= all.length;                      // 有的錄影停在等待確認就結束,後面沒有了
  const waiting = !running && isWaiting(steps) && !over;
  const ended = !running && started && !waiting && (!replay || over);

  // 重播:一步一步放;停在等待確認,按送出才往下
  useEffect(() => {
    if (!replay || !running) return;
    const last = pos > 0 ? all[pos - 1] : undefined;
    if (pos >= all.length || (last?.action === "wait" && !replied.current)) { setRunning(false); return; }
    const timer = setTimeout(() => { replied.current = false; setPos(pos + 1); }, last ? pause(last) : 0);
    return () => clearTimeout(timer);
  }, [replay, running, pos, all]);

  // 有新的內容(工具或審核意見)就跟回最新的進度
  const newest = rows.reduce((found, r, i) => (hasDetail(r) ? i : found), -1);
  const newestSize = rows[newest]?.tools?.length;
  useEffect(() => setSelected(null), [newest, newestSize]);
  const shown = rows[selected ?? newest];

  async function play(id: string) {
    const mine = ++turn.current;
    newConversation();
    replied.current = false;
    setLive([]); setReplay(null); setPos(0); setText(""); setRunning(true);
    try {
      const d = await load(id);
      if (mine !== turn.current) return;
      setReplay({ events: eventsFromRecord(d), model: d.meta["模型"] ?? "",
                  mode: (d.meta["組別"] ?? "").split("·").pop()!.trim().replace("RAG(", "RAG (") });
    } catch (e) {
      if (mine !== turn.current) return;
      setLive([{ kind: "error", data: { message: (e as Error).message } }]);
      setRunning(false);
    }
  }

  // 技術說明指定的重播。正在即時執行就不打斷
  const played = useRef(0);
  useEffect(() => {
    if (!request || request.nonce === played.current) return;
    played.current = request.nonce;
    if (running && !replay) return;
    setSource("replay"); setCard(null);
    void play(request.id);
  }, [request]);   // eslint-disable-line react-hooks/exhaustive-deps

  async function run(question: string) {
    if (!credentials) return;
    const mine = ++turn.current;
    const push = (e: StreamEvent) => { if (mine === turn.current) setLive((list) => [...list, e]); };
    push({ kind: "user", data: { text: question } });
    setText(""); setRunning(true);
    try {
      await ask(question, credentials, (e) => {
        // 推理與逐字文字不顯示;使用者的話送出時已經放上去了
        if (e.kind !== "text" && e.kind !== "thinking" && e.kind !== "status" && e.kind !== "user") push(e);
      });
    } catch (e) {
      push({ kind: "error", data: { message: (e as Error).message } });
    } finally {
      if (mine === turn.current) setRunning(false);
    }
  }

  // 重播停在等待確認時,錄影裡的下一句話就是要送出的內容,不能改字
  const scripted = replay && waiting ? all[pos]?.said.find((s) => s.who === "user")?.text ?? "" : null;
  const value = scripted ?? text;
  const locked = running || source === "replay" || !!replay;
  const ready = !running && !!value.trim() && (replay ? waiting : source !== "replay" || card !== null);
  useEffect(() => { if (waiting && !replay) setText("可以"); }, [waiting, replay]);

  function submit() {
    if (!ready) return;
    if (replay) { replied.current = true; setRunning(true); }
    else if (source === "replay") void play(CARDS[card!].id);
    else void run(value.trim());
  }

  // 倒數只用在重播:即時執行的確認要由使用者自己按。示範護欄的重播停在這裡就演完了,也不倒數。
  // 點畫面任何地方就取消;切到別頁或別的分頁時不走
  const counting = !!scripted && !hidden && !steps.some((s) => s.action === "block");
  const [left, setLeft] = useState<number | null>(null);
  useEffect(() => {
    if (!counting) { setLeft(null); return; }
    setLeft(COUNTDOWN);
    const tick = setInterval(() => { if (!document.hidden) setLeft((n) => (n === null ? null : n - 1)); }, 1000);
    const cancel = () => { clearInterval(tick); setLeft(null); };
    document.addEventListener("pointerdown", cancel);
    return () => { clearInterval(tick); document.removeEventListener("pointerdown", cancel); };
  }, [counting, pos]);
  useEffect(() => { if (left === 0) submit(); }, [left]);   // eslint-disable-line react-hooks/exhaustive-deps

  function fresh() {
    turn.current += 1;
    newConversation();
    setReplay(null); setLive([]); setPos(0); setRunning(false); setText(""); setCard(null);
  }

  function choose(i: number) { setCard(i); setText(CARDS[i].question); }

  function pickSource(next: "replay" | Mode) {
    setSource(next);
    if (next !== "replay") switchMode(next);
    else setText(card !== null ? CARDS[card].question : "");
  }

  // 輸入框跟著題目長度拉高
  const box = useRef<HTMLTextAreaElement>(null);
  useLayoutEffect(() => {
    const el = box.current;
    if (!el || hidden) return;
    el.style.height = "auto";
    el.style.height = `${el.scrollHeight + 2}px`;
  }, [value, hidden, lang, waiting]);

  const said = steps.flatMap((s) => s.said);
  const messages = useRef<HTMLDivElement>(null);
  useEffect(() => { if (messages.current && started) messages.current.scrollTop = messages.current.scrollHeight; },
            [said.length, running, started, waiting]);

  const { rejected, accepted, forced } = reviewCounts(steps);
  const current = [...steps].reverse().find((s) => s.action);
  const origin = replay ? [t.replay, replay.mode, replay.model]
    : [t.running, source === "replay" ? "" : modeInfo(source).name, credentials?.model ?? ""];
  const other: Lang = lang === "en" ? "zh" : "en";

  const bubble = (s: Said, i: number) => {
    if (s.who === "user") return <div key={i} className="lv-me">{s.text}</div>;
    if (s.who === "problem") return <div key={i} className="lv-problem"><b>{t.problem[s.kind]}</b>{s.text}</div>;
    return (
      <div key={i} className="lv-ai">
        <Icon name="analyst" />
        <div>
          <Answer text={s.text} />
          <div className="lv-origin">
            {[...origin, s.seconds === undefined ? "" : t.seconds(+s.seconds.toFixed(1))].filter(Boolean)
              .map((x, k, list) => <span key={k}>{x}{k < list.length - 1 && "｜"}</span>)}
          </div>
        </div>
      </div>
    );
  };

  return (
    <div className="lv" hidden={hidden}>
      <header className="lv-top">
        <Link to={HOME_PATH[lang]} go={go} className="lv-brand">{t.brand}</Link>
        <Link to={DOCS_PATH[lang]} go={go}>{t.docs}</Link>
        <Link to={LIVE_PATH[lang]} go={go} current>{t.live}</Link>
        <span className={`lv-key ${credentials ? "on" : ""}`}>{credentials ? credentials.model : t.noKey}</span>
        <button type="button" onClick={onOpenSettings}>{t.settings}</button>
        <button type="button" lang={other === "en" ? "en" : "zh-Hant"} onClick={() => go(LIVE_PATH[other])}>{t.other}</button>
      </header>

      <main>
        <div className="lv-title agent"><Icon name="analyst" />Agent Loop</div>
        <div className="lv-title talk"><Icon name="chat" />{t.chat}{t.chatNote && <small>{t.chatNote}</small>}</div>

        <section className="lv-loop" aria-label="Agent Loop">
          <Sequence rows={rows} current={current} lang={lang} selected={selected ?? newest} onSelect={setSelected} />
          <div className={`lv-dock ${shown ? "" : "empty"}`}>{shown && <Detail row={shown} t={t} lang={lang} />}</div>
          <div className="lv-reviews">
            {rejected + accepted + forced > 0 && <>
              {t.reviews(rejected + accepted + forced)}
              <b className="no">{t.rejected(rejected)}</b>{t.comma}<b className="ok">{t.accepted(accepted)}</b>
              {forced > 0 && <>{t.comma}<b className="no">{t.forced(forced)}</b></>}
            </>}
          </div>
        </section>

        <section className={`lv-chat ${waiting ? "wait" : ""}`} aria-label={t.chat}>
          <div className="lv-messages" ref={messages} aria-live="polite">
            {!started && !running ? (
              <div className="lv-cards">
                {CARDS.map((c, i) => (
                  <button type="button" key={c.id} className={card === i && text === c.question ? "on" : ""} onClick={() => choose(i)}>
                    <b>{t.cards[i]}</b>{c.question}
                  </button>
                ))}
              </div>
            ) : said.map(bubble)}
            {running && <div className="lv-ai"><Icon name="analyst" /><div className="lv-dots"><i /><i /><i /></div></div>}
          </div>
          <form onSubmit={(e) => { e.preventDefault(); submit(); }}>
            <textarea ref={box} rows={2} value={value} readOnly={locked} aria-label={t.placeholder} placeholder={t.placeholder}
                      onChange={(e) => setText(e.target.value)}
                      onKeyDown={(e) => { if (e.key === "Enter" && e.ctrlKey) { e.preventDefault(); submit(); } }} />
            <select value={source} disabled={started || running} aria-label={t.replay}
                    onChange={(e) => pickSource(e.target.value as "replay" | Mode)}>
              <option value="replay">{t.replay}</option>
              {MODES.map((m) => {
                const why = unavailable(m.id);
                return <option key={m.id} value={m.id} disabled={!!why}>{`${m.name}${why}`}</option>;
              })}
            </select>
            {ended && <button type="button" className="fresh" onClick={fresh}>{t.fresh}</button>}
            <button className={`send ${ready ? "ready" : ""}`} disabled={!ready}>{ready && <Icon name="tap" />}{left ? t.count(left) : t.send}</button>
          </form>
        </section>
      </main>
    </div>
  );
}
