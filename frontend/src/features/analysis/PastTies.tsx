import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router-dom";
import { useCountries, usePastTies } from "../../shared/hooks";
import { useLocalized } from "../../shared/i18n";
import type { HistoryDataset, PastRecord, PastTies as PastTiesData } from "../../shared/types";
import { ErrorBox, Loading, Panel } from "../../shared/ui";
import { safeHref } from "../../shared/url";

const SHOWN = 10;
const COLOR = { agreement: "#38bdf8", exercise: "#34d399", arms_sale_notice: "#d97706", document_act: "#a78bfa" };
const KINDS = ["agreement", "exercise", "arms_sale_notice", "document_act"] as const;
type YearRow = PastTiesData["years"][number];
const total = (r: Omit<YearRow, "year">) => KINDS.reduce((n, k) => n + (r[k] ?? 0), 0);

/** Agreements and arms sale notices from open datasets, apart from news (GET /countries/{iso2}/history). */
export function PastTies({ iso2, partner }: { iso2: string; partner?: string }) {
  const { t, i18n } = useTranslation();
  const q = usePastTies(iso2, partner);
  const countries = useCountries();
  const loc = useLocalized();
  const [all, setAll] = useState(false);
  const name = (code: string) => loc.name((countries.data ?? []).find((c) => c.iso2 === code)) || t(`acts.org.${code}`, code);
  const usd = (v: number) =>
    new Intl.NumberFormat(i18n.language, { style: "currency", currency: "USD", notation: "compact", maximumFractionDigits: 1 }).format(v);

  if (q.error) return <ErrorBox error={q.error} />;
  const d = q.data;
  const records = d?.records ?? [];
  return (
    <Panel title={t("history.title")}>
      <div data-testid="past-ties">
        {q.isLoading && <Loading />}
        {d && !d.total && <div className="p-3 text-sm text-slate-500">{t("history.none")}</div>}
        {d && d.total > 0 && <Years rows={d.years} from={Math.min(...d.datasets.map((x) => x.from))} to={Math.max(...d.datasets.map((x) => x.to))} />}
        {d && !partner && d.partners.length > 0 && (
          <div className="flex flex-wrap gap-1 px-3 pb-2">
            {d.partners.slice(0, 12).map((p) => (
              <Link key={p.iso2} to={`/relations/${iso2}/${p.iso2}`} className="chip border-slate-700 text-slate-300 hover:border-sky-600">
                {name(p.iso2)} <span className="text-slate-500 tabular-nums">{total(p)}</span>
              </Link>
            ))}
          </div>
        )}
        <ul className="divide-y divide-slate-800 border-t border-slate-800">
          {(all ? records : records.slice(0, SHOWN)).map((r) => (
            <Row key={r.id} r={r} name={name} usd={usd} />
          ))}
        </ul>
        {!all && records.length > SHOWN && (
          <button className="btn-ghost m-3 text-xs" onClick={() => setAll(true)}>
            {t("acts.showAll", { count: records.length })}
          </button>
        )}
        <DatasetNote datasets={d?.datasets ?? []} />
      </div>
    </Panel>
  );
}

function Row({ r, name, usd }: { r: PastRecord; name: (c: string) => string; usd: (v: number) => string }) {
  const { t } = useTranslation();
  const href = safeHref(r.url);
  return (
    <li className="px-3 py-1.5 text-sm text-slate-300">
      <span className="mr-2 inline-block h-2 w-2 rounded-full" style={{ background: COLOR[r.kind] }} />
      <span className="mr-2 text-slate-500 tabular-nums">{r.day ?? r.year}</span>
      {r.kind === "agreement" ? (
        <>
          {name(r.a)} – {name(r.b)} · {t(`history.subtype.${r.subtype}`, r.subtype ?? "")}
          {r.certainty !== "document" && <span className="ml-1 text-[11px] text-amber-300">{t(`history.certainty.${r.certainty}`)}</span>}
        </>
      ) : r.kind === "exercise" ? (
        <>
          {name(r.a)} – {name(r.b)} · {t("acts.type.joint_exercise")}
          {r.title && <> · {r.title}</>}
          {Number(r.subtype) > 2 && <span className="ml-1 text-[11px] text-slate-500">{t("history.countries", { n: r.subtype })}</span>}
        </>
      ) : r.kind === "document_act" ? (
        <span title={r.quote}>
          {name(r.a)} → {name(r.b)} · {t(`acts.type.${r.subtype}`, r.subtype ?? "")}
          {r.title && <> · {r.title}</>}
          <span className="ml-1 text-[11px] text-slate-500">{t("acts.uploaded", { title: r.document ?? "" })}</span>
          {r.claimed_by && <span className="ml-1 text-[11px] text-amber-300">{t("acts.claimed", { who: r.claimed_by })}</span>}
        </span>
      ) : (
        <>
          {name(r.a)} → {name(r.b)} · {r.title ?? t("history.kind.arms_sale_notice")}
          {r.value_usd != null && <> · {usd(r.value_usd)}</>}
          {href && (
            <a className="ml-2 text-[11px] text-slate-500 hover:underline" href={href} target="_blank" rel="noopener noreferrer">
              {t("acts.source")}
            </a>
          )}
        </>
      )}
    </li>
  );
}

/** The axis spans the years the datasets cover, so that years without a record stay visible. */
function Years({ rows, from: first, to: last }: { rows: YearRow[]; from: number; to: number }) {
  const { t } = useTranslation();
  const by = new Map(rows.map((r) => [r.year, r]));
  const years = Array.from({ length: last - first + 1 }, (_, i) => first + i);
  const max = Math.max(...rows.map(total));
  return (
    <div className="p-3">
      <div className="flex h-16 items-end gap-px" role="img" aria-label={t("history.perYear")}>
        {years.map((y) => {
          const r = by.get(y);
          return (
            <div
              key={y}
              className="flex h-full min-w-0 flex-1 flex-col justify-end"
              title={`${y}: ${KINDS.filter((k) => r?.[k]).map((k) => `${r?.[k]} ${t(`history.kind.${k}`)}`).join(", ") || 0}`}
            >
              {KINDS.map((k) => (
                <div key={k} style={{ height: `${((r?.[k] ?? 0) / max) * 100}%`, background: COLOR[k] }} />
              ))}
            </div>
          );
        })}
      </div>
      <div className="mt-1 flex justify-between text-[11px] text-slate-500 tabular-nums">
        <span>{first}</span>
        <span className="flex gap-3">
          {KINDS.map((k) => (
            <span key={k}>
              <span className="mr-1 inline-block h-2 w-2 rounded-full" style={{ background: COLOR[k] }} />
              {t(`history.kind.${k}`)}
            </span>
          ))}
        </span>
        <span>{last}</span>
      </div>
    </div>
  );
}

/** Which years each dataset covers: a gap there is missing data, not missing relations. */
export function DatasetNote({ datasets }: { datasets: HistoryDataset[] }) {
  const { t } = useTranslation();
  return (
    <div className="border-t border-slate-800 px-3 py-2 text-[11px] text-slate-500">
      <p>{t("history.note")}</p>
      {datasets.map((d) => {
        const href = safeHref(d.url);
        return (
          <p key={d.key} title={d.citation ?? undefined}>
            {t(`history.kind.${d.kind}`)}: {d.from}–{d.to} {d.name && "· "}
            {href ? (
              <a className="hover:underline" href={href} target="_blank" rel="noopener noreferrer">
                {d.name}
              </a>
            ) : (
              d.name
            )}
          </p>
        );
      })}
    </div>
  );
}
