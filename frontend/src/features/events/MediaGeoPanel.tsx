import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { api } from "../../shared/api";
import { Badge, Button, ErrorBox, Panel } from "../../shared/ui";
import { toMgrs } from "../../shared/mgrs";
import { EventImage } from "./EventImage";

export type Candidate = {
  name: string;
  country_iso2: string | null;
  basis: "visible_text" | "landmark" | "article_context" | "unverified" | "exif_gps";
  evidence: string;
  status: string;
  precision: string | null;
  note: string;
  gazetteer: {
    name: string;
    country_iso2: string | null;
    keep_point: boolean;
    city_point?: { lat: number; lon: number };
    camera_point?: { lat: number; lon: number };
    admin1: { id: number; name: string } | null;
    admin2: { id: number; name: string } | null;
  } | null;
};
export type Analysis = {
  id: string;
  status: "pending" | "done" | "refused" | "failed";
  model: string | null;
  flags: Record<string, boolean> | null;
  refused_reason: string | null;
  visible_text: string[] | null;
  scene: string | null;
  candidates: Candidate[] | null;
  country_hints?: { country_iso2: string; score: number }[] | null;
  error: string | null;
  decision: "approved" | "rejected" | null;
  approved_index: number | null;
};
export type Exif = {
  taken_at: string | null;
  timezone_known: boolean;
  camera: string | null;
  software: string | null;
  edited: boolean;
  has_gps: boolean;
  settings?: {
    lens?: string;
    focal_mm?: number;
    focal_35mm?: number;
    f_number?: number;
    exposure?: string;
    iso?: number;
    flash?: boolean;
    pixels?: string;
    orientation?: number;
  } | null;
};
type DateCheck = { status: "older" | "after" | "consistent"; days: number };
type Listing = {
  uploads: Upload[];
  images: { raw_document_id: string; title: string | null; exif: Exif | null; date_check: DateCheck | null; analyses: Analysis[] }[];
  note: string;
};

const BASIS_STYLE: Record<Candidate["basis"], string> = {
  visible_text: "bg-emerald-900/60 text-emerald-200",
  landmark: "bg-sky-900/60 text-sky-200",
  article_context: "bg-slate-700 text-slate-200",
  unverified: "bg-amber-900/60 text-amber-200",
  exif_gps: "bg-violet-900/60 text-violet-200",
};

type Upload = { id: string; filename: string | null; note: string | null; exif: Exif | null; date_check: DateCheck | null; analyses: Analysis[] };
export type Actions = { approve: (id: string, index: number) => void; reject: (id: string) => void };

/**
 * Place-name suggestions from a LOCAL vision model for the event's images (news images + images analysts
 * attach). Suggestions only: an analyst approves one gazetteer match, which becomes an event-site location.
 * Photos showing forces, equipment or launches are not geolocated (the server keeps nothing about the place).
 * Camera GPS of an attached image: the original file stays in this browser tab and is re-sent only after the
 * photo passed screening; the server turns it into a district and drops the point.
 */
