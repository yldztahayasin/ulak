import { AlertTriangle, ExternalLink, Search, Send, ShieldCheck } from "lucide-react";
import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link, useSearchParams } from "react-router-dom";
import { toParams } from "../shared/filters";
import { useAsk, useAssistantHistory, useAssistantQuery, useCurrentFilters, usePassageSearch } from "../shared/hooks";
import { useLocalized } from "../shared/i18n";
import type { AnswerSentence, AssistantQuery, RetrievedSnippet } from "../shared/types";
import { Badge, DemoBadge, ErrorBox, Loading, Panel, VerificationBadge, cx } from "../shared/ui";
import { safeHref } from "../shared/url";

function SnippetCard({ s, highlight }: { s: RetrievedSnippet; highlight?: string | null }) {
  const { t } = useTranslation();
  const loc = useLocalized();
  const href = safeHref(s.url);
  const text = s.text;
  const i = highlight ? text.toLowerCase().indexOf(highlight.toLowerCase()) : -1;
  return (
    <div id={s.n ? `snip-${s.n}` : undefined} className="border-b border-slate-800 px-3 py-2.5 text-sm">
      <div className="mb-1 flex flex-wrap items-center gap-1.5 text-[11px] text-slate-500">
        {s.n && <span className="rounded bg-slate-700 px-1.5 font-semibold text-slate-100">{s.n}</span>}
        <span className="text-slate-300">{s.source ?? "?"}</span>
        <span>· {loc.date(s.published_at)}</span>
        {s.language && <span>· {s.language}</span>}
        <DemoBadge origin={s.data_origin} />
        {s.via.map((v) => (
          <Badge key={v} className="bg-slate-800 text-slate-400">
            {t(`assistant.via.${v}`)}
          </Badge>
        ))}
        {href && (
          <a className="ml-auto inline-flex items-center gap-0.5 text-sky-400 hover:underline" href={href} target="_blank" rel="noopener noreferrer nofollow">
            {t("detail.openSource")} <ExternalLink size={10} />
          </a>
        )}
      </div>
      {s.title && <div className="mb-1 font-medium text-slate-200">{s.title}</div>}
      {/* source text is untrusted: rendered as plain text, never as HTML */}
      <p className="text-xs leading-relaxed whitespace-pre-line text-slate-400">
        {i >= 0 && highlight ? (
          <>
            {text.slice(0, i)}
            <mark className="bg-amber-400/30 text-amber-100">{text.slice(i, i + highlight.length)}</mark>
            {text.slice(i + highlight.length)}
          </>
        ) : (
          text
        )}
      </p>
      {s.events.length > 0 && (
        <div className="mt-1.5 flex flex-col gap-1">
          {s.events.map((e) => (
            <Link key={e.id} to={`/events/${e.id}`} className="flex items-center gap-1.5 text-[11px] text-sky-300 hover:underline">
              <VerificationBadge status={e.verification_status} /> {loc.title(e)}
            </Link>
          ))}
        </div>
      )}
    </div>
  );
}

function Sentence({ s, onCite }: { s: AnswerSentence; onCite: (n: number, quote: string | null) => void }) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  return (
    <li className="leading-relaxed">
      <span className="text-slate-100">{s.text}</span>{" "}
      {s.citations.map((n) => (
        <button
          key={n}
          className="mx-0.5 rounded bg-sky-900/60 px-1 text-[11px] font-semibold text-sky-200 hover:bg-sky-700"
          onClick={() => onCite(n, s.quote)}
          title={t("assistant.goToSource")}
        >
          {n}
        </button>
      ))}
      <button className="ml-1 text-[11px] text-slate-500 underline" onClick={() => setOpen(!open)}>
        {open ? t("assistant.hideQuote") : t("assistant.showQuote")}
      </button>
      {open && s.quote && (
        <blockquote className="mt-1 border-l-2 border-emerald-600 pl-2 text-xs text-emerald-200/80">“{s.quote}”</blockquote>
      )}
    </li>
  );
}

function Answer({ q }: { q: AssistantQuery }) {
  const { t } = useTranslation();
  const [quote, setQuote] = useState<string | null>(null);
  const cite = (n: number, qt: string | null) => {
    setQuote(qt);
    document.getElementById(`snip-${n}`)?.scrollIntoView({ behavior: "smooth", block: "center" });
  };
  if (q.status === "queued" || q.status === "running") {
    return <div className="p-4 text-sm text-slate-400">{t(`assistant.status.${q.status}`)}…</div>;
  }
  const a = q.answer;
  return (
    <div className="grid gap-3 lg:grid-cols-[minmax(0,1.1fr)_minmax(0,1fr)]">
      <Panel title={t("assistant.answer")}>
        <div className="space-y-3 p-3">
          <p className="flex gap-1.5 rounded border border-amber-700/40 bg-amber-950/30 px-2 py-1.5 text-[11px] text-amber-300">
            <AlertTriangle size={13} className="mt-0.5 shrink-0" /> {t("assistant.disclaimer")}
          </p>
          {q.status === "failed" && <div className="text-sm text-rose-300">{t("assistant.failed", { error: q.error ?? "" })}</div>}
          {a?.insufficient && <div className="text-sm text-slate-400">{t("assistant.insufficient")}</div>}
          {a && a.sentences.length > 0 && (
            <ul className="list-none space-y-2 text-sm">
              {a.sentences.map((s, i) => (
                <Sentence key={i} s={s} onCite={cite} />
              ))}
            </ul>
          )}
          {a && a.rejected.length > 0 && (
            <details className="text-xs text-slate-500">
              <summary className="cursor-pointer">{t("assistant.rejected", { count: a.rejected.length })}</summary>
              <ul className="mt-1 space-y-1">
                {a.rejected.map((s, i) => (
                  <li key={i} className="line-through decoration-slate-600">
                    {s.text} <span className="no-underline">({(s.reasons ?? []).map((r) => t(`assistant.reason.${r.split(":")[0]}`)).join(", ")})</span>
                  </li>
                ))}
              </ul>
            </details>
          )}
          <div className="flex flex-wrap gap-x-3 border-t border-slate-800 pt-2 text-[11px] text-slate-500">
            <span className="flex items-center gap-1">
              <ShieldCheck size={11} /> {t("assistant.checks")}
            </span>
            {q.model_version && <span>{q.model_version}</span>}
            {q.prompt_version && <span>{q.prompt_version}</span>}
            {q.latency_ms != null && <span>{(q.latency_ms / 1000).toFixed(1)} s</span>}
            {a?.retrieval && <span>{t("assistant.retrieval")}: {a.retrieval.modes.map((m) => t(`assistant.via.${m}`)).join(" + ")}</span>}
          </div>
        </div>
      </Panel>
      <Panel title={t("assistant.sources", { count: q.retrieved?.length ?? 0 })}>
        <div className="max-h-[70vh] overflow-y-auto">
          {(q.retrieved ?? []).map((s) => (
            <SnippetCard key={s.chunk_id} s={s} highlight={quote} />
          ))}
        </div>
      </Panel>
    </div>
  );
}

