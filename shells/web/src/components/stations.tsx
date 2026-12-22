// 時序圖的站名、圖示與動作名稱。即時分析與技術說明共用,兩頁的叫法才會一樣。
import type { ReactNode } from "react";
import type { Action, Station } from "../loop";
import type { Lang } from "../route";

const ICONS: Record<Station | "chat" | "tap" | "chart" | "cloud", ReactNode> = {
  retriever: <><circle cx="10.5" cy="10.5" r="6" /><path d="M15 15l5.5 5.5" /></>,
  crag: <path d="M4 5h16l-6.2 7.4V19l-3.6-2v-4.6z" />,
  analyst: <><rect x="4" y="8" width="16" height="11" rx="3" /><path d="M12 8V4M1.8 12v3.5M22.2 12v3.5M9 12.4v1.4M15 12.4v1.4M9.6 16.4h4.8" /></>,
  tools: <path d="M14.5 6.5a4 4 0 0 0 5 5L11 20a2.5 2.5 0 0 1-3.6-3.6L16 8M14.5 6.5 17 4a4 4 0 0 0-5 5" />,
  reviewer: <><path d="M12 3l7.5 3v5.5c0 4.5-3 7.6-7.5 9.5-4.5-1.9-7.5-5-7.5-9.5V6z" /><path d="M8.5 12l2.5 2.5 4.5-5" /></>,
  writer: <path d="M4 20l1-4.5L16 4.5l3.5 3.5L8.5 19z" />,
  user: <><circle cx="12" cy="8" r="3.8" /><path d="M4.6 20c.8-3.9 3.7-5.9 7.4-5.9s6.6 2 7.4 5.9" /></>,
  chat: <path d="M4 5h16v11H10l-5 4v-4H4z" />,
  tap: <path d="M9.5 12.5V6a1.6 1.6 0 0 1 3.2 0v5l4.7 1.1c1 .25 1.6 1.1 1.5 2.1l-.5 4c-.15 1.1-1 1.8-2 1.8h-4.2c-.7 0-1.3-.3-1.7-.8l-4-5c-.9-1.2.6-2.7 1.8-1.8zM7.2 6.3a4 4 0 0 1 7.8-.9" />,
  chart: <path d="M4 20V4M4 20h16M8 16v-4M12.5 16V8M17 16v-6" />,
  cloud: <path d="M7 18h10.5a4 4 0 0 0 .5-8A6 6 0 0 0 6.5 9.5 4.3 4.3 0 0 0 7 18z" />,
};
export type IconName = keyof typeof ICONS;

export const Icon = ({ name, className }: { name: IconName; className: string }) => (
  <svg className={className} viewBox="0 0 24 24" aria-hidden="true">{ICONS[name]}</svg>
);

const NAMES: Record<Exclude<Station, "user">, string> = {
  retriever: "Retriever", crag: "CRAG", analyst: "Analyst", tools: "Tools", reviewer: "Reviewer", writer: "Writer",
};
export const stationName = (s: Station, lang: Lang): string => (s === "user" ? (lang === "en" ? "User" : "使用者") : NAMES[s]);

export const ACTION_NAMES: Record<Lang, Record<Action, string>> = {
  zh: {
    search: "檢索知識", deliver: "交付知識", call: "呼叫工具", back: "回傳數據", block: "護欄攔下",
    submit_candidates: "提交候選", reject_candidates: "退回候選", accept_candidates: "接受候選", force_candidates: "附意見放行候選",
    submit_conclusion: "提交結論", reject_conclusion: "退回結論", accept_conclusion: "接受結論", force_conclusion: "附意見放行結論",
    wait: "等待確認", reply: "回覆", write: "撰寫答案", answer: "交付答案",
  },
  en: {
    search: "Retrieve knowledge", deliver: "Deliver knowledge", call: "Call tools", back: "Return data", block: "Blocked by guardrail",
    submit_candidates: "Submit candidates", reject_candidates: "Reject candidates", accept_candidates: "Accept candidates", force_candidates: "Pass with comments",
    submit_conclusion: "Submit conclusion", reject_conclusion: "Reject conclusion", accept_conclusion: "Accept conclusion", force_conclusion: "Pass with comments",
    wait: "Await confirmation", reply: "Reply", write: "Write answer", answer: "Deliver answer",
  },
};
