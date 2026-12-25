import { AlertTriangle, Video } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import { EventImage } from "./EventImage";
import { Link } from "react-router-dom";
import { categoryColor } from "../../shared/geo";
import { useCategories, useCountries, useCurrentFilters, useEvents } from "../../shared/hooks";
import { useLocalized } from "../../shared/i18n";
import { useBlurred } from "../../shared/media";
import type { EventListItem } from "../../shared/types";
import { DemoBadge, ErrorBox, Loading, Pager, Panel, VerificationBadge } from "../../shared/ui";

export function EventRow({ e, extra }: { e: EventListItem; extra?: React.ReactNode }) {
  const { t } = useTranslation();
  const loc = useLocalized();
  const cats = useCategories();
  const countries = useCountries();
  const cat = cats.data?.find((c) => c.id === e.category_id);
  const blurred = useBlurred(e.category_id);
  const names = useMemo(() => {
    const m = new Map((countries.data ?? []).map((c) => [c.iso2, loc.name(c)]));
    return e.countries.map((c) => m.get(c.country_iso2) ?? c.country_iso2);
  }, [countries.data, e.countries, loc]);
  // the list is sorted by the first report's time, so that is always shown; the event's own date only if it differs
  const happenedElse =
    e.event_date && (e.event_date_precision !== "day" || !e.published_at || e.event_date !== e.published_at.slice(0, 10));
  return (
    <Link to={`/events/${e.id}`} className="block border-b border-slate-800/80 px-3 py-2.5 hover:bg-slate-800/40">
      <div className="mb-1 flex items-center gap-1.5 text-[11px] text-slate-500">
        <span className="h-2 w-2 shrink-0 rounded-full" style={{ background: categoryColor(cat?.id, cat?.color) }} />
        <span>{cat ? loc.name(cat) : t("common.unknown")}</span>
        <span>·</span>
        <span title={t("events.datesHint")} data-testid="event-dates">
          {e.published_at ? `${t("events.reported")}: ${loc.dateTime(e.published_at)}` : t("events.noDate")}
          {happenedElse ? ` · ${t("events.happened")}: ${loc.eventDate(e.event_date, e.event_date_precision)}` : ""}
        </span>
        <span className="ml-auto flex items-center gap-1">
          <DemoBadge origin={e.data_origin} />
          <VerificationBadge status={e.verification_status} />
        </span>
      </div>
      <div className="flex gap-2">
        <div className="min-w-0 flex-1 text-sm leading-snug text-slate-100">{loc.title(e)}</div>
        <EventImage eventId={e.id} documentId={e.image_document_id} alt="" blurred={blurred} className="h-12 w-20 shrink-0 rounded border border-slate-800" />
      </div>
      <div className="mt-1 flex flex-wrap items-center gap-x-2 text-[11px] text-slate-500">
        {names.length > 0 && <span className="truncate">{names.join(", ")}</span>}
        {e.has_video && (
          <span className="flex items-center gap-0.5 text-sky-300" title={t("video.badgeTitle")}>
            <Video size={11} /> {t("video.badge")}
          </span>
        )}
        <span>{t("events.sources", { count: e.source_count })}</span>
        <span>{t("events.independent", { count: e.independent_source_count })}</span>
        {e.has_contradictions && (
          <span className="flex items-center gap-0.5 text-rose-400">
            <AlertTriangle size={11} /> {t("events.contradiction")}
          </span>
        )}
        {extra}
      </div>
    </Link>
  );
}

export function EventList() {
  const { t } = useTranslation();
  const [page, setPage] = useState(1);
  const [sort, setSort] = useState("published_at");
  const filters = useCurrentFilters();
  useEffect(() => setPage(1), [filters, sort]);
  const { data, error, isLoading } = useEvents(page, sort);

  return (
    <Panel
      title={`${t("events.title")}${data ? ` · ${data.total}` : ""}`}
      className="h-full"
      actions={
        <select className="rounded border border-slate-700 bg-slate-950 px-1 py-0.5 text-xs" value={sort} onChange={(e) => setSort(e.target.value)} aria-label={t("events.sort")}>
          <option value="published_at">{t("events.sortPublished")}</option>
          <option value="event_date">{t("events.sortEvent")}</option>
          <option value="source_count">{t("events.sortSources")}</option>
        </select>
      }
    >
      <div className="min-h-0 flex-1 overflow-y-auto">
        {isLoading && <Loading />}
        {error && <ErrorBox error={error} />}
        {data?.items.length === 0 && <div className="p-4 text-sm text-slate-500">{t("common.none")}</div>}
        {data?.items.map((e) => <EventRow key={e.id} e={e} />)}
      </div>
      {data && data.total > data.page_size && <Pager page={page} total={data.total} pageSize={data.page_size} onPage={setPage} />}
    </Panel>
  );
}
