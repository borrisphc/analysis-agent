// 技術說明:第一屏是樹狀圖(一眼看完重要數值),第二屏是示意流程 —— 左邊點箭頭,右邊換說明。
//
// 流程跟即時分析同一組站名與動作名稱,每種箭頭只畫一次。
// 數字全部來自 data/docs_numbers.json(scripts/export_docs_numbers.py 從評估紀錄算出來),不在這裡寫死。
import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import numbers from "../data/docs_numbers.json";
import { ABOUT_ME, DOCKER_HUB, GITHUB } from "../links";
import { STATIONS, type Action } from "../loop";
import { DOCS_PATH, HOME_PATH, LIVE_PATH, type Lang } from "../route";
import Link from "./Link";
import { ACTION_NAMES, Icon, stationName, type IconName } from "./stations";
import "../docs.css";

type Topic = "rag" | "tool" | "review" | "guard" | "confirm" | "score";
const TOPICS: Topic[] = ["rag", "tool", "review", "guard", "confirm", "score"];
interface Rate { pass: number; n: number }
const pct = (r: Rate) => `${Math.round((r.pass / r.n) * 100)}%`;
const { accuracy, reviewer, confirm, guard, rag, runs, replays } = numbers;

// 示意流程:動作、從第幾站、到第幾站、顏色、對應的說明
const FLOW: [Action, number, number, "ok" | "no" | "human", Topic][] = [
  ["search", 0, 1, "ok", "rag"], ["deliver", 1, 2, "ok", "rag"], ["call", 2, 3, "ok", "tool"],
  ["submit_candidates", 2, 4, "ok", "review"], ["reject_candidates", 4, 2, "no", "review"],
  ["block", 3, 2, "no", "guard"], ["wait", 6, 6, "human", "confirm"], ["reply", 6, 2, "human", "confirm"],
  ["answer", 5, 6, "ok", "score"],
];

// ── 文字 ────────────────────────────────────────────────────────────

const B = ({ children }: { children: ReactNode }) => <b className="dc-num">{children}</b>;

/** 中文只在標點後換行:每一小段自成一塊,放不下整段移到下一行。英文照單字換行 */
const Phrase = ({ text }: { text: string }) => (
  /[\u4e00-\u9fff]/.test(text)
    ? <>{text.split(/(?<=[，；、。：])/).map((s, i) => <span key={i} className="dc-part">{s}</span>)}</>
    : <>{text}</>
);
const wrap = (node: ReactNode): ReactNode => (typeof node === "string" ? <Phrase text={node} /> : node);

interface Rule { rule: string; out: string; cause?: string; tool: string; labels: string[] }
type Pair = [string, string];
interface Words {
  brand: string; docs: string; live: string; other: string; title: string; hint: string; illustrative: string;
  how: string; when: string; result: string;
  tree: { name: string; note: string[]; value: string; icon: IconName; topic?: Topic }[];
  rag: { title: string; fact: ReactNode; how: string; base: string; documents: Pair[]; retrieval: string; methods: Pair[]; right: string; noise: string };
  tool: { title: string; rules: Rule[] };
  review: { title: string; fact: ReactNode; how: string; when: string; blocks: { name: string; items: ReactNode[]; wide?: boolean }[]; button: string };
  guard: { title: string; how: string; when: string; result: ReactNode; button: string };
  confirm: { title: string; how: string; when: string; result: ReactNode; note: string };
  score: { title: string; how: string; types: Record<keyof typeof runs, string>; legend: Record<"ok" | "wrong" | "extra", string>;
           play: string; data: string; nth: (i: number) => string };
}

