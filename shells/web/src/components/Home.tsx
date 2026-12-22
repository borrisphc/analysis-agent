// 主頁:左邊是 Agent 執行的時序圖,右邊是同一次執行產出的分析報告。第一次打開自動從頭播到底。
//
// 資料是 data/home_replay.json(scripts/export_home_replay.py 從評估的逐字紀錄取出),包在前端裡,
// 所以播放不連後端。箭頭先走完,報告才填上那一步得到的結果。
// 畫面完全由「播到第幾個事件」決定,換語言不會打斷播放。
import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import replay from "../data/home_replay.json";
import { ACCURACY as score, pct } from "../modes";
import { DOCS_PATH, HOME_PATH, LIVE_PATH, type Lang } from "../route";
import Link from "./Link";
import Sequence, { type Arrow } from "./Sequence";
import { Icon } from "./stations";
import "../home.css";

type Verdict = "noise" | "flip" | "cost" | "flat" | "pick" | "none";
interface Row {
  rank: number; column: string; diff_a: number; diff_b: number; u: number; verdict: Verdict;
  loss?: number; trend?: number; segments?: number[];
}
interface Dataset {
  source: string; return_rate: string; pick: number; alternative: number; limit: string; loss: string; rows: Row[];
  arrows: Arrow[]; caught: number[];      // caught:Reviewer 退回時點名的那幾項,等退回的箭頭出現才判定
}
const DATA = replay as Dataset[];

interface Words {
  brand: string; title: string; question: (d: Dataset) => string; play: string; again: string; recorded: string;
  steps: [string, string, string, string]; head: string[]; verdict: Record<Verdict, string>;
  agent: string; advice: (d: Dataset) => ReactNode[]; decide: string; checks: (d: Dataset) => string[];
  trust: string; swap: string; docs: string; live: string; other: string;
  replay: string; watch: string; watchNote: string;
}
const T: Record<Lang, Words> = {
  zh: {
    brand: "製程異常根因分析 Agent", title: "資料科學建立檢查，Agent 執行，R&D 決定是否採納",
    question: (d) => `一條產線的客戶退貨率 ${d.return_rate}%，退貨品都通過出廠檢驗。120 項量測參數中，哪一項是原因？`,
    play: "播放分析", again: "重新播放", recorded: "重播，實際約 2 分鐘",
    steps: ["比較產線", "排除雜訊與方向翻轉", "評估良率損失與時間趨勢", "決定是否採納"],
    head: ["名次", "與好產線 A 差異", "與好產線 B 差異", "自身波動", "全廠良率損失", "時間趨勢", "判定"],
    verdict: { noise: "雜訊", flip: "方向翻轉", cost: "良率損失過高", flat: "無時間趨勢", pick: "建議採納", none: "未列入候選" },
    agent: "Agent 建議",
    advice: (d) => [<>第 {d.pick} 名參數不得高於 <strong>{d.limit}</strong></>, "該站設備點檢",
                    <>全廠良率損失 <strong>{d.loss}%</strong></>],
    decide: "待 R&D 決定", checks: (d) => ["物理機制是否成立", "良率損失是否可接受", `第 ${d.alternative} 名是否排除`],
    trust: `已知答案測試：${score.n} 次答對 ${score.pass} 次（${pct(score)}）｜模擬資料`,
    swap: "換一組資料", docs: "技術說明", live: "即時分析", other: "English",
    replay: "重播", watch: "查看 Agent 執行過程", watchNote: "可重播，輸入 API 金鑰即可使用",
  },
  en: {
    brand: "Process-Anomaly Root-Cause Analysis Agent",
    title: "Data science builds the checks, the Agent runs them, R&D confirms",
    question: (d) => `One line has a ${d.return_rate}% customer return rate, yet every returned unit passed outgoing inspection. Which of 120 parameters is the cause?`,
    play: "Play analysis", again: "Replay", recorded: "Recorded run, about 2 min",
    steps: ["Compare lines", "Remove noise and direction flips", "Assess yield loss and trend", "Decide"],
    head: ["Rank", "vs good line A", "vs good line B", "u_percent", "Plant yield loss", "Trend", "Verdict"],
    verdict: { noise: "Noise", flip: "Direction flips", cost: "Yield loss too high", flat: "No trend", pick: "Recommended", none: "Not shortlisted" },
    agent: "Agent recommends",
    advice: (d) => [<>Limit parameter #{d.pick} to <strong>{d.limit}</strong></>, "Inspect that station",
                    <>Plant yield loss <strong>{d.loss}%</strong></>],
    decide: "Pending R&D decision",
    checks: (d) => ["Does it fit the physics?", "Is the yield loss worth it?", `Rule out #${d.alternative}?`],
    trust: `${score.pass} of ${score.n} runs correct (${pct(score)}) against known answers｜Simulated data`,
    swap: "Another dataset", docs: "Technical notes", live: "Live analysis", other: "中文",
    replay: "Replay", watch: "Watch the Agent run", watchNote: "Replay it, or enter an API key to use it",
  },
};

