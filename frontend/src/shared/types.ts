export type VerificationStatus =
  | "unverified"
  | "single_source"
  | "multiple_sources"
  | "primary_source_supported"
  | "human_reviewed"
  | "disputed"
  | "retracted";

export interface Page<T> {
  items: T[];
  total: number;
  page: number;
  page_size: number;
}

export interface Me {
  id: string;
  email: string;
  full_name: string | null;
  roles: string[];
  permissions: string[];
}

export interface Subcategory {
  id: number;
  slug: string;
  name_tr: string;
  name_en: string;
}

export interface Category {
  id: number;
  slug: string;
  name_tr: string;
  name_en: string;
  color: string | null;
  subcategories: Subcategory[];
}

export interface Country {
  iso2: string;
  name_tr: string;
  name_en: string;
}

export interface EventListItem {
  id: string;
  title: string;
  title_tr: string | null;
  title_en: string | null;
  category_id: number | null;
  subcategory_id: number | null;
  status: string;
  event_date: string | null;
  event_date_precision?: string | null; // day | month | year: a year-only date is stored as 1 January
  published_at: string | null;
  location_precision: string;
  source_count: number;
  independent_source_count: number;
  verification_status: VerificationStatus;
  review_status: string;
  data_origin: "real" | "demo" | "manual";
  hidden_at?: string | null;
  source_assessment_score: number | null;
  has_contradictions: boolean;
  countries: { country_iso2: string; role: string | null }[];
  image_document_id?: string | null;
  has_video?: boolean;
}

/** A source report that carries a video: only the external link and metadata (never embedded). */
export interface VideoInfo {
  raw_document_id: string;
  url: string | null; // null when withdrawn at the source
  /** click-to-play player (YouTube privacy-enhanced / Vimeo); null offline or for other providers */
  embed: { provider: "youtube" | "vimeo"; id: string } | null;
  /** local copy (public-domain DVIDS) served from our own origin */
  local: { width: number | null; height: number | null; size: number | null } | null;
  provider: string | null;
  detected_by: "media_content" | "enclosure" | "media_player" | "embed" | "og_video" | "url_path" | "api";
  duration_seconds: number | null;
  license: string | null;
  credit: string | null;
  status: "active" | "removed";
}

export interface Criterion {
  key: string;
  points: number;
  max: number;
  explanation: string;
  code?: string;
  params?: Record<string, number>;
}

export interface EventDetail extends EventListItem {
  summary_tr: string | null;
  summary_en: string | null;
  keywords: string[] | null;
  verification_breakdown: {
    score: number;
    criteria: Criterion[];
    note: string;
    independence_groups?: { representative: string; members: string[]; reasons: string[] }[];
  } | null;
  ai_extraction_score: number | null;
  model_version: string | null;
  provenance: Record<string, unknown> | null;
}

export interface Claim {
  id: number;
  type: string;
  text: string;
  quote: string;
  span: [number | null, number | null];
  span_verified: boolean;
}

export interface Evidence {
  documents: {
    event_source_id: number;
    source_name: string | null;
    url: string;
    title: string | null;
    language: string | null;
    published_at: string | null;
    is_independent: boolean;
    syndicated_from: string | null;
    claims: Claim[];
    image_document_id?: string | null;
    video?: VideoInfo | null;
  }[];
  locations: EventLocationView[];
  location_attribution?: string;
}

export interface EventLocationView {
  name: string;
  country_iso2: string | null;
  role: "event_site" | "mentioned" | "reported_origin" | null;
  precision: string;
  geocoded: boolean;
  lat: number | null;
  lon: number | null;
  admin1: { id: number; name: string | null } | null;
  admin2: { id: number; name: string | null } | null;
  status: "resolved" | "ambiguous" | "not_found" | "country_only" | "sublocal" | "pending" | null;
  note: string | null;
  source: string | null;
  /** recent conflict event: the point exists but is not served until the conflict delay has passed */
  withheld: boolean;
}

export interface Contradiction {
  id: number;
  field: string;
  severity: "low" | "medium" | "high";
  status: "open" | "resolved" | "dismissed";
  description: string;
  resolution_note: string | null;
  claim_a: { text: string; quote: string };
  claim_b: { text: string; quote: string };
}

export interface EventVerification {
  merged_into_id: string | null;
  contradictions: Contradiction[];
  relationships: { id: number; type: string; from_event_id: string; to_event_id: string; score: number | null }[];
  history: { previous_status: string | null; new_status: string; score: number | null; method: string; note: string | null; created_at: string }[];
}

