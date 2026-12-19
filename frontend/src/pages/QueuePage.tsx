import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router-dom";
import { ApiError, api } from "../shared/api";
import { useCan, useSources } from "../shared/hooks";
import { Badge, ErrorBox, Loading, Pager, Panel } from "../shared/ui";
import { safeHref } from "../shared/url";
import { STATUS } from "./DocumentsPage";
import { CapacityPanel } from "../features/queue/CapacityPanel";
import { PriorityPanel } from "../features/queue/PriorityPanel";

type Summary = {
  by_status: Record<string, number>;
  pending: number;
  pending_with_video: number;
  processed_last_hour: number;
  processed_last_day: number;
  eta_hours: number | null;
  oldest_pending_fetched_at: string | null;
};
type Item = {
  id: string;
  title: string | null;
  url: string;
  source_name: string | null;
  language_hint: string | null;
  published_at: string | null;
  fetched_at: string;
  status: string;
  video_provider: string | null;
  has_video: boolean;
  event_id: string | null;
  position: number | null;
  sent_to_worker: boolean;
  prioritized: boolean;
  priority_score: number | null;
  priority_country: string | null;
  priority_group: string | null;
};

const STATUSES = ["pending", "processing", "processed", "irrelevant", "insufficient_text", "failed", "duplicate"];
const PAGE_SIZE = 50;

