import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import { ApiError, api } from "../../shared/api";
import { useCountries } from "../../shared/hooks";
import { useLocalized } from "../../shared/i18n";
import { ErrorBox, Loading, Panel } from "../../shared/ui";

type Group = { key: string; name: string; weight: number; countries: string[] };
type Config = { enabled: boolean; groups: Group[]; impact_max: number; newest_share: number };
type Overview = {
  config: Config;
  defaults: Config;
  pending_by_group: Record<string, number>;
  impact_days: number;
  impact: { iso2: string; weight: number; events: number }[];
  suggest_days: number;
  suggest_min_events: number;
  suggestions: { iso2: string; events: number }[];
};

const KEY = ["queue-priority"];

/** Which countries the AI worker reads first. Administrators only (the API enforces `ai:admin`). */
export function PriorityPanel() {
  const { t } = useTranslation();
  const loc = useLocalized();
  const qc = useQueryClient();
  const countries = useCountries();
  const [draft, setDraft] = useState<Config | null>(null); // null = nothing edited
  const q = useQuery({ queryKey: KEY, queryFn: () => api<Overview>("/queue/priority"), refetchInterval: 60_000 });
  const save = useMutation({
    mutationFn: (body: Config) => api<Overview>("/queue/priority", { method: "PUT", body }),
    onSuccess: (data) => {
      qc.setQueryData(KEY, data);
      setDraft(null);
      void qc.invalidateQueries({ queryKey: ["queue-documents"] });
    },
  });

  const names = useMemo(() => new Map((countries.data ?? []).map((c) => [c.iso2, loc.name(c)])), [countries.data, loc]);
  const sorted = useMemo(
    () => [...names].sort((a, b) => a[1].localeCompare(b[1], loc.lang)),
    [names, loc.lang],
  );

  const o = q.data;
  const cfg = draft ?? o?.config;
  const label = (iso: string) => names.get(iso) ?? iso;
  const edit = (patch: Partial<Config>) => {
    if (cfg) setDraft({ ...cfg, ...patch });
  };
  const editGroup = (key: string, patch: Partial<Group>) => {
    if (cfg) edit({ groups: cfg.groups.map((g) => (g.key === key ? { ...g, ...patch } : g)) });
  };
  const addTo = (g: Group, iso: string) => {
    if (iso && !g.countries.includes(iso)) editGroup(g.key, { countries: [...g.countries, iso] });
  };
  const partners = cfg?.groups.find((g) => g.key === "partners");
  const invalid = cfg?.groups.some((g) => !g.name.trim()) ?? false;
  const err = save.error instanceof ApiError ? save.error.message.replace(/^"|"$/g, "") : null;

  return (
    <Panel
      title={t("queuePriority.title")}
      actions={
        <div className="flex items-center gap-2 text-xs">
          {draft && <span className="text-amber-300">{t("queuePriority.unsaved")}</span>}
          {o && (
            <button type="button" className="btn-ghost" onClick={() => setDraft(o.defaults)}>
              {t("queuePriority.defaults")}
            </button>
          )}
          <button type="button" className="btn-ghost" disabled={!draft || save.isPending} onClick={() => setDraft(null)}>
            {t("queuePriority.cancel")}
          </button>
          <button
            type="button"
            className="rounded bg-sky-600 px-3 py-1 text-white disabled:opacity-40"
            disabled={!draft || invalid || save.isPending}
            onClick={() => draft && save.mutate(draft)}
          >
            {t("queuePriority.save")}
          </button>
        </div>
      }
    >
      {q.isLoading && <Loading />}
      {q.error && <ErrorBox error={q.error} />}
      {err && <div className="px-3 pt-2 text-sm text-rose-400">{err}</div>}
      {cfg && o && (
        <div className="space-y-3 p-3 text-xs text-slate-400" data-testid="queue-priority">
          <p className="text-slate-500">{t("queuePriority.intro")}</p>
          <label className="flex items-center gap-2 text-sm text-slate-200">
            <input type="checkbox" checked={cfg.enabled} onChange={(e) => edit({ enabled: e.target.checked })} />
            {t("queuePriority.enabled")}
          </label>

          <div className="grid gap-2 md:grid-cols-2">
            {cfg.groups.map((g) => (
              <fieldset key={g.key} className="rounded border border-slate-800 p-2" data-testid={`priority-group-${g.key}`}>
                <div className="flex items-center gap-2">
                  <input
                    className="input min-w-0 flex-1"
                    aria-label={t("queuePriority.groupName")}
                    value={g.name}
                    maxLength={80}
                    onChange={(e) => editGroup(g.key, { name: e.target.value })}
                  />
                  <span className="whitespace-nowrap">{t("queuePriority.waiting", { n: o.pending_by_group[g.key] ?? 0 })}</span>
                  <button
                    type="button"
                    className="btn-ghost"
                    aria-label={t("queuePriority.removeGroup", { name: g.name })}
                    onClick={() => edit({ groups: cfg.groups.filter((x) => x.key !== g.key) })}
                  >
                    ×
                  </button>
                </div>
                <Slider
                  label={t("queuePriority.weight")}
                  value={g.weight}
                  onChange={(weight) => editGroup(g.key, { weight })}
                />
                <div className="mt-1 flex flex-wrap gap-1">
                  {g.countries.map((iso) => (
                    <button
                      key={iso}
                      type="button"
                      className="chip border-sky-600 bg-sky-900/40 text-sky-200"
                      aria-label={t("queuePriority.removeCountry", { name: label(iso) })}
                      onClick={() => editGroup(g.key, { countries: g.countries.filter((x) => x !== iso) })}
                    >
                      {label(iso)} ×
                    </button>
                  ))}
                  <select
                    className="rounded border border-slate-700 bg-slate-900 px-1 text-xs"
                    aria-label={t("queuePriority.addCountry", { name: g.name })}
                    value=""
                    onChange={(e) => addTo(g, e.target.value)}
                  >
                    <option value="">{t("queuePriority.add")}</option>
                    {sorted
                      .filter(([iso]) => !g.countries.includes(iso))
                      .map(([iso, name]) => (
                        <option key={iso} value={iso}>
                          {name}
                        </option>
                      ))}
                  </select>
                </div>
              </fieldset>
            ))}
          </div>
          {cfg.groups.length < 20 && (
            <button
              type="button"
              className="btn-ghost"
              onClick={() =>
                edit({
                  groups: [...cfg.groups, { key: `g_${Date.now()}`, name: t("queuePriority.newGroup"), weight: 50, countries: [] }],
                })
              }
            >
              + {t("queuePriority.addGroup")}
            </button>
          )}

          <div className="grid gap-3 md:grid-cols-2">
            <div>
              <Slider label={t("queuePriority.impact")} value={cfg.impact_max} onChange={(impact_max) => edit({ impact_max })} />
              <p className="mt-1 text-slate-500">
                {t("queuePriority.impactHint", { days: o.impact_days })}
                {o.impact.length > 0 && ` ${o.impact.slice(0, 8).map((x) => `${label(x.iso2)} ${Math.round(x.weight)}`).join(" · ")}`}
              </p>
            </div>
            <div>
              <Slider label={t("queuePriority.newest")} value={cfg.newest_share} onChange={(newest_share) => edit({ newest_share })} />
              <p className="mt-1 text-slate-500">{t("queuePriority.newestHint")}</p>
            </div>
          </div>

          <div>
            <span className="text-slate-300">{t("queuePriority.suggestions")}</span>{" "}
            {o.suggestions.length === 0 ? (
              t("queuePriority.noSuggestions", { n: o.suggest_min_events, days: o.suggest_days })
            ) : (
              <span className="inline-flex flex-wrap gap-1">
                {o.suggestions.map((s) => (
                  <button
                    key={s.iso2}
                    type="button"
                    className="chip border-slate-700 text-slate-300 disabled:opacity-40"
                    disabled={!partners || partners.countries.includes(s.iso2)}
                    onClick={() => partners && addTo(partners, s.iso2)}
                  >
                    + {label(s.iso2)} ({s.events})
                  </button>
                ))}
              </span>
            )}
          </div>
          <p className="text-slate-500">
            {t("queuePriority.rest", {
              impact: o.pending_by_group.impact ?? 0,
              none: o.pending_by_group.none ?? 0,
              unscored: o.pending_by_group.unscored ?? 0,
            })}
          </p>
        </div>
      )}
    </Panel>
  );
}

function Slider({ label, value, onChange }: { label: string; value: number; onChange: (v: number) => void }) {
  return (
    <label className="mt-2 flex items-center gap-2">
      <span className="whitespace-nowrap">{label}</span>
      <input type="range" min={0} max={100} step={5} value={value} className="flex-1" onChange={(e) => onChange(Number(e.target.value))} />
      <span className="w-8 text-right text-slate-200 tabular-nums">{value}</span>
    </label>
  );
}