export function MediaGeoPanel({ eventId, canReview, blurred }: { eventId: string; canReview: boolean; blurred: boolean }) {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const [file, setFile] = useState<File | null>(null);
  const [note, setNote] = useState("");
  const q = useQuery({
    queryKey: ["media-geo", eventId],
    queryFn: () => api<Listing>(`/events/${eventId}/media-geo`),
    refetchInterval: (query) =>
      [...(query.state.data?.images ?? []), ...(query.state.data?.uploads ?? [])].some((i) => i.analyses[0]?.status === "pending")
        ? 5000
        : false,
  });
  const refresh = () => {
    qc.invalidateQueries({ queryKey: ["media-geo", eventId] });
    qc.invalidateQueries({ queryKey: ["evidence", eventId] });
  };
  const ask = useMutation({
    mutationFn: (raw: string) => api(`/events/${eventId}/media-geo/${raw}`, { method: "POST" }),
    onSuccess: refresh,
  });
  const upload = useMutation({
    mutationFn: async ({ f, n }: { f: File; n: string }) => {
      const fd = new FormData();
      fd.append("file", f);
      if (n.trim()) fd.append("note", n.trim());
      return api<Analysis>(`/events/${eventId}/media-geo-uploads`, { method: "POST", body: fd });
    },
    onSuccess: () => {
      setFile(null);
      setNote("");
      refresh();
    },
  });
  const approve = useMutation({
    mutationFn: ({ id, index }: { id: string; index: number }) => api(`/media-geo/${id}/approve`, { method: "POST", body: { index } }),
    onSuccess: refresh,
  });
  const reject = useMutation({ mutationFn: (id: string) => api(`/media-geo/${id}/reject`, { method: "POST" }), onSuccess: refresh });
  const actions: Actions = { approve: (id, index) => approve.mutate({ id, index }), reject: (id) => reject.mutate(id) };

  if (!q.data) return null;
  const { images, uploads } = q.data;
  if (!images.length && !uploads.length && !canReview) return null;
  return (
    <Panel title={t("mediaGeo.title")}>
      <div className="space-y-3 p-3" data-testid="media-geo">
        <p className="text-xs text-slate-400">{t("mediaGeo.help")}</p>
        {[ask.error, upload.error, approve.error, reject.error].map((err, i) => (err ? <ErrorBox key={i} error={err} /> : null))}
        {images.map((img) => {
          const a = img.analyses[0];
          return (
            <div key={img.raw_document_id} className="flex gap-3 border-t border-slate-800 pt-3">
              <EventImage eventId={eventId} documentId={img.raw_document_id} alt="" blurred={blurred} className="h-24 w-36 shrink-0 rounded border border-slate-800" />
              <div className="min-w-0 flex-1 space-y-1.5 text-sm">
                <div className="truncate text-xs text-slate-500">{img.title}</div>
                <ExifLine exif={img.exif} check={img.date_check} />
                {!a && canReview && (
                  <Button onClick={() => ask.mutate(img.raw_document_id)} disabled={ask.isPending}>
                    {t("mediaGeo.ask")}
                  </Button>
                )}
                {!a && !canReview && <div className="text-xs text-slate-500">{t("mediaGeo.none")}</div>}
                {a?.status === "failed" && canReview && (
                  <button className="text-xs text-sky-400 hover:underline" onClick={() => ask.mutate(img.raw_document_id)}>
                    {t("mediaGeo.retry")}
                  </button>
                )}
                {a && <AnalysisBody a={a} canReview={canReview} actions={actions} />}
              </div>
            </div>
          );
        })}
        {uploads.map((u) => {
          const a = u.analyses[0];
          return (
            <div key={u.id} className="flex gap-3 border-t border-slate-800 pt-3" data-testid="media-geo-upload">
              <UploadThumb eventId={eventId} imageId={u.id} blurred={blurred} />
              <div className="min-w-0 flex-1 space-y-1.5 text-sm">
                <div className="truncate text-xs text-slate-500">
                  {t("mediaGeo.upload.attached")}: {u.filename}
                  {u.note && ` — ${u.note}`}
                </div>
                <ExifLine exif={u.exif} check={u.date_check} />
                {a && <AnalysisBody a={a} canReview={canReview} actions={actions} />}
              </div>
            </div>
          );
        })}
        {canReview && (
          <form
            className="flex flex-wrap items-center gap-2 border-t border-slate-800 pt-3 text-xs"
            onSubmit={(e) => {
              e.preventDefault();
              if (file) upload.mutate({ f: file, n: note });
            }}
          >
            <span className="text-slate-300">{t("mediaGeo.upload.title")}</span>
            <input
              type="file"
              aria-label={t("mediaGeo.upload.file")}
              accept="image/jpeg,image/png,image/webp,image/gif"
              onChange={(e) => setFile(e.target.files?.[0] ?? null)}
            />
            <input
              className="min-w-40 flex-1 rounded border border-slate-700 bg-slate-900 px-2 py-1"
              placeholder={t("mediaGeo.upload.note")}
              maxLength={1000}
              value={note}
              onChange={(e) => setNote(e.target.value)}
            />
            <Button type="submit" disabled={!file || upload.isPending}>
              {t("mediaGeo.upload.submit")}
            </Button>
            <p className="w-full text-[11px] text-slate-500">{t("mediaGeo.upload.help")}</p>
          </form>
        )}
      </div>
    </Panel>
  );
}

