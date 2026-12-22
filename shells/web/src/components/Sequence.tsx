// 時序圖:站名在上、箭頭一行一行往下。主頁與即時分析共用,兩頁看起來才會是同一個 Agent。
import { useEffect, useRef } from "react";
import { STATIONS, type Row, type Station, type Tone } from "../loop";
import type { Lang } from "../route";
import { ACTION_NAMES, Icon, stationName } from "./stations";
import "../sequence.css";

export type Arrow = Pick<Row, "action" | "from" | "to" | "tone" | "returned" | "tools" | "comment">;

const center = (station: number) => ((station + 0.5) / STATIONS.length) * 100;

/** onSelect 只有即時分析有:可以點開的那幾行列出工具次數並能展開;主頁只放站名與動作。 */
export default function Sequence({ rows, current, lang, selected, onSelect, canOpen }: {
  rows: Arrow[]; current: { to: Station; tone: Tone } | undefined; lang: Lang;
  selected?: number; onSelect?: (i: number) => void; canOpen?: (r: Arrow) => boolean;
}) {
  const box = useRef<HTMLDivElement>(null);
  // 捲到最新的一行;外框變矮時(播完按鈕放大)也要再捲一次,最後一行才不會被切掉
  useEffect(() => {
    const el = box.current;
    if (!el) return;
    const latest = () => { el.scrollTop = el.scrollHeight; };
    latest();
    const watcher = new ResizeObserver(latest);
    watcher.observe(el);
    return () => watcher.disconnect();
  }, [rows.length]);
  return (
    <>
      <div className="lv-lanes">
        {STATIONS.map((s) => (
          <span key={s} className={current?.to === s ? `cur ${current.tone}` : ""}><Icon name={s} className="lv-icon" />{stationName(s, lang)}</span>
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
                {onSelect && canOpen?.(r)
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
