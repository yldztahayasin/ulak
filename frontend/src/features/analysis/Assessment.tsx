import { Sparkles } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router-dom";
import { useAssessment, useCan, useCountries, useRequestAssessment, useReviewAssessment } from "../../shared/hooks";
import { useLocalized } from "../../shared/i18n";
import type { AssessmentEvidence, CountryAssessment, Likelihood } from "../../shared/types";
import { Badge, Button, ErrorBox, Loading, Panel } from "../../shared/ui";
import { safeHref } from "../../shared/url";

export const LIKELIHOOD_TONE: Record<Likelihood, string> = {
  likely: "bg-sky-600/20 text-sky-300",
  possible: "bg-amber-600/20 text-amber-300",
  unlikely: "bg-slate-700 text-slate-300",
};

function Refs({ refs }: { refs: string[] }) {
  return <span className="ml-1 text-[11px] text-slate-500">[{refs.join(", ")}]</span>;
}

function EvidenceRow({ e }: { e: AssessmentEvidence }) {
  const { t } = useTranslation();
  const loc = useLocalized();
  const href = safeHref(e.url);
  return (
    <li>
      <span className="mr-1 font-semibold text-slate-400">{e.n}</span>
      {e.event_id ? (
        <Link className="hover:underline" to={`/events/${e.event_id}`}>
          {e.said}
        </Link>
      ) : (
        e.said
      )}
      {e.claimed_by && <span className="text-amber-300"> · {t("assess.claim", { who: e.claimed_by })}</span>}
      <span className="text-slate-500">
        {" "}
        · {e.date && `${loc.date(e.date)} · `}
        {href ? (
          <a className="text-sky-400 hover:underline" href={href} target="_blank" rel="noopener noreferrer nofollow">
            {e.source ?? t("detail.openSource")}
          </a>
        ) : (
          e.source
        )}
      </span>
    </li>
  );
}

function Review({ a }: { a: CountryAssessment }) {
  const { t } = useTranslation();
  const review = useReviewAssessment();
  const [note, setNote] = useState("");
  const send = (verdict: "confirmed" | "rejected") => review.mutate({ id: a.id, review: verdict, note });
  return (
    <div className="flex flex-wrap items-center gap-2">
      <input
        className="min-w-48 flex-1 rounded border border-slate-700 bg-slate-900 px-2 py-1 text-xs text-slate-200"
        value={note}
        maxLength={1000}
        placeholder={t("assess.notePlaceholder")}
        aria-label={t("assess.notePlaceholder")}
        onChange={(e) => setNote(e.target.value)}
      />
      <Button disabled={review.isPending} onClick={() => send("confirmed")}>
        {t("assess.confirm")}
      </Button>
      <Button disabled={review.isPending} onClick={() => send("rejected")}>
        {t("assess.reject")}
      </Button>
      {review.error && <ErrorBox error={review.error} />}
    </div>
  );
}

