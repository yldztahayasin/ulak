import type { FeatureCollection } from "geojson";
import {
  keepPreviousData,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import { useShallow } from "zustand/react/shallow";
import { api } from "./api";
import { pickFilters, toParams, useFilters } from "./filters";
import type {
  AssessmentState,
  AppNotification,
  AssistantQuery,
  Candidate,
  Category,
  Country,
  CountryAgg,
  CountryPair,
  CountryProfile,
  StateTopics,
  PastTies,
  CountryPatterns,
  EventDetail,
  EventListItem,
  EventVerification,
  Evidence,
  GraphData,
  Me,
  Overview,
  Page,
  Ranking,
  ReportBrief,
  ReportSchedule,
  RetrievedSnippet,
  SavedFilterRow,
  Source,
} from "./types";

export function useCurrentFilters() {
  return useFilters(useShallow(pickFilters));
}

export function useMe(enabled = true) {
  return useQuery({
    queryKey: ["me"],
    queryFn: () => api<Me>("/auth/me"),
    enabled,
    retry: false,
    staleTime: 60_000,
  });
}

export function useCan(permission: string): boolean {
  const { data } = useMe();
  return !!data?.permissions.includes(permission);
}

export function useCategories() {
  return useQuery({
    queryKey: ["categories"],
    queryFn: () => api<Category[]>("/categories"),
    staleTime: 3_600_000,
  });
}

export function useCountries() {
  return useQuery({
    queryKey: ["countries"],
    queryFn: () => api<Country[]>("/countries"),
    staleTime: 3_600_000,
  });
}

export function useBoundaries() {
  return useQuery({
    queryKey: ["boundaries"],
    queryFn: () => api<FeatureCollection>("/map/boundaries.geojson"),
    staleTime: Infinity,
  });
}

export function useEvents(page: number, sort: string) {
  const f = useCurrentFilters();
  return useQuery({
    queryKey: ["events", f, page, sort],
    queryFn: () =>
      api<Page<EventListItem>>("/events", {
        params: { ...toParams(f), page, page_size: 30, sort },
      }),
    placeholderData: keepPreviousData,
  });
}

/** Latest arrivals for the "breaking" ticker: newest created first, panel filters ignored (demo setting kept). */
export function useLatestEvents(size = 15) {
  const includeDemo = useFilters((s) => s.includeDemo);
  return useQuery({
    queryKey: ["events-latest", size, includeDemo],
    queryFn: () =>
      api<Page<EventListItem>>("/events", { params: { page: 1, page_size: size, sort: "created_at", include_demo: includeDemo } }),
    refetchInterval: 60_000,
    placeholderData: keepPreviousData,
  });
}

export function useMapPlaces() {
  const f = useCurrentFilters();
  return useQuery({
    queryKey: ["map-places", f],
    queryFn: () => api<FeatureCollection>("/map/locations", { params: toParams(f) }),
    refetchInterval: 60_000, // "new" badges appear and expire without a reload
    placeholderData: keepPreviousData,
  });
}

export function useMapAreas(level: 1 | 2) {
  const f = useCurrentFilters();
  return useQuery({
    queryKey: ["map-areas", level, f],
    queryFn: () => api<FeatureCollection>("/map/areas", { params: { ...toParams(f), level } }),
    placeholderData: keepPreviousData,
  });
}

export function useCountryAgg() {
  const f = useCurrentFilters();
  return useQuery({
    queryKey: ["map-countries", f],
    queryFn: () =>
      api<{ countries: CountryAgg[]; conflict_delay_days: number; new_window_hours: number }>(
        "/map/countries",
        { params: toParams(f) },
      ),
    refetchInterval: 60_000,
    placeholderData: keepPreviousData,
  });
}

export function useRelations(enabled: boolean) {
  const f = useCurrentFilters();
  return useQuery({
    queryKey: ["map-relations", f],
    queryFn: () =>
      api<{ relations: { a: string; b: string; events: number }[] }>(
        "/map/relations",
        { params: toParams(f) },
      ),
    enabled,
    placeholderData: keepPreviousData,
  });
}

export function useTimeline(interval: "day" | "week" | "month") {
  // The timeline ignores the date filter so the brush can widen it again.
  const f = { ...useCurrentFilters(), dateFrom: null, dateTo: null };
  return useQuery({
    queryKey: ["timeline", f, interval],
    queryFn: () =>
      api<{ buckets: Record<string, Record<string, number>> }>(
        "/stats/timeline",
        {
          params: { ...toParams(f), interval },
        },
      ),
    placeholderData: keepPreviousData,
  });
}

export function useKpi() {
  const f = useCurrentFilters();
  return useQuery({
    queryKey: ["kpi", f],
    queryFn: () =>
      api<Record<string, number>>("/stats/kpi", { params: toParams(f) }),
    placeholderData: keepPreviousData,
  });
}

export function useEvent(id: string) {
  return useQuery({
    queryKey: ["event", id],
    queryFn: () => api<EventDetail>(`/events/${id}`),
  });
}

export function useEvidence(id: string) {
  return useQuery({
    queryKey: ["evidence", id],
    queryFn: () => api<Evidence>(`/events/${id}/evidence`),
  });
}

export function useEventVerification(id: string) {
  return useQuery({
    queryKey: ["event-verification", id],
    queryFn: () => api<EventVerification>(`/events/${id}/verification`),
  });
}

export function useQueue(reason: string[], page: number) {
  return useQuery({
    queryKey: ["queue", reason, page],
    queryFn: () =>
      api<Page<EventListItem & { reasons: string[] }>>("/verification/queue", {
        params: { reason, page, page_size: 30 },
      }),
    placeholderData: keepPreviousData,
  });
}

export function useHiddenEvents(page: number) {
  return useQuery({
    queryKey: ["hidden-events", page],
    queryFn: () => api<Page<EventListItem>>("/events", { params: { hidden: true, page, page_size: 30 } }),
    placeholderData: keepPreviousData,
  });
}

export function useCandidates(page: number) {
  return useQuery({
    queryKey: ["candidates", page],
    queryFn: () =>
      api<Page<Candidate>>("/verification/candidates", {
        params: { page, page_size: 20 },
      }),
    placeholderData: keepPreviousData,
  });
}

export function useSources() {
  return useQuery({
    queryKey: ["sources"],
    queryFn: () =>
      api<Page<Source>>("/sources", { params: { page_size: 200 } }),
  });
}

/** Mutations invalidate every event-derived view (map, list, KPIs, queue). */
export function useEventMutation<TBody>(
  path: (body: TBody) => string,
  method = "POST",
) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: TBody) =>
      api<Record<string, unknown>>(path(body), { method, body }),
    onSuccess: () => qc.invalidateQueries(),
  });
}