// ── 播放順序 ────────────────────────────────────────────────────────
// 一次只動一個地方:箭頭走一步,報告再填一步。wait 是這個事件出現前等幾毫秒。

interface Beat { key: string; step: number; wait: number }
interface Timeline { events: Beat[]; at: Record<string, number> }

function buildTimeline(d: Dataset): Timeline {
  const events: Beat[] = [];
  const add = (key: string, step: number, wait: number) => events.push({ key, step, wait });
  const judge = (step: number, ok: (r: Row) => boolean) => d.rows.filter(ok).forEach((r) => add(`verdict${r.rank}`, step, 650));
  const each = (name: string, step: number, rows: Row[], first: number, next: number) =>
    rows.forEach((r, i) => add(`${name}${r.rank}`, step, i ? next : first));
  const candidates = d.rows.filter((r) => r.loss !== undefined);
  const caught = (r: Row) => d.caught.includes(r.rank);

  let calls = 0, step = -1;
  d.arrows.forEach((a, i) => {
    if (a.action === "call") step = calls ? 2 : 0;
    if (a.action === "submit_candidates") step = 1;
    add(`arrow${i}`, step, i ? 750 : 0);
    if (a.action === "reject_candidates") judge(1, caught);
    if (a.action !== "call") return;
    calls += 1;
    if (calls === 1) {
      each("diff", 0, d.rows, 500, 240);
      each("u", 1, d.rows, 700, 110);
      judge(1, (r) => (r.verdict === "noise" || r.verdict === "flip" || r.verdict === "none") && !caught(r));
    } else {
      each("loss", 2, candidates, 600, 320);
      judge(2, (r) => r.verdict === "cost");
      each("trend", 2, candidates, 600, 320);
      judge(2, (r) => r.verdict === "flat");
      judge(2, (r) => r.verdict === "pick");
    }
  });
  add("agent", 2, 700);
  add("decide", 3, 1000);
  return { events, at: Object.fromEntries(events.map((e, i) => [e.key, i + 1])) };
}

// 每一步負責的欄位,播到那一步時標出來
const STEP_COLUMNS = [[1, 2], [3], [4, 5], []];
// 哪一欄是被排除的理由
const REASON: Record<Verdict, number[]> = { noise: [3], flip: [1, 2], cost: [4], flat: [5], pick: [], none: [] };

// ── 小圖 ────────────────────────────────────────────────────────────

const Robot = () => <Icon name="analyst" className="hm-icon" />;

