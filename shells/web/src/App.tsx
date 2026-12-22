import { Suspense, lazy, useCallback, useEffect, useState } from "react";
import Home from "./components/Home";
import type { ReplayRequest } from "./components/Live";
import { getSchema } from "./api";
import { LIVE_PATH, parseRoute, type Lang } from "./route";
import type { Credentials, Schema } from "./types";

// 主頁只載自己要用的;另外兩頁點開才載
const Live = lazy(() => import("./components/Live"));
const Docs = lazy(() => import("./components/Docs"));
const Settings = lazy(() => import("./components/Settings"));

const TITLE: Record<Lang, string> = {
  zh: "製程異常根因分析 Agent", en: "Process-Anomaly Root-Cause Analysis Agent",
};
const Loading = () => <div className="empty"><span className="spinner" /></div>;

export default function App() {
  const [route, setRoute] = useState(() => parseRoute(window.location.pathname));
  // 即時分析開過就一直掛著、只是藏起來:卸載的話,跑到一半的分析就看不到了
  const [liveOpened, setLiveOpened] = useState(route.page === "live");
  const [schema, setSchema] = useState<Schema | null>(null);
  const [settingsOpen, setSettingsOpen] = useState(false);
  // 金鑰只放在這個元件的狀態裡 —— 不寫 localStorage,重整就要重貼
  const [credentials, setCredentials] = useState<Credentials | null>(null);
  const [request, setRequest] = useState<ReplayRequest | null>(null);

  const apply = useCallback(() => {
    const next = parseRoute(window.location.pathname);
    setRoute(next);
    if (next.page === "live") setLiveOpened(true);
  }, []);

  const go = useCallback((path: string) => {
    window.history.pushState(null, "", path);
    apply();
    if (!path.includes("#")) window.scrollTo(0, 0);
  }, [apply]);

  useEffect(() => {
    window.addEventListener("popstate", apply);
    return () => window.removeEventListener("popstate", apply);
  }, [apply]);

  useEffect(() => {
    document.documentElement.lang = route.lang === "en" ? "en" : "zh-Hant";
    document.title = TITLE[route.lang];
  }, [route.lang]);

  // 主頁與技術說明的重播:切到即時分析播放
  const playReplay = useCallback((id: string) => {
    setRequest((last) => ({ id, nonce: (last?.nonce ?? 0) + 1 }));
    go(LIVE_PATH[route.lang]);
  }, [go, route.lang]);

  // 主頁與技術說明不連後端;打開即時分析才取設定視窗要用的供應商清單。拿不到就維持空的,送出時後端會回錯誤
  const { page, lang } = route;
  useEffect(() => {
    if (liveOpened) getSchema().then(setSchema).catch(() => {});
  }, [liveOpened]);

  return (
    <>
      {page === "home" && <Home lang={lang} go={go} onPlayReplay={playReplay} />}

      {liveOpened && (
        <Suspense fallback={page === "live" ? <Loading /> : null}>
          <Live lang={lang} go={go} hidden={page !== "live"} credentials={credentials}
                onOpenSettings={() => setSettingsOpen(true)} request={request} />
        </Suspense>
      )}

      {page === "docs" && (
        <Suspense fallback={<Loading />}>
          <Docs lang={lang} go={go} onPlayReplay={playReplay} />
        </Suspense>
      )}

      {settingsOpen && (
        <Suspense fallback={null}>
          <Settings
            lang={lang}
            schema={schema}
            credentials={credentials}
            onClose={() => setSettingsOpen(false)}
            onSave={(cred) => { setCredentials(cred); setSettingsOpen(false); }}
          />
        </Suspense>
      )}
    </>
  );
}
