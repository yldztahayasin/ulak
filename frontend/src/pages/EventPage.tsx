import { ArrowLeft, EyeOff, ExternalLink, Video } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Link, useNavigate, useParams } from "react-router-dom";
import { api } from "../shared/api";
import { MediaGeoPanel } from "../features/events/MediaGeoPanel";
import { useCan, useCategories, useCountries, useEvent, useEventMutation, useEventVerification, useEvidence } from "../shared/hooks";
import { useLocalized } from "../shared/i18n";
import { EventImage } from "../features/events/EventImage";
import { VideoPlayer } from "../features/events/VideoPlayer";
import { formatDuration, useBlurred } from "../shared/media";
import type { Contradiction, Evidence, VideoInfo } from "../shared/types";
import { safeHref } from "../shared/url";
import { Badge, Button, DemoBadge, ErrorBox, Loading, Panel, VerificationBadge, cx } from "../shared/ui";
import { useQueryClient } from "@tanstack/react-query";

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div>
      <div className="text-[11px] text-slate-500">{label}</div>
      <div className="text-sm text-slate-200">{children}</div>
    </div>
  );
}

const SEVERITY = { low: "bg-slate-700 text-slate-300", medium: "bg-amber-600/30 text-amber-200", high: "bg-rose-600/30 text-rose-200" };