const T: Record<Lang, Words> = {
  zh: {
    brand: "製程異常根因分析 Agent", docs: "技術說明", live: "即時分析", other: "English",
    title: "每份分析結果都經流程把關，分析步驟可追溯（Traceability）。",
    hint: "示意流程，點箭頭看說明", illustrative: "示意",
    how: "機制說明", when: "啟動條件", result: "實測結果",
    tree: [
      { name: "Agent 效能評估", note: ["CRAG 答對率"], value: pct(accuracy), icon: "chart", topic: "score" },
      { name: "AI Agent 架構", note: ["導入 Reviewer 後的答對率"], value: `${pct(reviewer.before)} → ${pct(reviewer.after)}`, icon: "reviewer", topic: "review" },
      { name: "RAG 知識庫", note: ["拿到正確的文件"], value: `${pct(rag.right.naive)} → ${pct(rag.right.crag)}`, icon: "retriever", topic: "rag" },
      { name: "資料分析工具", note: ["統計由工具算，判斷照資料科學定的規則"], value: "", icon: "tools", topic: "tool" },
      { name: "網站服務架構", value: "閒置零成本", icon: "cloud",
        note: ["線上版：AWS Lambda，記憶體上限 3,008 MB，提供 Naive RAG 即時分析", "本機版：同一個 Docker image，記憶體 6 GB，提供三種模式即時分析"] },
    ],
    rag: {
      title: "RAG：把參考的分析方法交給 Analyst",
      fact: <>導入 CRAG 後，拿到正確文件的比例由 <B>{pct(rag.right.naive)}</B> 提升至 <B>{pct(rag.right.crag)}</B></>,
      how: "不同題型需要不同的分析步驟；先檢索知識庫，再把對應的方法交給 Analyst",
      base: "知識庫內容",
      documents: [["分析方法", "解題步驟與檢查清單"], ["解題範例", "其他資料的完整解題過程"],
                  ["背景知識", "SPC、PCA 等現有工具未涵蓋的方法，以及可改用的做法"], ["干擾文件", "用詞相近、任務不同的廠內文件，用來測試檢索"]],
      retrieval: "檢索方法",
      methods: [["Naive RAG", "以向量相似度（FAISS）比對問題與文件，取最相近的幾份"],
                ["Rerank RAG", "再以 Cross-Encoder 逐份比對問題與全文，重新評分排序"],
                ["CRAG", "再由 LLM 判斷整組文件是否足夠，剔除無關文件，並對照方法清單補撈"]],
      right: "拿到正確的文件", noise: "混入無關文件",
    },
    tool: {
      title: "Tool calling：統計由工具算，判斷由 Analyst 照資料科學定的規則做",
      rules: [
        { rule: "差異大，可能只是雜訊", out: "自身波動過大，排除", tool: "compare_groups", labels: ["好產線", "問題產線"] },
        { rule: "每次比較都要成立", out: "方向翻轉，排除", tool: "compare_groups", labels: ["好產線 A", "問題產線", "好產線 B"] },
        { rule: "良率損失要值得", out: "全廠良率損失過高，排除", tool: "evaluate_threshold", labels: ["成因", "其他候選"] },
        { rule: "持續惡化，才有可修的源頭", out: "無時間趨勢，排除", cause: "持續上升，判定為成因", tool: "time_profile", labels: ["持續上升", "持平", "生產順序"] },
      ],
    },
    review: {
      title: "Reviewer：更正 Analyst 的錯誤", button: "看退回的重播",
      fact: <>導入 Reviewer 後，答對率由 <B>{pct(reviewer.before)}</B> 提升至 <B>{pct(reviewer.after)}</B></>,
      how: "對照工具回傳，檢查 Analyst 的候選與結論", when: "每次提交候選或結論時",
      blocks: [
        { name: "Analyst 常見錯誤", items: ["雜訊列入候選", "數字或出處與工具回傳不符", "結論與證據矛盾"] },
        { name: "Reviewer 審核材料", items: ["User 的問題", "對應的分析方法（RAG）", "所有工具呼叫與完整回傳結果"] },
        { name: "Reviewer 審核原則", wide: true, items: ["依資料科學訂定的檢查清單",
          <><b>候選</b><Phrase text="已排除雜訊、每次比較方向一致、同一站只取一項" /></>,
          <><b>結論</b><Phrase text="每個候選都評估過良率損失與時間趨勢，數字與工具回傳一致" /></>] },
        { name: "Reviewer 審核結果", wide: true, items: [<><b className="dc-ok">通過</b>進入下一步</>, <><b className="dc-no">未通過</b>附上原因，退回 Analyst</>] },
      ],
    },
    guard: {
      title: "Guardrails：由程式檢查候選是否已經 User 確認", button: "看攔下的重播",
      how: "由程式檢查，候選經 User 確認後才執行門檻評估", when: "候選尚未經 User 確認，Analyst 就要評估門檻",
      result: <>換成較小的模型時，<B>{pct(guard)}</B>{" "}<Phrase text="會跳過 User 確認，由程式全部擋下" /></>,
    },
    confirm: {
      title: "Human-in-the-loop：由 User 確認方向",
      how: "Analyst 與 Reviewer 依資料判斷，User 補上資料以外的知識，例如物理機制",
      when: "Analyst 挑出候選後，進入門檻評估前暫停（後續分析消耗大量 token）；User 可刪除或新增候選",
      result: <><B>{pct(confirm)}</B>{" "}<Phrase text="的題目需要 User 確認；Agent 都會停下來。" /></>,
      note: "模擬資料中 User 一律同意候選，答對率不變；實務上由 R&D 判斷是否符合物理機制",
    },
    score: {
      title: `Evaluation：CRAG 答對率 ${pct(accuracy)}（${accuracy.pass}/${accuracy.n}）`,
      how: "以已知答案重複測試，由另一個模型盲評（LLM-as-a-judge）",
      types: { cause: "找根因", fact: "查詢事實", scope: "資料範圍外" },
      legend: { ok: "答對", wrong: "答錯", extra: "答對，附帶內容產生幻覺" },
      play: "按圓點播放該次分析", data: "兩組模擬資料的成因不同，Agent 依資料推論出各自的答案", nth: (i) => `第 ${i} 次`,
    },
  },
  en: {
    brand: "Process-Anomaly Root-Cause Analysis Agent", docs: "Technical notes", live: "Live analysis", other: "中文",
    title: "Every result passes built-in checks, and every step is traceable.",
    hint: "Illustrative flow. Click an arrow for details.", illustrative: "Illustrative",
    how: "How it works", when: "When it runs", result: "Test results",
    tree: [
      { name: "Agent evaluation", note: ["CRAG accuracy"], value: pct(accuracy), icon: "chart", topic: "score" },
      { name: "Agent architecture", note: ["Accuracy with the Reviewer"], value: `${pct(reviewer.before)} → ${pct(reviewer.after)}`, icon: "reviewer", topic: "review" },
      { name: "RAG knowledge base", note: ["Right document delivered"], value: `${pct(rag.right.naive)} → ${pct(rag.right.crag)}`, icon: "retriever", topic: "rag" },
      { name: "Analysis tools", note: ["Tools compute the statistics; decisions follow data-science rules"], value: "", icon: "tools", topic: "tool" },
      { name: "Deployment", value: "Zero idle cost", icon: "cloud",
        note: ["Online: AWS Lambda, 3,008 MB memory cap, live analysis with Naive RAG", "Local: same Docker image, 6 GB memory, live analysis with all three modes"] },
    ],
    rag: {
      title: "RAG: give the Analyst a reference method",
      fact: <>With CRAG, the right document is delivered in <B>{pct(rag.right.crag)}</B> of runs, up from <B>{pct(rag.right.naive)}</B></>,
      how: "Different question types need different steps; the knowledge base is searched first, then the matching method goes to the Analyst",
      base: "Knowledge base",
      documents: [["Analysis methods", "steps and checklists"], ["Worked examples", "full solutions on other data"],
                  ["Background", "methods beyond the current tools, such as SPC and PCA, with alternatives"],
                  ["Distractors", "plant documents with similar wording but a different purpose, used to test retrieval"]],
      retrieval: "Retrieval methods",
      methods: [["Naive RAG", "matches the question to documents by vector similarity (FAISS) and takes the closest few"],
                ["Rerank RAG", "then a Cross-Encoder reads the question with each full document and re-scores them"],
                ["CRAG", "then an LLM judges whether the set is sufficient, drops irrelevant documents and fills gaps from a method list"]],
      right: "Right document delivered", noise: "Irrelevant documents included",
    },
    tool: {
      title: "Tool calling: tools compute the statistics, the Analyst decides by data-science rules",
      rules: [
        { rule: "A big shift may be noise", out: "Varies too much on its own, ruled out", tool: "compare_groups", labels: ["good line", "problem line"] },
        { rule: "Must hold in every comparison", out: "Direction flips, ruled out", tool: "compare_groups", labels: ["good line A", "problem line", "good line B"] },
        { rule: "Loss must be worth it", out: "Plant yield loss too high, ruled out", tool: "evaluate_threshold", labels: ["Root cause", "Other candidate"] },
        { rule: "A worsening trend has a source to fix", out: "No trend, ruled out", cause: "rising, root cause", tool: "time_profile", labels: ["rising", "flat", "production order"] },
      ],
    },
    review: {
      title: "Reviewer: correct the Analyst's errors", button: "Watch a rejection",
      fact: <>Adding the Reviewer raised accuracy from <B>{pct(reviewer.before)}</B> to <B>{pct(reviewer.after)}</B></>,
      how: "Checks the Analyst's candidates and conclusions against tool output", when: "Every time candidates or a conclusion are submitted",
      blocks: [
        { name: "Common Analyst errors", items: ["Noise listed as a candidate", "Numbers or sources that do not match tool output", "Conclusion contradicts the evidence"] },
        { name: "What the Reviewer sees", items: ["The User's question", "The matching analysis method (RAG)", "Every tool call with its full output"] },
        { name: "Review criteria", wide: true, items: ["A checklist defined by data science",
          <><b>Candidates</b>noise removed, same direction in every comparison, one per station</>,
          <><b>Conclusion</b>yield loss and trend assessed for every candidate, numbers match tool output</>] },
        { name: "Review outcome", wide: true, items: [<><b className="dc-ok">Pass</b>next step</>, <><b className="dc-no">Fail</b>returned to the Analyst with reasons</>] },
      ],
    },
    guard: {
      title: "Guardrails: code checks that the User has confirmed the candidates", button: "Watch a block",
      how: "Code runs the limit evaluation only after the User confirms the candidates",
      when: "The Analyst tries to evaluate limits before the User has confirmed",
      result: <>With a smaller model, <B>{pct(guard)}</B> of required confirmations were skipped; code blocked every one</>,
    },
    confirm: {
      title: "Human-in-the-loop: the User confirms the direction",
      how: "The Analyst and Reviewer judge from data; the User adds knowledge beyond it, such as physics",
      when: "Pauses after the Analyst picks candidates and before limits are evaluated (the rest of the analysis uses many tokens); the User can remove or add candidates",
      result: <><B>{pct(confirm)}</B> of questions need User confirmation; the Agent stops for every one.</>,
      note: "In simulated tests the User always accepts the candidates, so accuracy is unchanged; in practice, R&D judges whether they fit the physics",
    },
    score: {
      title: `Evaluation: CRAG accuracy ${pct(accuracy)} (${accuracy.pass}/${accuracy.n})`,
      how: "Tested repeatedly against known answers, judged blind by a different model (LLM-as-a-judge)",
      types: { cause: "Find root cause", fact: "Look up a fact", scope: "Out of scope" },
      legend: { ok: "Correct", wrong: "Incorrect", extra: "Correct, with a hallucinated detail" },
      play: "Click a dot to replay that run", data: "The two simulated datasets have different root causes; the Agent works out each one from its data", nth: (i) => `Run ${i}`,
    },
  },
};

