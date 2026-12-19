import { useTranslation } from "react-i18next";
import { Link } from "react-router-dom";
import { categoryColor } from "../../shared/geo";
import { useCategories, useLatestEvents } from "../../shared/hooks";
import { useLocalized } from "../../shared/i18n";
import type { EventListItem } from "../../shared/types";

/** Time of the report: clock time for today, date otherwise. */
function when(iso: string | null, lang: string): string {
  if (!iso) return "";
  const d = new Date(iso);
  const locale = lang === "en" ? "en-GB" : "tr-TR";
  return d.toDateString() === new Date().toDateString()
    ? d.toLocaleTimeString(locale, { hour: "2-digit", minute: "2-digit" })
    : d.toLocaleDateString(locale, { day: "2-digit", month: "2-digit" });
}

/**
 * "Son dakika" band: the latest events scroll right-to-left; hover or keyboard focus pauses it,
 * reduced-motion users get a static, horizontally scrollable row. Refreshes every minute.
 */
export function NewsTicker() {
  const { t, i18n } = useTranslation();
  const loc = useLocalized();
  const cats = useCategories();
  const { data } = useLatestEvents();
  const items = data?.items ?? [];
  if (items.length === 0) return null;

  const row = (e: EventListItem, copy: boolean) => {
    const cat = cats.data?.find((c) => c.id === e.category_id);
    return (
      <Link
        key={`${copy ? "b" : "a"}-${e.id}`}
        to={`/events/${e.id}`}
        tabIndex={copy ? -1 : undefined}
        aria-hidden={copy || undefined}
        className="inline-flex items-center gap-1.5 px-4 text-sm text-slate-200 hover:text-sky-300 focus:text-sky-300 focus:outline-none"
      >
        <span className="h-2 w-2 shrink-0 rounded-full" style={{ background: categoryColor(cat?.id, cat?.color) }} />
        <span className="text-xs text-slate-500 tabular-nums">{when(e.published_at, i18n.language)}</span>
        <span>{loc.title(e)}</span>
      </Link>
    );
  };

  return (
    <div className="flex h-8 shrink-0 items-stretch overflow-hidden rounded-lg border border-slate-800 bg-slate-900" data-testid="news-ticker">
      <div className="flex shrink-0 items-center bg-rose-600 px-3 text-xs font-semibold tracking-wide text-white uppercase">
        {t("ticker.label")}
      </div>
      <div className="ticker-viewport relative min-w-0 flex-1 overflow-hidden" role="region" aria-label={t("ticker.aria")}>
        {/* the list is rendered twice so the loop is seamless; the copy is hidden from assistive tech */}
        <div className="ticker-track flex h-full w-max items-center whitespace-nowrap" style={{ animationDuration: `${items.length * 7}s` }}>
          {items.map((e) => row(e, false))}
          {items.map((e) => row(e, true))}
        </div>
      </div>
    </div>
  );
}