function UploadThumb({ eventId, imageId, blurred }: { eventId: string; imageId: string; blurred: boolean }) {
  const q = useQuery({
    queryKey: ["media-geo-upload", imageId],
    queryFn: async () => URL.createObjectURL(await (await api<Response>(`/events/${eventId}/media-geo-uploads/${imageId}`, { raw: true })).blob()),
    staleTime: Infinity,
  });
  return (
    <div className="h-24 w-36 shrink-0 overflow-hidden rounded border border-slate-800 bg-slate-900">
      {q.data && <img src={q.data} alt="" className={`h-full w-full object-cover ${blurred ? "blur-xl" : ""}`} />}
    </div>
  );
}

/** `actions` absent: suggestions can be checked but not decided (image not attached to an event). */
export function AnalysisBody({ a, canReview, actions }: { a: Analysis; canReview: boolean; actions?: Actions }) {
  const { t } = useTranslation();
  if (a.status === "pending") return <div className="text-xs text-sky-300">{t("mediaGeo.pending")}</div>;
  if (a.status === "failed") return <div className="text-xs text-rose-300">{t("mediaGeo.failed")}</div>;
  if (a.status === "refused")
    return <div className="rounded bg-rose-950/50 px-2 py-1 text-xs text-rose-200">{t("mediaGeo.refused")}</div>;
  return (
    <>
      {a.scene && <div className="text-xs text-slate-300">{a.scene}</div>}
      {!!a.visible_text?.length && (
        <div className="text-xs text-slate-400">
          {t("mediaGeo.visibleText")}: <span className="text-slate-200">{a.visible_text.join(" · ")}</span>
        </div>
      )}
      {a.flags?.military_facility && <div className="text-xs text-amber-300">{t("mediaGeo.facility")}</div>}
      {!!a.country_hints?.length && (
        <div className="text-xs text-slate-400" data-testid="country-hints" title={t("mediaGeo.hints.help")}>
          {t("mediaGeo.hints.label")}:{" "}
          <span className="text-slate-200">{a.country_hints.map((h) => `${h.country_iso2} ${h.score.toFixed(2)}`).join(" · ")}</span>
          <span className="text-slate-500"> — {t("mediaGeo.hints.help")}</span>
        </div>
      )}
      {!a.candidates?.length && <div className="text-xs text-slate-500">{t("mediaGeo.noCandidates")}</div>}
      <ul className="space-y-1">
        {(a.candidates ?? []).map((c, i) => {
          const ok = c.status === "resolved" && c.gazetteer;
          const approved = a.decision === "approved" && a.approved_index === i;
          return (
            <li key={i} className="flex flex-wrap items-center gap-2 text-xs">
              <Badge className={BASIS_STYLE[c.basis]}>{t(`mediaGeo.basis.${c.basis}`)}</Badge>
              <span className="font-medium text-slate-100">{c.name}</span>
              <span className="text-slate-500">“{c.evidence}”</span>
              {ok ? (
                <Match c={c} />
              ) : (
                <span className="text-slate-500">→ {t(`loc.status.${c.status}`, c.status)}</span>
              )}
              {approved && <Badge className="bg-emerald-800 text-emerald-100">{t("mediaGeo.approved")}</Badge>}
              {ok && canReview && actions && !a.decision && (
                <button className="text-emerald-400 hover:underline" onClick={() => actions.approve(a.id, i)}>
                  {t("mediaGeo.approve")}
                </button>
              )}
            </li>
          );
        })}
      </ul>
      {canReview && !!a.candidates?.length && <ShadowCheck analysisId={a.id} />}
      {a.decision === "rejected" && <div className="text-xs text-slate-500">{t("mediaGeo.rejected")}</div>}
      {canReview && actions && !a.decision && (
        <button className="text-xs text-slate-400 hover:underline" onClick={() => actions.reject(a.id)}>
          {t("mediaGeo.reject")}
        </button>
      )}
      <div className="text-[10px] text-slate-600">{a.model}</div>
    </>
  );
}