const Play = () => <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M8 5v14l11-7z" /></svg>;

// ── 規則的示意圖:分布、全廠產線、時間趨勢 ─────────────────────────

const bell = (mid: number, width: number, height: number) => {
  let d = "";
  for (let x = 0; x <= 240; x += 4) d += `${x ? "L" : "M"}${x} ${(86 - height * Math.exp(-((x - mid) ** 2) / (2 * width * width))).toFixed(1)}`;
  return d;
};
const Axis = ({ x = 0, y = 86 }) => <line className="axis" x1={x} x2={240} y1={y} y2={y} />;
const Line10 = ({ y, off = [] }: { y: number; off?: number[] }) => (
  <>{Array.from({ length: 10 }, (_, i) => <circle key={i} cx={104 + i * 14.4} cy={y + (off[i] ?? 0)} r={5} className={off[i] ? "hit" : ""} />)}</>
);

function Sketch({ index, labels: l }: { index: number; labels: string[] }) {
  return (
    <svg viewBox="0 0 240 106" aria-hidden="true">
      {index === 0 && <><Axis /><path className="good" d={bell(88, 42, 56)} /><path className="problem" d={bell(152, 42, 56)} />
        <text x={62} y={20}>{l[0]}</text><text x={182} y={20} className="main">{l[1]}</text></>}
      {index === 1 && <><Axis /><path className="good" d={bell(44, 17, 52)} /><path className="problem" d={bell(120, 17, 52)} /><path className="good" d={bell(196, 17, 52)} />
        <text x={40} y={24}>{l[0]}</text><text x={120} y={24} className="main">{l[1]}</text><text x={200} y={24}>{l[2]}</text></>}
      {index === 2 && <><Axis x={98} y={30} /><Axis x={98} y={74} /><text x={0} y={35} className="main start">{l[0]}</text><text x={0} y={79} className="start">{l[1]}</text>
        <Line10 y={30} /><Line10 y={74} off={[0, 14, 0, -13, 11, 0, 15, -12, 0, 13]} /></>}
      {index === 3 && <><Axis /><path className="cause" d="M8 74 32 68 56 69 80 56 104 52 128 42 152 44 176 30 200 26 232 14" />
        <path className="good" d="M8 78 40 76 72 79 104 77 136 78 168 76 200 78 232 77" />
        <text x={146} y={22} className="cause">{l[0]}</text><text x={206} y={70}>{l[1]}</text><text x={238} y={102} className="end">{l[2]}</text></>}
    </svg>
  );
}