/** AI processing queue — administrators only (the API enforces `ai:admin`; the page is also hidden). */
export function QueuePage() {
  const { t, i18n } = useTranslation();
  const qc = useQueryClient();
  const canAdmin = useCan("ai:admin");
  const sources = useSources();
  const [f, setF] = useState({ status: "pending", source_id: "", has_video: false, q: "" });
  const [page, setPage] = useState(1);
  const set = (patch: Partial<typeof f>) => {
    setF((x) => ({ ...x, ...patch }));
    setPage(1);
  };

  const summary = useQuery({
    queryKey: ["queue-summary"],
    queryFn: () => api<Summary>("/queue/summary"),
    enabled: canAdmin,
    refetchInterval: 30_000,
  });
  const list = useQuery({
    queryKey: ["queue-documents", f, page],
    queryFn: () =>
      api<{ items: Item[]; total: number }>("/queue/documents", {
        params: {
          status: f.status || undefined,
          source_id: f.source_id || undefined,
          has_video: f.has_video || undefined,
          q: f.q.trim() || undefined,
          page,
          page_size: PAGE_SIZE,
        },
      }),
    enabled: canAdmin,
    refetchInterval: 15_000,
  });
  const prioritize = useMutation({
    mutationFn: (id: string) => api<{ task_id: string }>(`/queue/documents/${id}/prioritize`, { method: "POST" }),
    onSettled: () => qc.invalidateQueries({ queryKey: ["queue-documents"] }),
  });

  if (!canAdmin) return <p className="p-4 text-sm text-slate-400">{t("aiQueue.adminOnly")}</p>;

  const locale = i18n.language === "en" ? "en-GB" : "tr-TR";
  const fmt = (d: string | null) => (d ? new Date(d).toLocaleString(locale) : "—");
  const n = (x: number) => x.toLocaleString(locale);
  const s = summary.data;
  const prioErr = prioritize.error instanceof ApiError ? prioritize.error.message.replace(/^"|"$/g, "") : null;

  return (
    <div className="mx-auto max-w-7xl space-y-4 p-4">
      <h1 className="text-xl font-semibold text-slate-100">{t("aiQueue.title")}</h1>
      <p className="text-xs text-slate-500">{t("aiQueue.intro")}</p>

      {summary.error && <ErrorBox error={summary.error} />}
      {s && (
        <div className="grid gap-2 text-sm md:grid-cols-5" data-testid="queue-summary">
          <Stat label={t("aiQueue.pending")} value={n(s.pending)} />
          <Stat label={t("aiQueue.pendingVideo")} value={n(s.pending_with_video)} />
          <Stat label={t("aiQueue.lastHour")} value={n(s.processed_last_hour)} hint={t("aiQueue.lastDay", { n: n(s.processed_last_day) })} />
          <Stat label={t("aiQueue.eta")} value={s.eta_hours == null ? "—" : t("aiQueue.hours", { h: s.eta_hours })} hint={t("aiQueue.etaHint")} />
          <Stat label={t("aiQueue.oldest")} value={fmt(s.oldest_pending_fetched_at)} />
          <div className="flex flex-wrap gap-1 md:col-span-5">
            {STATUSES.filter((k) => s.by_status[k]).map((k) => (
              <Badge key={k} className={STATUS[k] ?? "bg-slate-700"}>
                {t(`documents.st_${k}`, k)}: {n(s.by_status[k])}
              </Badge>
            ))}
          </div>
        </div>
      )}

      <PriorityPanel />

      <CapacityPanel />

      <Panel title={t("aiQueue.list")}>
        <div className="flex flex-wrap items-end gap-3 p-3 text-xs text-slate-400">
          <label>
            {t("documents.status")}
            <select className="input mt-1" value={f.status} onChange={(e) => set({ status: e.target.value })}>
              <option value="">{t("aiQueue.all")}</option>
              {STATUSES.map((k) => (
                <option key={k} value={k}>
                  {t(`documents.st_${k}`, k)}
                </option>
              ))}
            </select>
          </label>
          <label>
            {t("aiQueue.source")}
            <select className="input mt-1" value={f.source_id} onChange={(e) => set({ source_id: e.target.value })}>
              <option value="">{t("aiQueue.all")}</option>
              {sources.data?.items.map((src) => (
                <option key={src.id} value={src.id}>
                  {src.name}
                </option>
              ))}
            </select>
          </label>
          <label>
            {t("aiQueue.search")}
            <input className="input mt-1" value={f.q} maxLength={200} onChange={(e) => set({ q: e.target.value })} />
          </label>
          <label className="flex items-center gap-1 pb-1">
            <input type="checkbox" checked={f.has_video} onChange={(e) => set({ has_video: e.target.checked })} />
            {t("aiQueue.videoOnly")}
          </label>
        </div>
        {prioErr && <div className="px-3 pb-2 text-sm text-rose-400">{prioErr}</div>}
        {list.isLoading && <Loading />}
        {list.error && <ErrorBox error={list.error} />}
        {list.data && list.data.items.length === 0 && <p className="p-3 text-sm text-slate-500">{t("aiQueue.empty")}</p>}
        {list.data && list.data.items.length > 0 && (
          <>
            <table className="w-full text-sm">
              <thead>
                <tr className="text-left text-[11px] text-slate-500">
                  <th className="px-3 py-2">{t("aiQueue.position")}</th>
                  <th className="px-3 py-2">{t("documents.docTitle")}</th>
                  <th className="px-3 py-2">{t("aiQueue.source")}</th>
                  <th className="px-3 py-2">{t("documents.publishedAt")}</th>
                  <th className="px-3 py-2">{t("documents.status")}</th>
                  <th className="px-3 py-2" />
                </tr>
              </thead>
              <tbody>
                {list.data.items.map((d) => {
                  const href = safeHref(d.url);
                  const canMove = (d.status === "pending" || d.status === "failed") && !d.prioritized;
                  return (
                    <tr key={d.id} className="border-t border-slate-800 align-top">
                      <td className="px-3 py-2 text-xs text-slate-400">
                        {d.position == null ? "—" : n(d.position)}
                        {d.status === "pending" && d.priority_score != null && (
                          <div className="mt-0.5 text-[11px] text-slate-500">
                            {t("queuePriority.score", { n: Math.round(d.priority_score) })}
                            {d.priority_country && ` · ${d.priority_country}`}
                            {d.priority_group === "impact" && ` (${t("queuePriority.auto")})`}
                          </div>
                        )}
                      </td>
                      <td className="px-3 py-2 text-slate-200">
                        {/* source text: rendered as plain text, never as HTML */}
                        {d.title ?? "—"}
                        {d.has_video && (
                          <Badge className="ml-2 bg-sky-900/50 text-sky-300">
                            {t("aiQueue.video")}
                            {d.video_provider ? ` · ${t(`video.provider.${d.video_provider}`, d.video_provider)}` : ""}
                          </Badge>
                        )}
                        <div className="mt-0.5 flex gap-2 text-[11px]">
                          {href && (
                            <a className="text-sky-400 hover:underline" href={href} target="_blank" rel="noopener noreferrer nofollow">
                              {t("documents.original")}
                            </a>
                          )}
                          {d.event_id && (
                            <Link className="text-emerald-400 hover:underline" to={`/events/${d.event_id}`}>
                              {t("aiQueue.event")}
                            </Link>
                          )}
                          {d.language_hint && <span className="uppercase text-slate-500">{d.language_hint}</span>}
                        </div>
                      </td>
                      <td className="px-3 py-2 text-xs text-slate-400">{d.source_name ?? "—"}</td>
                      <td className="px-3 py-2 text-xs text-slate-400">{fmt(d.published_at)}</td>
                      <td className="px-3 py-2">
                        <Badge className={STATUS[d.status] ?? "bg-slate-700"}>{t(`documents.st_${d.status}`, d.status)}</Badge>
                        {d.prioritized ? (
                          <div className="mt-1 text-[11px] text-amber-300">{t("aiQueue.prioritized")}</div>
                        ) : (
                          d.sent_to_worker && <div className="mt-1 text-[11px] text-slate-500">{t("aiQueue.sent")}</div>
                        )}
                      </td>
                      <td className="px-3 py-2 text-right">
                        {canMove && (
                          <button
                            type="button"
                            className="rounded border border-amber-700 px-2 py-0.5 text-xs text-amber-200 hover:bg-amber-900/30 disabled:opacity-40"
                            disabled={prioritize.isPending}
                            onClick={() => prioritize.mutate(d.id)}
                          >
                            {t("aiQueue.moveUp")}
                          </button>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
            <Pager page={page} total={list.data.total} pageSize={PAGE_SIZE} onPage={setPage} />
          </>
        )}
      </Panel>
    </div>
  );
}

function Stat({ label, value, hint }: { label: string; value: string; hint?: string }) {
  return (
    <div className="rounded border border-slate-800 bg-slate-900/60 p-2">
      <div className="text-[11px] text-slate-500">{label}</div>
      <div className="text-lg text-slate-100">{value}</div>
      {hint && <div className="text-[11px] text-slate-500">{hint}</div>}
    </div>
  );
}
