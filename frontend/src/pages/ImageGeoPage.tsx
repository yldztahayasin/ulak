import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, type ReactNode, useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { useNavigate } from "react-router-dom";
import { type Analysis, AnalysisBody, type Exif, ExifLine } from "../features/events/MediaGeoPanel";
import { type Footprint, type MapPoint, PointMap } from "../features/map/PointMap";
import { api } from "../shared/api";
import { useCan } from "../shared/hooks";
import { useLocalized } from "../shared/i18n";
import { toMgrs } from "../shared/mgrs";
import { Button, cx, ErrorBox, Loading, Panel } from "../shared/ui";

type Item = { id: string; filename: string | null; note: string | null; exif: Exif | null; created_at: string; expires_at: string; analyses: Analysis[]; satellite: Satellite | null };
type Match = { footprint: Footprint; inliers: number; agreeing: number };
type Satellite = { id: string; status: "pending" | "done" | "failed"; place: string | null; radius_km: number | null; scene_date: string | null; matches: Match[] | null; error: string | null };
type Place = { id: number; name: string; admin1: string | null; country_iso2: string | null };
type Kind = "photo" | "satellite";
type Listing = { images: Item[]; keep_days: number; daily_limit: number; used_today: number; satellite_enabled: boolean };
type EventRow = { id: string; title: string; title_tr: string | null; title_en: string | null; event_date: string | null };

const MAX_BYTES = 20_000_000;

function pointsOf(a: Analysis | undefined): MapPoint[] {
  return (a?.candidates ?? []).flatMap((c): MapPoint[] => {
    const g = c.gazetteer;
    if (g?.camera_point) return [{ kind: "camera", ...g.camera_point, label: g.name }];
    if (g?.city_point) return [{ kind: "city", ...g.city_point, label: g.name }];
    return [];
  });
}

/** Where was this image taken? Uploads are private to the user until attached to an event; nothing here reaches
 *  the event map without that step and an approval on the event page. */
