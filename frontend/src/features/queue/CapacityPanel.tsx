import { useQuery } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { api } from "../../shared/api";
import { Badge, ErrorBox, Panel } from "../../shared/ui";

type Hour = { hour: string; arrived: number; finished: number; worker_seconds: number | null; model_seconds: number };
type Capacity = {
  status: "ok" | "tight" | "over" | "unknown";
  arrivals_per_hour: number;
  finished_per_hour: number;
  seconds_per_report: number | null;
  capacity_per_hour: number | null;
  required_share: number | null;
  workers_needed: number | null;
  worker_busy_share: number | null;
  model_time_share: number | null;
  backlog: number;
  backlog_trend_per_hour: number;
  drain_hours: number | null;
  hints: string[];
  window_hours: number;
  timed_hours: number;
  dispatch_per_hour: number;
  ollama_models: { name: string; vram_mb: number; size_mb: number; cpu_share: number | null }[] | null;
  series: Hour[];
  usage: Usage;
};
type Usage = {
  by_task: { task: string; calls: number; input_tokens: number | null; output_tokens: number | null }[];
  models: { model: string; engine: string; local: boolean; input_tokens: number; output_tokens: number; api_cost: number | null }[];
  input_tokens: number;
  output_tokens: number;
  tokens_per_report: number | null;
  currency: string;
  api_cost: number;
  unpriced_external_models: string[];
  kwh: number | null;
  electricity_cost: number | null;
  electricity_set: boolean;
  total_cost: number | null;
  cost_per_1000_reports: number | null;
  what_if: WhatIf | null;
};
type WhatIf = {
  currency: string;
  as_of: string | null;
  sources: string[];
  batch_discount: number | null;
  rows: {
    label: string;
    vendor: string;
    input_per_mtok: number;
    output_per_mtok: number;
    window_cost: number;
    per_day: number;
    per_month: number;
    per_month_batch: number | null;
    per_1000_reports: number | null;
  }[];
};

const STATUS_STYLE: Record<Capacity["status"], string> = {
  ok: "bg-emerald-800 text-emerald-100",
  tight: "bg-amber-700 text-amber-50",
  over: "bg-rose-800 text-rose-100",
  unknown: "bg-slate-700 text-slate-200",
};