// ---- Phase 7: analysis (all follow the global filter store) ----
export function useCountryProfile(iso2: string) {
  // The page itself defines the country; the dashboard's country filter would double-filter.
  const f = { ...useCurrentFilters(), countries: [] };
  return useQuery({
    queryKey: ["country-profile", iso2, f],
    queryFn: () =>
      api<CountryProfile>(`/countries/${encodeURIComponent(iso2)}/profile`, {
        params: toParams(f),
      }),
    placeholderData: keepPreviousData,
  });
}

export function useCountryPair(a: string, b: string) {
  // The page itself defines the country; the dashboard's country filter would double-filter.
  const f = { ...useCurrentFilters(), countries: [] };
  return useQuery({
    queryKey: ["country-pair", a, b, f],
    queryFn: () =>
      api<CountryPair>(
        `/relations/${encodeURIComponent(a)}/${encodeURIComponent(b)}`,
        { params: toParams(f) },
      ),
    placeholderData: keepPreviousData,
  });
}

export function useStateTopics(iso2: string, partner?: string) {
  return useQuery({
    queryKey: ["state-topics", iso2, partner ?? null],
    queryFn: () => api<StateTopics>(`/countries/${encodeURIComponent(iso2)}/acts`, { params: partner ? { partner } : {} }),
  });
}

export function usePastTies(iso2: string, partner?: string) {
  return useQuery({
    queryKey: ["past-ties", iso2, partner ?? null],
    queryFn: () => api<PastTies>(`/countries/${encodeURIComponent(iso2)}/history`, { params: partner ? { partner } : {} }),
  });
}

export function usePatterns(country?: string) {
  return useQuery({
    queryKey: ["patterns", country ?? null],
    queryFn: () => api<CountryPatterns>("/stats/patterns", { params: country ? { country } : {} }),
  });
}

export function useAssessment(a: string, b: string) {
  return useQuery({
    queryKey: ["assessment", a, b],
    queryFn: () => api<AssessmentState>(`/relations/${a}/${b}/assessment`),
    refetchInterval: (q) => (q.state.data?.pending ? 5000 : false),
  });
}