/** What the AI expects two countries to do, with the evidence behind every statement (GET /relations/a/b/assessment). */
export function Assessment({ a, b }: { a: string; b: string }) {
  const { t } = useTranslation();
  const loc = useLocalized();
  const q = useAssessment(a, b);
  const ask = useRequestAssessment(a, b);
  const countries = useCountries();
  const canAsk = useCan("assistant:use");
  const canReview = useCan("events:review");
  const name = (code: string) => loc.name((countries.data ?? []).find((c) => c.iso2 === code)) || code;

  const d = q.data;
  const x = d?.assessment;
  const c = x?.content;
  return (
    <Panel
      title={
        <span className="inline-flex items-center gap-1">
          <Sparkles size={14} /> {t("assess.title")}
        </span>
      }
      actions={
        canAsk && d && !d.pending ? (
          <button className="btn-ghost text-xs" disabled={ask.isPending} onClick={() => ask.mutate()}>
            {t(x ? "assess.again" : "assess.make")}
          </button>
        ) : undefined
      }
    >
      <div data-testid="assessment" className="space-y-3 p-3 text-sm">
        {q.isLoading && <Loading />}
        {(q.error || ask.error) && <ErrorBox error={q.error ?? ask.error} />}
        {d?.pending && <p className="text-sky-300">{t("assess.pending")}</p>}
        {d?.error && !d.pending && <p className="text-amber-300">{t(`assess.error.${d.error}`, t("assess.error.other"))}</p>}
        {d && !x && !d.pending && !d.error && <p className="text-slate-500">{t("assess.none")}</p>}
        {x && c && (
          <>
            <div className="flex flex-wrap items-center gap-2 text-[11px] text-slate-500">
              <Badge className="bg-slate-700 text-slate-200">{t(`assess.confidence.${c.confidence}`)}</Badge>
              {x.review && (
                <Badge className={x.review === "confirmed" ? "bg-emerald-600/20 text-emerald-300" : "bg-rose-600/20 text-rose-300"}>
                  {t(`assess.review.${x.review}`)}
                </Badge>
              )}
              <span>
                {loc.date(x.created_at)} · {x.model_version}
              </span>
              {d.outdated && <span className="text-amber-300">{t("assess.outdated")}</span>}
            </div>
            {x.review_note && <p className="text-xs text-slate-400">{t("assess.reviewNote", { note: x.review_note })}</p>}
            <p className="text-slate-100">
              {c.summary.text}
              <Refs refs={c.summary.refs} />
            </p>

            <section>
              <h3 className="mb-1 text-[11px] font-semibold text-slate-500 uppercase">{t("assess.outlook", { n: c.horizon_months })}</h3>
              <ul className="space-y-2">
                {c.outlook.map((e, i) => (
                  <li key={i} className="border-l-2 border-slate-700 pl-3">
                    <span className="font-semibold text-slate-100">{name(e.country)}</span>
                    <Badge className={`ml-2 ${LIKELIHOOD_TONE[e.likelihood]}`}>{t(`assess.likelihood.${e.likelihood}`)}</Badge>
                    <div className="text-slate-200">
                      {e.text}
                      <Refs refs={e.refs} />
                    </div>
                    <div className="text-xs text-slate-400">{t("assess.reason", { text: e.reason })}</div>
                    {e.signs.length > 0 && <div className="text-xs text-slate-400">{t("assess.signs", { text: e.signs.join(" · ") })}</div>}
                  </li>
                ))}
              </ul>
            </section>

            {c.counter && (
              <section>
                <h3 className="mb-1 text-[11px] font-semibold text-slate-500 uppercase">{t("assess.counter")}</h3>
                <p className="text-slate-300">
                  {c.counter.text}
                  <Refs refs={c.counter.refs} />
                </p>
              </section>
            )}
            {c.aims.length > 0 && (
              <section>
                <h3 className="mb-1 text-[11px] font-semibold text-slate-500 uppercase">{t("assess.aims")}</h3>
                <ul className="space-y-1 text-slate-300">
                  {c.aims.map((s, i) => (
                    <li key={i}>
                      <span className="font-semibold">{name(s.country)}:</span> {s.text}
                      <Refs refs={s.refs} />
                    </li>
                  ))}
                </ul>
              </section>
            )}
            {c.gaps.length > 0 && (
              <section>
                <h3 className="mb-1 text-[11px] font-semibold text-slate-500 uppercase">{t("assess.gaps")}</h3>
                <ul className="list-disc space-y-1 pl-5 text-xs text-slate-400">
                  {c.gaps.map((g, i) => (
                    <li key={i}>{g}</li>
                  ))}
                </ul>
              </section>
            )}
            <details className="text-xs">
              <summary className="cursor-pointer text-slate-400">{t("assess.evidence", { n: x.evidence.length })}</summary>
              <ul className="mt-2 space-y-1 text-slate-300">
                {x.evidence.map((e) => (
                  <EvidenceRow key={e.n} e={e} />
                ))}
              </ul>
            </details>
            {canReview && <Review key={x.id} a={x} />}
          </>
        )}
        <p className="border-t border-slate-800 pt-2 text-[11px] text-slate-500">{t("assess.note")}</p>
      </div>
    </Panel>
  );
}