/** Where a point is known, the MGRS grid reference replaces province/district. Digits follow what the point means:
 *  10 m for camera GPS, 1 km for a town's gazetteer point. */
function Match({ c }: { c: Candidate }) {
  const { t } = useTranslation();
  const g = c.gazetteer!;
  const point = g.camera_point ?? g.city_point;
  if (!point) {
    const precision = c.precision === "point" ? t("mediaGeo.point") : c.precision && t(`precision.${c.precision}`, c.precision);
    return (
      <span className="text-slate-300">
        → {[g.name, g.admin2?.name, g.admin1?.name, g.country_iso2].filter(Boolean).join(" · ")}
        {precision ? ` (${precision})` : ""}
      </span>
    );
  }
  const mgrs = toMgrs(point.lat, point.lon, g.camera_point ? 4 : 2);
  const decimals = g.camera_point ? 6 : 4;
  return (
    <span className="text-slate-300" data-testid={g.camera_point ? "camera-point" : "city-point"}>
      → {[g.name, g.country_iso2].filter(Boolean).join(" · ")}
      {mgrs && <span className="font-mono font-medium text-slate-100"> · MGRS {mgrs}</span>}
      <span className={g.camera_point ? "text-violet-200" : "text-amber-300"}> — {t(g.camera_point ? "mediaGeo.cameraPoint" : "mediaGeo.cityPoint")}</span>
      <span className="text-slate-500">
        {" "}
        · {point.lat.toFixed(decimals)}, {point.lon.toFixed(decimals)}
      </span>
    </span>
  );
}

type ShadowResult = {
  measured_deg: number;
  candidates: { index: number; name: string; verdict: "consistent" | "inconsistent" | "sun_below_horizon" | "not_checked"; expected_deg?: number; delta_deg?: number }[];
  countries: { country_iso2: string; provinces_consistent: number; provinces_total: number }[];
  note: string;
};

const VERDICT_STYLE: Record<string, string> = {
  consistent: "text-emerald-300",
  inconsistent: "text-rose-300",
  sun_below_horizon: "text-rose-300",
  not_checked: "text-slate-500",
};

/** ShadowFinder-style aid: verdicts for the suggested places, never a coordinate (server returns none). */
function ShadowCheck({ analysisId }: { analysisId: string }) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const [f, setF] = useState({ time: "", height: "", shadow: "", window: "0", tolerance: "2" });
  const run = useMutation({
    mutationFn: () =>
      api<ShadowResult>(`/media-geo/${analysisId}/shadow-check`, {
        method: "POST",
        body: {
          time_utc: `${f.time}:00Z`,
          object_height: Number(f.height),
          shadow_length: Number(f.shadow),
          time_uncertainty_min: Number(f.window),
          tolerance_deg: Number(f.tolerance),
        },
      }),
  });
  if (!open)
    return (
      <button className="text-xs text-sky-400 hover:underline" onClick={() => setOpen(true)}>
        {t("mediaGeo.shadow.open")}
      </button>
    );
  const field = (k: keyof typeof f, label: string, props: React.InputHTMLAttributes<HTMLInputElement>) => (
    <label className="flex flex-col gap-0.5">
      <span className="text-slate-400">{label}</span>
      <input
        className="rounded border border-slate-700 bg-slate-900 px-2 py-1"
        value={f[k]}
        onChange={(e) => setF({ ...f, [k]: e.target.value })}
        {...props}
      />
    </label>
  );
  const ready = f.time && Number(f.height) > 0 && Number(f.shadow) > 0;
  return (
    <div className="space-y-2 rounded border border-slate-800 p-2 text-xs" data-testid="shadow-check">
      <p className="text-slate-400">{t("mediaGeo.shadow.help")}</p>
      <form
        className="flex flex-wrap items-end gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          if (ready) run.mutate();
        }}
      >
        {field("time", t("mediaGeo.shadow.time"), { type: "datetime-local", required: true })}
        {field("height", t("mediaGeo.shadow.height"), { type: "number", min: 0, step: "any", className: "w-24 rounded border border-slate-700 bg-slate-900 px-2 py-1" })}
        {field("shadow", t("mediaGeo.shadow.shadow"), { type: "number", min: 0, step: "any", className: "w-24 rounded border border-slate-700 bg-slate-900 px-2 py-1" })}
        {field("window", t("mediaGeo.shadow.window"), { type: "number", min: 0, max: 180, className: "w-20 rounded border border-slate-700 bg-slate-900 px-2 py-1" })}
        {field("tolerance", t("mediaGeo.shadow.tolerance"), { type: "number", min: 0.5, max: 10, step: 0.5, className: "w-20 rounded border border-slate-700 bg-slate-900 px-2 py-1" })}
        <Button type="submit" disabled={!ready || run.isPending}>
          {t("mediaGeo.shadow.run")}
        </Button>
      </form>
      {run.error && <ErrorBox error={run.error} />}
      {run.data && (
        <div className="space-y-1">
          <div className="text-slate-300">
            {t("mediaGeo.shadow.measured")}: {run.data.measured_deg}°
          </div>
          <ul>
            {run.data.candidates.map((c) => (
              <li key={c.index}>
                <span className="text-slate-100">{c.name}</span>{" "}
                <span className={VERDICT_STYLE[c.verdict]}>{t(`mediaGeo.shadow.verdict.${c.verdict}`)}</span>
                {c.expected_deg !== undefined && (
                  <span className="text-slate-500">
                    {" "}
                    ({t("mediaGeo.shadow.expected")} {c.expected_deg}°, Δ {c.delta_deg}°)
                  </span>
                )}
              </li>
            ))}
          </ul>
          {!!run.data.countries.length && (
            <div className="text-slate-400">
              {t("mediaGeo.shadow.countries")}:{" "}
              {run.data.countries
                .slice(0, 40)
                .map((c) => `${c.country_iso2} (${c.provinces_consistent}/${c.provinces_total})`)
                .join(", ")}
            </div>
          )}
          <p className="text-[11px] text-slate-500">{run.data.note}</p>
        </div>
      )}
    </div>
  );
}