export function ImageGeoPage() {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const canReview = useCan("events:review");
  const fileRef = useRef<HTMLInputElement>(null);
  const [note, setNote] = useState("");
  const [kind, setKind] = useState<Kind>("photo");
  const [tooLarge, setTooLarge] = useState(false);
  const [selected, setSelected] = useState<string | null>(null);
  const q = useQuery({
    queryKey: ["image-geo"],
    queryFn: () => api<Listing>("/image-geo"),
    enabled: canReview,
    refetchInterval: (query) => (query.state.data?.images.some((i) => i.analyses[0]?.status === "pending" || i.satellite?.status === "pending") ? 5000 : false),
  });
  const refresh = () => qc.invalidateQueries({ queryKey: ["image-geo"] });
  const upload = useMutation({
    mutationFn: (fd: FormData) => api<{ id: string }>("/image-geo", { method: "POST", body: fd }),
    onSuccess: (r) => {
      if (fileRef.current) fileRef.current.value = "";
      setNote("");
      setSelected(r.id);
      return refresh();
    },
  });
  const submit = (e: FormEvent) => {
    e.preventDefault();
    const file = fileRef.current?.files?.[0];
    if (!file) return;
    setTooLarge(file.size > MAX_BYTES);
    if (file.size > MAX_BYTES) return;
    const fd = new FormData();
    fd.append("file", file);
    if (note.trim()) fd.append("note", note.trim());
    fd.append("kind", kind);
    upload.mutate(fd);
  };

  const images = q.data?.images ?? [];
  const item = images.find((i) => i.id === selected) ?? images[0];
  const [matchIndex, setMatchIndex] = useState(0);
  const match = item?.satellite?.matches?.[matchIndex] ?? item?.satellite?.matches?.[0];
  const picture = useImage(item?.id);
  return (
    <div className="mx-auto max-w-7xl space-y-4 p-4">
      <div>
        <h1 className="text-xl font-semibold text-slate-100">{t("imageGeo.title")}</h1>
        <p className="mt-1 text-sm text-slate-400">{t("imageGeo.help")}</p>
      </div>
      {q.error && <ErrorBox error={q.error} />}
      <div className="grid gap-4 lg:grid-cols-[380px_1fr]">
        <div className="space-y-4">
          <Panel title={t("imageGeo.upload")}>
            <form onSubmit={submit} className="space-y-3 p-3 text-xs text-slate-400">
              <label className="block">
                {t("imageGeo.file")}
                <input ref={fileRef} className="input mt-1" type="file" required accept="image/jpeg,image/png,image/webp,image/gif" />
              </label>
              {q.data?.satellite_enabled && (
                <fieldset className="grid grid-cols-2 gap-2">
                  <legend className="mb-1">{t("imageGeo.kind.label")}</legend>
                  {(["photo", "satellite"] as const).map((k) => (
                    <label key={k} className={cx("cursor-pointer rounded border p-2", k === kind ? "border-sky-500 text-slate-100" : "border-slate-700")}>
                      <input type="radio" name="kind" className="mr-1.5" checked={k === kind} onChange={() => setKind(k)} />
                      {t(`imageGeo.kind.${k}`)}
                      <span className="mt-0.5 block text-[11px] text-slate-500">{t(`imageGeo.kind.${k}Hint`)}</span>
                    </label>
                  ))}
                </fieldset>
              )}
              <label className="block">
                {t("imageGeo.note")}
                <input className="input mt-1" maxLength={1000} value={note} onChange={(e) => setNote(e.target.value)} />
              </label>
              <Button type="submit" disabled={upload.isPending || !canReview}>
                {t(kind === "satellite" ? "imageGeo.kind.submitSatellite" : "imageGeo.submit")}
              </Button>
              {tooLarge && <p className="text-rose-300">{t("imageGeo.tooLarge")}</p>}
              {upload.error && <ErrorBox error={upload.error} />}
              {q.data && <p className="text-[11px] text-slate-500">{t("imageGeo.limits", { used: q.data.used_today, limit: q.data.daily_limit, days: q.data.keep_days })}</p>}
            </form>
          </Panel>
          <Panel title={t("imageGeo.mine")}>
            {q.isLoading && <Loading />}
            {q.data && !images.length && <p className="p-3 text-xs text-slate-500">{t("imageGeo.empty")}</p>}
            <ul className="max-h-80 divide-y divide-slate-800 overflow-auto" data-testid="image-geo-list">
              {images.map((i) => (
                <li key={i.id}>
                  <button
                    className={cx("flex w-full items-center gap-2 px-3 py-2 text-left text-xs hover:bg-slate-800/60", i.id === item?.id && "bg-slate-800")}
                    onClick={() => setSelected(i.id)}
                  >
                    <span className="min-w-0 flex-1 truncate text-slate-200">{i.filename ?? i.id}</span>
                    <span className="text-slate-400">{t(`imageGeo.status.${i.analyses[0]?.status ?? i.satellite?.status ?? "satellite"}`)}</span>
                  </button>
                </li>
              ))}
            </ul>
          </Panel>
        </div>
        <Panel title={t("imageGeo.map")} className="self-start">
          <div className="min-h-0 flex-1">
            <PointMap points={pointsOf(item?.analyses[0])} area={match?.footprint} image={picture} />
          </div>
          <div className="flex gap-4 border-t border-slate-800 px-3 py-2 text-[11px] text-slate-400">
            <span className="flex items-center gap-1.5">
              <span className="h-3 w-3 rounded-full bg-violet-600" /> {t("imageGeo.legendCamera")}
            </span>
            <span className="flex items-center gap-1.5">
              <span className="h-3 w-3 rounded-full border-2 border-amber-600" /> {t("imageGeo.legendCity")}
            </span>
            {match && (
              <span className="flex items-center gap-1.5">
                <span className="h-3 w-3 border-2 border-violet-600" /> {t("imageGeo.sat.legend")}
              </span>
            )}
          </div>
        </Panel>
      </div>
      {item && (
        <Result key={item.id} item={item} picture={picture} canReview={canReview} onChange={refresh}>
          {q.data?.satellite_enabled && <SatelliteSearch item={item} selected={match} onSelect={setMatchIndex} onChange={refresh} />}
        </Result>
      )}
    </div>
  );
}