export function EventPage() {
  const { id = "" } = useParams();
  const { t } = useTranslation();
  const loc = useLocalized();
  const nav = useNavigate();
  const qc = useQueryClient();
  const ev = useEvent(id);
  const evidence = useEvidence(id);
  const ver = useEventVerification(id);
  const cats = useCategories();
  const countries = useCountries();
  const canReview = useCan("events:review");
  const [picked, setPicked] = useState<number[]>([]);
  const [note, setNote] = useState("");
  const [actionError, setActionError] = useState<unknown>(null);
  const sensitive = useBlurred(ev.data?.category_id);
  const [revealed, setRevealed] = useState(false);
  const blurred = sensitive && !revealed;

  const split = useEventMutation<{ event_source_ids: number[]; note: string }>(() => `/events/${id}/split`);
  const review = useEventMutation<{ review_status?: string; hidden?: boolean; note: string }>(() => `/events/${id}`, "PATCH");

  if (ev.isLoading) return <Loading />;
  if (ev.error) return <ErrorBox error={ev.error} />;
  const e = ev.data!;
  const cat = cats.data?.find((c) => c.id === e.category_id);
  const sub = cat?.subcategories.find((s) => s.id === e.subcategory_id);
  const countryName = (iso: string) => loc.name(countries.data?.find((c) => c.iso2 === iso)) || iso;
  const translated = loc.lang === "en" ? e.title_en : e.title_tr;
  const summary = loc.lang === "en" ? e.summary_en : e.summary_tr;
  const b = e.verification_breakdown;

  const run = async (fn: () => Promise<unknown>) => {
    setActionError(null);
    try {
      await fn();
      setNote("");
      setPicked([]);
    } catch (err) {
      setActionError(err);
    }
  };

  const updateContradiction = (c: Contradiction, status: string) =>
    run(async () => {
      await api(`/contradictions/${c.id}`, { method: "PATCH", body: { status, note: note || null } });
      await qc.invalidateQueries();
    });

  return (
    <div className="mx-auto max-w-6xl space-y-4 p-4">
      <button className="btn-ghost flex items-center gap-1 text-sm" onClick={() => nav(-1)}>
        <ArrowLeft size={14} /> {t("common.back")}
      </button>
      <Link className="btn-ghost ml-2 text-xs" to={`/graph?center=event:${e.id}`}>
        {t("nav.graph")}
      </Link>

      {e.data_origin === "demo" && (
        <div className="rounded border border-fuchsia-700 bg-fuchsia-950/40 p-2 text-sm text-fuchsia-200">{t("common.demoWarning")}</div>
      )}
      {e.hidden_at && (
        <div className="rounded border border-slate-600 bg-slate-800/60 p-2 text-sm text-slate-200">{t("detail.hidden")}</div>
      )}
      {ver.data?.merged_into_id && (
        <div className="rounded border border-amber-700 bg-amber-950/40 p-2 text-sm text-amber-200">
          {t("detail.merged")}{" "}
          <Link className="underline" to={`/events/${ver.data.merged_into_id}`}>
            {t("detail.goMerged")}
          </Link>
        </div>
      )}

      <header className="space-y-2">
        <div className="flex flex-wrap items-center gap-2 text-xs text-slate-400">
          <span>{cat ? loc.name(cat) : t("common.unknown")}</span>
          {sub && <span>/ {loc.name(sub)}</span>}
          <DemoBadge origin={e.data_origin} />
          <VerificationBadge status={e.verification_status} />
          {e.has_contradictions && <Badge className="bg-rose-600/30 text-rose-200">{t("detail.contradictions")}</Badge>}
        </div>
        <h1 className="text-xl font-semibold text-slate-50">{e.title}</h1>
        <div className="text-[11px] text-slate-500">{t("detail.original")}</div>
        {translated && translated !== e.title && (
          <div>
            <div className="text-base text-slate-300">{translated}</div>
            <div className="text-[11px] text-slate-500">{t("detail.translated")}</div>
          </div>
        )}
      </header>

      <div className="grid gap-4 lg:grid-cols-3">
        <Panel title={t("detail.aiSummary")} className="lg:col-span-2">
          {e.image_document_id && (
            <LeadImage eventId={e.id} documentId={e.image_document_id} docs={evidence.data?.documents ?? []} blurred={blurred} onReveal={() => setRevealed(true)} />
          )}
          <div className="space-y-2 p-3">
            <p className="text-sm leading-relaxed text-slate-200">{summary ?? <span className="text-slate-500">{t("detail.noSummary")}</span>}</p>
            <p className="text-[11px] text-slate-500">{t("detail.aiSummaryNote")}</p>
          </div>
        </Panel>
        <Panel>
          <div className="grid grid-cols-2 gap-3 p-3">
            <Field label={t("detail.eventDate")}>
              {e.event_date ? `${loc.date(e.event_date)}${e.event_date_precision && e.event_date_precision !== "day" ? ` (${e.event_date_precision})` : ""}` : "—"}
              {e.provenance?.event_date_year_inferred === true && <div className="text-[11px] text-amber-400">{t("detail.yearInferred")}</div>}
            </Field>
            <Field label={t("detail.published")}>{loc.date(e.published_at)}</Field>
            <Field label={t("detail.status")}>{t(`eventStatus.${e.status}`, e.status)}</Field>
            <Field label={t("detail.precision")}>{t(`precision.${e.location_precision}`, e.location_precision)}</Field>
            <div className="col-span-2">
              <Field label={t("detail.countries")}>
                {e.countries.length
                  ? e.countries.map((c, i) => (
                      <span key={c.country_iso2}>
                        {i > 0 && ", "}
                        <Link className="hover:underline" to={`/countries/${c.country_iso2}`}>
                          {countryName(c.country_iso2)}
                        </Link>
                        {c.role && <span className="text-slate-500"> ({t(`analysis.role.${c.role}`, c.role)})</span>}
                      </span>
                    ))
                  : "—"}
              </Field>
            </div>
            <Field label={t("detail.extraction")}>{e.ai_extraction_score ?? "—"}</Field>
            <Field label={t("detail.model")}>
              <span className="text-xs">{e.model_version ?? "—"}</span>
            </Field>
          </div>
        </Panel>
      </div>

      {b && (
        <Panel title={`${t("detail.assessment")}: ${b.score} / 100`}>
          <div className="p-3">
            <p className="mb-2 text-xs text-amber-300/90">{t("detail.notProbability")}</p>
            <table className="w-full text-sm">
              <thead>
                <tr className="text-left text-[11px] text-slate-500">
                  <th className="py-1">{t("detail.criterion")}</th>
                  <th className="w-24 py-1">{t("detail.points")}</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {b.criteria.map((c) => (
                  <tr key={c.key} className="border-t border-slate-800">
                    <td className="py-1.5 pr-3">{t(`criteria.${c.key}`, c.key)}</td>
                    <td className={cx("py-1.5 tabular-nums", c.points < 0 && "text-rose-300")}>
                      {c.points}
                      {c.max ? ` / ${c.max}` : ""}
                    </td>
                    <td className="py-1.5 text-xs text-slate-400">
                      {c.code ? t(`criteriaExplain.${c.code}`, { ...c.params, defaultValue: c.explanation }) : c.explanation}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            {!!b.independence_groups?.length && (
              <div className="mt-3">
                <div className="mb-1 text-[11px] text-slate-500">{t("detail.groups")}</div>
                <ul className="space-y-1 text-xs text-slate-300">
                  {b.independence_groups.map((g, i) => (
                    <li key={i}>
                      <span className="font-medium">{g.representative}</span>
                      {g.members.length > 1 && <span className="text-slate-500"> — {g.reasons.join("; ")}</span>}
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        </Panel>
      )}

      <Panel title={t("detail.sourcesTitle")}>
        <div className="divide-y divide-slate-800">
          {evidence.data?.documents.map((d) => {
            const href = safeHref(d.url);
            return (
              <div key={d.event_source_id} className="space-y-2 p-3">
                <div className="flex items-start gap-2">
                  {canReview && (evidence.data?.documents.length ?? 0) > 1 && (
                    <input
                      type="checkbox"
                      className="mt-1"
                      checked={picked.includes(d.event_source_id)}
                      onChange={() =>
                        setPicked((p) => (p.includes(d.event_source_id) ? p.filter((x) => x !== d.event_source_id) : [...p, d.event_source_id]))
                      }
                    />
                  )}
                  <EventImage eventId={e.id} documentId={d.image_document_id} alt="" blurred={blurred} className="h-14 w-24 shrink-0 rounded border border-slate-800" />
                  <div className="min-w-0 flex-1">
                    <div className="text-sm text-slate-100">{d.title}</div>
                    <div className="flex flex-wrap items-center gap-2 text-[11px] text-slate-500">
                      <span>{d.source_name}</span>
                      <span>{loc.date(d.published_at)}</span>
                      {d.language && <span>{d.language}</span>}
                      <Badge className={d.is_independent ? "bg-emerald-600/20 text-emerald-300" : "bg-slate-700 text-slate-300"}>
                        {d.is_independent ? t("detail.independentYes") : `${t("detail.independentNo")}: ${d.syndicated_from ?? ""}`}
                      </Badge>
                      {href && (
                        <a href={href} target="_blank" rel="noopener noreferrer nofollow" className="flex items-center gap-0.5 text-sky-400 hover:underline">
                          {t("detail.openSource")} <ExternalLink size={11} />
                        </a>
                      )}
                    </div>
                    {d.video && <VideoLine v={d.video} />}
                    {d.video && d.video.status === "active" && <VideoPlayer eventId={e.id} v={d.video} />}
                  </div>
                </div>
                {d.claims.length > 0 && (
                  <details className="ml-6">
                    <summary className="cursor-pointer text-xs text-slate-400">
                      {t("detail.evidence")} ({d.claims.length})
                    </summary>
                    <ul className="mt-2 space-y-1.5">
                      {d.claims.map((c) => (
                        <li key={c.id} className="text-xs">
                          <Badge className="mr-1 bg-slate-800 text-slate-400">{c.type}</Badge>
                          <span className="text-slate-300">{c.text}</span>
                          <blockquote className="mt-0.5 border-l-2 border-sky-700 pl-2 text-slate-400 italic">“{c.quote}”</blockquote>
                        </li>
                      ))}
                    </ul>
                  </details>
                )}
              </div>
            );
          })}
        </div>
        {canReview && (evidence.data?.documents.length ?? 0) > 1 && (
          <div className="flex items-center gap-2 border-t border-slate-800 p-3">
            <Button
              disabled={!picked.length || split.isPending}
              onClick={() =>
                run(async () => {
                  const r = await split.mutateAsync({ event_source_ids: picked, note });
                  nav(`/events/${r.new_event_id}`);
                })
              }
            >
              {t("detail.split")}
            </Button>
            {!picked.length && <span className="text-xs text-slate-500">{t("detail.splitHint")}</span>}
          </div>
        )}
      </Panel>

      {!!evidence.data?.locations.length && (
        <Panel title={t("detail.locations")}>
          <ul className="divide-y divide-slate-800 text-xs">
            {evidence.data.locations.map((l, i) => {
              const area = [l.admin2?.name, l.admin1?.name, l.country_iso2 && countryName(l.country_iso2)].filter(Boolean).join(", ");
              return (
                <li key={i} className="space-y-0.5 px-3 py-2 text-slate-300">
                  <div className="flex flex-wrap items-center gap-2">
                    {/* source text: plain text only */}
                    <span className="font-medium text-slate-100">{l.name}</span>
                    <Badge className={l.role === "reported_origin" ? "bg-amber-900/50 text-amber-300" : "bg-slate-800 text-slate-400"}>
                      {t(`loc.role.${l.role ?? "none"}`)}
                    </Badge>
                    <Badge className="bg-slate-800 text-slate-400">{t(`precision.${l.precision}`, l.precision)}</Badge>
                    {l.status && l.status !== "resolved" && <span className="text-slate-500">{t(`loc.status.${l.status}`, l.status)}</span>}
                    {l.withheld && <Badge className="bg-rose-900/40 text-rose-300">{t("loc.withheldShort")}</Badge>}
                  </div>
                  {area && <div className="text-slate-400">{area}</div>}
                  {l.lat != null && l.lon != null && (
                    <div className="text-slate-500">
                      {t("loc.coords", { lat: l.lat.toFixed(4), lon: l.lon.toFixed(4) })} · {t("loc.cityNote")}
                    </div>
                  )}
                  {l.withheld && <div className="text-rose-300/80">{t("loc.withheld")}</div>}
                  {l.role === "reported_origin" && <div className="text-amber-300/80">{t("loc.originNote")}</div>}
                </li>
              );
            })}
          </ul>
          {evidence.data.location_attribution && (
            <p className="border-t border-slate-800 px-3 py-1.5 text-[10px] text-slate-500">{evidence.data.location_attribution}</p>
          )}
        </Panel>
      )}

      <MediaGeoPanel eventId={e.id} canReview={canReview} blurred={blurred} />

      {!!ver.data?.contradictions.length && (
        <Panel title={t("detail.contradictions")}>
          <ul className="divide-y divide-slate-800">
            {ver.data.contradictions.map((c) => (
              <li key={c.id} className="space-y-1.5 p-3 text-sm">
                <div className="flex items-center gap-2">
                  <Badge className={SEVERITY[c.severity]}>{t(`severity.${c.severity}`)}</Badge>
                  <Badge className="bg-slate-800 text-slate-400">{c.status}</Badge>
                  <span className="text-slate-200">{c.description}</span>
                </div>
                <blockquote className="border-l-2 border-slate-600 pl-2 text-xs text-slate-400 italic">“{c.claim_a.quote}”</blockquote>
                <blockquote className="border-l-2 border-slate-600 pl-2 text-xs text-slate-400 italic">“{c.claim_b.quote}”</blockquote>
                {c.resolution_note && <div className="text-xs text-slate-500">{c.resolution_note}</div>}
                {canReview && (
                  <div className="flex gap-2">
                    {c.status === "open" ? (
                      <>
                        <Button onClick={() => updateContradiction(c, "resolved")}>{t("detail.resolve")}</Button>
                        <Button onClick={() => updateContradiction(c, "dismissed")}>{t("detail.dismiss")}</Button>
                      </>
                    ) : (
                      <Button onClick={() => updateContradiction(c, "open")}>{t("detail.reopen")}</Button>
                    )}
                  </div>
                )}
              </li>
            ))}
          </ul>
        </Panel>
      )}

      {canReview && (
        <Panel title={t("detail.review")}>
          <div className="flex flex-wrap items-center gap-2 p-3">
            <input className="input max-w-md" placeholder={t("common.note")} value={note} maxLength={2000} onChange={(x) => setNote(x.target.value)} />
            <Button variant="primary" onClick={() => run(() => review.mutateAsync({ review_status: "approved", note }))}>
              {t("detail.approve")}
            </Button>
            <Button variant="danger" onClick={() => run(() => review.mutateAsync({ review_status: "rejected", note }))}>
              {t("detail.reject")}
            </Button>
            <Button onClick={() => run(() => review.mutateAsync({ hidden: !e.hidden_at, note }))}>
              {t(e.hidden_at ? "detail.show" : "detail.hide")}
            </Button>
            <span className="text-xs text-slate-500">{e.review_status}</span>
          </div>
          {!!actionError && <ErrorBox error={actionError} />}
        </Panel>
      )}

      {!!ver.data?.history.length && (
        <Panel title={t("detail.history")}>
          <ul className="divide-y divide-slate-800 text-xs">
            {ver.data.history.map((h, i) => (
              <li key={i} className="flex flex-wrap gap-2 px-3 py-1.5 text-slate-400">
                <span>{loc.date(h.created_at)}</span>
                <span>
                  {h.previous_status ? `${t(`verification.${h.previous_status}`)} → ` : ""}
                  {t(`verification.${h.new_status}`)}
                </span>
                {h.score !== null && <span>{h.score}</span>}
                <span className="text-slate-500">{h.method}</span>
                {h.note && <span className="text-slate-300">{h.note}</span>}
              </li>
            ))}
          </ul>
        </Panel>
      )}
    </div>
  );
}

/**
 * Video of a source report: a link to the publisher's page only. Nothing is embedded or proxied (no third-party
 * player; CSP allows no other origin). Withdrawn videos keep a note but lose the link.
 */
function VideoLine({ v }: { v: VideoInfo }) {
  const { t } = useTranslation();
  const href = v.url ? safeHref(v.url) : null;
  const duration = formatDuration(v.duration_seconds);
  if (v.status === "removed") {
    return <div className="mt-1 text-[11px] text-slate-500">{t("video.removed")}</div>;
  }
  return (
    <div className="mt-1 flex flex-wrap items-center gap-2 text-[11px] text-slate-400">
      <Video size={12} className="text-sky-300" />
      {href ? (
        <a href={href} target="_blank" rel="noopener noreferrer nofollow" className="flex items-center gap-0.5 text-sky-400 hover:underline">
          {t("video.watch", { provider: v.provider ? t(`video.provider.${v.provider}`, v.provider) : t("video.publisher") })} <ExternalLink size={11} />
        </a>
      ) : (
        <span>{t("video.badge")}</span>
      )}
      {duration && <span>{duration}</span>}
      {v.credit && <span>{v.credit}</span>}
      {v.license && <span className="text-slate-500">{v.license}</span>}
      {v.detected_by === "url_path" && <span className="text-amber-400/80">{t("video.heuristic")}</span>}
    </div>
  );
}

/** Lead image with attribution: the publisher keeps the rights; the link leads to the original report. */
function LeadImage({
  eventId,
  documentId,
  docs,
  blurred,
  onReveal,
}: {
  eventId: string;
  documentId: string;
  docs: Evidence["documents"];
  blurred: boolean;
  onReveal: () => void;
}) {
  const { t } = useTranslation();
  const doc = docs.find((d) => d.image_document_id === documentId);
  const href = doc ? safeHref(doc.url) : null;
  return (
    <figure className="border-b border-slate-800">
      <div className="relative flex justify-center overflow-hidden bg-slate-950/60">
        <EventImage eventId={eventId} documentId={documentId} alt={doc?.title ?? ""} fit="natural" blurred={blurred} className="max-h-80 max-w-full" />
        {blurred && (
          <button
            type="button"
            onClick={onReveal}
            className="absolute inset-0 flex flex-col items-center justify-center gap-1 bg-slate-950/40 text-xs text-slate-200 hover:bg-slate-950/30"
          >
            <EyeOff size={18} />
            <span>{t("video.sensitive")}</span>
            <span className="text-sky-300 underline">{t("video.reveal")}</span>
          </button>
        )}
      </div>
      <figcaption className="px-3 py-1 text-[11px] text-slate-500">
        {t("detail.imageCredit", { source: doc?.source_name ?? t("common.unknown") })}
        {href && (
          <>
            {" · "}
            <a href={href} target="_blank" rel="noopener noreferrer nofollow" className="text-sky-400 hover:underline">
              {t("detail.openSource")}
            </a>
          </>
        )}
      </figcaption>
    </figure>
  );
}
