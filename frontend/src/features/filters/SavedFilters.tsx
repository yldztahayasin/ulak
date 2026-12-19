import { Bell, BellOff, Save, Trash2 } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { EMPTY_FILTERS, toParams, useFilters } from "../../shared/filters";
import { useApiMutation, useCurrentFilters, useSavedFilters } from "../../shared/hooks";
import type { SavedFilterRow } from "../../shared/types";
import { ErrorBox, cx } from "../../shared/ui";

/** Save the current dashboard filter; optionally subscribe (in-app notification for new matching events). */
export function SavedFilters() {
  const { t } = useTranslation();
  const f = useCurrentFilters();
  const set = useFilters((s) => s.set);
  const list = useSavedFilters();
  const [name, setName] = useState("");
  const create = useApiMutation<Record<string, unknown>>(() => "/saved-filters", "POST", [["saved-filters"]]);
  const patch = useApiMutation<{ id: string; is_subscription: boolean }>((b) => `/saved-filters/${b.id}`, "PATCH", [["saved-filters"]]);
  const del = useApiMutation<{ id: string }>((b) => `/saved-filters/${b.id}`, "DELETE", [["saved-filters"]]);

  const save = () => {
    const p = toParams(f);
    create.mutate(
      {
        name: name.trim(),
        filters: {
          date_from: p.date_from, date_to: p.date_to, category_id: p.category_id, country: p.country,
          verification_status: p.verification_status, q: p.q, include_demo: p.include_demo,
          ...(f.hasVideo ? { has_video: true } : {}),
        },
        is_subscription: false,
      },
      { onSuccess: () => setName("") },
    );
  };
  const apply = (s: SavedFilterRow) => {
    const x = s.filters as Record<string, unknown>;
    set({
      ...EMPTY_FILTERS,
      dateFrom: (x.date_from as string) ?? null,
      dateTo: (x.date_to as string) ?? null,
      categoryIds: (x.category_id as number[]) ?? [],
      countries: (x.country as string[]) ?? [],
      verification: (x.verification_status as string[]) ?? [],
      q: (x.q as string) ?? "",
      hasVideo: !!x.has_video,
      includeDemo: false, // the UI no longer offers demo data
    } as never);
  };

  return (
    <div className="space-y-2 border-t border-slate-800 pt-3">
      <h3 className="text-xs text-slate-400">{t("saved.title")}</h3>
      <div className="flex gap-1">
        <input className="input flex-1 py-1 text-xs" placeholder={t("saved.name")} value={name} maxLength={120} onChange={(e) => setName(e.target.value)} />
        <button className="btn-ghost" disabled={!name.trim() || create.isPending} onClick={save} title={t("saved.save")} aria-label={t("saved.save")}>
          <Save size={13} />
        </button>
      </div>
      {create.error && <ErrorBox error={create.error} />}
      <ul className="space-y-1">
        {(list.data ?? []).map((s) => (
          <li key={s.id} className="flex items-center gap-1 text-xs">
            <button className="flex-1 truncate text-left text-slate-300 hover:underline" onClick={() => apply(s)} title={t("saved.apply")}>
              {s.name}
            </button>
            <button
              className={cx("btn-ghost px-1", s.is_subscription ? "text-amber-300" : "text-slate-500")}
              onClick={() => patch.mutate({ id: s.id, is_subscription: !s.is_subscription })}
              title={s.is_subscription ? t("saved.unsubscribe") : t("saved.subscribe")}
              aria-label={s.is_subscription ? t("saved.unsubscribe") : t("saved.subscribe")}
            >
              {s.is_subscription ? <Bell size={12} /> : <BellOff size={12} />}
            </button>
            <button className="btn-ghost px-1 text-slate-500 hover:text-rose-300" onClick={() => del.mutate({ id: s.id })} aria-label={t("saved.delete")} title={t("saved.delete")}>
              <Trash2 size={12} />
            </button>
          </li>
        ))}
      </ul>
      <p className="text-[10px] text-slate-500">{t("saved.note")}</p>
    </div>
  );
}
