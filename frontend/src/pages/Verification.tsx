import { useState } from "react";
import { useTranslation } from "react-i18next";
import { EventRow } from "../features/events/EventList";
import { useCan, useCandidates, useEventMutation, useHiddenEvents, useQueue } from "../shared/hooks";
import type { Candidate } from "../shared/types";
import { Badge, Button, ErrorBox, Loading, Pager, Panel, cx } from "../shared/ui";

const REASONS = ["contradictions", "disputed", "candidate", "unreviewed"] as const;

function QueueTab() {
  const { t } = useTranslation();
  const [reasons, setReasons] = useState<string[]>(["contradictions", "disputed", "candidate"]);
  const [page, setPage] = useState(1);
  const q = useQueue(reasons, page);
  return (
    <Panel
      className="min-h-0 flex-1"
      actions={
        <div className="flex flex-wrap gap-1">
          {REASONS.map((r) => {
            const on = reasons.includes(r);
            return (
              <span
                key={r}
                className={cx("chip", on ? "border-sky-500 bg-sky-900/40 text-sky-200" : "border-slate-700 text-slate-400")}
                onClick={() => {
                  setPage(1);
                  setReasons((cur) => (on ? cur.filter((x) => x !== r) : [...cur, r]));
                }}
              >
                {t(`queue.reasons.${r}`)}
              </span>
            );
          })}
        </div>
      }
      title={q.data ? `${q.data.total}` : ""}
    >
      <div className="min-h-0 flex-1 overflow-y-auto">
        {q.isLoading && <Loading />}
        {q.error && <ErrorBox error={q.error} />}
        {q.data?.items.length === 0 && <div className="p-4 text-sm text-slate-500">{t("common.none")}</div>}
        {q.data?.items.map((e) => (
          <EventRow
            key={e.id}
            e={e}
            extra={e.reasons.map((r) => (
              <Badge key={r} className="bg-amber-600/20 text-amber-300">
                {t(`queue.reasons.${r}`)}
              </Badge>
            ))}
          />
        ))}
      </div>
      {q.data && q.data.total > q.data.page_size && <Pager page={page} total={q.data.total} pageSize={q.data.page_size} onPage={setPage} />}
    </Panel>
  );
}

function CandidateCard({ c, canReview }: { c: Candidate; canReview: boolean }) {
  const { t } = useTranslation();
  const [note, setNote] = useState("");
  const accept = useEventMutation<{ note: string }>(() => `/verification/candidates/${c.id}/accept`);
  const reject = useEventMutation<{ note: string }>(() => `/verification/candidates/${c.id}/reject`);
  const err = accept.error ?? reject.error;
  return (
    <div className="rounded-lg border border-slate-800 bg-slate-900/70">
      <div className="flex items-center justify-between border-b border-slate-800 px-3 py-2 text-xs text-slate-400">
        <span>{t("queue.sameEvent")}</span>
        <span>{t("queue.similarity", { score: c.score ?? "—" })}</span>
      </div>
      <div className="grid md:grid-cols-2">
        <EventRow e={c.event_a} />
        <EventRow e={c.event_b} />
      </div>
      {c.details?.reasons && (
        <div className="px-3 py-2 text-xs text-slate-400">
          <span className="text-slate-500">{t("queue.why")}: </span>
          {c.details.reasons.join(" · ")}
        </div>
      )}
      {canReview ? (
        <div className="flex flex-wrap items-center gap-2 border-t border-slate-800 p-3">
          <input className="input max-w-sm" placeholder={t("common.note")} value={note} maxLength={2000} onChange={(e) => setNote(e.target.value)} />
          <Button variant="primary" disabled={accept.isPending || reject.isPending} onClick={() => accept.mutate({ note })}>
            {t("queue.accept")}
          </Button>
          <Button disabled={accept.isPending || reject.isPending} onClick={() => reject.mutate({ note })}>
            {t("queue.rejectCandidate")}
          </Button>
        </div>
      ) : (
        <div className="border-t border-slate-800 p-3 text-xs text-slate-500">{t("queue.noPermission")}</div>
      )}
      {!!err && <ErrorBox error={err} />}
    </div>
  );
}

function CandidatesTab() {
  const { t } = useTranslation();
  const [page, setPage] = useState(1);
  const canReview = useCan("events:review");
  const q = useCandidates(page);
  return (
    <div className="min-h-0 flex-1 space-y-3 overflow-y-auto">
      {q.isLoading && <Loading />}
      {q.error && <ErrorBox error={q.error} />}
      {q.data?.items.length === 0 && <div className="p-4 text-sm text-slate-500">{t("common.none")}</div>}
      {q.data?.items.map((c) => <CandidateCard key={c.id} c={c} canReview={canReview} />)}
      {q.data && q.data.total > q.data.page_size && <Pager page={page} total={q.data.total} pageSize={q.data.page_size} onPage={setPage} />}
    </div>
  );
}

function HiddenTab() {
  const { t } = useTranslation();
  const [page, setPage] = useState(1);
  const q = useHiddenEvents(page);
  return (
    <Panel className="min-h-0 flex-1" title={q.data ? `${q.data.total}` : ""}>
      <p className="px-3 py-2 text-xs text-slate-400">{t("queue.hiddenHelp")}</p>
      <div className="min-h-0 flex-1 overflow-y-auto">
        {q.isLoading && <Loading />}
        {q.error && <ErrorBox error={q.error} />}
        {q.data?.items.length === 0 && <div className="p-4 text-sm text-slate-500">{t("common.none")}</div>}
        {q.data?.items.map((e) => <EventRow key={e.id} e={e} />)}
      </div>
      {q.data && q.data.total > q.data.page_size && <Pager page={page} total={q.data.total} pageSize={q.data.page_size} onPage={setPage} />}
    </Panel>
  );
}

export function VerificationPage() {
  const { t } = useTranslation();
  const [tab, setTab] = useState<"queue" | "candidates" | "hidden">("queue");
  return (
    <div className="mx-auto flex h-full max-w-6xl flex-col gap-3 p-4">
      <div className="flex items-center gap-4">
        <h1 className="text-lg font-semibold">{t("queue.title")}</h1>
        <div className="flex gap-1 text-sm">
          {(["queue", "candidates", "hidden"] as const).map((k) => (
            <button key={k} className={cx("btn-ghost", tab === k && "bg-slate-800 text-sky-300")} onClick={() => setTab(k)}>
              {t(`queue.${k}Tab`)}
            </button>
          ))}
        </div>
      </div>
      {tab === "queue" ? <QueueTab /> : tab === "candidates" ? <CandidatesTab /> : <HiddenTab />}
    </div>
  );
}
