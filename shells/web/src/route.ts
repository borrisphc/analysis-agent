// 三個頁面的網址。後端對不認得的路徑一律回 index.html,所以直接打開任何一個都可以。
export type Page = "home" | "docs" | "live";
export type Lang = "zh" | "en";
export interface Route { page: Page; lang: Lang }

export function parseRoute(pathname: string): Route {
  const path = pathname.replace(/\/+$/, "") || "/";
  if (path === "/docs") return { page: "docs", lang: "zh" };
  if (path === "/en/docs") return { page: "docs", lang: "en" };
  if (path === "/live") return { page: "live", lang: "zh" };
  if (path === "/en/live") return { page: "live", lang: "en" };
  return { page: "home", lang: path === "/en" ? "en" : "zh" };
}

export const HOME_PATH: Record<Lang, string> = { zh: "/", en: "/en" };
export const DOCS_PATH: Record<Lang, string> = { zh: "/docs", en: "/en/docs" };
export const LIVE_PATH: Record<Lang, string> = { zh: "/live", en: "/en/live" };