export function ExifLine({ exif, check }: { exif: Exif | null; check: DateCheck | null }) {
  const { t } = useTranslation();
  if (!exif) return <div className="text-[11px] text-slate-600">{t("mediaGeo.exif.none")}</div>;
  return (
    <div className="space-y-0.5 text-[11px] text-slate-400" data-testid="exif">
      <div>
        EXIF:{" "}
        {[
          exif.taken_at && `${t("mediaGeo.exif.taken")} ${exif.taken_at.replace("T", " ").slice(0, 16)}${exif.timezone_known ? "" : ` (${t("mediaGeo.exif.noZone")})`}`,
          exif.camera,
          exif.software && `${t("mediaGeo.exif.software")}: ${exif.software}`,
          exif.has_gps && t("mediaGeo.exif.gps"),
        ]
          .filter(Boolean)
          .join(" · ")}
      </div>
      {exif.settings && (
        <div data-testid="exif-settings">
          {[
            exif.settings.lens,
            exif.settings.focal_mm != null &&
              `${exif.settings.focal_mm} mm${exif.settings.focal_35mm ? ` (${t("mediaGeo.exif.eq35", { mm: exif.settings.focal_35mm })})` : ""}`,
            exif.settings.f_number != null && `f/${exif.settings.f_number}`,
            exif.settings.exposure && `${exif.settings.exposure} s`,
            exif.settings.iso != null && `ISO ${exif.settings.iso}`,
            exif.settings.flash != null && t(exif.settings.flash ? "mediaGeo.exif.flashOn" : "mediaGeo.exif.flashOff"),
            exif.settings.pixels && `${t("mediaGeo.exif.original")} ${exif.settings.pixels}`,
          ]
            .filter(Boolean)
            .join(" · ")}
        </div>
      )}
      {exif.edited && <div className="text-amber-300">{t("mediaGeo.exif.edited")}</div>}
      {check?.status === "older" && <div className="text-rose-300">{t("mediaGeo.exif.older", { days: check.days })}</div>}
      {check?.status === "after" && <div className="text-amber-300">{t("mediaGeo.exif.after", { days: check.days })}</div>}
      {check?.status === "consistent" && <div className="text-emerald-300">{t("mediaGeo.exif.consistent")}</div>}
    </div>
  );
}