export function useRequestAssessment(a: string, b: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => api<AssessmentState>(`/relations/${a}/${b}/assessment`, { method: "POST" }),
    onSuccess: (d) => qc.setQueryData(["assessment", a, b], d),
  });
}

export function useReviewAssessment() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, ...body }: { id: string; review: "confirmed" | "rejected"; note: string }) =>
      api(`/assessments/${id}/review`, { method: "POST", body }),
    onSuccess: () => Promise.all(["assessment", "patterns"].map((k) => qc.invalidateQueries({ queryKey: [k] }))),
  });
}

export function useRanking() {
  const f = useCurrentFilters();
  return useQuery({
    queryKey: ["ranking", f],
    queryFn: () => api<Ranking>("/stats/countries", { params: toParams(f) }),
    placeholderData: keepPreviousData,
  });
}

export function useOverview() {
  const f = useCurrentFilters();
  return useQuery({
    queryKey: ["overview", f],
    queryFn: () => api<Overview>("/stats/overview", { params: toParams(f) }),
    placeholderData: keepPreviousData,
  });
}

// ---- Phase 8: assistant & graph ----
export function useAssistantHistory() {
  return useQuery({
    queryKey: ["assistant-history"],
    queryFn: () => api<AssistantQuery[]>("/assistant/queries"),
  });
}

export function useAssistantQuery(id: string | null) {
  return useQuery({
    queryKey: ["assistant-query", id],
    queryFn: () => api<AssistantQuery>(`/assistant/queries/${id}`),
    enabled: !!id,
    // poll while the AI worker is busy with it
    refetchInterval: (q) =>
      q.state.data && ["queued", "running"].includes(q.state.data.status)
        ? 2000
        : false,
  });
}

export function usePassageSearch(text: string) {
  const f = useCurrentFilters();
  return useQuery({
    queryKey: ["passages", text, f],
    queryFn: () =>
      api<{ hits: RetrievedSnippet[]; retrieval: { modes: string[] } }>(
        "/search",
        {
          params: { ...toParams(f), text, k: 10 },
        },
      ),
    enabled: text.trim().length >= 2,
  });
}

export function useGraph(center: string | null, limit: number) {
  const f = useCurrentFilters();
  return useQuery({
    queryKey: ["graph", center, limit, f],
    queryFn: () =>
      api<GraphData>("/graph", {
        params: { ...toParams(f), center, limit },
      }),
    placeholderData: keepPreviousData,
  });
}

export function useOrgSearch(q: string) {
  return useQuery({
    queryKey: ["orgs", q],
    queryFn: () =>
      api<
        { id: string; name: string; acronym: string | null; events: number }[]
      >("/organizations", { params: { q } }),
    enabled: q.trim().length >= 2,
  });
}

export function useAsk() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: {
      question: string;
      language: string;
      filters: Record<string, unknown>;
    }) => api<AssistantQuery>("/assistant/queries", { method: "POST", body }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["assistant-history"] }),
  });
}

// ---- Phase 9: reports & notifications ----
export function useReports(enabled = true) {
  return useQuery({
    queryKey: ["reports"],
    queryFn: () => api<ReportBrief[]>("/reports"),
    enabled,
  });
}

export function useSchedules(enabled = true) {
  return useQuery({
    queryKey: ["schedules"],
    queryFn: () => api<ReportSchedule[]>("/report-schedules"),
    enabled,
  });
}

export function useNotifications() {
  return useQuery({
    queryKey: ["notifications"],
    queryFn: () =>
      api<{ items: AppNotification[]; unread: number }>("/notifications"),
    refetchInterval: 60_000,
  });
}

export function useSavedFilters() {
  return useQuery({
    queryKey: ["saved-filters"],
    queryFn: () => api<SavedFilterRow[]>("/saved-filters"),
  });
}

/** Generic mutation that refreshes the given query keys afterwards. */
export function useApiMutation<TBody>(
  path: (b: TBody) => string,
  method: string,
  invalidate: string[][],
) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (b: TBody) =>
      api<unknown>(path(b), {
        method,
        body: method === "DELETE" ? undefined : b,
      }),
    onSuccess: () =>
      invalidate.forEach((k) => qc.invalidateQueries({ queryKey: k })),
  });
}

/** Non-sensitive server settings (mode, locale); no login needed. */
export function usePublicSettings() {
  return useQuery({
    queryKey: ["settings-public"],
    queryFn: () => api<{ mode: string }>("/settings/public"),
    staleTime: 600_000,
  });
}
