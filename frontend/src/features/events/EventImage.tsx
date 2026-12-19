import { useQuery } from "@tanstack/react-query";
import { useEffect, useMemo } from "react";
import { api } from "../../shared/api";
import { cx } from "../../shared/ui";

/**
 * Lead image of a source report. The server re-encodes the publisher's image and serves it from our own
 * origin (the browser never contacts the publisher). Fetched with the session token and shown as a blob URL
 * (CSP img-src 'self' blob:). Renders nothing while loading or when there is no image.
 */
export function EventImage({
  eventId,
  documentId,
  alt,
  className,
  fit = "cover",
  blurred = false,
}: {
  eventId: string;
  documentId: string | null | undefined;
  alt: string;
  className?: string;
  /** cover: cropped thumbnail; natural: never scaled above the stored size (small feed thumbnails stay sharp) */
  fit?: "cover" | "natural";
  /** sensitive category: heavy blur until revealed by the caller */
  blurred?: boolean;
}) {
  const q = useQuery({
    queryKey: ["event-image", eventId, documentId],
    queryFn: async () => (await api<Response>(`/events/${eventId}/images/${documentId}`, { raw: true })).blob(),
    enabled: !!documentId,
    staleTime: 3_600_000,
    gcTime: 600_000,
    retry: false,
  });
  const url = useMemo(() => (q.data ? URL.createObjectURL(q.data) : null), [q.data]);
  useEffect(() => () => void (url && URL.revokeObjectURL(url)), [url]);
  if (!url) return null;
  return <img src={url} alt={alt} loading="lazy" decoding="async" className={cx(fit === "cover" ? "object-cover" : "h-auto w-auto object-contain", blurred && "blur-xl", className)} />;
}