function Result({ item, picture, canReview, onChange, children }: { item: Item; picture: string | null; canReview: boolean; onChange: () => void; children: ReactNode }) {
  const { t, i18n } = useTranslation();
  const a = item.analyses[0];
  const [tab, setTab] = useState<Kind>(a || !children ? "photo" : "satellite");
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [copied, setCopied] = useState(false);
  const retry = useMutation({ mutationFn: () => api(`/image-geo/${item.id}/retry`, { method: "POST" }), onSuccess: onChange });
  const remove = useMutation({ mutationFn: () => api(`/image-geo/${item.id}`, { method: "DELETE" }), onSuccess: onChange });
  const camera = pointsOf(a).find((p) => p.kind === "camera");
  const latlon = camera && `${camera.lat.toFixed(6)}, ${camera.lon.toFixed(6)}`;
  const mgrs = camera && toMgrs(camera.lat, camera.lon, 4);
  return (
    <Panel
      title={`${t("imageGeo.result")}: ${item.filename ?? ""}`}
      actions={
        <button className="btn-ghost text-xs text-rose-300" disabled={remove.isPending} onClick={() => (confirmDelete ? remove.mutate() : setConfirmDelete(true))}>
          {t(confirmDelete ? "imageGeo.deleteConfirm" : "imageGeo.delete")}
        </button>
      }
    >
      <div className="grid gap-4 p-3 md:grid-cols-[320px_1fr]" data-testid="image-geo-result">
        <div className="space-y-2">
          <Picture src={picture} />
          {item.note && <p className="text-xs text-slate-300">{item.note}</p>}
          <p className="text-[11px] text-slate-500">{t("imageGeo.expires", { date: new Date(item.expires_at).toLocaleDateString(i18n.language) })}</p>
        </div>
        <div className="min-w-0 space-y-3 text-sm">
          {!!children && (
            <div className="flex gap-1 border-b border-slate-800" role="tablist">
              {(["photo", "satellite"] as const).map((k) => (
                <button
                  key={k}
                  role="tab"
                  aria-selected={k === tab}
                  className={cx("-mb-px border-b-2 px-3 py-1.5 text-xs", k === tab ? "border-sky-500 text-slate-100" : "border-transparent text-slate-400")}
                  onClick={() => setTab(k)}
                >
                  {t(`imageGeo.kind.${k}`)}
                </button>
              ))}
            </div>
          )}
          {tab === "satellite" ? (
            children
          ) : a || !children ? (
            <>
              {camera ? (
                <div className="rounded border border-violet-700 p-3" data-testid="exact-point">
                  <div className="text-xs text-violet-200">{t("imageGeo.exact")}</div>
                  <div className="font-mono text-lg text-slate-100">{mgrs ? `MGRS ${mgrs}` : latlon}</div>
                  <div className="flex flex-wrap items-center gap-3 text-xs text-slate-400">
                    {mgrs && <span className="font-mono">{latlon}</span>}
                    <button
                      className="text-sky-400 hover:underline"
                      onClick={() => navigator.clipboard?.writeText(latlon!).then(() => setCopied(true)).catch(() => setCopied(false))}
                    >
                      {t(copied ? "imageGeo.copied" : "imageGeo.openExternal")}
                    </button>
                  </div>
                  <p className="mt-1 text-[11px] text-slate-500">{t("imageGeo.exactHint")}</p>
                </div>
              ) : (
                <div className="rounded border border-slate-700 p-3 text-xs text-slate-300">{t("imageGeo.exactUnknown")}</div>
              )}
              <ExifLine exif={item.exif} check={null} />
              {a && <AnalysisBody a={a} canReview={canReview} />}
              {a?.status === "failed" && (
                <button className="text-xs text-sky-400 hover:underline" disabled={retry.isPending} onClick={() => retry.mutate()}>
                  {t("mediaGeo.retry")}
                </button>
              )}
            </>
          ) : (
            <Button disabled={retry.isPending} onClick={() => retry.mutate()}>
              {t("imageGeo.kind.asPhoto")}
            </Button>
          )}
          {[retry.error, remove.error].map((err, i) => (err ? <ErrorBox key={i} error={err} /> : null))}
          <Attach id={item.id} onDone={onChange} />
        </div>
      </div>
    </Panel>
  );
}