/** Admin-only: is the single AI worker keeping up with what arrives? (GET /queue/capacity, ai:admin) */
export function CapacityPanel() {
  const { t, i18n } = useTranslation();
  const q = useQuery({ queryKey: ["queue-capacity"], queryFn: () => api<Capacity>("/queue/capacity"), refetchInterval: 60_000 });
  const locale = i18n.language === "en" ? "en-GB" : "tr-TR";
  const num = (x: number | null, d = 0) => (x == null ? "—" : x.toLocaleString(locale, { maximumFractionDigits: d }));
  const pct = (x: number | null) => (x == null ? "—" : `${Math.round(x * 100)}%`);
  const c = q.data;
  const max = Math.max(1, ...(c?.series ?? []).flatMap((h) => [h.arrived, h.finished]));
  return (
    <Panel
      title={t("aiQueue.capacity.title")}
      actions={c && <Badge className={STATUS_STYLE[c.status]}>{t(`aiQueue.capacity.status.${c.status}`)}</Badge>}
    >
      <div className="space-y-3 p-3 text-sm" data-testid="queue-capacity">
        {q.error && <ErrorBox error={q.error} />}
        {c && (
          <>
            <div className="grid gap-2 md:grid-cols-4">
              <Kpi label={t("aiQueue.capacity.arrivals")} value={num(c.arrivals_per_hour, 1)} hint={t("aiQueue.capacity.perHour")} />
              <Kpi label={t("aiQueue.capacity.finished")} value={num(c.finished_per_hour, 1)} hint={t("aiQueue.capacity.perHour")} />
              <Kpi
                label={t("aiQueue.capacity.required")}
                value={pct(c.required_share)}
                hint={c.workers_needed == null ? undefined : t("aiQueue.capacity.workers", { n: num(c.workers_needed, 1) })}
                strong={c.status === "over"}
              />
              <Kpi
                label={t("aiQueue.capacity.drain")}
                value={c.drain_hours == null ? (c.backlog ? t("aiQueue.capacity.never") : "—") : t("aiQueue.hours", { h: num(c.drain_hours, 1) })}
                hint={t("aiQueue.capacity.trend", { n: num(c.backlog_trend_per_hour, 1) })}
              />
              <Kpi label={t("aiQueue.capacity.perReport")} value={c.seconds_per_report == null ? "—" : `${num(c.seconds_per_report, 1)} s`} />
              <Kpi label={t("aiQueue.capacity.max")} value={num(c.capacity_per_hour, 0)} hint={t("aiQueue.capacity.perHour")} />
              <Kpi label={t("aiQueue.capacity.busy")} value={pct(c.worker_busy_share)} />
              <Kpi label={t("aiQueue.capacity.model")} value={pct(c.model_time_share)} hint={t("aiQueue.capacity.modelHint")} />
            </div>
            {!!c.hints.length && (
              <ul className="space-y-1 text-xs">
                {c.hints.map((h) => (
                  <li key={h} className="rounded bg-slate-800/70 px-2 py-1 text-amber-200">
                    {t(`aiQueue.capacity.hint.${h}`, { dispatch: num(c.dispatch_per_hour) })}
                  </li>
                ))}
              </ul>
            )}
            <div>
              <div className="mb-1 flex gap-3 text-[11px] text-slate-400">
                <span>
                  <i className="mr-1 inline-block h-2 w-2 bg-sky-500" />
                  {t("aiQueue.capacity.arrivals")}
                </span>
                <span>
                  <i className="mr-1 inline-block h-2 w-2 bg-emerald-500" />
                  {t("aiQueue.capacity.finished")}
                </span>
              </div>
              <div className="flex h-24 items-end gap-px" role="img" aria-label={t("aiQueue.capacity.chart")}>
                {c.series.map((h) => (
                  <div
                    key={h.hour}
                    className="flex h-full flex-1 items-end gap-px"
                    title={`${new Date(h.hour).toLocaleString(locale, { hour: "2-digit", day: "2-digit", month: "2-digit" })} — ${t("aiQueue.capacity.arrivals")}: ${h.arrived}, ${t("aiQueue.capacity.finished")}: ${h.finished}`}
                  >
                    <div className="flex-1 bg-sky-500/80" style={{ height: `${(100 * h.arrived) / max}%` }} />
                    <div className="flex-1 bg-emerald-500/80" style={{ height: `${(100 * h.finished) / max}%` }} />
                  </div>
                ))}
              </div>
              <div className="mt-1 flex justify-between text-[10px] text-slate-500">
                <span>{t("aiQueue.capacity.ago", { h: c.window_hours })}</span>
                <span>{t("aiQueue.capacity.now")}</span>
              </div>
            </div>
            <div className="text-xs text-slate-400">
              {t("aiQueue.capacity.gpu")}:{" "}
              {c.ollama_models == null
                ? t("aiQueue.capacity.ollamaDown")
                : c.ollama_models.length
                  ? c.ollama_models
                      .map(
                        (m) =>
                          `${m.name} (${num(m.vram_mb / 1024, 1)} GB VRAM${(m.cpu_share ?? 0) > 0.1 ? `, %${Math.round((m.cpu_share ?? 0) * 100)} ${t("aiQueue.capacity.onCpu")}` : ""})`,
                      )
                      .join(" · ")
                  : t("aiQueue.capacity.noModel")}
            </div>
            <UsageBlock u={c.usage} hours={c.window_hours} num={num} />
            <p className="text-[11px] text-slate-500">{t("aiQueue.capacity.note", { timed: c.timed_hours, window: c.window_hours })}</p>
          </>
        )}
      </div>
    </Panel>
  );
}

function Kpi({ label, value, hint, strong }: { label: string; value: string; hint?: string; strong?: boolean }) {
  return (
    <div className="rounded border border-slate-800 bg-slate-950/40 px-3 py-2">
      <div className="text-[11px] text-slate-400">{label}</div>
      <div className={`text-lg font-semibold ${strong ? "text-rose-300" : "text-slate-100"}`}>{value}</div>
      {hint && <div className="text-[11px] text-slate-500">{hint}</div>}
    </div>
  );
}

