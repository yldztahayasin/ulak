import { create } from "zustand";
import type { Params } from "./api";

/** One filter state shared by map, list, timeline and KPIs so every view stays in sync. */
export interface Filters {
  dateFrom: string | null;
  dateTo: string | null;
  categoryIds: number[];
  countries: string[];
  verification: string[];
  q: string;
  hasVideo: boolean;
  includeDemo: boolean;
}

export const EMPTY_FILTERS: Filters = {
  dateFrom: null,
  dateTo: null,
  categoryIds: [],
  countries: [],
  verification: [],
  q: "",
  hasVideo: false,
  includeDemo: false,
};

interface FilterStore extends Filters {
  set: (patch: Partial<Filters>) => void;
  toggle: (key: "categoryIds" | "countries" | "verification", value: number | string) => void;
  reset: () => void;
}

export const useFilters = create<FilterStore>((set) => ({
  ...EMPTY_FILTERS,
  set: (patch) => set(patch),
  toggle: (key, value) =>
    set((s) => {
      const cur = s[key] as (number | string)[];
      const next = cur.includes(value) ? cur.filter((v) => v !== value) : [...cur, value];
      return { [key]: next } as Partial<Filters>;
    }),
  reset: () => set(EMPTY_FILTERS),
}));

/** Map the store to API query parameters (names match the backend EventFilters). */
export function toParams(f: Filters): Params {
  return {
    date_from: f.dateFrom,
    date_to: f.dateTo,
    category_id: f.categoryIds,
    country: f.countries,
    verification_status: f.verification,
    q: f.q.trim() || null,
    has_video: f.hasVideo || null,
    include_demo: f.includeDemo,
  };
}

export function pickFilters(s: Filters): Filters {
  return {
    dateFrom: s.dateFrom,
    dateTo: s.dateTo,
    categoryIds: s.categoryIds,
    countries: s.countries,
    verification: s.verification,
    q: s.q,
    hasVideo: s.hasVideo,
    includeDemo: s.includeDemo,
  };
}