export interface CountryAgg {
  new_events: number;
  iso2: string;
  events: number;
  corroborated: number;
  disputed: number;
  by_category: Record<string, number>;
}

export interface Candidate {
  id: number;
  score: number | null;
  details: { reasons: string[]; features: Record<string, unknown> } | null;
  event_a: EventListItem;
  event_b: EventListItem;
}

export interface Source {
  id: string;
  slug: string;
  name: string;
  url: string;
  source_type: string;
  language: string | null;
  connector: string;
  is_primary_source: boolean;
  parent_agency: string | null;
  status: string;
  last_success_at: string | null;
  last_error: string | null;
  document_count: number;
  requires_credentials: boolean;
}

// ---- Phase 7: analysis ----
export interface Provenance {
  dataset: string;
  basis: string;
  record_count: number;
  includes_demo: boolean;
  active_sources: number;
  generated_at: string;
  caveat: string;
}

export interface IndicatorValue {
  key: string;
  value: number;
  year: number;
  unit: string;
  indicator: string;
  name: string;
  source_org: string;
  dataset: string;
  license: string;
  terms_url: string;
  url: string;
  retrieved_at: string;
}

export interface EventStats {
  total: number;
  by_category: { category_id: number | null; events: number }[];
  by_verification: Record<string, number>;
  monthly: { month: string; events: number }[];
  organizations: { name: string; acronym: string | null; events: number }[];
  recent: EventListItem[];
  provenance: Provenance;
  partners?: { iso2: string; events: number }[];
}

export interface CountryProfile {
  country: { iso2: string; iso3: string | null; name_tr: string; name_en: string; geo_source: string | null };
  indicators: IndicatorValue[];
  events: EventStats;
}

export interface CountryPair {
  a: { iso2: string; name_tr: string; name_en: string; indicators: IndicatorValue[] };
  b: { iso2: string; name_tr: string; name_en: string; indicators: IndicatorValue[] };
  shared: EventStats;
  roles: { iso2: string; role: string | null; events: number }[];
  note: string;
}

export interface StateAct {
  id: string;
  a: string;
  b: string;
  type: string;
  stage: string;
  basis: "fact" | "official_claim" | "media_report";
  claimed_by: string | null;
  system: string | null;
  summary_tr: string | null;
  quote: string;
  date: string | null;
  event_id: string | null; // an uploaded document may have no event
  uploaded: boolean;
  title: string;
  title_tr: string | null;
  title_en: string | null;
  url: string | null;
  source: string | null;
}

export interface StateTopics {
  topics: {
    partner: string;
    types: string[];
    systems: string[];
    reports: number;
    events: number;
    sources: number;
    first: string | null;
    last: string | null;
    acts: StateAct[];
  }[];
  acts: number;
  reports_waiting: number;
}

export interface HistoryDataset {
  key: string;
  kind: "agreement" | "exercise" | "arms_sale_notice" | "document_act";
  name: string | null; // null for uploaded documents
  citation: string | null;
  license: string | null;
  url: string | null;
  from: number;
  to: number;
  records: number;
}

export interface PastRecord {
  id: string;
  dataset: string;
  kind: HistoryDataset["kind"];
  a: string;
  b: string;
  year: number;
  day: string | null;
  subtype: string | null;
  certainty: "document" | "press" | "press_weak";
  title: string | null;
  value_usd: number | null;
  url: string | null;
  document?: string | null;
  claimed_by?: string | null;
  quote?: string;
}

type KindCounts = { agreement?: number; exercise?: number; arms_sale_notice?: number; document_act?: number };

export interface PastTies {
  datasets: HistoryDataset[];
  total: number;
  years: ({ year: number } & KindCounts)[];
  partners: ({ iso2: string } & KindCounts)[];
  records: PastRecord[];
}

export interface CountryPattern {
  a: string;
  b: string;
  rule: "no_past_record" | "continuing" | "mixed" | "strained";
  cooperation: number;
  tension: number;
  reports: number;
  sources: number;
  past: { agreements: number; exercises: number; sales: number; documents: number; last_year: number | null };
  example: StateAct;
  expected: { text: string; likelihood: Likelihood; confidence: string; review: string | null } | null;
}

export type Likelihood = "likely" | "possible" | "unlikely";
interface AssessedStatement {
  text: string;
  refs: string[];
}