/** The uploaded image as a blob URL (the endpoint needs the login token). */
function useImage(id: string | undefined): string | null {
  const [loaded, setLoaded] = useState<{ id: string; url: string } | null>(null);
  useEffect(() => {
    if (!id) return;
    let url: string | null = null;
    let gone = false;
    api<Response>(`/image-geo/${id}/image`, { raw: true })
      .then((r) => r.blob())
      .then((b) => {
        if (gone) return;
        url = URL.createObjectURL(b);
        setLoaded({ id, url });
      })
      .catch(() => setLoaded(null));
    return () => {
      gone = true;
      if (url) URL.revokeObjectURL(url);
    };
  }, [id]);
  return loaded && loaded.id === id ? loaded.url : null; // never the previous image: its URL is already revoked
}

function Picture({ src }: { src: string | null }) {
  return src ? <img src={src} alt="" className="max-h-72 w-full rounded border border-slate-800 object-contain" /> : <div className="h-40 rounded border border-slate-800 bg-slate-900" />;
}

/** Where on the map is this satellite image: inside a named town (Sentinel-2) or anywhere (wide views only). */
function SatelliteSearch({ item, selected, onSelect, onChange }: { item: Item; selected: Match | undefined; onSelect: (i: number) => void; onChange: () => void }) {
  const { t, i18n } = useTranslation();
  const [text, setText] = useState("");
  const [term, setTerm] = useState("");
  const [place, setPlace] = useState<Place | null>(null);
  useEffect(() => {
    const h = setTimeout(() => setTerm(text.trim()), 300);
    return () => clearTimeout(h);
  }, [text]);
  const places = useQuery({
    queryKey: ["image-geo-places", term],
    queryFn: () => api<{ items: Place[] }>("/image-geo/places", { params: { q: term } }),
    enabled: !place && term.length >= 2,
  });
  const start = useMutation({
    mutationFn: (geonameid: number | null) => api(`/image-geo/${item.id}/satellite`, { method: "POST", body: { geonameid } }),
    onSuccess: () => {
      onSelect(0);
      return onChange();
    },
  });
  const s = item.satellite;
  const busy = start.isPending || s?.status === "pending";
  const label = (p: Place) => [p.name, p.admin1, p.country_iso2].filter(Boolean).join(", ");
  return (
    <div className="space-y-2 text-xs" data-testid="satellite-search">
      <p className="text-slate-400">{t("imageGeo.sat.help")}</p>
      <div className="flex flex-wrap items-center gap-2">
        <input
          className="input max-w-xs"
          aria-label={t("imageGeo.sat.place")}
          placeholder={t("imageGeo.sat.place")}
          maxLength={100}
          value={place ? label(place) : text}
          onChange={(e) => {
            setPlace(null);
            setText(e.target.value);
          }}
        />
        <Button disabled={busy || !place} onClick={() => start.mutate(place!.id)}>
          {t("imageGeo.sat.region")}
        </Button>
        <button className="btn-ghost" disabled={busy} title={t("imageGeo.sat.worldHint")} onClick={() => start.mutate(null)}>
          {t("imageGeo.sat.world")}
        </button>
      </div>
      {!place && !!places.data?.items.length && (
        <ul className="max-w-xs rounded border border-slate-800">
          {places.data.items.map((p) => (
            <li key={p.id}>
              <button className="w-full px-2 py-1 text-left hover:bg-slate-800" onClick={() => setPlace(p)}>
                {label(p)}
              </button>
            </li>
          ))}
        </ul>
      )}
      {!place && places.data && !places.data.items.length && <p className="text-slate-500">{t("imageGeo.sat.noPlace")}</p>}
      {[places.error, start.error].map((err, i) => (err ? <ErrorBox key={i} error={err} /> : null))}
      {s && (
        <div className="rounded border border-slate-700 p-3 text-slate-300" data-testid="satellite-result">
          <div className="text-slate-400">
            {s.place ? t("imageGeo.sat.inPlace", { place: s.place, km: s.radius_km }) : t("imageGeo.sat.inWorld")}
            {s.scene_date && ` · Sentinel-2, ${new Date(s.scene_date).toLocaleDateString(i18n.language)}`}
          </div>
          {s.status === "pending" && <p>{t("imageGeo.sat.pending")}</p>}
          {s.status === "failed" && <p className="text-rose-300">{t("imageGeo.sat.failed", { error: s.error ?? "" })}</p>}
          {s.status === "done" && !s.matches?.length && <p>{t("imageGeo.sat.notFound")}</p>}
          {!!s.matches?.length && (
            <>
              <ul className="mt-1 space-y-1">
                {s.matches.map((m, i) => {
                  const lon = m.footprint.reduce((n, c) => n + c[0], 0) / 4;
                  const lat = m.footprint.reduce((n, c) => n + c[1], 0) / 4;
                  const mgrs = toMgrs(lat, lon, 2);
                  return (
                    <li key={i}>
                      <button className={cx("rounded px-2 py-1 text-left hover:bg-slate-800", m === selected && "bg-slate-800")} onClick={() => onSelect(i)}>
                        <span className="font-mono text-slate-100">{mgrs ? `MGRS ${mgrs}` : `${lat.toFixed(3)}, ${lon.toFixed(3)}`}</span>{" "}
                        <span className="text-slate-400">{t("imageGeo.sat.match", { inliers: m.inliers })}</span>
                      </button>
                    </li>
                  );
                })}
              </ul>
              <p className="mt-1 text-[11px] text-amber-300">{t("imageGeo.sat.check")}</p>
            </>
          )}
        </div>
      )}
      <p className="text-[11px] text-slate-500">{t("imageGeo.sat.credit")}</p>
    </div>
  );
}