function UsageBlock({ u, hours, num }: { u: Usage; hours: number; num: (x: number | null, d?: number) => string }) {
  const { t } = useTranslation();
  const money = (x: number | null) => (x == null ? t("aiQueue.usage.unset") : `${num(x, 2)} ${u.currency}`);
  return (
    <div className="space-y-2 border-t border-slate-800 pt-3" data-testid="queue-usage">
      <div className="text-xs font-semibold text-slate-300">{t("aiQueue.usage.title", { h: hours })}</div>
      <div className="grid gap-2 md:grid-cols-4">
        <Kpi label={t("aiQueue.usage.input")} value={num(u.input_tokens)} />
        <Kpi label={t("aiQueue.usage.output")} value={num(u.output_tokens)} />
        <Kpi label={t("aiQueue.usage.perReport")} value={num(u.tokens_per_report)} />
        <Kpi
          label={t("aiQueue.usage.total")}
          value={money(u.total_cost)}
          hint={u.cost_per_1000_reports == null ? undefined : t("aiQueue.usage.per1000", { v: money(u.cost_per_1000_reports) })}
        />
      </div>
      <table className="w-full text-xs">
        <thead className="text-left text-slate-500">
          <tr>
            <th className="py-1 font-normal">{t("aiQueue.usage.task")}</th>
            <th className="py-1 text-right font-normal">{t("aiQueue.usage.calls")}</th>
            <th className="py-1 text-right font-normal">{t("aiQueue.usage.input")}</th>
            <th className="py-1 text-right font-normal">{t("aiQueue.usage.output")}</th>
          </tr>
        </thead>
        <tbody className="text-slate-300">
          {u.by_task.map((r) => (
            <tr key={r.task} className="border-t border-slate-800/60">
              <td className="py-1">{t(`aiQueue.usage.taskName.${r.task}`, r.task)}</td>
              <td className="py-1 text-right">{num(r.calls)}</td>
              <td className="py-1 text-right">{num(r.input_tokens)}</td>
              <td className="py-1 text-right">{num(r.output_tokens)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <div className="text-xs text-slate-400">
        {t("aiQueue.usage.api")}: {money(u.api_cost)} · {t("aiQueue.usage.electricity")}:{" "}
        {u.electricity_set ? `${money(u.electricity_cost)} (${num(u.kwh, 2)} kWh)` : t("aiQueue.usage.unset")}
      </div>
      {!!u.unpriced_external_models.length && (
        <div className="text-xs text-amber-200">{t("aiQueue.usage.unpriced", { models: u.unpriced_external_models.join(", ") })}</div>
      )}
      <p className="text-[11px] text-slate-500">{t("aiQueue.usage.note")}</p>
      {u.what_if && !!u.what_if.rows.length && <WhatIfTable w={u.what_if} hours={hours} num={num} />}
    </div>
  );
}

function WhatIfTable({ w, hours, num }: { w: WhatIf; hours: number; num: (x: number | null, d?: number) => string }) {
  const { t } = useTranslation();
  const m = (x: number | null) => (x == null ? "—" : `${num(x, 2)} ${w.currency}`);
  return (
    <div className="space-y-2 border-t border-slate-800 pt-3" data-testid="queue-what-if">
      <div className="text-xs font-semibold text-slate-300">{t("aiQueue.whatIf.title")}</div>
      <div className="overflow-x-auto">
        <table className="w-full text-xs">
          <thead className="text-left text-slate-500">
            <tr>
              <th className="py-1 font-normal">{t("aiQueue.whatIf.model")}</th>
              <th className="py-1 text-right font-normal">{t("aiQueue.whatIf.price")}</th>
              <th className="py-1 text-right font-normal">{t("aiQueue.whatIf.window", { h: hours })}</th>
              <th className="py-1 text-right font-normal">{t("aiQueue.whatIf.month")}</th>
              <th className="py-1 text-right font-normal">{t("aiQueue.whatIf.batch")}</th>
              <th className="py-1 text-right font-normal">{t("aiQueue.whatIf.per1000")}</th>
            </tr>
          </thead>
          <tbody className="text-slate-300">
            {w.rows.map((r) => (
              <tr key={r.label} className="border-t border-slate-800/60">
                <td className="py-1">
                  {r.label} <span className="text-slate-500">{r.vendor}</span>
                </td>
                <td className="py-1 text-right text-slate-400">
                  {num(r.input_per_mtok, 2)} / {num(r.output_per_mtok, 2)}
                </td>
                <td className="py-1 text-right">{m(r.window_cost)}</td>
                <td className="py-1 text-right font-semibold">{m(r.per_month)}</td>
                <td className="py-1 text-right">{m(r.per_month_batch)}</td>
                <td className="py-1 text-right">{m(r.per_1000_reports)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="text-[11px] text-slate-500">
        {t("aiQueue.whatIf.note", { date: w.as_of ?? "—", currency: w.currency })} {w.sources.join(" · ")}
      </p>
    </div>
  );
}