// ── 說明 ────────────────────────────────────────────────────────────

function Detail({ topic, t, onPlay }: { topic: Topic; t: Words; onPlay: (id: string) => void }) {
  const button = (text: string, id: string) => <button type="button" className="dc-go" onClick={() => onPlay(id)}><Play />{text}</button>;
  const part = (name: string, body: ReactNode) => <div className="dc-part-of"><h3>{name}</h3>{typeof body === "string" ? <p>{wrap(body)}</p> : body}</div>;
  const pairs = (list: Pair[]) => <ul>{list.map(([name, text]) => <li key={name}><b>{name}</b><Phrase text={text} /></li>)}</ul>;
  if (topic === "rag") {
    const modes = ["naive", "rerank", "crag"] as const;
    const line = (name: string, by: Record<(typeof modes)[number], Rate>) => (
      <tr><th scope="row">{name}</th>{modes.map((m) => <td key={m} className={m === "crag" ? "on" : ""}>{pct(by[m])}</td>)}</tr>
    );
    return (
      <>
        <h2>{wrap(t.rag.title)}</h2><p className="dc-fact">{t.rag.fact}</p>
        {part(t.how, t.rag.how)}
        {part(t.rag.base, pairs(t.rag.documents))}
        {part(t.rag.retrieval, pairs(t.rag.methods))}
        {part(t.result, (
          <table className="dc-modes">
            <thead><tr><td />{t.rag.methods.map(([name], i) => <th key={name} scope="col" className={i === 2 ? "on" : ""}>{name}</th>)}</tr></thead>
            <tbody>{line(t.rag.right, rag.right)}{line(t.rag.noise, rag.noise)}</tbody>
          </table>
        ))}
      </>
    );
  }
  if (topic === "tool") return (
    <>
      <h2 className="dc-tagged"><span><Phrase text={t.tool.title} /></span><span className="dc-tag">{t.illustrative}</span></h2>
      <div className="dc-rules">
        {t.tool.rules.map((r, i) => (
          <div key={r.rule}>
            <h3>{r.rule}</h3><Sketch index={i} labels={r.labels} />
            <p><span className="dc-no"><Phrase text={r.out} /></span>{r.cause && <>{/[\u4e00-\u9fff]/.test(r.cause) ? "；" : "; "}<span className="dc-ok"><Phrase text={r.cause} /></span></>}</p>
            <code>{r.tool}</code>
          </div>
        ))}
      </div>
    </>
  );
  if (topic === "review") return (
    <>
      <h2>{wrap(t.review.title)}</h2><p className="dc-fact">{t.review.fact}</p>
      <div className="dc-two">{part(t.how, t.review.how)}{part(t.when, t.review.when)}</div>
      <div className="dc-blocks">
        {t.review.blocks.map((b) => (
          <div key={b.name} className={b.wide ? "wide" : ""}><h3>{b.name}</h3><ul>{b.items.map((x, i) => <li key={i}>{wrap(x)}</li>)}</ul></div>
        ))}
      </div>
      {button(t.review.button, replays.rejected)}
    </>
  );
  if (topic === "guard") return (
    <>
      <h2>{wrap(t.guard.title)}</h2>{part(t.how, t.guard.how)}{part(t.when, t.guard.when)}
      {part(t.result, <p className="dc-fact">{t.guard.result}</p>)}{button(t.guard.button, replays.blocked)}
    </>
  );
  if (topic === "confirm") return (
    <>
      <h2>{wrap(t.confirm.title)}</h2>{part(t.how, t.confirm.how)}{part(t.when, t.confirm.when)}
      {part(t.result, <><p className="dc-fact">{t.confirm.result}</p><p>{wrap(t.confirm.note)}</p></>)}
    </>
  );
  const s = t.score;
  return (
    <>
      <h2>{wrap(s.title)}</h2><p className="dc-fact">{wrap(s.how)}</p>
      <div className="dc-types">
        {(Object.keys(s.types) as (keyof typeof runs)[]).map((k) => (
          <div key={k}><h3>{s.types[k]}</h3>
            <div className="dc-dots">
              {runs[k].map((r, i) => {
                const state = r.state as keyof typeof s.legend;
                return <button type="button" key={r.id} className={`dc-dot ${state}`} title={s.legend[state]} aria-label={`${s.types[k]} ${s.nth(i + 1)}: ${s.legend[state]}`} onClick={() => onPlay(r.id)}><Play /></button>;
              })}
            </div>
          </div>
        ))}
      </div>
      <p className="dc-legend">{(["ok", "wrong", "extra"] as const).map((k) => <span key={k}><i className={k} />{s.legend[k]}</span>)}<span>{s.play}</span></p>
      <p>{wrap(s.data)}</p>
    </>
  );
}

