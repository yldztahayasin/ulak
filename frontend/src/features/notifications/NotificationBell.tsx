import { useQueryClient } from "@tanstack/react-query";
import { Bell } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router-dom";
import { api } from "../../shared/api";
import { useNotifications } from "../../shared/hooks";
import { useLocalized } from "../../shared/i18n";
import { cx } from "../../shared/ui";

export function NotificationBell() {
  const { t, i18n } = useTranslation();
  const loc = useLocalized();
  const q = useNotifications();
  const qc = useQueryClient();
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const close = (e: MouseEvent) => {
      if (box.current && !box.current.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", close);
    return () => document.removeEventListener("mousedown", close);
  }, []);
  const read = async (id: string) => {
    await api(`/notifications/${id}/read`, { method: "POST" });
    void qc.invalidateQueries({ queryKey: ["notifications"] });
  };
  const readAll = async () => {
    await api("/notifications/read-all", { method: "POST" });
    void qc.invalidateQueries({ queryKey: ["notifications"] });
  };
  const unread = q.data?.unread ?? 0;
  return (
    <div className="relative" ref={box}>
      <button className="btn-ghost relative" onClick={() => setOpen(!open)} aria-label={t("notifications.title")} title={t("notifications.title")}>
        <Bell size={15} />
        {unread > 0 && (
          <span className="absolute -top-1 -right-1 rounded-full bg-rose-600 px-1 text-[10px] leading-4 font-semibold text-white">{unread > 99 ? "99+" : unread}</span>
        )}
      </button>
      {open && (
        <div className="absolute right-0 z-50 mt-2 w-96 rounded-lg border border-slate-700 bg-slate-900 shadow-xl">
          <div className="flex items-center justify-between border-b border-slate-800 px-3 py-2 text-xs text-slate-400">
            <span className="font-semibold uppercase">{t("notifications.title")}</span>
            {unread > 0 && (
              <button className="underline" onClick={readAll}>
                {t("notifications.readAll")}
              </button>
            )}
          </div>
          <div className="max-h-96 overflow-y-auto">
            {(q.data?.items ?? []).length === 0 && <div className="p-3 text-xs text-slate-500">{t("notifications.none")}</div>}
            {(q.data?.items ?? []).map((n) => (
              <div key={n.id} className={cx("border-b border-slate-800 px-3 py-2 text-xs", !n.read_at && "bg-sky-950/30")} onMouseEnter={() => !n.read_at && read(n.id)}>
                <div className="flex items-center gap-1 text-[10px] text-slate-500">
                  {t(`notifications.kind.${n.kind}`, n.kind)} · {new Date(n.created_at).toLocaleString(i18n.language === "en" ? "en-GB" : "tr-TR")}
                </div>
                {n.payload?.report_id ? (
                  <Link className="text-slate-100 hover:underline" to={`/reports?open=${n.payload.report_id}`} onClick={() => setOpen(false)}>
                    {n.title}
                  </Link>
                ) : (
                  <div className="text-slate-100">
                    {n.title}
                    {n.payload?.count != null && <span className="text-slate-400"> — {t("notifications.newEvents", { count: n.payload.count })}</span>}
                  </div>
                )}
                {n.payload?.events?.map((e) => (
                  <Link key={e.id} className="mt-0.5 block truncate text-sky-300 hover:underline" to={`/events/${e.id}`} onClick={() => setOpen(false)}>
                    • {loc.title(e)}
                  </Link>
                ))}
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
