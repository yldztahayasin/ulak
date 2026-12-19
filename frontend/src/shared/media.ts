import { create } from "zustand";
import { useCategories } from "./hooks";

const BLUR_KEY = "stratos.blurSensitive";

/** Categories whose images/videos may show violence or casualties: thumbnails start blurred. */
export const SENSITIVE_CATEGORY_SLUGS = new Set(["conflicts", "humanitarian_crises"]);

interface MediaPrefs {
  blurSensitive: boolean;
  setBlurSensitive: (v: boolean) => void;
}

/** Per-browser preference (default on): blur lead images of sensitive categories until the user reveals them. */
export const useMediaPrefs = create<MediaPrefs>((set) => ({
  blurSensitive: typeof localStorage === "undefined" || localStorage.getItem(BLUR_KEY) !== "0",
  setBlurSensitive: (v) => {
    localStorage.setItem(BLUR_KEY, v ? "1" : "0");
    set({ blurSensitive: v });
  },
}));

/** True when the event's images should start blurred (sensitive category and the preference is on). */
export function useBlurred(categoryId: number | null | undefined): boolean {
  const cats = useCategories();
  const blur = useMediaPrefs((s) => s.blurSensitive);
  const slug = cats.data?.find((c) => c.id === categoryId)?.slug;
  return blur && !!slug && SENSITIVE_CATEGORY_SLUGS.has(slug);
}

export function formatDuration(seconds: number | null | undefined): string | null {
  if (!seconds || seconds <= 0) return null;
  const h = Math.floor(seconds / 3600);
  const m = Math.floor((seconds % 3600) / 60);
  const s = Math.floor(seconds % 60);
  const mm = h ? String(m).padStart(2, "0") : String(m);
  return `${h ? `${h}:` : ""}${mm}:${String(s).padStart(2, "0")}`;
}
