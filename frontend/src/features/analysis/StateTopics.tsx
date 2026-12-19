import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router-dom";
import { useCountries, useStateTopics } from "../../shared/hooks";
import { useLocalized } from "../../shared/i18n";
import type { StateAct, StateTopics as Data } from "../../shared/types";
import { ErrorBox, Loading, Panel } from "../../shared/ui";
import { safeHref } from "../../shared/url";

const SHOWN = 8;
const HOSTILE = new Set(["sanction_or_restriction", "dispute", "military_incident"]);

/** What states did with each other according to the reports, one block per matter (GET /countries/{iso2}/acts). */
export function StateTopics({ iso2, partner }: { iso2: string; partner?: string }) {
  const { t, i18n } = useTranslation();
  const q = useStateTopics(iso2, partner);
  const countries = useCountries();
  const loc = useLocalized();
  const [all, setAll] = useState(false);

  const name = (code: string) => {
    const c = (countries.data ?? []).find((x) => x.iso2 === code);
    return c ? loc.name(c) : t(`acts.org.${code}`, code);
  };
  const title = (e: StateAct) => (i18n.language.startsWith("tr") ? e.title_tr : e.title_en) || e.title;

  if (q.error) return <ErrorBox error={q.error} />;
  const topics = q.data?.topics ?? [];
  return (
    <Panel title={t("acts.title")}>
      <div data-testid="state-topics">
        {q.isLoading && <Loading />}
        {q.data && !topics.length && <div className="p-3 text-sm text-slate-500">{t("acts.none")}</div>}
        {(all ? topics : topics.slice(0, SHOWN)).map((topic) => (
          <Topic key={topic.acts[0].id} topic={topic} name={name} title={title} iso2={iso2} showPartner={!partner} />
        ))}
        {!all && topics.length > SHOWN && (
          <button className="btn-ghost m-3 text-xs" onClick={() => setAll(true)}>
            {t("acts.showAll", { count: topics.length })}
          </button>
        )}
        <p className="border-t border-slate-800 px-3 py-2 text-[11px] text-slate-500">
          {t("acts.note")} {!!q.data?.reports_waiting && t("acts.waiting", { count: q.data.reports_waiting })}
        </p>
      </div>
    </Panel>
  );
}

function Topic(p: {
  topic: Data["topics"][number];
  name: (code: string) => string;
  title: (e: StateAct) => string;
  iso2: string;
  showPartner: boolean;
}) {
  const { t, i18n } = useTranslation();
  const { topic, name } = p;
  const isCountry = topic.partner.length === 2 && topic.partner !== "EU" && topic.partner !== "UN";
  return (
    <details className="border-b border-slate-800 px-3 py-2 last:border-0">
      <summary className="cursor-pointer text-sm text-slate-200">
        {p.showPartner && <span className="font-semibold">{name(topic.partner)} · </span>}
        {topic.types.map((x) => (
          <span key={x} className={`mr-1 rounded border border-slate-700 px-1.5 py-0.5 text-[11px] ${HOSTILE.has(x) ? "text-rose-300" : "text-emerald-300"}`}>
            {t(`acts.type.${x}`, x)}
          </span>
        ))}
        <span>{p.title(topic.acts[0])}</span>
        <span className="ml-2 text-[11px] text-slate-500">
          {topic.first === topic.last ? topic.last : `${topic.first} – ${topic.last}`} · {t("acts.counts", { reports: topic.reports, sources: topic.sources })}
        </span>
      </summary>
      <ul className="mt-2 space-y-2">
        {topic.acts.map((e) => {
          const href = safeHref(e.url);
          return (
            <li key={e.id} className="border-l border-slate-700 pl-3 text-xs text-slate-300">
              <div>
                {name(e.a)} → {name(e.b)} · {t(`acts.type.${e.type}`, e.type)} · {t(`acts.stage.${e.stage}`, e.stage)}
                {e.system && <> · {e.system}</>}
                {e.claimed_by && <span className="text-amber-300"> · {t("acts.claimed", { who: e.claimed_by })}</span>}
              </div>
              {e.summary_tr && i18n.language.startsWith("tr") && <div className="mt-0.5 text-sm text-slate-200">{e.summary_tr}</div>}
              <blockquote className="my-0.5 text-slate-400">“{e.quote}”</blockquote>
              <div className="text-[11px] text-slate-500">
                {e.date}
                {e.event_id && (
                  <>
                    {" · "}
                    <Link className="hover:underline" to={`/events/${e.event_id}`}>
                      {t("acts.openEvent")}
                    </Link>
                  </>
                )}
                {e.uploaded && ` · ${t("acts.uploaded", { title: e.title })}`}
                {href && (
                  <>
                    {" · "}
                    <a className="hover:underline" href={href} target="_blank" rel="noopener noreferrer">
                      {e.source ?? t("acts.source")}
                    </a>
                  </>
                )}
              </div>
            </li>
          );
        })}
      </ul>
      {p.showPartner && isCountry && (
        <Link className="mt-1 inline-block text-[11px] text-slate-400 hover:underline" to={`/relations/${p.iso2}/${topic.partner}`}>
          {name(p.iso2)} – {name(topic.partner)}
        </Link>
      )}
    </details>
  );
}