function Attach({ id, onDone }: { id: string; onDone: () => void }) {
  const { t } = useTranslation();
  const loc = useLocalized();
  const navigate = useNavigate();
  const [open, setOpen] = useState(false);
  const [text, setText] = useState("");
  const [term, setTerm] = useState("");
  const [picked, setPicked] = useState<string | null>(null);
  useEffect(() => {
    const h = setTimeout(() => setTerm(text.trim()), 300);
    return () => clearTimeout(h);
  }, [text]);
  const events = useQuery({
    queryKey: ["image-geo-events", term],
    queryFn: () => api<{ items: EventRow[] }>("/events", { params: { q: term, page_size: 8 } }),
    enabled: open && term.length >= 3,
  });
  const attach = useMutation({
    mutationFn: (eventId: string) => api(`/image-geo/${id}/attach`, { method: "POST", body: { event_id: eventId } }),
    onSuccess: (_r, eventId) => {
      onDone();
      navigate(`/events/${eventId}`);
    },
  });
  if (!open)
    return (
      <div className="flex flex-wrap items-center gap-3 border-t border-slate-800 pt-3">
        <Button onClick={() => setOpen(true)}>{t("imageGeo.attach")}</Button>
        <span className="text-xs text-slate-500">{t("imageGeo.attachHelp")}</span>
      </div>
    );
  return (
    <div className="space-y-2 border-t border-slate-800 pt-3 text-xs" data-testid="image-geo-attach">
      <p className="text-amber-300">{t("imageGeo.attachWarning")}</p>
      <input className="input" aria-label={t("imageGeo.search")} placeholder={t("imageGeo.search")} maxLength={200} value={text} onChange={(e) => setText(e.target.value)} />
      {events.error && <ErrorBox error={events.error} />}
      {events.data && !events.data.items.length && <p className="text-slate-500">{t("imageGeo.noEvents")}</p>}
      <ul className="space-y-1">
        {(events.data?.items ?? []).map((ev) => (
          <li key={ev.id} className="flex items-center gap-2">
            <button className={cx("min-w-0 flex-1 truncate rounded px-2 py-1 text-left hover:bg-slate-800", picked === ev.id && "bg-slate-800")} onClick={() => setPicked(ev.id)}>
              {loc.title(ev)} {ev.event_date && <span className="text-slate-500">· {ev.event_date}</span>}
            </button>
            {picked === ev.id && (
              <Button onClick={() => attach.mutate(ev.id)} disabled={attach.isPending}>
                {t("imageGeo.attachConfirm")}
              </Button>
            )}
          </li>
        ))}
      </ul>
      {attach.error && <ErrorBox error={attach.error} />}
    </div>
  );
}
