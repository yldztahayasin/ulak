import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router-dom";
import { useCountries, usePatterns } from "../../shared/hooks";
import { useLocalized } from "../../shared/i18n";
import type { CountryPattern } from "../../shared/types";
import { Badge, ErrorBox, Loading, Panel } from "../../shared/ui";
import { LIKELIHOOD_TONE } from "./Assessment";
import { DatasetNote } from "./PastTies";

const SHOWN = 10;
const COUNTS = ["agreements", "exercises", "sales", "documents"] as const;
const TONE: Record<CountryPattern["rule"], string> = {
  no_past_record: "bg-sky-600/20 text-sky-300",
  continuing: "bg-emerald-600/20 text-emerald-300",
  mixed: "bg-amber-600/20 text-amber-300",
  strained: "bg-rose-600/20 text-rose-300",
};

/** Present reports compared with past records, one line per pair with its reasons (GET /stats/patterns). */
export function Patterns({ iso2 }: { iso2?: string }) {
  const { t, i18n } = useTranslation();
  const q = usePatterns(iso2);
  const countries = useCountries();
  const loc = useLocalized();
  const [all, setAll] = useState(false);
  const name = (code: string) => loc.name((countries.data ?? []).find((c) => c.iso2 === code)) || code;

  if (q.error) return <ErrorBox error={q.error} />;
  const rows = q.data?.patterns ?? [];
  return (
    <Panel title={t("patterns.title")}>
      <div data-testid="patterns">
        {q.isLoading && <Loading />}
        {q.data && !rows.length && <div className="p-3 text-sm text-slate-500">{t("patterns.none")}</div>}
        <ul className="divide-y divide-slate-800">
          {(all ? rows : rows.slice(0, SHOWN)).map((p) => {
            const [a, b] = p.b === iso2 ? [p.b, p.a] : [p.a, p.b];
            const e = p.example;
            return (
              <li key={`${a}-${b}`} className="px-3 py-2 text-sm">
                <Link className="font-semibold text-slate-100 hover:underline" to={`/relations/${a}/${b}`}>
                  {name(a)} – {name(b)}
                </Link>
                <Badge className={`ml-2 ${TONE[p.rule]}`}>{t(`patterns.rule.${p.rule}`)}</Badge>
                {p.sources < 2 && <span className="ml-2 text-[11px] text-amber-300">{t("patterns.oneSource")}</span>}
                <div className="text-xs text-slate-400">
                  {t("patterns.now", { cooperation: p.cooperation, tension: p.tension, reports: p.reports, sources: p.sources })}{" "}
                  {p.past.last_year
                    ? t("patterns.past", {
                        list: COUNTS.filter((k) => p.past[k]).map((k) => t(`patterns.count.${k}`, { n: p.past[k] })).join(", "),
                        year: p.past.last_year,
                      })
                    : t("patterns.noPast")}
                </div>
                {p.expected && (
                  <Link className="my-1 block border-l-2 border-sky-700 pl-2 text-xs text-slate-200 hover:underline" to={`/relations/${a}/${b}`}>
                    <span className="text-slate-400">{t("assess.expected")}</span> {p.expected.text}
                    <Badge className={`ml-1 ${LIKELIHOOD_TONE[p.expected.likelihood]}`}>{t(`assess.likelihood.${p.expected.likelihood}`)}</Badge>
                  </Link>
                )}
                <div className="text-xs text-slate-500">
                  {t("patterns.example")}{" "}
                  {e.event_id ? (
                    <Link className="hover:underline" to={`/events/${e.event_id}`}>
                      {(i18n.language.startsWith("tr") && e.summary_tr) || e.title_en || e.title}
                    </Link>
                  ) : (
                    (i18n.language.startsWith("tr") && e.summary_tr) || e.title
                  )}
                </div>
              </li>
            );
          })}
        </ul>
        {!all && rows.length > SHOWN && (
          <button className="btn-ghost m-3 text-xs" onClick={() => setAll(true)}>
            {t("acts.showAll", { count: rows.length })}
          </button>
        )}
        <p className="border-t border-slate-800 px-3 pt-2 text-[11px] text-slate-500">
          {t("patterns.note")} {!!q.data?.reports_waiting && t("acts.waiting", { count: q.data.reports_waiting })}
        </p>
        <DatasetNote datasets={q.data?.datasets ?? []} />
      </div>
    </Panel>
  );
}
