// 站內連結:一般點擊在頁面內切換(進行中的分析不會中斷),按住 Ctrl/中鍵照常開新分頁。
import type { ReactNode } from "react";

export default function Link({ to, go, className, current, children }: {
  to: string; go: (path: string) => void; className?: string; current?: boolean; children: ReactNode;
}) {
  return (
    <a href={to} className={className} aria-current={current ? "page" : undefined}
       onClick={(e) => {
         if (e.button !== 0 || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return;
         e.preventDefault();
         e.stopPropagation();
         go(to);
       }}>
      {children}
    </a>
  );
}
