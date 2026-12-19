import { useQuery, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { ApiError, api } from "../shared/api";
import { useSources } from "../shared/hooks";
import { Badge, Button, ErrorBox, Loading, Pager, Panel } from "../shared/ui";
import { safeHref } from "../shared/url";

type Doc = { id: string; url: string; title: string | null; status: string; fetched_at: string; data_origin: string; acts: number | null };
type Uploaded = Doc & { chars: number; kind: string; content_duplicate_of: string | null };

export const STATUS: Record<string, string> = {
  pending: "bg-slate-700 text-slate-300",
  processing: "bg-sky-600/20 text-sky-300",
  processed: "bg-emerald-600/20 text-emerald-300",
  irrelevant: "bg-slate-700 text-slate-400",
  failed: "bg-rose-600/20 text-rose-300",
  duplicate: "bg-amber-600/20 text-amber-300",
  insufficient_text: "bg-amber-600/20 text-amber-300",
};
const MAX_MB = 10;

/** Error detail from the API: {message, existing_id} for upload refusals, plain text otherwise. */
function uploadError(err: unknown): string {
  if (!(err instanceof ApiError)) return String(err);
  try {
    const d = JSON.parse(err.message);
    return d.message ?? err.message;
  } catch {
    return err.message;
  }
}

export function DocumentsPage() {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const sources = useSources();
  const fileRef = useRef<HTMLInputElement>(null);
  const [page, setPage] = useState(1);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<Uploaded | null>(null);
  const [form, setForm] = useState({ title: "", language: "", published_at: "", source_id: "", original_url: "", note: "" });

  const list = useQuery({
    queryKey: ["manual-documents", page],
    queryFn: () => api<{ items: Doc[]; total: number }>("/documents", { params: { origin: "manual", page, page_size: 20 } }),
    refetchInterval: 15_000, // status moves from pending to processed in the background
  });

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    const file = fileRef.current?.files?.[0];
    if (!file) return;
    if (file.size > MAX_MB * 1_000_000) {
      setError(t("documents.tooLarge", { mb: MAX_MB }));
      return;
    }
    const fd = new FormData();
    fd.append("file", file);
    for (const [k, v] of Object.entries(form)) if (v.trim()) fd.append(k, k === "published_at" ? `${v}T00:00:00Z` : v.trim());
    setBusy(true);
    setError(null);
    setDone(null);
    try {
      setDone(await api<Uploaded>("/documents/upload", { method: "POST", body: fd }));
      setForm({ title: "", language: "", published_at: "", source_id: "", original_url: "", note: "" });
      if (fileRef.current) fileRef.current.value = "";
      await qc.invalidateQueries({ queryKey: ["manual-documents"] });
    } catch (err) {
      setError(uploadError(err));
    } finally {
      setBusy(false);
    }
  };

  const field = (k: keyof typeof form) => ({
    value: form[k],
    onChange: (e: { target: { value: string } }) => setForm((f) => ({ ...f, [k]: e.target.value })),
  });

  return (
    <div className="mx-auto max-w-6xl space-y-4 p-4">
      <h1 className="text-xl font-semibold text-slate-100">{t("documents.title")}</h1>
      <Panel title={t("documents.upload")}>
        <form onSubmit={submit} className="grid gap-3 p-3 text-xs text-slate-400 md:grid-cols-2">
          <label className="md:col-span-2">
            {t("documents.file")}
            <input ref={fileRef} className="input mt-1" type="file" required accept=".pdf,.docx,.txt,.md,.html,.htm" />
          </label>
          <label>
            {t("documents.docTitle")}
            <input className="input mt-1" maxLength={500} {...field("title")} />
          </label>
          <label>
            {t("documents.language")}
            <select className="input mt-1" {...field("language")}>
              <option value="">{t("documents.autoDetect")}</option>
              <option value="tr">Türkçe</option>
              <option value="en">English</option>
              <option value="fr">Français</option>
              <option value="de">Deutsch</option>
              <option value="ru">Русский</option>
              <option value="ar">العربية</option>
            </select>
          </label>
          <label>
            {t("documents.publishedAt")}
            <input className="input mt-1" type="date" {...field("published_at")} />
          </label>
          <label>
            {t("documents.source")}
            <select className="input mt-1" {...field("source_id")}>
              <option value="">{t("documents.noSource")}</option>
              {sources.data?.items.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.name}
                </option>
              ))}
            </select>
          </label>
          <label className="md:col-span-2">
            {t("documents.originalUrl")}
            <input className="input mt-1" type="url" placeholder="https://" maxLength={2000} {...field("original_url")} />
          </label>
          <label className="md:col-span-2">
            {t("documents.note")}
            <input className="input mt-1" maxLength={1000} {...field("note")} />
          </label>
          <div className="space-y-2 md:col-span-2">
            <p className="text-[11px] text-slate-500">{t("documents.rules", { mb: MAX_MB })}</p>
            {error && <div className="text-sm text-rose-400">{error}</div>}
            {done && (
              <div className="text-sm text-emerald-300">
                {t("documents.uploaded", { chars: done.chars.toLocaleString(), kind: done.kind.toUpperCase() })}
                {done.content_duplicate_of && <span className="text-amber-300"> {t("documents.sameText")}</span>}
              </div>
            )}
            <Button type="submit" variant="primary" disabled={busy}>
              {busy ? t("documents.uploading") : t("documents.submit")}
            </Button>
          </div>
        </form>
      </Panel>
      <Panel title={t("documents.mine")}>
        {list.isLoading && <Loading />}
        {list.error && <ErrorBox error={list.error} />}
        {list.data && list.data.items.length === 0 && <p className="p-3 text-sm text-slate-500">{t("documents.empty")}</p>}
        {list.data && list.data.items.length > 0 && (
          <>
            <table className="w-full text-sm">
              <thead>
                <tr className="text-left text-[11px] text-slate-500">
                  <th className="px-3 py-2">{t("documents.docTitle")}</th>
                  <th className="px-3 py-2">{t("documents.status")}</th>
                  <th className="px-3 py-2">{t("documents.acts")}</th>
                  <th className="px-3 py-2">{t("documents.uploadedAt")}</th>
                </tr>
              </thead>
              <tbody>
                {list.data.items.map((d) => {
                  const href = safeHref(d.url);
                  return (
                    <tr key={d.id} className="border-t border-slate-800">
                      <td className="px-3 py-2 text-slate-200">
                        {d.title ?? "—"}
                        {href && (
                          <a className="ml-2 text-[11px] text-sky-400 hover:underline" href={href} target="_blank" rel="noopener noreferrer nofollow">
                            {t("documents.original")}
                          </a>
                        )}
                      </td>
                      <td className="px-3 py-2">
                        <Badge className={STATUS[d.status] ?? "bg-slate-700"}>{t(`documents.st_${d.status}`, d.status)}</Badge>
                      </td>
                      <td className="px-3 py-2 text-xs text-slate-300">{d.acts ?? t("documents.actsWaiting")}</td>
                      <td className="px-3 py-2 text-xs text-slate-400">{new Date(d.fetched_at).toLocaleString()}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
            <Pager page={page} total={list.data.total} pageSize={20} onPage={setPage} />
          </>
        )}
      </Panel>
    </div>
  );
}
