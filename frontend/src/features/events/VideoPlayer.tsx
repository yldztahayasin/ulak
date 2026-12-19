import { Play } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { api } from "../../shared/api";
import type { VideoInfo } from "../../shared/types";
import { ErrorBox } from "../../shared/ui";

const ID = { youtube: /^[A-Za-z0-9_-]{11}$/, vimeo: /^\d{1,12}$/ };

/** Player URL built from a validated id only (never from a URL in the data). */
export function embedSrc(e: NonNullable<VideoInfo["embed"]>): string | null {
  if (e.provider === "youtube" && ID.youtube.test(e.id)) return `https://www.youtube-nocookie.com/embed/${e.id}?autoplay=1&rel=0`;
  if (e.provider === "vimeo" && ID.vimeo.test(e.id)) return `https://player.vimeo.com/video/${e.id}?autoplay=1&dnt=1`;
  return null;
}

/**
 * Click-to-play video. Nothing loads before the user presses play:
 *  - local copy (public-domain DVIDS): played from our own origin with a short-lived media URL;
 *  - YouTube (privacy-enhanced host) / Vimeo: the provider's player in a sandboxed iframe — from that moment the
 *    browser talks to the provider (said next to the button).
 */
export function VideoPlayer({ eventId, v }: { eventId: string; v: VideoInfo }) {
  const { t } = useTranslation();
  const [src, setSrc] = useState<string | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const frame = v.embed ? embedSrc(v.embed) : null;
  if (!v.local && !frame) return null;

  const playLocal = async () => {
    setBusy(true);
    setError(null);
    try {
      const r = await api<{ url: string }>(`/events/${eventId}/videos/${v.raw_document_id}/play`);
      if (r.url.startsWith("/api/v1/media/videos/")) setSrc(r.url);
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  };

  if (src && v.local) {
    return <video src={src} controls autoPlay preload="metadata" className="mt-2 max-h-[28rem] w-full rounded border border-slate-800 bg-black" />;
  }
  if (src && frame) {
    return (
      <div className="mt-2 aspect-video w-full overflow-hidden rounded border border-slate-800 bg-black">
        <iframe
          src={src}
          title={t("video.playerTitle")}
          className="h-full w-full"
          allow="autoplay; encrypted-media; picture-in-picture; fullscreen"
          allowFullScreen
          referrerPolicy="strict-origin-when-cross-origin"
          sandbox="allow-scripts allow-same-origin allow-presentation allow-popups allow-popups-to-escape-sandbox"
        />
      </div>
    );
  }
  return (
    <div className="mt-1 flex flex-wrap items-center gap-2">
      <button
        type="button"
        disabled={busy}
        onClick={() => (v.local ? void playLocal() : setSrc(frame))}
        className="flex items-center gap-1 rounded border border-sky-700 bg-sky-900/30 px-2 py-0.5 text-xs text-sky-200 hover:bg-sky-800/40"
      >
        <Play size={12} /> {t("video.play")}
      </button>
      <span className="text-[11px] text-slate-500">
        {v.local ? t("video.localNote") : t("video.embedNote", { provider: t(`video.provider.${v.embed!.provider}`) })}
      </span>
      {error != null && <ErrorBox error={error} />}
    </div>
  );
}