export function AssistantPage() {
  const { t, i18n } = useTranslation();
  const [params, setParams] = useSearchParams();
  const id = params.get("q");
  const [question, setQuestion] = useState("");
  const [useFilters, setUseFilters] = useState(false);
  const [searchOnly, setSearchOnly] = useState("");
  const filters = useCurrentFilters();
  const ask = useAsk();
  const current = useAssistantQuery(id);
  const history = useAssistantHistory();
  const passages = usePassageSearch(searchOnly);

  useEffect(() => {
    if (current.data && current.data.status === "done") history.refetch();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [current.data?.status]);

  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    const p = toParams(filters);
    const f = useFilters
      ? { date_from: p.date_from, date_to: p.date_to, category_id: p.category_id, country: p.country, verification_status: p.verification_status, include_demo: p.include_demo }
      : {};
    ask.mutate(
      { question, language: i18n.language === "en" ? "en" : "tr", filters: f },
      { onSuccess: (q) => setParams({ q: q.id }) },
    );
  };

  return (
    <div className="mx-auto grid max-w-[1500px] gap-3 p-4 xl:grid-cols-[16rem_minmax(0,1fr)]">
      <Panel title={t("assistant.history")} className="max-h-[85vh]">
        <div className="overflow-y-auto">
          {history.data?.map((h) => (
            <button
              key={h.id}
              onClick={() => setParams({ q: h.id })}
              className={cx("block w-full border-b border-slate-800 px-3 py-2 text-left text-xs hover:bg-slate-800/50", h.id === id && "bg-slate-800")}
            >
              <div className="line-clamp-2 text-slate-200">{h.question}</div>
              <div className="text-[10px] text-slate-500">{t(`assistant.status.${h.status}`)}</div>
            </button>
          ))}
          {history.data?.length === 0 && <div className="p-3 text-xs text-slate-500">{t("assistant.noHistory")}</div>}
        </div>
      </Panel>

      <div className="space-y-3">
        <Panel title={t("assistant.title")}>
          <form onSubmit={submit} className="space-y-2 p-3">
            <textarea
              className="input min-h-20 w-full"
              maxLength={500}
              placeholder={t("assistant.placeholder")}
              value={question}
              onChange={(e) => setQuestion(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) submit(e);
              }}
            />
            <div className="flex flex-wrap items-center gap-3 text-xs text-slate-400">
              <label className="flex items-center gap-1.5">
                <input type="checkbox" checked={useFilters} onChange={(e) => setUseFilters(e.target.checked)} /> {t("assistant.useFilters")}
              </label>
              <span className="text-slate-500">{t("assistant.scopeNote")}</span>
              <button className="btn-ghost ml-auto flex items-center gap-1 text-sky-300" disabled={question.trim().length < 3 || ask.isPending}>
                <Send size={13} /> {t("assistant.ask")}
              </button>
            </div>
            {ask.error && <ErrorBox error={ask.error} />}
          </form>
        </Panel>

        {current.isLoading && <Loading />}
        {current.error && <ErrorBox error={current.error} />}
        {current.data && (
          <>
            <h2 className="text-sm text-slate-300">
              <span className="text-slate-500">{t("assistant.question")}:</span> {current.data.question}
            </h2>
            <Answer q={current.data} />
          </>
        )}

        <Panel title={t("assistant.passageSearch")}>
          <div className="flex items-center gap-2 p-3">
            <Search size={14} className="text-slate-500" />
            <input
              className="input flex-1"
              placeholder={t("assistant.passagePlaceholder")}
              defaultValue=""
              onKeyDown={(e) => {
                if (e.key === "Enter") setSearchOnly((e.target as HTMLInputElement).value);
              }}
            />
          </div>
          <p className="px-3 pb-2 text-[11px] text-slate-500">{t("assistant.passageNote")}</p>
          {passages.isFetching && <Loading />}
          {passages.error && <ErrorBox error={passages.error} />}
          {passages.data?.hits.map((h) => <SnippetCard key={h.chunk_id} s={h} />)}
          {passages.data && passages.data.hits.length === 0 && <div className="p-3 text-sm text-slate-500">{t("analysis.noData")}</div>}
        </Panel>
      </div>
    </div>
  );
}