// ── 頁面 ────────────────────────────────────────────────────────────

let remembered: Topic = "rag";      // 去看重播再回來,停在原本那一項

/** 讀者沒有動作時,每一項停幾毫秒就換下一項 */
const STAY = 10000;
let taken = false;                  // 讀者點過,或已經播完一輪:之後不再自動換

export default function Docs({ lang, go, onPlayReplay }: {
  lang: Lang; go: (path: string) => void; onPlayReplay: (id: string) => void;
}) {
  const t = T[lang], names = ACTION_NAMES[lang], other: Lang = lang === "en" ? "zh" : "en";
  const [topic, setTopic] = useState<Topic>(remembered);
  useEffect(() => { remembered = topic; }, [topic]);

  // 捲到示意流程才開始;滑鼠在說明上移動過就先停,移開再繼續;停在最後一項。
  // 單欄版面(手機)說明排在流程下方、各項高度不同,自動換會讓畫面跳動,所以不換
  const split = useRef<HTMLDivElement>(null);
  const [auto, setAuto] = useState(() => !taken && !window.matchMedia("(max-width: 1020px), (prefers-reduced-motion: reduce)").matches);
  const [reached, setReached] = useState(false);
  const [reading, setReading] = useState(false);
  const take = () => { taken = true; setAuto(false); };
  useEffect(() => {
    if (!auto || !split.current) return;
    const watch = new IntersectionObserver(([e]) => setReached(e.isIntersecting), { rootMargin: "0px 0px -50% 0px" });
    watch.observe(split.current);
    return () => watch.disconnect();
  }, [auto]);
  useEffect(() => {
    if (!auto || !reached || reading) return;
    const next = TOPICS[TOPICS.indexOf(topic) + 1];
    if (!next) { take(); return; }
    let timer = 0;
    const arm = () => { clearTimeout(timer); if (!document.hidden) timer = window.setTimeout(() => setTopic(next), STAY); };
    arm();
    document.addEventListener("visibilitychange", arm);
    return () => { clearTimeout(timer); document.removeEventListener("visibilitychange", arm); };
  }, [auto, reached, reading, topic]);

  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      if (e.key !== "ArrowRight" && e.key !== "ArrowLeft") return;
      take();
      setTopic((now) => TOPICS[TOPICS.indexOf(now) + (e.key === "ArrowRight" ? 1 : -1)] ?? now);
    };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, []);

  // 樹狀圖的連線對準每一格的中線(格子高度會隨文字變)
  const links = useRef<SVGSVGElement>(null);
  const kids = useRef<HTMLDivElement>(null);
  const [ends, setEnds] = useState<number[]>([]);
  useLayoutEffect(() => {
    const measure = () => {
      const box = links.current?.getBoundingClientRect();
      if (!box?.height || !kids.current) return setEnds([]);
      setEnds([...kids.current.children].map((k) => {
        const r = k.getBoundingClientRect();
        return ((r.top + r.height / 2 - box.top) / box.height) * 100;
      }));
    };
    measure();
    const watch = new ResizeObserver(measure);
    if (kids.current) watch.observe(kids.current);
    return () => watch.disconnect();
  }, [lang]);

  const flow = useRef<HTMLDivElement>(null);
  const lit = new Map(FLOW.filter((f) => f[4] === topic).flatMap(([, a, b]) => [[a, true], [b, true]] as [number, boolean][]));
  const center = (i: number) => ((i + 0.5) / STATIONS.length) * 100;

  return (
    <div className="dc">
      <header className="dc-top">
        <Link to={HOME_PATH[lang]} go={go} className="dc-brand">{t.brand}</Link>
        <Link to={DOCS_PATH[lang]} go={go} current>{t.docs}</Link>
        <Link to={LIVE_PATH[lang]} go={go}>{t.live}</Link>
        <a href={ABOUT_ME} target="_blank" rel="noopener">About me ↗</a>
        <a href={DOCKER_HUB} target="_blank" rel="noopener">Docker Image ↗</a>
        <a href={GITHUB} target="_blank" rel="noopener">GitHub ↗</a>
        <button type="button" lang={other === "en" ? "en" : "zh-Hant"} onClick={() => go(DOCS_PATH[other])}>{t.other}</button>
      </header>

      <main>
        <section className="dc-tree">
          <h1>{wrap(t.title)}</h1>
          <svg ref={links} viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
            {ends.map((y, i) => <path key={i} d={`M0 50C55 50 45 ${y} 100 ${y}`} />)}
          </svg>
          <div ref={kids}>
            {t.tree.map((k) => {
              const inner = <><Icon name={k.icon} className="dc-icon" /><span><b>{k.name}</b>{k.note.map((n) => <small key={n}>{n}</small>)}</span><em>{k.value}</em></>;
              return k.topic
                ? <button type="button" key={k.name} onClick={() => { take(); setTopic(k.topic!); flow.current?.scrollIntoView({ behavior: "smooth" }); }}>{inner}</button>
                : <div key={k.name}>{inner}</div>;
            })}
          </div>
        </section>

        <div ref={flow} className="dc-hint">{t.hint}</div>
        <div ref={split} className="dc-split" onPointerDown={take}>
          <section className="dc-flow" aria-label={t.hint}>
            <div className="dc-lanes">
              {STATIONS.map((s, i) => (
                <span key={s} className={lit.has(i) ? `on ${topic === "guard" ? "no" : s === "user" ? "human" : ""}` : ""}>
                  <Icon name={s} className="dc-icon" />{stationName(s, lang)}
                </span>
              ))}
            </div>
            <div className="dc-rows">
              {FLOW.map(([action, a, b, tone, of]) => (
                <button type="button" key={action} className={`${tone} ${a === b ? "self" : ""} ${of === topic ? "sel" : ""}`} aria-pressed={of === topic} onClick={() => { take(); setTopic(of); }}>
                  {a !== b && <i className={`${b > a ? "right" : "left"} ${action === "call" ? "both" : ""}`}
                                 style={{ left: `calc(${center(Math.min(a, b))}% + 5px)`, width: `calc(${(Math.abs(b - a) / STATIONS.length) * 100}% - 10px)` }} />}
                  <span style={a === b ? { right: 6, transform: "none" } : { left: `${(center(a) + center(b)) / 2}%` }}>{names[action]}</span>
                </button>
              ))}
            </div>
          </section>
          <section key={topic} className="dc-detail" aria-live={auto ? "off" : "polite"} onPointerLeave={() => setReading(false)}
                   onPointerMove={(e) => { if (e.movementX || e.movementY) setReading(true); }}><Detail topic={topic} t={t} onPlay={onPlayReplay} /></section>
        </div>
      </main>
    </div>
  );
}
