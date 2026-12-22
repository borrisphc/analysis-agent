// 自帶金鑰的設定面板。
// 金鑰只放在這個分頁的記憶體裡,不寫 localStorage、不送去除了供應商以外的地方。
import { useEffect, useState } from "react";
import { asciiOnly, listModels } from "../api";
import type { Lang } from "../route";
import type { Credentials, Schema, Style } from "../types";

const T = {
  zh: {
    title: "供應商設定",
    note: "金鑰由 User 提供，僅存放於此瀏覽器分頁的記憶體，分頁關閉即失效。不會寫入資料庫、不會記錄於分析歷程、不會出現於系統日誌。",
    style: "供應商類型", url: "端點網址", key: "API 金鑰", model: "模型",
    keyHint: "貼上 API 金鑰", modelHint: "直接輸入模型名稱",
    list: "查詢可用模型", manual: "改為手動輸入", pick: "改回從清單選擇",
    clear: "清除金鑰", cancel: "取消", save: "儲存",
    noKey: "請填入 API 金鑰。", noModel: "請填入模型名稱。", noUrl: "請填入端點網址。",
  },
  en: {
    title: "Provider settings",
    note: "Your key stays in this browser tab and is gone when you close it. It is never stored or logged.",
    style: "Provider type", url: "Endpoint URL", key: "API key", model: "Model",
    keyHint: "Paste API key", modelHint: "Enter model name",
    list: "List models", manual: "Enter manually", pick: "Choose from list",
    clear: "Clear key", cancel: "Cancel", save: "Save",
    noKey: "Enter an API key.", noModel: "Enter a model name.", noUrl: "Enter an endpoint URL.",
  },
} satisfies Record<Lang, Record<string, string>>;

interface Props {
  lang: Lang;
  schema: Schema | null;
  credentials: Credentials | null;
  onSave: (cred: Credentials | null) => void;
  onClose: () => void;
}

const EMPTY: Credentials = { style: "anthropic", apiKey: "", model: "", baseUrl: "" };

export default function Settings({ lang, schema, credentials, onSave, onClose }: Props) {
  const t = T[lang];
  const [draft, setDraft] = useState<Credentials>(credentials ?? EMPTY);
  const [models, setModels] = useState<string[]>([]);
  const [hint, setHint] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [manual, setManual] = useState(!!credentials);

  const needsBaseUrl =
    schema?.styles.find((s) => s.value === draft.style)?.needs_base_url ?? false;

  useEffect(() => {
    if (needsBaseUrl && !draft.baseUrl) setManual(true);
  }, [needsBaseUrl, draft.baseUrl]);

  const set = (patch: Partial<Credentials>) => setDraft((d) => ({ ...d, ...patch }));

  async function fetchModels() {
    setError("");
    setHint("");
    try {
      asciiOnly("API 金鑰", draft.apiKey);
      asciiOnly("端點網址", draft.baseUrl);
    } catch (e) {
      setError((e as Error).message);
      return;
    }
    if (!draft.apiKey.trim()) {
      setError(t.noKey);
      return;
    }
    if (needsBaseUrl && !draft.baseUrl.trim()) {
      setError(t.noUrl);
      return;
    }
    setBusy(true);
    try {
      const res = await listModels(draft.style, draft.apiKey, draft.baseUrl);
      setModels(res.models);
      setHint(res.hint);
      setManual(res.models.length === 0);
      if (res.models.length && !res.models.includes(draft.model)) {
        set({ model: res.models[0] });
      }
    } catch (e) {
      setError((e as Error).message);
      setManual(true);
    } finally {
      setBusy(false);
    }
  }

  function save() {
    setError("");
    try {
      asciiOnly("API 金鑰", draft.apiKey);
      asciiOnly("模型名稱", draft.model);
      asciiOnly("端點網址", draft.baseUrl);
    } catch (e) {
      setError((e as Error).message);
      return;
    }
    if (!draft.apiKey.trim()) return setError(t.noKey);
    if (!draft.model.trim()) return setError(t.noModel);
    if (needsBaseUrl && !draft.baseUrl.trim()) return setError(t.noUrl);
    onSave({ ...draft, apiKey: draft.apiKey.trim(), model: draft.model.trim(),
             baseUrl: draft.baseUrl.trim() });
  }

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal" onClick={(e) => e.stopPropagation()}>
        <h2>{t.title}</h2>
        <p className="hint">{t.note}</p>

        <div className="field">
          <label htmlFor="style">{t.style}</label>
          <select
            id="style"
            value={draft.style}
            onChange={(e) => {
              const style = e.target.value as Style;
              set({ style, model: "" });
              setModels([]);
              setHint("");
            }}
          >
            {(schema?.styles ?? []).map((s) => (
              <option key={s.value} value={s.value}>{s.label}</option>
            ))}
          </select>
        </div>

        {needsBaseUrl && (
          <div className="field">
            <label htmlFor="baseurl">{t.url}</label>
            <input
              id="baseurl" type="text" placeholder="https://api.example.com/v1"
              value={draft.baseUrl}
              onChange={(e) => set({ baseUrl: e.target.value })}
            />
          </div>
        )}

        <div className="field">
          <label htmlFor="key">{t.key}</label>
          <input
            id="key" type="password" autoComplete="off" placeholder={t.keyHint}
            value={draft.apiKey}
            onChange={(e) => set({ apiKey: e.target.value })}
          />
        </div>

        <div className="field">
          <label htmlFor="model">{t.model}</label>
          <div style={{ display: "flex", gap: 8 }}>
            {manual ? (
              <input
                id="model" type="text" placeholder={t.modelHint}
                value={draft.model}
                onChange={(e) => set({ model: e.target.value })}
                style={{ flex: 1 }}
              />
            ) : (
              <select
                id="model" value={draft.model} style={{ flex: 1 }}
                onChange={(e) => set({ model: e.target.value })}
              >
                {models.map((m) => <option key={m} value={m}>{m}</option>)}
              </select>
            )}
            <button className="btn" onClick={fetchModels} disabled={busy}>
              {busy ? <span className="spinner" /> : t.list}
            </button>
          </div>
        </div>

        {models.length > 0 && !manual && (
          <button className="btn ghost small" onClick={() => setManual(true)}>
            {t.manual}
          </button>
        )}
        {manual && models.length > 0 && (
          <button className="btn ghost small" onClick={() => setManual(false)}>
            {t.pick}
          </button>
        )}

        {hint && <div className="notice warn" style={{ marginTop: 10 }}>{hint}</div>}
        {error && <div className="notice bad" style={{ marginTop: 10 }}>{error}</div>}

        <footer>
          {credentials && (
            <button className="btn" onClick={() => onSave(null)}>{t.clear}</button>
          )}
          <button className="btn" onClick={onClose}>{t.cancel}</button>
          <button className="btn primary" onClick={save}>{t.save}</button>
        </footer>
      </div>
    </div>
  );
}