const signed = (x: number) => `${x > 0 ? "+" : x < 0 ? "−" : ""}${Math.abs(x)}%`;
const U_MAX = Math.max(...DATA.flatMap((d) => d.rows.map((r) => r.u)));
const Bar = ({ value }: { value: number }) => (
  <span className="hm-viz" aria-hidden="true"><i style={{ width: `${Math.max((value / U_MAX) * 100, 3)}%` }} /></span>
);
const Spark = ({ points }: { points: number[] }) => (
  <span className="hm-viz" aria-hidden="true">
    <svg viewBox="0 0 92 21" preserveAspectRatio="none">
      <polyline points={points.map((y, i) => `${i * 10 + 1},${(18 - (y / 40) * 17).toFixed(1)}`).join(" ")} />
    </svg>
  </span>
);

/** 第一次打開,停幾毫秒再自動播放。時序圖一開始就要動,讓人看得出後面有 Agent 在跑 */
const AUTOPLAY = 600;
let opened = false;      // 這個分頁播過了:從別頁回來直接顯示結果

export default function Home({ lang, go, onPlayReplay }: {
  lang: Lang; go: (path: string) => void; onPlayReplay: (id: string) => void;
}) {
  const t = T[lang];
  const [index, setIndex] = useState(0);
  const [pos, setPos] = useState(() => (opened ? buildTimeline(DATA[0]).events.length : 0));
  const [playing, setPlaying] = useState(false);
  const data = DATA[index];
  const { events, at } = useMemo(() => buildTimeline(data), [data]);
  const done = pos >= events.length;
  const step = pos ? events[pos - 1].step : -1;
  const shown = (key: string) => pos > 0 && at[key] <= pos;
  const arrows = data.arrows.filter((_, i) => shown(`arrow${i}`));
  const watch = () => { opened = true; onPlayReplay(`demo:${data.source}`); };

  useEffect(() => {
    if (!playing) return;
    if (done) { setPlaying(false); return; }
    const timer = setTimeout(() => setPos((p) => p + 1), events[pos].wait);
    return () => clearTimeout(timer);
  }, [playing, pos, done, events]);

  // 第一次打開自動播放;還沒開始就按了播放鍵,或分頁還沒顯示出來,都不搶著播
  const auto = useRef(0);
  useEffect(() => {
    if (opened) return;
    const arm = () => {
      if (document.hidden || opened) return;
      clearTimeout(auto.current);
      auto.current = window.setTimeout(() => { opened = true; setPlaying(true); }, AUTOPLAY);
    };
    arm();
    document.addEventListener("visibilitychange", arm);
    return () => { clearTimeout(auto.current); document.removeEventListener("visibilitychange", arm); };
  }, []);

  const toggle = useCallback(() => {
    clearTimeout(auto.current);
    opened = true;
    if (done) setPos(0);
    setPlaying((p) => !p);
  }, [done]);

  // 播放中點頁面任何空白處暫停,再點一次繼續;空白鍵也可以
  useEffect(() => {
    const onControl = (e: Event) => (e.target as HTMLElement).closest?.("button, a, .hm-loop") != null;
    const click = (e: MouseEvent) => { if (!onControl(e) && (playing || (pos > 0 && !done))) toggle(); };
    const key = (e: KeyboardEvent) => {
      if (e.code === "Space" && !onControl(e)) { e.preventDefault(); toggle(); }
    };
    document.addEventListener("click", click);
    document.addEventListener("keydown", key);
    return () => { document.removeEventListener("click", click); document.removeEventListener("keydown", key); };
  }, [playing, pos, done, toggle]);

  const active = STEP_COLUMNS[step] ?? [];
  const other: Lang = lang === "en" ? "zh" : "en";
  const links = <><Link to={DOCS_PATH[lang]} go={go}>{t.docs}</Link><Link to={LIVE_PATH[lang]} go={go}>{t.live}</Link></>;

  return (
    <div className={`hm ${done ? "done" : ""}`}>
      <header className="hm-top">
        <span className="hm-brand">{t.brand}</span>
        {links}
        <button className="hm-lang" lang={other === "en" ? "en" : "zh-Hant"} onClick={() => go(HOME_PATH[other])}>{t.other}</button>
      </header>

      <main>
        <div className="hm-lead">
          <h1>{t.title}</h1>
          <p>{t.question(data)}</p>
          <div className="hm-control">
            <button className="hm-play" onClick={toggle} aria-label={playing ? t.play : undefined}>
              <svg viewBox="0 0 24 24" aria-hidden="true"><path d={playing ? "M6 19h4V5H6zm8-14v14h4V5z" : "M8 5v14l11-7z"} /></svg>
              {!playing && (done ? t.again : t.play)}
            </button>
            <span>{t.recorded}</span>
          </div>
        </div>

        {/* 整塊都能點;鍵盤與螢幕閱讀器用裡面的按鈕 */}
        <section className="hm-loop" aria-label="Agent Loop" onClick={watch}>
          <h2><Robot />Agent Loop<small>{t.replay}</small></h2>
          <Sequence rows={arrows} current={arrows[arrows.length - 1]} lang={lang} />
          <div className="hm-watch">
            <button type="button" onClick={(e) => { e.stopPropagation(); watch(); }}>
              {t.watch}<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5 12h14M13 6l6 6-6 6" /></svg>
            </button>
            <small>{t.watchNote}</small>
          </div>
        </section>

        <div className="hm-report">
          <ol className="hm-steps">
            {t.steps.map((label, i) => (
              <li key={i} className={`${i === 3 ? "rd" : ""} ${i === step ? "now" : i < step ? "past" : ""}`}
                  aria-current={i === step ? "step" : undefined}>{label}</li>
            ))}
          </ol>

          <div className="hm-table">
            <table>
              <thead>
                <tr>{t.head.map((h, i) => <th key={i} scope="col" className={`c${i} ${active.includes(i) ? "on" : ""}`}>{h}</th>)}</tr>
              </thead>
              <tbody>
                {data.rows.map((r) => {
                  const judged = shown(`verdict${r.rank}`);
                  const state = !judged ? "" : r.verdict === "pick" ? "pick" : r.verdict === "none" ? "out skip" : "out";
                  const cell = (i: number, key: string, content: ReactNode) => (
                    <td className={`c${i} ${judged && REASON[r.verdict].includes(i) ? "why" : ""} ${active.includes(i) ? "on" : ""}`}>
                      {content != null && <span className={shown(key) ? "show" : ""}>{content}</span>}
                    </td>
                  );
                  return (
                    <tr key={`${index}-${r.rank}`} className={state}>
                      {cell(0, `diff${r.rank}`, r.rank)}
                      {cell(1, `diff${r.rank}`, signed(r.diff_a))}
                      {cell(2, `diff${r.rank}`, signed(r.diff_b))}
                      {cell(3, `u${r.rank}`, <><Bar value={r.u} /><em>{r.u.toFixed(2)}</em></>)}
                      {cell(4, `loss${r.rank}`, r.loss === undefined ? null : `${r.loss.toFixed(2)}%`)}
                      {cell(5, `trend${r.rank}`, r.trend === undefined ? null
                        : <><Spark points={r.segments ?? []} /><em>{signed(r.trend)}</em></>)}
                      {cell(6, `verdict${r.rank}`, t.verdict[r.verdict])}
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>

          <section className={`hm-agent ${shown("agent") ? "show" : ""}`} aria-hidden={!shown("agent")}>
            <h2><Robot />{t.agent}</h2>
            <ul>{t.advice(data).map((x, i) => <li key={i}>{x}</li>)}</ul>
          </section>
          <section className={`hm-decide ${shown("decide") ? "show" : ""}`} aria-hidden={!shown("decide")}>
            <h2>{t.decide}</h2>
            <ul>{t.checks(data).map((x) => <li key={x}>{x}</li>)}</ul>
          </section>
        </div>

        <footer className="hm-foot">
          <span>{t.trust}</span>
          <button onClick={() => { clearTimeout(auto.current); opened = true; setIndex((i) => (i + 1) % DATA.length); setPos(0); setPlaying(true); }}>{t.swap}</button>
          {links}
        </footer>
      </main>
    </div>
  );
}
