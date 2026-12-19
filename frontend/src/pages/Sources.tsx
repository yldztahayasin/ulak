import { useTranslation } from "react-i18next";
import { useSources } from "../shared/hooks";
import { useLocalized } from "../shared/i18n";
import { Badge, ErrorBox, Loading, Panel } from "../shared/ui";
import { safeHref } from "../shared/url";

const STATUS = {
  active: "bg-emerald-600/20 text-emerald-300",
  inactive: "bg-slate-700 text-slate-400",
  missing_credentials: "bg-amber-600/20 text-amber-300",
  error: "bg-rose-600/20 text-rose-300",
  rate_limited: "bg-amber-600/20 text-amber-300",
} as Record<string, string>;

export function SourcesPage() {
  const { t } = useTranslation();
  const loc = useLocalized();
  const q = useSources();
  return (
    <div className="mx-auto max-w-6xl p-4">
      <Panel title={t("sources.title")}>
        {q.isLoading && <Loading />}
        {q.error && <ErrorBox error={q.error} />}
        {q.data && (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="text-left text-[11px] text-slate-500">
                  <th className="px-3 py-2">{t("sources.name")}</th>
                  <th className="px-3 py-2">{t("sources.type")}</th>
                  <th className="px-3 py-2">{t("sources.status")}</th>
                  <th className="px-3 py-2 text-right">{t("sources.documents")}</th>
                  <th className="px-3 py-2">{t("sources.lastSuccess")}</th>
                  <th className="px-3 py-2">{t("sources.lastError")}</th>
                </tr>
              </thead>
              <tbody>
                {q.data.items.map((s) => {
                  const href = safeHref(s.url);
                  return (
                    <tr key={s.id} className="border-t border-slate-800 align-top">
                      <td className="px-3 py-2">
                        {href ? (
                          <a className="text-slate-100 hover:underline" href={href} target="_blank" rel="noopener noreferrer nofollow">
                            {s.name}
                          </a>
                        ) : (
                          s.name
                        )}
                        <div className="flex gap-1 text-[11px] text-slate-500">
                          {s.connector}
                          {s.language && ` · ${s.language}`}
                          {s.is_primary_source && <Badge className="bg-sky-600/20 text-sky-300">{t("sources.primary")}</Badge>}
                          {s.parent_agency && <span>· {t("sources.agency")}: {s.parent_agency}</span>}
                        </div>
                      </td>
                      <td className="px-3 py-2 text-xs text-slate-400">{s.source_type}</td>
                      <td className="px-3 py-2">
                        <Badge className={STATUS[s.status] ?? "bg-slate-700"}>{t(`sources.status_${s.status}`, s.status)}</Badge>
                      </td>
                      <td className="px-3 py-2 text-right tabular-nums">{s.document_count}</td>
                      <td className="px-3 py-2 text-xs text-slate-400">{loc.date(s.last_success_at)}</td>
                      <td className="max-w-xs truncate px-3 py-2 text-xs text-rose-300" title={s.last_error ?? ""}>
                        {s.last_error}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </Panel>
    </div>
  );
}