/** An AI judgement about two countries. Every statement points at numbered evidence. */
export interface AssessmentEvidence {
  n: string;
  said: string;
  date?: string | null;
  source: string | null;
  url: string | null;
  event_id?: string | null;
  claimed_by?: string | null;
}

export interface CountryAssessment {
  id: string;
  content: {
    summary: AssessedStatement;
    aims: (AssessedStatement & { country: string })[];
    outlook: (AssessedStatement & { country: string; likelihood: Likelihood; reason: string; signs: string[] })[];
    counter: AssessedStatement | null;
    gaps: string[];
    confidence: "low" | "medium" | "high";
    confidence_reason: string;
    horizon_months: number;
  };
  evidence: AssessmentEvidence[];
  model_version: string;
  created_at: string;
  review: "confirmed" | "rejected" | null;
  review_note: string | null;
}

export interface AssessmentState {
  pending: boolean;
  error: string | null;
  outdated: boolean;
  assessment: CountryAssessment | null;
}

export interface CountryPatterns {
  patterns: CountryPattern[];
  datasets: HistoryDataset[];
  reports_waiting: number;
}

export interface Overview {
  category_verification: { category_id: number | null; category: string | null; verification_status: VerificationStatus; events: number }[];
  sources: { source_id: string; name: string; parent_agency: string | null; is_primary: boolean; events: number; as_independent: number }[];
  event_status: Record<string, number>;
  data_quality: { events: number; with_event_date: number; with_country: number; multi_source: number; disputed: number };
  provenance: Provenance;
}

export interface Ranking {
  countries: { iso2: string; events: number; multi_source: number }[];
  provenance: Provenance;
}

// ---- Phase 8: assistant & graph ----
export interface RetrievedSnippet {
  n?: number;
  chunk_id: number;
  score: number;
  text: string;
  document_id: string;
  title: string | null;
  url: string;
  source: string | null;
  published_at: string | null;
  language: string | null;
  data_origin: string;
  events: { id: string; title: string; title_tr: string | null; title_en: string | null; verification_status: VerificationStatus }[];
  via: string[];
}

export interface AnswerSentence {
  text: string;
  citations: number[];
  quote: string | null;
  reasons?: string[];
}

export interface AssistantQuery {
  id: string;
  question: string;
  language: "tr" | "en";
  filters: Record<string, unknown> | null;
  status: "queued" | "running" | "done" | "failed";
  answer: {
    insufficient: boolean | null;
    sentences: AnswerSentence[];
    rejected: AnswerSentence[];
    retrieval: { modes: string[]; candidates: Record<string, number> };
  } | null;
  retrieved: RetrievedSnippet[] | null;
  model_version: string | null;
  prompt_version: string | null;
  error: string | null;
  latency_ms: number | null;
  created_at: string | null;
  finished_at: string | null;
}

export interface GraphNode {
  id: string;
  type: "country" | "organization" | "event";
  label: string;
  label_tr?: string | null;
  label_en?: string | null;
  acronym?: string | null;
  weight: number;
  center?: boolean;
  category_id?: number | null;
  verification_status?: VerificationStatus;
  date?: string | null;
}

export interface GraphEdge {
  source: string;
  target: string;
  type: string;
  weight: number;
  role?: string | null;
}

export interface GraphData {
  nodes: GraphNode[];
  edges: GraphEdge[];
  center: string | null;
  truncated: boolean;
  events_total: number;
  provenance: Provenance;
}

// ---- Phase 9: reports & notifications ----
export interface ReportBrief {
  id: string;
  report_type: string;
  title: string;
  status: string;
  error: string | null;
  parameters: Record<string, unknown> | null;
  created_at: string;
  data_as_of: string | null;
  events_total: number | null;
  includes_demo: boolean | null;
  formats: string[];
}

export interface ReportSchedule {
  id: string;
  name: string;
  report_type: string;
  frequency: string;
  parameters: Record<string, unknown> | null;
  is_active: boolean;
  next_run_at: string;
  last_run_at: string | null;
  last_report_id: string | null;
}

export interface AppNotification {
  id: string;
  kind: "report_ready" | "report_failed" | "subscription_match" | string;
  title: string;
  body: string | null;
  payload: {
    report_id?: string;
    count?: number;
    events?: { id: string; title: string; title_tr: string | null; title_en: string | null }[];
  } | null;
  read_at: string | null;
  created_at: string;
}

export interface SavedFilterRow {
  id: string;
  name: string;
  filters: Record<string, unknown>;
  is_subscription: boolean;
  notify_channels: string[];
  last_notified_at: string | null;
  created_at: string;
}
