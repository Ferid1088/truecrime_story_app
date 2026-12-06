export type CaseStatus =
  | "new"
  | "researching"
  | "researched"
  | "writing"
  | "story_ready"
  | "producing"
  | "rendered"
  | "published"
  | "completed"
  | "rejected"
  | "archived"
  | "budget stopped";

export type CaseCostPanel = {
  case_id: number;
  cap_eur: number;
  spent_eur: number;
  remaining_eur: number;
  status: string;
  stop_reason: string | null;
  calls: Array<{
    id: number;
    stage: string | null;
    model: string | null;
    units: number | null;
    tokens_in: number;
    tokens_out: number;
    cost_eur: number | null;
    cost_usd: number | null;
    ok: boolean;
    error: string | null;
    created_at: string;
  }>;
};

export type DocumentaryDryRunResult = {
  dry_run: boolean;
  case_id: number;
  languages: string[];
  cap_eur: number;
  estimated_cost_eur: number;
  estimate_range_eur: { low: number; expected: number; high: number };
  within_cap: boolean;
  stop_stage_if_cap_hit: string | null;
  provider_calls: number;
  sent: boolean;
  pricing_last_verified: string;
  pilot_seconds: number | null;
  price_warnings: { stage: string; reason: string }[];
  token_assumptions: Record<string, Record<string, number>>;
  token_formulas: Record<string, string | number>;
  metrics: Record<string, Record<string, number> | number | string | boolean>;
  stages: Array<{
    stage: string;
    prompt: string;
    status: "run" | "skipped";
    reason: string | null;
    units: Record<string, number>;
    unit_price_eur: Record<string, number>;
    eur: { low: number; expected: number; high: number };
    estimated_cost_eur: number;
    sends: boolean;
    price_status?: "verified" | "unverified" | string;
    price_warning?: string | null;
  }>;
};

export type RunStatus = "waiting" | "running" | "completed" | "failed";

/**
 * Whether the real-world case is solved — a first-class case attribute
 * (app/lifecycle/status.py), separate from the workflow `status`.
 */
export type ResolutionStatus = "SOLVED" | "UNSOLVED" | "UNKNOWN" | "STATUS_UNDER_REVIEW";

/** `resolution_dict` of app/lifecycle/api.py — carried by every case payload. */
export interface ResolutionFields {
  resolution_status: ResolutionStatus;
  /** 0–1; null when nobody has judged it. */
  resolution_confidence: number | null;
  resolution_summary: string | null;
  resolution_checked_at: string | null;
  legal_risk: boolean;
  legal_risk_reasons: string[];
}

/** How a case entered the system. */
export type CaseOrigin = "discovery" | "manual" | "follow_up";

export interface DashboardStats {
  total_cases: number;
  cases_researched: number;
  stories_completed: number;
  cases_waiting: number;
  sources_collected: number;
  facts_extracted: number;
  contradictions_found: number;
}

export interface AgentActivity {
  agent_name: string;
  status: RunStatus;
  started_at: string | null;
  duration_ms: number | null;
}

export interface GenerationUsage {
  input_tokens: number | null;
  output_tokens: number | null;
  total_tokens: number | null;
  estimated_cost_usd: number | null;
}

export interface ShortFormCaseItem {
  id: number;
  title: string;
  produced_at: string;
  shorts: number;
  published: number;
  archived: boolean;
}

export interface CaseListItem extends ResolutionFields {
  id: number;
  title: string;
  status: CaseStatus;
  language: string;
  created_at: string;
  last_activity: string;
  archived: boolean;
  archive_reason: "manual" | "all_published" | null;
  sources: number;
  facts: number;
  contradictions: number;
  story_versions: number;
  latest_story_version: number | null;
  engagement_score: number | null;
  generation_usage: GenerationUsage;
}

export interface CaseDetail extends ResolutionFields {
  id: number;
  title: string;
  slug: string;
  status: CaseStatus;
  /** Identity of the real-world incident (duplicate detection). */
  aliases: string[];
  people: string[];
  location: string | null;
  incident_date: string | null;
  latest_development_date: string | null;
  origin: CaseOrigin | null;
  language: string;
  summary: string | null;
  created_at: string;
  languages_found: string[];
  narrative_angle: string | null;
  sources: number;
  facts: number;
  contradictions: number;
  story_versions: number;
  latest_story_version: number | null;
  engagement_score: number | null;
  generation_usage: GenerationUsage;
}

export interface DashboardResponse {
  stats: DashboardStats;
  recent_cases: CaseListItem[];
  agent_activity: AgentActivity[];
  /** Previously covered UNSOLVED cases that are now SOLVED, waiting for a decision. */
  follow_up_candidates: FollowUpCandidate[];
  resolution_counts: Record<ResolutionStatus, number>;
}

export interface VideoCostSummaryRow {
  video_id: number;
  case_id: number;
  case_title: string | null;
  language: string;
  title: string | null;
  state: FilmState;
  direct_cost_usd: number | null;
  shared_allocation_usd: number | null;
  fully_loaded_cost_usd: number | null;
  run_count: number;
  missing_cost_runs: number;
}

export interface VideoCostSummary {
  scope: "archived_library" | string;
  states: FilmState[];
  summary: {
    video_count: number;
    job_count: number;
    direct_cost_usd: number | null;
    shared_cost_usd: number | null;
    total_cost_usd: number | null;
    missing_cost_runs: number;
  };
  videos: VideoCostSummaryRow[];
}

export interface Source {
  id: number;
  case_id: number;
  title: string;
  url: string;
  source_type: string;
  language: string;
  declared_language: string | null;
  detected_language: string | null;
  language_confidence: number | null;
  language_detection_method: string | null;
  publisher: string | null;
  raw_text: string | null;
  notes: string | null;
  reliability_score: number;
  is_authorized_text: boolean;
  summary: string | null;
  summary_en: string | null;
  content_status: string;
  value_flags: string[];
  source_family: string | null;
  retrieval_method: string | null;
  retrieval_notes: string | null;
  chunk_count: number;
  raw_text_length: number;
  published_at: string | null;
  retrieved_at: string | null;
  research_provider: string | null;
  external_reference: string | null;
  status: string;
  created_at: string;
}

export interface Fact {
  id: number;
  case_id: number;
  claim: string;
  original_claim: string | null;
  original_language: string;
  narrative_value: string | null;
  evidence_strength: string | null;
  quote_status: string | null;
  speaker: string | null;
  people: string[];
  locations: string[];
  supporting_text: string | null;
  category: string;
  confidence: number;
  disputed: boolean;
  event_date: string | null;
  source_ids: number[];
  chunk_ids: number[];
}

export interface Contradiction {
  id: number;
  case_id: number;
  topic: string;
  description: string;
  severity: string;
  source_ids: number[];
}

export interface VideoSourceItem {
  id: number;
  source_id: number | null;
  video_id: string;
  platform: string;
  url: string;
  title: string;
  channel_name: string | null;
  channel_url: string | null;
  language: string;
  research_language: string | null;
  duration_seconds: number | null;
  view_count: number | null;
  published_at: string | null;
  description: string | null;
  discovery_query: string | null;
  classification: string;
  source_independence: string;
  creator_source_family: string | null;
  duplicate_group: string | null;
  relevance_score: number | null;
  novel_information_ratio: number | null;
  value_score: number | null;
  transcript_status: string;
  transcript_type: string | null;
  segment_count: number;
  claim_count: number;
  skip_reason: string | null;
  /** research_only: its transcript is read, it is never shown; film_candidate: open license with stored evidence. */
  use: "research_only" | "film_candidate";
  use_reason: string | null;
  rights_status: string;
  license_evidence_url: string | null;
  license_checked_at: string | null;
  attribution_text: string | null;
  transcript_quality_score: number | null;
  transcript_quality_verdict: "good" | "degraded" | "poor" | null;
  contradiction_count: number;
  processed_at: string | null;
}

export interface TranscriptClaimItem {
  id: number;
  canonical_claim_en: string;
  original_claim: string | null;
  original_language: string;
  claim_type: string;
  certainty: string;
  verification_status: string;
  timestamp_start: number | null;
  timestamp_end: number | null;
  speaker: string | null;
  quote_classification: string | null;
  confidence: number;
  cluster_id: number | null;
  promoted_fact_id: number | null;
  segment_ids: number[];
}

export interface NarrativeInsightItem {
  id: number;
  type: string;
  text_original: string | null;
  canonical_text_en: string;
  language: string;
  segment_ids: number[];
}

export interface TranscriptSegmentItem {
  id: number;
  index: number;
  start_seconds: number;
  end_seconds: number;
  text: string;
  canonical: string | null;
}

export interface VisualLeadItem {
  id: number;
  video_source_id: number;
  lead_type: string;
  description_en: string;
  original_owner: string | null;
  timestamp_start: number | null;
  timestamp_end: number | null;
  segment_ids: number[];
}

export interface VideoDetail extends VideoSourceItem {
  visual_leads: VisualLeadItem[];
  claims: TranscriptClaimItem[];
  insights: NarrativeInsightItem[];
  segments: TranscriptSegmentItem[];
}

export interface ClaimClusterItem {
  id: number;
  canonical_claim_en: string;
  claim_type: string;
  narrative_value: string | null;
  languages: string[];
  confidence: number;
  support_status: string;
  independent_source_family_count: number;
  member_count: number;
  promoted_fact_id: number | null;
  claims: (TranscriptClaimItem & {
    video_source_id: number;
    video: string | null;
    channel: string | null;
  })[];
}

export interface DossierSourceRef {
  kind: string;
  source_id?: number;
  title?: string | null;
  source_type?: string;
  language?: string;
  content_status?: string;
  claim_id?: number;
  video_source_id?: number;
  video_title?: string | null;
  channel?: string | null;
  timestamp_start?: number | null;
  timestamp_end?: number | null;
  timestamp_label?: string | null;
  segment_ids?: number[];
}

export interface DossierEntry {
  evidence_id: string;
  canonical_claim_en: string;
  original_claim?: string | null;
  category?: string;
  narrative_value?: string | null;
  evidence_strength?: string | null;
  quote_status?: string | null;
  speaker?: string | null;
  people?: string[];
  locations?: string[];
  event_date?: string | null;
  disputed?: boolean;
  confidence: number;
  status?: string;
  source_refs: DossierSourceRef[];
  independent_source_count?: number;
  languages?: string[];
}

export interface CaseDossier {
  case_id: number;
  case_identity: { title: string; summary: string | null; language: string };
  verified_facts: DossierEntry[];
  timeline: DossierEntry[];
  people: string[];
  locations: string[];
  human_details: DossierEntry[];
  scene_details: DossierEntry[];
  investigation_details: DossierEntry[];
  physical_evidence: DossierEntry[];
  legal_details: DossierEntry[];
  historical_context: DossierEntry[];
  quotes: DossierEntry[];
  contradictions: {
    evidence_id: string;
    topic: string;
    description: string;
    severity: string;
    source_refs: DossierSourceRef[];
  }[];
  disputed_claims: DossierEntry[];
  unverified_claims: {
    evidence_id: string;
    canonical_claim_en: string;
    claim_type: string;
    verification_status: string;
    video_title: string | null;
    timestamp_label: string | null;
  }[];
  theories: {
    evidence_id: string;
    canonical_claim_en: string;
    verification_status: string;
    video_title: string | null;
  }[];
  narrative_questions: {
    type: string;
    text: string;
    video_source_id: number | null;
  }[];
  research_gaps: unknown[];
  stats: {
    evidence_items: number;
    transcript_claims: number;
    claim_clusters: number;
    videos: number;
    insights: number;
  };
}

export type StoryStatus =
  | "draft"
  | "needs_revision"
  | "ready"
  | "approved"
  | "outdated"
  | "failed";

export type StoryKind = "draft" | "rewrite" | "inspection" | "final" | "direct" | "spoken";

export interface StoryMeta {
  id: number;
  case_id: number;
  version: number;
  narrative_angle: string;
  language: string;
  kind: StoryKind;
  story_plan_id: number | null;
  writer_prompt_name: string | null;
  writer_prompt_sha256: string | null;
  master_version_id: number | null;
  draft_version_id: number | null;
  reasoning_effort: string | null;
  minutes: number | null;
  cost_eur: number | null;
  native_quality_score: number | null;
  semantic_consistency_score: number | null;
  factual_consistency_score: number | null;
  engagement_score: number;
  similarity_score: number | null;
  similarity_status: string;
  status: StoryStatus;
  is_best: boolean;
  word_count: number;
  dimensions: Record<string, number>;
  problems: string[];
  rewrite_instructions: string[];
  generation_provider: string | null;
  generation_model: string | null;
  text_hash: string | null;
  approved_by: string | null;
  approved_at: string | null;
  narrative_structure: {
    title?: string | null;
    central_question?: string | null;
    acts?: { id: string; title?: string; purpose?: string; word_target?: number }[];
    sections?: { id: string; words: number }[];
  } | null;
  created_at: string;
}

export interface StoryFull extends StoryMeta {
  story_text: string;
}

export interface AgentRun {
  id: number;
  case_id: number | null;
  documentary_job_id: number | null;
  language: string | null;
  pipeline_stage: string | null;
  case_title?: string | null;
  agent_name: string;
  status: RunStatus;
  started_at: string | null;
  completed_at: string | null;
  duration_ms: number | null;
  input_summary: string | null;
  output_summary: string | null;
  error: string | null;
  provider: string | null;
  model: string | null;
  role: string | null;
  temperature: number | null;
  fallback_used: boolean;
  input_tokens: number | null;
  output_tokens: number | null;
  total_tokens: number | null;
  estimated_cost_usd: number | null;
  generation_id: string | null;
  text_hash: string | null;
}

/**
 * suggested: shown to the user · accepted: became a case · ignored: the
 * user said no · duplicate: the same real-world case exists already ·
 * filtered: UNSOLVED while the run did not include unsolved cases.
 */
export type SuggestionState =
  | "suggested" | "accepted" | "ignored" | "duplicate" | "filtered"
  | "archived" | "deleted";

/** `candidate_dict` of app/lifecycle/selection.py — one stored suggestion. */
export interface SuggestionRecord {
  id: number;
  candidate_id: number;
  title: string;
  query: string;
  rationale: string;
  state: SuggestionState;
  selected: boolean;
  rejected: boolean;
  case_id: number | null;
  resolution_status: ResolutionStatus;
  resolution_confidence: number | null;
  /** The evidence for the status (verifier's latest development, or the claim). */
  resolution_evidence: string | null;
  incident_date: string | null;
  latest_development_date: string | null;
  location: string | null;
  aliases: string[];
  people: string[];
  source_urls: string[];
  recency_score: number | null;
  rank_score: number | null;
  legal_risk: boolean;
  legal_risk_reasons: string[];
  /** Ranking, dates, status evidence and what it was checked against. */
  suggestion_reason: string | null;
  duplicate_of_case_id: number | null;
  duplicate_of_candidate_id: number | null;
  duplicate_reason: string | null;
  discovery_job_id: number | null;
  created_at: string | null;
  /** D3: the furthest state across every language, computed live. */
  case_status: DiscoveredCaseStatus;
  /** D3: per-production-language Video state, or "not_created". */
  language_badges: Record<string, string>;
  /** For a duplicate: the earlier suggestion (whatever its state) or the case it is, so it can be seen and used again. */
  known_earlier: KnownEarlier | null;
}

export interface KnownEarlier {
  kind: "suggestion" | "case";
  candidate_id: number | null;
  title: string;
  state: string;
  case_id: number | null;
  discovery_job_id: number | null;
}

/** What the `case_status_verifier` read from targeted searches. */
export interface StatusVerification {
  status?: ResolutionStatus;
  confidence?: number;
  solved_by?: string | null;
  latest_development?: string | null;
  latest_development_date?: string | null;
  incident_date?: string | null;
  key_facts?: ({ fact?: string; url?: string } | string)[];
  supporting_urls?: string[];
  reason?: string | null;
}

/**
 * A suggestion of a discovery run: the stored record plus what the
 * discovery extraction said about it. The fallback agent (no search
 * engine configured) returns only the legacy fields.
 */
export interface DiscoveryCandidate extends Partial<Omit<SuggestionRecord, "candidate_id" | "title" | "rationale">> {
  candidate_id: number;
  title: string;
  rationale: string;
  narrative_potential?: string | null;
  languages_available?: string[];
  source_richness?: string | null;
  angles?: string[];
  suggested_queries?: string[];
  already_covered?: boolean;
  matched_existing_title?: string | null;
  key_people?: string[];
  approximate_date?: string | null;
  verification?: StatusVerification | null;
}

export interface SelectionStats {
  duplicates?: number;
  filtered_unsolved?: number;
  filtered_solved?: number;
  filtered_geography?: number;
  verified?: number;
  status_searches?: number;
  checked_against?: { cases?: number; suggestions?: number };
}

export type ResolutionFilter = "solved_only" | "unsolved_only" | "both";

export interface DiscoveryRequest {
  count: number;
  languages: string[];
  theme: string;
  prefer_undercovered: boolean;
  require_multiple_sources: boolean;
  search_web: boolean;
  search_youtube: boolean;
  avoid_existing: boolean;
  /** "solved_only" (default): the standard pipeline. "unsolved_only": only
   * UNSOLVED is suggested. "both": no filtering by resolution status. */
  resolution_filter: ResolutionFilter;
  /** None = any country. A config/parameters/countries.json code (D1). */
  country_code: string | null;
  /** None = any year, for either bound. The year of the incident, never
   * the latest development. */
  incident_year_from: number | null;
  incident_year_to: number | null;
}

export interface DiscoveryCountry {
  code: string;
  name: string;
  aliases?: string[];
}

/** A before-you-start estimate built only from this app's own completed
 * discovery runs — never a hardcoded guess. estimated_eur is null until
 * at least one discovery run has completed. */
export interface DiscoveryCostEstimate {
  count: number;
  based_on_runs: number;
  estimated_eur: number | null;
  currency: "EUR";
  note: string;
}

/** 409 detail when the duplicate checker matched an existing case. */
export interface DuplicateConflict {
  message: string;
  duplicate: boolean;
  matched_kind: "case" | "candidate" | "batch" | string | null;
  matched_id: number | null;
  matched_title: string | null;
  matched_state: string | null;
  score: number;
  reasons: string[];
  /** e.g. "same victim 'Inga Gehricke' + same place 'Stendal'". */
  reason: string;
}

export interface CreateCasePayload {
  canonical_title: string;
  language?: string;
  summary?: string;
  resolution_status?: ResolutionStatus;
  aliases?: string[];
  people?: string[];
  location?: string | null;
  incident_date?: string | null;
  /** Create even though the duplicate checker found the same case. */
  force?: boolean;
}

export interface CreatedCase extends Partial<ResolutionFields> {
  id: number;
  canonical_title: string;
  slug: string;
  /** Investigate: the suggestion had already become this case. */
  existing?: boolean;
}

// ---------------------------------------------------------------------------
// Case lifecycle — app/lifecycle (status history, monitor, films, follow-ups)
// ---------------------------------------------------------------------------

/** A source behind a status decision. */
export interface StatusSource {
  url: string;
  title?: string | null;
}

/** Who changed a status. */
export type StatusChanger = "discovery" | "verifier" | "monitor" | "research" | "user";

export interface StatusHistoryEntry {
  id: number;
  case_id: number;
  /** null for the very first status of a case. */
  previous_status: ResolutionStatus | null;
  new_status: ResolutionStatus;
  confidence: number | null;
  reason: string | null;
  sources: StatusSource[];
  changed_by: StatusChanger | string;
  status_check_id: number | null;
  created_at: string;
}

/** GET/PUT /api/cases/{id}/status */
export interface CaseResolution extends ResolutionFields {
  statuses: ResolutionStatus[];
  history: StatusHistoryEntry[];
}

export interface SetStatusPayload {
  status: ResolutionStatus;
  reason: string;
  sources?: string[];
  summary?: string | null;
}

export interface MonitorSignal {
  /** arrest, suspect_identified, conviction … */
  signal: string;
  term: string;
  url: string | null;
  title: string | null;
  snippet: string;
  published_at: string | null;
}

export type StatusCheckOutcome =
  | "no_signal"
  | "signal"
  | "confirmed_change"
  | "not_confirmed"
  | "unchanged"
  | "error";

/** One monitor check of one case (`check_dict`). */
export interface StatusCheck {
  id: number;
  case_id: number;
  monitor_run_id: number | null;
  /** fast: searches + signal words only · deep: pages fetched + the verifier. */
  stage: "fast" | "deep";
  outcome: StatusCheckOutcome | string;
  previous_status: ResolutionStatus | null;
  current_status: ResolutionStatus | null;
  confidence: number | null;
  queries: { query: string; language?: string; time_range?: string }[];
  signals: MonitorSignal[];
  sources: StatusSource[];
  new_facts: ({ fact?: string; url?: string } | string)[];
  reason: string | null;
  search_calls: number;
  fetch_calls: number;
  llm_calls: number;
  created_at: string;
}

export interface MonitorRun {
  id: number;
  trigger: "scheduled" | "manual" | string;
  status: "running" | "completed" | "failed" | string;
  started_at: string;
  finished_at: string | null;
  cases_checked: number;
  deep_checks: number;
  status_changes: number;
  follow_ups_created: number;
  search_calls: number;
  fetch_calls: number;
  llm_calls: number;
  error: string | null;
}

/** GET /api/monitor */
export interface MonitorStatus {
  enabled: boolean;
  running_in_process: boolean;
  interval_hours: number;
  last_run_at: string | null;
  next_run_at: string | null;
  /** UNSOLVED / STATUS_UNDER_REVIEW cases the monitor checks. */
  watched_cases: number;
  runs: MonitorRun[];
}

export type ProductionType = "original" | "follow_up";
export type FilmState = "rendered" | "published" | "archived";

/** `video_dict` of app/lifecycle/videos.py — one film in one language. */
export interface Film {
  id: number;
  case_id: number;
  production_script_id: number | null;
  job_id: number | null;
  language: string;
  mode: DocumentaryMode;
  production_type: ProductionType;
  /** Follow-ups: the earlier video this one updates. */
  original_video_id: number | null;
  episode_number: number | null;
  title: string | null;
  youtube_title: string | null;
  youtube_description: string | null;
  youtube_tags: string[];
  status_at_production: ResolutionStatus;
  status_at_publication: ResolutionStatus | null;
  opening_strategy: string | null;
  duration_seconds: number | null;
  state: FilmState;
  published_at: string | null;
  youtube_url: string | null;
  metadata: Record<string, unknown>;
  created_at: string;
  /** Relative API path — prefix with API_BASE. */
  video_url: string | null;
  /** Owner decision 2026-10-22: null = no linked script to read this from; true/false once known.
   * false shows as "Draft, no avatar" (case page, run page) — publishing is blocked until true. */
  avatar_used: boolean | null;
}

export interface VideoCostRun extends AgentRun {
  scope: "direct" | "shared";
}

export interface VideoCostDetail {
  video: Film & { case_title: string | null };
  job: {
    id: number;
    status: string;
    mode: string;
    created_at: string;
    completed_at: string | null;
    languages: string[];
  } | null;
  summary: {
    direct: {
      run_count: number;
      priced_run_count: number;
      missing_cost_runs: number;
      cost_usd: number | null;
      input_tokens: number;
      output_tokens: number;
      total_tokens: number;
    };
    shared: {
      run_count: number;
      priced_run_count: number;
      missing_cost_runs: number;
      cost_usd: number | null;
      input_tokens: number;
      output_tokens: number;
      total_tokens: number;
    };
    shared_allocation_usd: number | null;
    fully_loaded_cost_usd: number | null;
    output_count: number;
    attribution: "documentary_job" | "unavailable" | string;
  };
  outputs: VideoCostSummaryRow[];
  runs: VideoCostRun[];
}

/** GET /api/films */
export interface FilmListItem extends Film {
  case_title: string;
  case_status: ResolutionStatus;
}

export interface ApprovalBundleItem {
  id: number;
  item_type: "film" | "short";
  item_id: number;
  label: string;
  content_hash: string;
  approved_hash: string | null;
  status: "pending" | "approved" | "excluded" | "needs_review";
  reviewed_at: string | null;
}

export interface ApprovalBundle {
  id: number;
  case_id: number;
  language: string;
  status: "draft" | "approved";
  visibility: "private" | "draft";
  account_connected: boolean;
  bundle_hash: string | null;
  approved_at: string | null;
  upload_status: string;
  upload_id: string | null;
  upload_error: string | null;
  uploaded_at: string | null;
  release_now: boolean;
  items: ApprovalBundleItem[];
}

export interface PublishFilmPayload {
  episode_number?: number | null;
  youtube_url?: string | null;
  published_at?: string | null;
}

export interface ArchiveCase extends ResolutionFields {
  id: number;
  title: string;
  status: CaseStatus;
  location: string | null;
  films: Film[];
}

export type ArchiveFilter = "ALL" | ResolutionStatus;

/** GET /api/archive — `counts` are of the cases in this response. */
export interface ArchiveResponse {
  filter: ArchiveFilter;
  counts: Record<ResolutionStatus, number>;
  cases: ArchiveCase[];
}

export type FollowUpState = "pending" | "approved" | "dismissed" | "in_production" | "produced";

/** A covered UNSOLVED case that is now SOLVED (`followups.candidate_dict`). */
export interface FollowUpCandidate {
  id: number;
  case_id: number;
  case_title: string | null;
  state: FollowUpState;
  previous_status: ResolutionStatus;
  new_status: ResolutionStatus;
  development: string | null;
  confidence: number | null;
  sources: StatusSource[];
  original_video: Film | null;
  status_check: { id: number; reason: string | null; created_at: string } | null;
  /** "Do you want to create an update video?" — asked by the API. */
  question: string;
  follow_up_job_id: number | null;
  follow_up_video_id: number | null;
  decided_at: string | null;
  created_at: string;
}

export interface ApproveFollowUpPayload {
  mode: DocumentaryMode;
  languages?: string[] | null;
  render_profile?: RenderProfile;
  pilot_seconds?: number | null;
}

/** One appearance of a picture in a production (MediaUsage). */
export interface AuditPicture {
  start: number | null;
  seconds: number | null;
  kind: string | null;
  tier: number | null;
  asset: string | number | null;
  title: string | null;
  sentence: string | null;
  reason: string | null;
  appearance: number;
  repeat_justified: boolean | null;
  repeat_reason: string | null;
}

/** One music cue or chosen silence (MusicUsage). */
export interface AuditMusicCue {
  start: number | null;
  end: number | null;
  purpose: string | null;
  mood: string | null;
  track: string | null;
  why: string | null;
  selection_reason: string | null;
}

/** A production-time visual search (visuals/gaps.py audit). */
export interface AuditSearchRequest {
  beat_id: string;
  from_sentence?: number | null;
  sentence?: string | null;
  entity?: string | null;
  entity_name?: string | null;
  why?: string | null;
  source?: string | null;
  queries: string[];
  assets_found: string[];
  used: boolean;
}

export interface AuditProduction {
  production_script_id: number;
  language: string;
  mode: DocumentaryMode;
  case_status: ResolutionStatus | null;
  production_type: ProductionType | null;
  opening_strategy: string | null;
  pictures: AuditPicture[];
  maps: { start: number | null; reason: string | null; sentence: string | null }[];
  music: AuditMusicCue[];
  search_requests: AuditSearchRequest[];
}

/** GET /api/cases/{id}/audit — why the system decided what it decided. */
export interface CaseAudit {
  case: { id: number; title: string; origin: CaseOrigin | null } & ResolutionFields;
  /** Suggestions that became this case, and duplicates that point to it. */
  suggestions: SuggestionRecord[];
  status_history: StatusHistoryEntry[];
  status_checks: StatusCheck[];
  productions: AuditProduction[];
  films: Film[];
  follow_ups: FollowUpCandidate[];
}

export interface SettingsStatus {
  generation: {
    provider: string;
    base_url?: string;
    configured: boolean;
    models: Record<string, string>;
    routing: Record<string, string>;
    fallbacks: Record<string, string[]>;
  };
  research?: {
    provider: string;
    models: Record<string, string>;
    routing: Record<string, string>;
  };
  search: { provider: string; configured: boolean };
  youtube: { configured: boolean };
  research_provider: { provider: string; configured: boolean };
  multilingual?: {
    production_languages: string[];
    optional_production_languages: string[];
    available_languages: Record<string, string>;
  };
  database: { connected: boolean; url: string };
}

export interface ResearchProviderStatus {
  provider: string;
  configured: boolean;
  reachable: boolean;
}

// TrueCrime Search Engine — first-party search/fetch/index infrastructure.
export interface SearchEngineStatus {
  provider: string;
  engine: string;
  configured: boolean;
  reachable: boolean;
  status: string;
  search_backend?: {
    backend?: string;
    healthy?: boolean;
    status_code?: number;
    base_url?: string;
    reason?: string;
  };
  fetcher?: { configured?: boolean };
  embedding?: {
    configured?: boolean;
    model?: string | null;
    cache_hits?: number;
  };
  llm?: { provider?: string; configured?: boolean };
  warning?: PolicyWarning;
}

// APIMaster — generation/analysis scope only.
export interface ApimasterStatus {
  provider: string;
  configured: boolean;
  reachable: boolean;
  authorized: boolean | null;
  status: string;
  detail?: string;
  models_available: string[];
  models_missing: string[];
  models: Record<string, string>;
  routing: Record<string, string>;
  fallbacks: Record<string, string[]>;
}

export type JobStatus = "queued" | "running" | "completed" | "failed";

export interface ResearchJob {
  id: number;
  case_id: number | null;
  provider: string;
  external_job_id: string | null;
  job_type: "discovery" | "research";
  status: JobStatus;
  current_stage: string | null;
  profile: string | null;
  model: string | null;
  search_calls: number | null;
  fetch_calls: number | null;
  input_tokens: number | null;
  output_tokens: number | null;
  total_tokens: number | null;
  model_cost_usd: number | null;
  search_cost_usd: number | null;
  fetch_cost_usd: number | null;
  total_cost_usd: number | null;
  /** Server-side conversion (config/parameters/policies.json's budget.usd_to_eur) — never recompute this rate in the UI. */
  total_cost_eur: number | null;
  sources_discovered: number | null;
  sources_accepted: number | null;
  sources_rejected: number | null;
  languages_completed: string[] | null;
  error_code: string | null;
  duration_ms: number | null;
  result_summary: string | null;
  error: string | null;
  result?: {
    candidates?: DiscoveryCandidate[];
    /** Not suggested: duplicates and filtered (unsolved) candidates, with reasons. */
    rejected?: DiscoveryCandidate[];
    selection_stats?: SelectionStats;
    skipped_duplicates?: number;
    no_candidates_reason?: string;
    sources_added?: number;
    language_stats?: Record<string, LanguageRunStats>;
    stop_reason?: string;
    [key: string]: unknown;
  } | null;
  /** D2: deterministic, never a model call — built from the stored criteria. */
  generated_name?: string;
  /** D2: the user's override of generated_name, or null. */
  display_name?: string | null;
  /** D2: display_name if set, else generated_name. */
  name?: string;
  created_at: string;
  started_at: string | null;
  completed_at: string | null;
}

/** D3: the furthest state across every language for one discovered case. */
export type DiscoveredCaseStatus =
  "free" | "created_not_published" | "created_published" | "archived";

export interface SearchCounts {
  total: number;
  free: number;
  created_not_published: number;
  created_published: number;
  archived: number;
  /** Cases the Search found again that were suggested before (any state) or already are a case. */
  known_earlier: number;
}

/** D2: one row of GET /api/discovery/searches — a discovery run as a Search. */
export interface Search extends ResearchJob {
  name: string;
  generated_name: string;
  counts: SearchCounts;
}

export interface LanguageRunStats {
  queries?: number;
  search_calls?: number;
  fetch_calls?: number;
  sources_found?: number;
  sources_accepted?: number;
  unique_sources?: number;
  full_text?: number;
  partial_text?: number;
  summary_only?: number;
  metadata_only?: number;
  rejected?: number;
  cost_usd?: number;
  stop_reason?: string;
}

export interface ResearchResultItem {
  id: number;
  url: string;
  final_url: string | null;
  title: string | null;
  rank: number | null;
  model: string | null;
  result_language: string | null;
  relevance_score: number | null;
  credibility_score: number | null;
  novelty_score: number | null;
  fetch_status: string | null;
  accepted: boolean;
  rejection_reason: string | null;
  source_ids: number[];
}

export interface ResearchQueryItem {
  id: number;
  language: string;
  query: string;
  purpose: string | null;
  priority: string | null;
  round: number;
  created_at: string;
  results: ResearchResultItem[];
}

export interface DiscoveredByQuery {
  query: string;
  language: string;
  purpose: string | null;
  round: number;
  link_type: string;
}

export interface SourceDetail extends Source {
  discovered_by: DiscoveredByQuery[];
}

export interface JobStartResponse {
  job_id: number | null;
  status: JobStatus;
  result?: Record<string, unknown>;
}

export type BackgroundJobStatus = "queued" | "running" | "done" | "failed";

export interface BackgroundJob {
  id: number;
  case_id: number | null;
  kind: string;
  status: BackgroundJobStatus;
  result: Record<string, unknown>;
  error: string | null;
  timeout_seconds: number;
  attempts: number;
  created_at: string;
  started_at: string | null;
  updated_at: string;
  completed_at: string | null;
}

export interface ResearchLanguageStats {
  name: string;
  research_only: boolean;
  enabled: boolean;
  searched: boolean;
  queries: string[];
  sources: number;
  full_text_sources: number;
  metadata_only: number;
  summary_only: number;
  partial_text: number;
  full_text: number;
  unavailable: number;
  chunks: number;
  source_families: number;
  evidence_items: number;
  unique_evidence: number;
  queries_run?: number | null;
  search_calls?: number | null;
  fetch_calls?: number | null;
  sources_found?: number | null;
  sources_accepted?: number | null;
  rejected?: number | null;
  cost_usd?: number | null;
  stop_reason?: string | null;
}

export interface ResearchLanguages {
  production_languages: string[];
  languages: Record<string, ResearchLanguageStats>;
  total_sources: number;
}

export interface NarrativeCapacity {
  requested_minutes: number;
  estimated_supported_minutes: number;
  minimum_required_minutes: number;
  confidence?: number;
  depth?: Record<string, number>;
  weak_areas?: string[];
  status: "ready" | "insufficient_for_requested_length";
}

export interface SourceReadiness {
  status: string; // ready | insufficient
  reasons: string[];
  source_depth_minutes: number;
  required_source_minutes: number;
  retrieved_sources: number;
  independent_source_families: number;
  by_status: Record<string, number>;
}

export interface EvidenceReadiness {
  status: string; // ready | incomplete | blocked_provider | failed
  detail?: string | null;
  extraction_failed: boolean;
  evidence_items: number;
  facts: number;
  contradictions: number;
  timeline_events: number;
  human_details: number;
  scene_details: number;
  quotes: number;
  facts_with_strength: number;
  facts_with_provenance_text: number;
  retrieved_sources: number;
}

export interface MasterReadiness {
  status: string; // ready | insufficient_research | incomplete_evidence
  // | provider_blocked | failed
  reason?: string | null;
}

export interface ResearchDepth {
  sources: number;
  by_status: Record<string, number>;
  independent_source_families: number;
  chunks: number;
  capacity: NarrativeCapacity;
  gap_plan: { type: string; priority: string; reason: string }[];
  source_readiness?: SourceReadiness;
  evidence_readiness?: EvidenceReadiness;
  master_readiness?: MasterReadiness;
}

export interface SourceChunk {
  id: number;
  chunk_index: number;
  text: string;
  token_count: number;
  section_title: string | null;
  page_or_location: string | null;
  language: string;
}

export interface CorpusHit {
  chunk_id: number;
  source_id: number;
  source_title: string;
  source_url: string | null;
  language: string | null;
  text: string;
  location: string | null;
  score: number;
  bm25_score: number;
  dense_score: number;
}

export interface CorpusSearchResponse {
  query: string;
  language: string | null;
  case_id: number;
  chunks_indexed: number;
  dense_enabled: boolean;
  hits: CorpusHit[];
}

export interface DbOverviewSection<T> {
  count: number;
  items: T[];
}

export interface DbOverview {
  cases: DbOverviewSection<{ id: number; title: string; status: string; created_at: string }>;
  sources: DbOverviewSection<{
    id: number;
    case_id: number;
    title: string;
    source_type: string;
    publisher: string | null;
    created_at: string;
  }>;
  facts: DbOverviewSection<{
    id: number;
    case_id: number;
    claim: string;
    category: string;
    confidence: number;
  }>;
  contradictions: DbOverviewSection<{
    id: number;
    case_id: number;
    topic: string;
    severity: string;
  }>;
  stories: DbOverviewSection<{
    id: number;
    case_id: number;
    version: number;
    engagement_score: number;
    created_at: string;
  }>;
  discovery_history: DbOverviewSection<{
    id: number;
    title: string;
    selected: boolean;
    rejected: boolean;
    created_at: string;
  }>;
  agent_runs: { count: number };
}

// ---------------------------------------------------------------------------
// Documentary production — mirrors app/documentary/api.py serializers.
// ---------------------------------------------------------------------------

export type DocumentaryMode = "pilot" | "full" | "plan";
export type RenderProfile = "preview" | "publish";
export type DocumentaryJobStatus =
  | "queued"
  | "running"
  | "cancelling"
  | "completed"
  /** Finished, but a required part was omitted and recorded in result.warnings. */
  | "completed_warnings"
  /** Finished, but at least one language failed (see `result.errors`). */
  | "partial"
  | "failed"
  | "cancelled"
  /** The app restarted while the job ran: saved stages are kept, Resume continues. */
  | "interrupted"
  /** Held by the case control: waits in queue until the case is resumed. */
  | "paused";
/** "blocked": never ran because its language failed earlier.
 * "degraded": finished without part of its work (reason in detail.degraded). */
export type DocumentaryStageStatus =
  | "pending"
  | "running"
  | "done"
  | "skipped"
  | "failed"
  | "blocked"
  | "degraded";

export interface DocumentaryStageError {
  at: string;
  attempt: number | null;
  type: string;
  message: string;
}

export interface FilmMinutesRange {
  min: number;
  max: number;
}

export interface VoiceStyleSettings {
  stability: number;
  similarity_boost: number;
  style: number;
  use_speaker_boost: boolean;
  speed: number;
}

/** Shared limits of what runs at the same time (config: concurrency). */
export interface ConcurrencyLimits {
  llm: number;
  vision: number;
  elevenlabs_tts: number;
  elevenlabs_sound: number;
  asr: number;
  render: number;
  downloads: number;
  /** Documentaries running at the same time; more wait in "queued". */
  jobs: number;
  /** Language branches of one documentary running at the same time. */
  languages: number;
}

/** GET /api/documentary/settings — never carries provider secrets. */
export interface DocumentarySettings {
  languages: string[];
  film_minutes: FilmMinutesRange;
  pilot_seconds: number;
  voices: Record<
    string,
    { voice_id: string | null; model_id: string; language_code: string | null; audio_tags: boolean }
  >;
  voice_performance: {
    enabled: boolean;
    /** Allowed audio tags per arc level "0".."3". */
    level_tags: Record<string, string[]>;
    /** Voice style per arc level. */
    level_styles: Record<string, string>;
  };
  concurrency: ConcurrencyLimits;
  styles: Record<string, VoiceStyleSettings>;
  render: {
    profile: string;
    width: number;
    height: number;
    fps: number;
    crf: number;
    preset: string;
    burn_subtitles: boolean;
    subtitle_max_chars: number;
    subtitle_max_seconds: number;
    show_credits: boolean;
  };
  rights_profiles: Record<string, string[]>;
  dynamic_eq: DynamicEQSettings;
  channels?: Record<string, { name: string; studio_dir?: string | null; studio_profile?: string | null }>;
  /** Avatar videos cost provider credits: generated only when enabled in config. */
  avatar_generation?: { enabled: boolean; output_format: string };
}

export interface DocumentaryStage {
  /** e.g. "blueprint", "spoken:fa", "render:en" */
  name: string;
  status: DocumentaryStageStatus;
  /** Stage result (object) or the failure message (string). */
  detail: unknown;
  /** How often the stage was started (resumes and retries included). */
  attempts?: number;
  started_at?: string;
  finished_at?: string;
  /** The last failures (newest last); kept when a later attempt succeeds. */
  errors?: DocumentaryStageError[];
}

export type StageControlAction = "continue" | "redo_with_prompt" | "edit" | "run_automatically";

export interface StageControlArtifact {
  id: number;
  type: string;
  language: string | null;
  status: string;
}

export interface StageControlState {
  case_id: number;
  job_id: number;
  stage: string;
  status: string;
  available_actions: StageControlAction[];
  blocked_actions: Record<StageControlAction, string | null>;
  pending_user_edit: boolean;
  automatic: boolean;
  artifacts: StageControlArtifact[];
}

export interface StageControlPreviewItem {
  id: number | string;
  type: string;
  language: string | null;
  stage: string | null;
  /** The backend may flag conservative/unproven scope members. */
  may_change?: boolean;
  /** The edited stage/root artifact is always included in the requested change. */
  will_change?: boolean;
  estimated_cost_eur?: number;
}

export interface StageControlPreview {
  case_id: number;
  job_id: number;
  stage: string;
  action: StageControlAction;
  prompt: string | null;
  edit: Record<string, unknown>;
  artifact_ids: number[];
  stage_names: string[];
  languages: string[];
  estimated_scope: StageControlPreviewItem[];
  estimated_provider_calls: {
    total: number;
    by_stage: Record<string, number>;
    cost_eur_by_stage?: Record<string, number>;
    total_cost_eur?: number;
  };
  bound_hashes: Record<string, { input_hash: string | null; output_hash: string | null }>;
  preview_id: number;
}

export interface StageControlApplyResult {
  preview_id: number;
  job_id: number;
  status: string;
  previewed_artifact_ids: number[];
  executed_artifact_ids: number[];
  executed_stage_names?: string[];
  changed_outside_scope: number[];
  error?: string;
}

export interface StageControlOperationResult {
  preview_id: number;
  case_id: number;
  status: string;
  preview: StageControlPreview;
  result: StageControlApplyResult;
}

export interface StageControlAuditEvent {
  id: number;
  created_at: string;
  stage: string | null;
  language: string | null;
  rule_id: string;
  decision: string;
  reason: string;
  context: Record<string, unknown>;
}

export type CaseControlAction =
  | "naming_approve"
  | "thumbnail_approve"
  | "thumbnail_reject";

export interface CaseControlPreview {
  case_id: number;
  action: CaseControlAction;
  target_id: number;
  scope: { id: string; type: string; language: string; may_change: boolean }[];
  estimated_provider_calls: { total: number; by_stage: Record<string, number> };
  bound_hashes: Record<string, string>;
  preview_id: number;
}

export interface CaseControlApplyResult {
  preview_id: number;
  case_id: number;
  status: string;
  previewed_scope: CaseControlPreview["scope"];
  executed_scope: CaseControlPreview["scope"];
  changed_outside_scope: string[];
}

export interface DocumentaryJob {
  id: number;
  case_id: number;
  /** The language's final version the job starts from; null until a from-zero job has written it. */
  final_version_id: number | null;
  mode: DocumentaryMode;
  languages: string[];
  pilot_seconds: number | null;
  render_profile: RenderProfile;
  /** Re-run visual research, verification and shot direction. */
  refresh_visuals: boolean;
  /** Researches the case and runs the language pipeline first. */
  from_zero: boolean;
  /** Film length the final text is written for (from-zero jobs). */
  target_minutes: number | null;
  batch_id: string | null;
  /** "follow_up": an update video about a case covered before (approved follow-up). */
  production_type: ProductionType;
  follow_up_id: number | null;
  status: DocumentaryJobStatus;
  /** Running stage names, comma-separated (stages run in parallel); may be truncated. */
  stage: string | null;
  /** 0–1: share of stages done or skipped. */
  progress: number;
  stages: DocumentaryStage[];
  /** `errors`: failure per language of a "partial" job; `renders`: the film per language. */
  result: {
    /** Current provider call, present only while a stage is actively calling. */
    call_progress?: {
      active: boolean;
      stage: string;
      call_number: number;
      provider: string;
      role?: string | null;
      started_at: string;
      elapsed_seconds: number;
      stage_budget_seconds?: number | null;
    };
    errors?: Record<string, string>;
    /** Stages that finished without part of their work, with the reason. */
    degraded?: Record<string, string>;
    warnings?: DocumentaryWarning[];
    renders?: Record<string, JobRender>;
    cost_report?: CostReport;
    [key: string]: unknown;
  };
  error: string | null;
  next_action?: string | null;
  resume_allowed?: boolean;
  resume_disabled_reason?: string | null;
  created_at: string;
  updated_at: string | null;
  completed_at: string | null;
}

export interface CostReport {
  rows: Array<{
    stage: string;
    estimated_eur: number;
    actual_eur: number | null;
    difference_percent: number | null;
    estimated: boolean;
    estimated_reason?: string | null;
    status: string;
    reason: string | null;
  }>;
  totals: { estimated_eur: number; actual_eur: number };
  pricing_last_verified?: string;
}

export interface DocumentaryWarning {
  policy: string;
  decision: string;
  rule_id: string;
  severity: "info" | "warning" | "error" | string;
  recoverable: boolean;
  actions: string[];
  context: Record<string, unknown>;
  code?: string;
  message?: string;
  stage: string;
  reason: string;
  language?: string;
}

export interface PolicyWarning {
  policy?: string;
  decision?: string;
  rule_id?: string;
  severity: "info" | "warning" | "error" | string;
  recoverable: boolean;
  actions: string[];
  context: Record<string, unknown>;
  code: string;
  message: string;
}

/** A language's render in a job result: the MP4 and the Video record made from it. */
export interface JobRender {
  production_script_id: number;
  video_id?: number;
  youtube_title?: string | null;
  [key: string]: unknown;
}

/** GET /api/documentary/jobs — jobs of every case. */
export interface DocumentaryJobListItem extends DocumentaryJob {
  case_title: string | null;
}

/** Options shared by a single job and a batch. */
export interface DocumentaryRunOptions {
  languages: string[];
  mode: DocumentaryMode;
  pilot_seconds: number | null;
  render_profile: RenderProfile;
  refresh_visuals: boolean;
}

/** One documentary of ONE language, from that language's approved final version. */
export interface DocumentaryJobRequest extends Omit<DocumentaryRunOptions, "languages"> {
  language: string;
  final_version_id: number | null;
  from_zero: boolean;
  /** Film length in minutes when starting from zero. */
  target_minutes: number | null;
}

export interface DocumentaryBatchItem {
  case_id: number;
  from_zero: boolean;
  target_minutes: number | null;
}

export interface DocumentaryBatchRequest extends DocumentaryRunOptions {
  items: DocumentaryBatchItem[];
}

export interface DocumentaryBatchStart {
  batch_id: string;
  jobs: DocumentaryJob[];
  rejected: { case_id: number; reason: string }[];
  max_parallel_jobs: number;
}

export interface DocumentaryBatch {
  batch_id: string;
  jobs: DocumentaryJob[];
  /** 0–1: mean progress of the batch's jobs. */
  progress: number;
  statuses: Record<string, number>;
}

/** GET /api/documentary/scheduler — what runs now and what waits. */
export interface DocumentaryScheduler {
  max_parallel_jobs: number;
  running: DocumentaryJob[];
  queued: DocumentaryJob[];
  limits: Record<string, { active: number; limit: number }>;
}

export type Level = "low" | "medium" | "high";

export interface ValidationIssue {
  code: string;
  [key: string]: unknown;
}

export interface BlueprintBeat {
  id: string;
  act_id: string;
  paragraphs: [number, number];
  summary: string;
  human_focus: string | null;
  purpose: string;
  emotional_load: Level;
  information_density: Level;
  mystery_intensity: Level;
  attention: string;
  visual_intent: string;
  audio_intent: string;
  pause_after: string;
  music_intent: string;
  words: number;
  reveals: string[];
  relies_on: string[];
  opens: string[];
  answers: string[];
  unresolved: string[];
  viewer_knows?: string[];
  open_questions?: string[];
}

export interface BlueprintQuestion {
  id: string;
  question: string;
  kind: "mystery" | "human" | "investigation";
  opened_in: string | null;
  resolved_in: string | null;
  status: "answered" | "unresolved" | "open" | "never_opened";
}

export interface BlueprintRecord {
  id: number;
  case_id: number;
  story_version_id: number;
  version: number;
  status: "valid" | "needs_review" | "invalid";
  evidence_fingerprint: string | null;
  generation_model: string | null;
  created_at: string;
  blueprint: {
    central_question?: string;
    editorial_thesis?: string;
    human_thread?: string;
    arcs?: Record<string, string>;
    questions?: BlueprintQuestion[];
    beats?: BlueprintBeat[];
  };
  validation: {
    status?: string;
    errors?: ValidationIssue[];
    warnings?: ValidationIssue[];
    unanswered_questions?: string[];
  };
}

export interface AudioPlanBeat {
  beat_id: string;
  purpose: string | null;
  paragraph_breath: string;
  bed: string;
  bed_level: string;
  after: { type: string; seconds: number | null; mood: string | null };
  why: string;
}

export interface AudioPlanRecord {
  id: number;
  case_id: number;
  blueprint_id: number;
  version: number;
  status: string;
  generation_model: string | null;
  created_at: string;
  plan: { notes?: string; beats?: AudioPlanBeat[] };
  validation: {
    status?: string;
    estimated_runtime_seconds?: number;
    music_only_seconds?: number;
    music_only_share?: number;
    music_moments?: number;
    bed_switches?: number;
  };
}

export interface CritiqueIssue {
  check: string;
  severity: "low" | "medium" | "high";
  why: string;
  shot?: number;
  time?: string;
  fix?: string;
}

export interface DeterministicReport {
  issues: CritiqueIssue[];
  changes_per_minute: number;
  music_only_share: number;
  high: number;
}

export interface CriticProblem {
  time?: string;
  shot?: number;
  beat_id?: string;
  severity?: string;
  why?: string;
  fix?: string;
  fix_detail?: string;
}

export interface CriticReport {
  score: number | null;
  summary: string | null;
  problems: CriticProblem[];
  model: string | null;
}

export interface AppliedFix {
  shot: number;
  fix: string;
  to?: string;
}

export interface CritiqueReport {
  deterministic: DeterministicReport;
  critics: Record<string, CriticReport>;
  fixes: AppliedFix[];
  after_fixes?: DeterministicReport;
  score: number | null;
}

export interface RenderInfo {
  path: string;
  srt: string;
  duration: number;
  width: number;
  height: number;
  fps: number;
  frames: number;
  shots: number;
}

export interface ScriptShot {
  index: number;
  beat_id: string;
  start: number;
  end: number;
  command: string;
  kind?: string;
  motion: string;
  speed?: number;
  transition_in: string;
  asset_id?: string | null;
  type?: string;
  role?: string;
  rights?: string;
  credit?: string | null;
  subject_type?: string | null;
  reframe?: boolean;
  /** Chapter / film-title card. */
  card?: { label?: string; title?: string | null };
  /** Running case timeline card (only dates the viewer already knows). */
  timeline?: {
    event: string;
    date: string;
    label?: string | null;
    events: { id: string; x: number; year?: string | null; current: boolean }[];
    from_x: number;
    to_x: number;
  };
}

/** Chapter titles, film title and timeline labels of one blueprint,
 * in every language, each approved by the chapter auditor. */
export interface ChapterPlanRecord {
  id: number;
  version: number;
  status: "approved" | "partial" | "no_texts";
  blueprint_id: number;
  languages: string[];
  plan: {
    languages: string[];
    cold_open: boolean;
    film_title: Record<string, string>;
    chapters: {
      act_id: string;
      number: number;
      first_beat: string;
      last_beat: string;
      title: Record<string, string>;
    }[];
    events: {
      id: string;
      date: string;
      claim: string;
      first_beat: string;
      label: Record<string, string>;
    }[];
  };
  audit: {
    rounds: { round: number; items: { key: string; approved: string[]; rejected: string[]; reason: string | null }[] }[];
    left_out: { key: string; languages: string[]; reason: string | null }[];
    error: string | null;
    max_redos: number;
  };
  created_at: string;
}

export interface ScriptOverlay {
  kind: string;
  text: string;
  start: number;
  end: number;
}

export interface ScriptMusic {
  role: string;
  cue_id: string | null;
  mood: string | null;
  start: number;
  duration: number;
  level_db: number | null;
  /** Library track (several variants per kind and mood). */
  track_code?: string | null;
  /** The audio director's reason for music (or silence) here. */
  why?: string | null;
  /** Why this track: unused in recent films, the film's theme … */
  selection_reason?: string | null;
}

export interface ScriptSilence {
  start: number;
  duration: number;
  kind: string | null;
}

/** Render-ready timeline of one language (app/documentary/production/script.py). */
export interface ProductionScriptData {
  language?: string;
  /** The case's resolution status when the script was composed (UNSOLVED films carry a status card). */
  case_status?: ResolutionStatus | null;
  production_type?: ProductionType;
  /** How the film opens (critical_moment, victim_introduction, previous_coverage …). */
  opening_strategy?: string | null;
  duration?: number;
  width?: number;
  height?: number;
  fps?: number;
  beats?: { beat_id: string; start: number; end: number }[];
  voice?: { block_id: string; start: number; end: number }[];
  silences?: ScriptSilence[];
  shots?: ScriptShot[];
  overlays?: ScriptOverlay[];
  music?: ScriptMusic[];
  subtitles?: { start: number; end: number; text: string }[];
  credits?: string[];
}

export interface VisualAuditReport {
  status: string;
  audited: number;
  approved: number;
  max_redos: number;
  replaced: { at: number; from: string; to: string; why: string[] }[];
  left_out: { at: number; rejected: string[]; why: string[]; done: string; sentences: string[] }[];
  symbolic: string[];
}

/** The cut's coverage report that the film's production stores as its audit (the picture planner's gate before render). */
export interface CoverageAuditReport {
  duration: number;
  covered_seconds: number;
  temporal_coverage: number;
  black_seconds: number;
  longest_black: number;
  long_stills: unknown[];
  unapproved_assets: unknown[];
  weak_sentence_count: number;
  review_ready: boolean;
  blocking: string[];
  publication_blockers: string[];
}

export interface ProductionSummary {
  id: number;
  story_version_id: number;
  language: string;
  version: number;
  mode: DocumentaryMode;
  status: string;
  duration_seconds: number | null;
  critique: CritiqueReport | null;
  /** The picture auditor's report (gate before render). */
  audit?: VisualAuditReport | CoverageAuditReport | null;
  render: RenderInfo | null;
  /** Relative API paths — prefix with API_BASE. */
  video_url: string | null;
  subtitles_url: string | null;
  created_at: string;
}

export interface Production extends ProductionSummary {
  script: ProductionScriptData;
}

export interface VoicePerformanceStats {
  sentences: number;
  directed: number;
  levels: { neutral: number; unease: number; dark: number; climax: number };
  /** Directed sentences carrying at least one audio tag. */
  tagged: number;
  tags: Record<string, number>;
  /** Validator findings by kind. */
  issues: Record<string, number>;
  /** Tags removed to keep each level's tag density. */
  thinned: number;
}

export interface DocumentaryLanguage {
  version_id: number;
  status: string;
  voice_performance: { id: number; status: string; stats: VoicePerformanceStats | null } | null;
  quality_gates: { pass: boolean; failures: string[] } | null;
  storyteller_beats: number | null;
  beats: number | null;
  estimated_film_minutes: number;
  production: ProductionSummary | null;
}

export interface DocumentaryFinal {
  id: number;
  version: number;
  language: string;
  status: string;
  words: number;
  approved_by: string | null;
  approved_at: string | null;
}

export interface DocumentaryOverview {
  finals: DocumentaryFinal[];
  final_version_id: number | null;
  film_minutes: FilmMinutesRange;
  blueprint: BlueprintRecord | null;
  audio_plan: AudioPlanRecord | null;
  languages: Record<string, DocumentaryLanguage | null>;
  visual_plan: {
    id: number;
    status: string;
    version: number;
    validation: Record<string, unknown>;
  } | null;
  jobs: DocumentaryJob[];
  /** Visual assets of the case by verification status. */
  visual_counts: Record<string, number>;
  research_preflight?: {
    needs_details: boolean;
    warning: string | null;
    queries: string[];
  };
}

export type AssetRole = "evidence" | "context" | "illustration";
export type VerificationStatus = "verified" | "needs_review" | "rejected" | "unverified";

export interface StoryPlanBeat {
  id: string;
  title: string | null;
  purpose: string | null;
  key_beats: string[];
  target_words: number | null;
  evidence_ids: string[];
  reveals: string[];
  introduces_people: string[];
  open_loops: string[];
  resolved_loops: string[];
  do_not_reveal: string[];
}

export interface StoryPlan {
  id: number;
  case_id: number;
  version: number;
  language: string;
  target_minutes: number;
  status: "draft" | "approved" | "superseded";
  origin: string;
  instruction: string | null;
  approved_by: string | null;
  approved_at: string | null;
  title: string | null;
  central_question: string | null;
  opening_strategy: string | null;
  beats: StoryPlanBeat[];
  validation: { status: string; errors: { code: string }[]; warnings: { code: string }[] };
}

export interface StoryPlanPreview {
  plan_id: number;
  action: string;
  approval_is_lost: boolean;
  masters_written_from_this_plan: number[];
  director_calls: number;
  token: string;
}

export interface MediaLinkItem {
  id: number;
  kind: string;
  url: string;
  title: string | null;
  description: string | null;
  creator: string | null;
  platform: string | null;
  duration: string | null;
  found_for: string | null;
  status: "new" | "dismissed";
}

export interface MediaCoverage {
  production_id: number;
  language: string;
  duration_seconds: number;
  case_specific_share: number;
  exact_share: number;
  generic_share: number;
  uncovered_share: number;
  seconds_by_category: Record<string, number>;
  per_minute: { minute: number; case_specific_share: number }[];
  per_beat: { beat_id: string; seconds: number; case_specific_share: number }[];
  gaps: { beat_id: string; seconds: number; case_specific_share: number; reason: string }[];
  min_beat_coverage: number;
}

export interface VisualAsset {
  /** Only in the answer of an upload of a photo: what the app found out about the owner's photo. */
  owner_photo?: boolean | { people: string[]; offered_for: number; card: string | null; waiting_for_plan?: boolean };
  /** The keys of the case's persons the owner said the photo shows. */
  owner_people?: string[];
  id: number;
  asset_id: string;
  type: string;
  subject_type: string | null;
  title: string | null;
  description: string | null;
  caption: string | null;
  entities: string[];
  role: AssetRole;
  provider: string;
  source_url: string | null;
  page_url: string | null;
  source_name: string | null;
  found_for: string | null;
  license: string | null;
  credit: string | null;
  rights: string;
  rights_reason: string | null;
  usable_preview: boolean;
  usable_publish: boolean;
  editorial_approved_by: string | null;
  editorial_approved_at: string | null;
  verification: VerificationStatus;
  verification_confidence: number | null;
  verification_detail: Record<string, unknown> | null;
  quality: number | null;
  reveals: string[];
  width: number | null;
  height: number | null;
  date: string | null;
  location: string | null;
  human_override: boolean;
  /** Relative API paths — prefix with API_BASE. */
  image_url: string;
  thumbnail_url: string;
  created_at: string;
  /** Video only: a kept video (source) or one of its pieces. */
  video?: VisualVideoInfo | null;
}

/** A kept video is never shown whole: it is cut by meaning into named,
 * described pieces; each piece is a window [start, end] of it. */
export type VisualVideoInfo =
  | { kind: "source"; pieces: number; segment_error: string | null; duration: number | null }
  | {
      kind: "piece" | "clip";
      parent: string | null;
      window: [number, number] | null;
      cut_by: string | null;
      why_here: string | null;
    };

export interface VisualFilters {
  role?: string;
  rights?: string;
  verification?: string;
  q?: string;
}

export interface VisualUpdate {
  role?: AssetRole;
  rights?: string;
  verification?: VerificationStatus;
}

/** The Main Visual Planner: one candidate picture judged for one requirement (five separate decisions). */
export interface MvpCut {
  status: "clean" | "cropped" | "unusable";
  crop: { x: number; y: number; w: number; h: number } | null;
  marks: { kind: string; what: string }[];
}

export interface MvpCandidate {
  width: number | null;
  height: number | null;
  cut: MvpCut | null;
  /** The persons the owner said an uploaded photo shows, and what the app saw on the picture. */
  photo_people: string[];
  picture_shows: string | null;
  clip_start: number | null;
  clip_end: number | null;
  duration_seconds: number | null;
  id: number;
  requirement: string;
  beat_id: string;
  entity: string | null;
  function: string;
  role_needed: string;
  need: string | null;
  asset_id: number;
  asset_code: string;
  asset_type: string;
  title: string | null;
  source: string | null;
  rights: string;
  owner_note: string | null;
  must_use: boolean;
  draw_priority: number | null;
  cover_photo: boolean;
  thumb_url: string;
  role: string | null;
  status: string;
  provenance: string;
  identity: string;
  rights_decision: string;
  ethics: string;
  scene: string;
  reasons: string[];
  verifiers: { verifier: string; model?: string | null; confidence?: number | null; decision?: string }[];
}

/** One picture as the owner reviews it: judged for several requirements, decided once (all its candidates). */
export interface MvpCandidateGroup extends MvpCandidate {
  rights_blocked: boolean;
  rights_reason: string | null;
  candidate_ids: number[];
  requirements: { requirement: string; beat_id: string; function: string; role_needed: string; need: string | null }[];
}

/** Moments of the film that have no picture, video or graphic after every alternative. */
export type ShortClipPart = "hook" | "context" | "detail" | "reaction" | "cta";

export interface ShortClipView {
  clip_key: string;
  angle: string | null;
  kind: string;
  status: string;
  parts: Record<ShortClipPart, string>;
  voiced: boolean;
  voice_seconds: number | null;
  review: "in_review" | "finished" | null;
  video: { seconds: number | null; bytes: number | null; url: string } | null;
}

export interface ShortClipsOverview {
  languages: { language: string; clips: ShortClipView[] }[];
}

export interface RejectedMediaKind {
  assets: number;
  entries: number;
  bytes: number;
}

export interface RejectedMedia {
  photo: RejectedMediaKind;
  video: RejectedMediaKind;
}

export interface RejectedMediaRemoved {
  removed: number;
  bytes: number;
  dismissed: number;
}

export interface MvpGaps {
  language: string;
  gap_count: number;
  gap_seconds: number;
  gaps: { beat: string; start: number; end: number; said: string }[];
  alternatives: Record<string, number>;
  neighbour_cover: { approved: boolean; covered: { beat: string; start: number; end: number; before: string; after: string; bare_seconds: number }[] };
  beats: { beat_id: string; needs_review: number; rejected: number }[];
}

export interface MvpSearchRound {
  round: number;
  provider: string;
  query: string;
  new_candidates: number;
  cost_eur: number | null;
  error: string | null;
}

export interface MvpRequirement {
  key: string;
  beat_id: string;
  node_key: string | null;
  function: string;
  entity: string | null;
  role_needed: string;
  priority: string;
  status: string;
  rounds_used: number;
  shortage: { rounds_used: number; queries: string[] } | null;
  candidates: number;
  approved: number;
  search_rounds: MvpSearchRound[];
}

export interface MvpPlan {
  visual_plan_id: number;
  reveal_graph_id: number | null;
  requirements: MvpRequirement[];
  candidate_totals: Record<string, number>;
  shortages: number;
}

export interface DetectiveAction {
  action_key: string;
  tool_id: string;
  purpose: string;
  content_bindings: string[];
  reuse_reason: string | null;
}

export interface DetectiveScene {
  scene_key: string;
  scene_order: number;
  mode: string;
  aim: string;
  change_in_understanding: string;
  why_selected: string;
  expected_audience_gain: string;
  covered_unit_keys: string[];
  active_question_keys: string[];
  active_entity_keys: string[];
  alternatives_considered: unknown[];
  stale: boolean;
  stale_reason: string | null;
  actions: DetectiveAction[];
}

export interface DetectivePlan {
  graph_id: number;
  scene_count: number;
  stale_count: number;
  scenes: DetectiveScene[];
  design_reviews: Array<Record<string, unknown>>;
}

export type MvpReviewState =
  | "IMPLEMENTING"
  | "PRODUCING"
  | "VALIDATING"
  | "AWAITING_OWNER_REVIEW"
  | "APPROVED"
  | "REVISION_REQUIRED"
  | "REJECTED";

export interface MvpFilmReview {
  id: number;
  case_id: number;
  language: string;
  state: MvpReviewState;
  production_script_id: number | null;
  render_path: string | null;
  render_sha256: string | null;
  validation: {
    review_ready?: boolean;
    blocking?: string[];
    publication_blockers?: string[];
    coverage?: { temporal_coverage: number; black_seconds: number; weak_sentence_count: number };
    file?: { duration: number; width: number; height: number; fps: number; video_codec: string;
      audio_codec: string; black_seconds: number; integrated_lufs: number | null };
  };
  owner_note: string | null;
  created_at: string;
  decided_at: string | null;
}

export interface VisualUpload {
  file: File;
  title: string;
  caption: string;
  role: AssetRole;
  rights: string;
  /** Keys of the case's persons the photos show (the app cannot name a person from a face). */
  people?: string[];
  /** Video only: second of the file where the kept part starts (max. 10 min are kept). */
  start?: number;
}

/** GET /api/documentary/music — one track of the library with its usage (`track_catalogue`). */
export interface MusicTrack {
  /** The track code (also used in the file URL). */
  id: string;
  track_code: string;
  /** Config cue a variant-1 track was imported from. */
  cue_id: string | null;
  kind: string;
  mood: string;
  variant: number;
  style: string | null;
  seconds: number;
  loop: boolean;
  prompt: string;
  active: boolean;
  characters_paid: number | null;
  generated: boolean;
  /** Relative API path — prefix with API_BASE. */
  url: string;
  /** Placements across all films. */
  usage_count: number;
  films_count: number;
  /** Film keys (one film across its languages), in order of first use. */
  films: string[];
  last_used_at: string | null;
  created_at: string;
}

export interface VoiceManifestBlock {
  block_id: string;
  section_id: string;
  words: number;
  est_seconds: number;
  actual_seconds: number;
  words_per_minute: number | null;
  attempts: number;
  cache_hit: boolean;
  characters_paid: number;
  style: string;
  beat_ids: string[];
  loudness_lufs: number | null;
  loudness_deviation_lu: number | null;
  asr: {
    passed: boolean;
    failures: string[];
    word_error_rate: number;
    heard_text?: string;
  } | null;
  flags: string[];
  /** Text actually sent to the voice (audio tags, added harakat) when it differs. */
  tts_text?: string | null;
}

/** Dynamic-EQ report inside the narration manifest (stats only — the
 * full gain-reduction curve is in dynamics.json via voiceDynamics). */
export interface DynamicEQBandReport {
  name: string;
  kind: "harsh" | "deesser";
  center_hz: number;
  baseline_db?: number;
  threshold_db?: number;
  max_gr_db?: number;
  mean_gr_db?: number;
  active_seconds: number;
  pct_active?: number;
}

export interface DynamicEQReport {
  enabled: boolean;
  applied: boolean;
  active?: "original" | "enhanced";
  cached?: boolean;
  error?: string;
  language?: string;
  active_seconds_reduced?: number;
  bands?: DynamicEQBandReport[];
  deesser?: DynamicEQBandReport | null;
}

/** GET .../voice/dynamics — the full sidecar report with curves+events. */
export interface VoiceDynamics {
  engine: string;
  language: string;
  duration_seconds: number;
  active_seconds_reduced: number;
  bands: (DynamicEQBandReport & {
    events: { start: number; end: number; max_gr_db: number }[];
    curve: { t: number; gr_db: number }[];
  })[];
  deesser:
    | (DynamicEQBandReport & {
        events: { start: number; end: number; max_gr_db: number }[];
        curve: { t: number; gr_db: number }[];
      })
    | null;
}

export interface DynamicEQSettings {
  enabled: boolean;
  strength: number;
  attack_ms: number;
  release_ms: number;
  bands: {
    name: string;
    center_hz: number;
    max_atten_db: number;
    threshold_offset_db: number;
  }[];
  deesser: {
    enabled: boolean;
    strength: number;
    center_hz: number;
    max_atten_db: number;
  };
  languages: string[];
}

export interface EQPreviewResponse {
  mp3_url: string;
  report: {
    cached: boolean;
    preview_seconds: number;
    active_seconds_reduced: number;
    bands: DynamicEQReport["bands"];
    deesser: DynamicEQReport["deesser"];
  };
}

/** GET /api/cases/{id}/stories/{version}/voice — narration manifest. */
export interface VoiceManifest {
  case_id: number;
  story_version_id: number;
  language: string;
  voice_id: string | null;
  model_id: string;
  styles_used: string[];
  provider: string;
  asr: string | null;
  asr_error: string | null;
  blocks_rendered: number;
  blocks_in_plan: number;
  duration_seconds: number;
  estimated_seconds: number;
  characters_paid: number;
  loudness: {
    target_lufs: number;
    before_lufs: number | null;
    after_lufs: number | null;
    after_true_peak_db: number | null;
  };
  flags: string[];
  blocks: VoiceManifestBlock[];
  dynamic_eq?: DynamicEQReport;
  files?: { narration_original_mp3?: string };
  mix?: {
    music_moments: number;
    beds: number;
    music_only_seconds: number;
    loudness_lufs: number | null;
  };
}

/** One sentence: what the narrator says and what people read (subtitles). */
export interface SpeechSentence {
  speech: string;
  display: string | null;
}

/** A sentence of the voice performance. */
export interface PerformanceSentence extends SpeechSentence {
  /** Text sent to the voice: [audio tags] and punctuation for timing. */
  tts: string | null;
  /** Arc level: 0 neutral · 1 unease · 2 dark · 3 climax. */
  level: number;
  directed: boolean;
}

export interface PerformanceBeat {
  beat_id: string;
  arc_level: number;
  arc_peak: number;
  paragraphs: PerformanceSentence[][];
}

/** GET/POST /api/documentary/versions/{id}/voice-performance */
export interface VoicePerformance {
  id: number;
  story_version_id: number;
  language: string;
  version: number;
  status: string;
  model: string | null;
  performance: {
    language: string;
    /** Beat of the story's first incident (everything before it stays neutral). */
    incident_beat: string | null;
    incident_sentence: number | null;
    stats: VoicePerformanceStats;
    beats: PerformanceBeat[];
  };
  validation: {
    arc_log: string[];
    level_log: string[];
    errors: string[];
    examples: { i: number; issue: string; raw: string | null }[];
  };
  created_at: string;
}

/** GET /api/documentary/versions/{id}/speech */
export interface SpeechStructure {
  version_id: number;
  language: string;
  beats: { beat_id: string; paragraphs: SpeechSentence[][] }[];
}

// ---------------------------------------------------------------------------
// Channel studios + host scenes
// ---------------------------------------------------------------------------

export interface StudioZone {
  x: number;
  y: number;
  width: number;
  height: number;
}

export interface StudioAssetView {
  id: string;
  language: string;
  file_name: string;
  camera: number | null;
  shot: string;
  asset_type: string;
  camera_angle: string;
  shot_size: string;
  width: number | null;
  height: number | null;
  aspect_ratio: number | null;
  orientation: string | null;
  approved_for_host: boolean;
  approved_for_avatar: boolean;
  lighting_style: string | null;
  studio_style: string | null;
  notes: string | null;
  safe_zones: {
    host?: StudioZone;
    head?: StudioZone;
    logo?: StudioZone;
    lower_third?: StudioZone;
    host_standing?: StudioZone;
    head_standing?: StudioZone;
  };
  file_present: boolean;
  image_url: string;
}

export interface FramingPreset {
  asset_id: string;
  crop?: StudioZone | null;
  background_blur: number;
  host_height_ratio: number;
  host_center_x: number;
  host_bottom: number;
  camera_safe: StudioZone;
  subtitle_safe: StudioZone;
}

export interface StudioProfile {
  id: string;
  language: string;
  primary_background: string;
  presets: Record<string, FramingPreset>;
  alternate_angles: string[];
  background_mode: string;
  review: { by?: string | null; confirmed?: boolean; confirmed_by?: string };
}

export interface StudioValidation {
  language: string;
  ok: boolean;
  errors: string[];
  warnings: string[];
}

export interface StudioChannel {
  language: string;
  channel_name: string;
  elevenlabs_voice_id: string | null;
  studio_profile_id: string;
  heygen_avatar_env: string;
  heygen_key_env: string;
  profile: StudioProfile | null;
  assets: StudioAssetView[];
  validation: StudioValidation | null;
  upscale: Record<string, number | null>;
}

export interface StudiosResponse {
  channels: StudioChannel[];
  presets: string[];
  background_modes: string[];
}

export interface StudioPatch {
  primary_background?: string;
  presets?: Record<string, string>;
  confirm?: boolean;
}

export interface HostPlanSegment {
  id: string;
  position: "opening" | "mid" | "final";
  beat_id: string | null;
  purpose: string;
  target_seconds: number;
  memory_reference: string | null;
  claims: { text: string; kind: string; evidence_ids: string[] }[];
}

export interface HostPlanRecord {
  id: number;
  version: number;
  status: string;
  persona_sha256: string | null;
  persona_state: "current" | "persona changed" | "unknown persona";
  plan: { segments: HostPlanSegment[]; notes?: string };
  validation: { status: string; errors: { code: string }[]; warnings: { code: string }[]; host_seconds?: number };
}

export interface HostSegmentsRecord {
  id: number;
  language: string;
  status: string;
  persona_sha256: string | null;
  persona_state: "current" | "persona changed" | "unknown persona";
  segments: {
    id: string;
    position: string;
    avatar_dialogue: string;
    estimated_seconds: number;
    quality: { pass: boolean; problems: { check: string; fix?: string }[] };
  }[];
}

export interface DirectionExecution {
  field: string;
  value: string | number | null;
  target: string;
  executed: boolean;
  shown_as: string;
}

// case controls: pause / resume / stop / restore / global emergency stop
export interface CaseControlView {
  case_id: number;
  /** running | pausing | paused | stopped | trashed */
  state: string;
  pausing_step: boolean;
  running_jobs: number[];
  paused_jobs: number[];
  /** configured channel languages — the pause dialog offers per-language holds */
  languages: string[];
  paused_languages: string[];
  trashed_at: string | null;
  purge_after: string | null;
  restorable: boolean;
  cost_eur: number;
  requeued?: number;
  state_before?: string;
}

export interface TrashPreview {
  files: number;
  bytes: number;
  db_rows: number;
  cost_eur: number;
}

export interface CaseControlEvent {
  id: number;
  action: string;
  actor: string;
  stage: string | null;
  reason: string | null;
  state_before: string | null;
  state_after: string | null;
  cost_eur_at_event: number | null;
  created_at: string;
  detail: Record<string, unknown>;
}

export interface GlobalStopState {
  active: boolean;
  at: string | null;
  by: string | null;
  stopped: { queued_jobs?: number; running_jobs?: number; autopilot_runs?: number };
}

export interface CaseTombstone {
  case_id: number;
  name: string;
  slug: string | null;
  who: string;
  total_cost_eur: number | null;
  deleted_at: string;
  restore_until: string | null;
  restored_at: string | null;
  purged_at: string | null;
}

export interface HostAppearanceItem {
  id: number;
  case_id: number;
  host_scene_id: number;
  language: string;
  channel: string;
  position: string | null;
  shots: { camera: string; framing: string; movement: string; start_sec: number; end_sec: number }[];
  outfit_id: string;
  posture: string;
  gestures: string[];
  lighting: string;
  emotion: string;
  persona_sha256: string | null;
  direction_sha256: string;
  created_at: string;
}

export interface HostMemoryItem {
  id: number;
  ref: string;
  case_id: number;
  kind: "opinion" | "reaction" | "correction" | "open_question" | "theme";
  text: string;
  origin: "host_plan" | "editor";
  host_plan_id: number | null;
  active: boolean;
  used_by: { plan_id: number; case_id: number; segment_id: string }[];
}

/** One outfit the host window offers for a language, with the photos of the outfit. */
export interface HostOutfitOption {
  key: string;
  name: string;
  ref: string | null;
  source: "case" | "library";
  status: string;
  selected: boolean;
  photos: { id: number; situation: string; stance: string; status: string; selected: boolean }[];
}

/** The outfit one host scene wears and the ones it can wear instead. */
export interface HostSceneOutfit {
  language: string;
  selected: string | null;
  options: HostOutfitOption[];
  outfit: { id: number; name: string; pinned: boolean } | null;
  video_made: boolean;
  running: boolean;
  avatar_enabled: boolean;
}

/** The outfit each section (S1 ... S4) of the host wears in one language, and the outfits to choose from. */
export interface HostSectionOutfits {
  language: string;
  sections: { section: string; chosen: boolean; outfit: { id: number; name: string } | null }[];
  video_outfit: { id: number; name: string } | null;
  options: HostOutfitOption[];
}

export interface HostScene {
  direction: Record<string, unknown> | null;
  direction_sha256: string | null;
  direction_execution: DirectionExecution[];
  persona_file: string | null;
  persona_sha256: string | null;
  persona_state: "current" | "persona changed" | "unknown persona";
  id: number;
  case_id: number;
  story_version_id: number;
  host_segments_id: number;
  host_segment_id: string;
  language: string;
  channel: string;
  position: string | null;
  beat_id: string | null;
  text: string;
  text_sha256: string;
  studio_profile_id: string;
  studio_asset_id: string;
  framing_preset: string;
  host_position: { center_x?: number; bottom?: number };
  host_scale: number | null;
  background_mode: string;
  planned_start: number | null;
  planned_duration: number | null;
  voice_id: string | null;
  voice_ready: boolean;
  voice_seconds: number | null;
  voice_sha256: string | null;
  host_outfit_id: number | null;
  chosen_outfit_id: number | null;
  look_id: number | null;
  look_choice: {
    look_id?: number;
    override?: boolean;
    exact?: boolean;
    why?: string;
    continuity?: string | null;
    cropped_from_framing?: string | null;
    wanted?: { stance: string; camera: string; framing: string };
    chosen?: { stance: string; camera: string; framing: string };
    considered?: number[];
  };
  voice_flags: string[];
  voice_checks: {
    tts_text?: string | null;
    asr?: { passed: boolean; word_error_rate: number; heard_text: string } | null;
    attempts?: number;
  };
  avatar_provider: string | null;
  avatar_id: string | null;
  provider_job_id: string | null;
  provider_generation: number;
  avatar_ready: boolean;
  avatar_video_sha256: string | null;
  status: string;
  failed_step: string | null;
  last_error: string | null;
  attempts: Record<string, number>;
  history: { at: string; step: string; outcome: string; detail?: unknown }[];
  running: boolean;
  created_at: string;
  updated_at: string;
}

// --- Case naming + episode identity -----------------------------------------

export type NamingLanguage = "en" | "de" | "fa" | "ar" | "es" | "it" | "fr" | "pt" | "tr";

export interface TitleCandidate {
  id: number;
  case_id: number;
  language: NamingLanguage;
  title: string;
  status: "candidate" | "selected" | "rejected";
  rejection_reason: string | null;
  origin: "generated" | "manual";
  collision_status: "clear" | "near" | "exact";
  collision_with: string | null;
  near_collision_score: number | null;
  semantic_collision_score: number | null;
  memorability: number | null;
  curiosity: number | null;
  specificity: number | null;
  brevity: number | null;
  sensationalism_risk: number | null;
  epistemic_risk: number | null;
  native_quality: number | null;
  rank: number | null;
  recommended: boolean;
  angle: string | null;
  reason: string | null;
}

export interface EpisodeIdentity {
  id: number;
  case_uid: string | null;
  episode_sequence: number | null;
  channel_id: string;
  language: NamingLanguage;
  editorial_title: string | null;
  resolution_status: string | null;
  resolution_label: string | null;
  youtube_title: string | null;
  title_family_id: string | null;
  thumbnail_status_label: string | null;
  published: boolean;
  published_title: string | null;
  title_version: number;
}

export interface NamingLanguageState {
  candidates: TitleCandidate[];
  rejected: TitleCandidate[];
  target: number;
  short_by: number;
  identity: EpisodeIdentity | null;
}

export interface CaseNaming {
  case_id: number;
  case_uid: string | null;
  title_family_id: string | null;
  editorial_concept: string | null;
  externally_verified: boolean;
  candidates_per_language: number;
  provenance: {
    case_resolution_status: string;
    public_status: "solved" | "unsolved" | null;
    resolution_confidence: number | null;
    needs_review: boolean;
  };
  corpus: Record<string, number>;
  languages: Record<NamingLanguage, NamingLanguageState>;
}

// --- Thumbnails -------------------------------------------------------------

export interface ThumbnailScorecard {
  host_visibility: number | null;
  case_visual_clarity: number | null;
  brand_consistency: number | null;
  cleanliness: number | null;
  curiosity: number | null;
  authenticity: number | null;
  readability: number | null;
  /** Risks: 0 is best. */
  crowding: number | null;
  spoiler_risk: number | null;
  misleading_risk: number | null;
  automation_feel: number | null;
}

export interface ThumbnailCritic {
  verdict: "pass" | "needs_review" | "fail";
  vision_checked: boolean;
  failures: string[];
  problems?: string[];
  reason?: string;
  checks: { name: string; ok: boolean; detail: string }[];
  scorecard: ThumbnailScorecard;
}

export interface ThumbnailRecord {
  id: number;
  case_id: number;
  language: NamingLanguage;
  version: number;
  status: "draft" | "approved" | "rejected" | "superseded";
  brief: {
    channel: string;
    resolution_label: string;
    thumbnail_text: string;
    host: { person: string; side: "left" | "right"; size: string; pose: string; outfit_id: string };
    case_visuals: { asset_id: number; kind: string; role: string }[];
  };
  critic: ThumbnailCritic;
  outfit_id: string | null;
  status_label: string | null;
  image_url: string;
}

export interface ThumbnailAssetOption {
  asset_id: number;
  code: string;
  kind: string;
  title: string | null;
  rights: string;
  tier: number | null;
  thumb: string;
  reason?: string;
}

export interface ThumbnailOptions {
  outfit_id: string | null;
  outfits: { id: string; label: string; pose_count: number }[];
  host_poses: { id: string; pose: string; facing: string }[];
  host_error: string | null;
  usable: ThumbnailAssetOption[];
  rejected: ThumbnailAssetOption[];
}

export interface ShortQueueItem {
  id: number;
  film_job_id: number;
  language: string | null;
  stage: string;
  status: "queued" | "running" | "done" | "failed" | "skipped";
  attempts: number;
  error: string | null;
  provider_cost_usd: number;
  created_at: string;
  updated_at: string;
}

// ---------------------------------------------------------------------------
// Language pipeline: one shared English draft, then an independent pipeline per language
// ---------------------------------------------------------------------------

export interface PipelineUsage {
  calls: number;
  tokens_in: number;
  tokens_cached: number;
  tokens_reasoning: number;
  tokens_out: number;
  cost_eur: number;
}

export interface PipelineStage {
  id: number;
  stage: "draft" | "rewrite" | "inspection" | "final";
  language: string;
  status: string;
  model: string | null;
  reasoning_effort: string | null;
  minutes: number | null;
  words: number;
  cost_eur: number | null;
  prompt: string | null;
  prompt_sha256: string | null;
  derived_from: { id: number; kind: string; language: string; prompt_sha256: string | null } | null;
  usage: PipelineUsage | null;
  approved_by: string | null;
  approved_at: string | null;
  requested_minutes: number | null;
  /** This version is the result of the bounded length correction (its acts were not inspected). */
  length_corrected: boolean;
  acts_changed: string[];
  corrects_version_id: number | null;
  text?: string;
}

export interface ActLength {
  target: number;
  words: number;
  ratio: number | null;
  within_tolerance: boolean;
}

export interface ActShortfall {
  act_id: string;
  current_words: number;
  target_words: number;
  shortfall_words: number;
  master_words: number;
  qualifies: boolean;
}

/** The bounded length correction of one chain: skipped, rejected or stored, never more than once. */
export interface LengthCorrectionReport {
  status: "skipped" | "started" | "rejected" | "stored";
  reason?: string;
  shortfalls?: ActShortfall[];
  acts_changed?: string[];
  not_inspected?: boolean;
  repetition?: Record<string, { trigram_before: number; trigram_after: number; likely_padded: boolean }>;
  corrected_version_id?: number;
  corrects_version_id?: number;
}

export interface CritiqueItem {
  id?: number;
  severity: "high" | "medium" | "low";
  kind: string;
  act?: string;
  quote?: string;
  problem?: string;
  instruction?: string;
}

export interface PipelineCritique {
  verdict: string | null;
  scores: Record<string, number | null>;
  items: CritiqueItem[];
  summary: string;
}

export interface GateFailure {
  gate: string;
  problem: string;
  passages: string[];
}

export interface PipelineGates {
  pass: boolean;
  failures: string[];
  details: GateFailure[];
  reports: Record<string, Record<string, unknown>>;
}

export interface PipelineLanguage {
  language: string;
  /** The writing direction of the language's script. */
  direction: "ltr" | "rtl";
  stages: Partial<Record<"rewrite" | "inspection" | "final", PipelineStage>>;
  critique: PipelineCritique | null;
  gates: PipelineGates | null;
  gate_history: { words: number; failures: string[] }[] | null;
  /** Gates that block this language's final text; null = all of them. */
  blocking_gates: string[] | null;
  /** The system approves this language's final text itself (no approval button). */
  automatic_approval: boolean;
  fact_report: FilmFactReport | null;
  /** Words per act against the act's target; information only, never blocks. */
  act_lengths: Record<string, ActLength> | null;
  /** The one-pass evidence audit run on this language's final text (report only). */
  evidence_audit: EvidenceAuditReport | null;
  length_correction: LengthCorrectionReport | null;
  originality: Record<string, unknown> | null;
  approved: boolean;
  final_version_id: number | null;
  /** Why this language has no stages yet (e.g. waiting on the English final to be approved). */
  waiting_reason: string | null;
}

export interface LedgerRow {
  stage: string;
  language: string | null;
  calls: number;
  tokens_in: number;
  tokens_cached: number;
  tokens_reasoning: number;
  tokens_out: number;
  eur: number;
  cache_share: number;
  cache_saving_eur: number;
}

export interface GlossaryLanguageEntry {
  spellings: string[];
  status: "proposed" | "approved";
  origin: "evidence" | "agent" | "owner";
}

export interface GlossaryEntity {
  entity: string;
  kind: "people" | "locations";
  evidence_ids: string[];
  languages: Record<string, GlossaryLanguageEntry>;
}

export interface GlossaryView {
  languages: string[];
  approved: Record<string, boolean>;
  entities: GlossaryEntity[];
}

/** The English film text against the English master (deterministic, never blocks). */
export interface FilmFactReport {
  added: { figures: { figure: string; context: string | null }[]; names: string[] };
  missing: { figures: string[]; names: string[]; evidence_names: string[] };
  master_figures: number;
  film_figures: number;
  master_names: number;
  film_names: number;
  blocking: false;
  model_calls: 0;
  /** false for a film text in another script: only numbers are compared. */
  names_compared?: boolean;
  names_mode?: "added_and_missing" | "missing" | "none";
  /** Arabic-script texts: counts of what a right-to-left display or a voice can trip over. */
  script_hygiene?: Record<string, { count: number; styles?: string[]; example: { line: number; column: number; context: string } | null } | boolean | number>;
  note?: string;
}
export interface AuditItem {
  id: number;
  severity: "high" | "medium" | "low";
  kind: string;
  act: string;
  quote: string;
  claim: string;
  evidence_ids: string[];
  evidence: string;
  problem: string;
  correction: string;
  evidence_facts: { id: string; text: string | null }[];
}
export interface AuditChunk {
  acts: string[];
  status: "ok" | "failed";
  error: string | null;
  model: string | null;
  verdict: string | null;
  summary: string | null;
  usage: PipelineUsage;
}
/** The one-pass evidence audit of the English draft: a model's report, nothing was changed. */
export interface EvidenceAuditReport {
  status: "ok" | "partial" | "failed";
  verdict?: "pass" | "issues" | "failed";
  report_only: true;
  note?: string;
  error?: string;
  items?: AuditItem[];
  counts?: { severity: Record<string, number>; kind: Record<string, number> };
  chunks?: AuditChunk[];
  chunks_expected?: number;
  models?: string[];
  usage?: PipelineUsage;
  summary?: string;
}
export interface DraftChecks {
  numbers_and_names: {
    unsupported_figures: { figure: string; context: string }[];
    names_not_in_evidence: string[];
    model_calls: 0;
  };
  coverage: {
    skipped?: string;
    facts_in_pack?: number;
    told?: number;
    not_told?: string[];
    key_facts_not_told?: string[];
    model_calls: 0;
  };
}
/** The English draft with its audit, its reports and its automatic approval record. */
export type PipelineDraft = PipelineStage & {
  evidence_audit: EvidenceAuditReport | null;
  draft_checks: DraftChecks | null;
  approval: { by: string; at: string; draft_version_id: number; cost_eur: number | null; evidence_audit: string | null } | null;
  /** Set once new facts exist that this plan's acts were never checked against; the plan is kept. */
  plan_note: string | null;
};
export interface LanguagePipelineState {
  draft: PipelineDraft | null;
  /** Rows of the retired fact-check loop: history, never the source of a stage. */
  retired_method: { id: number; kind: string; status: string; cost_eur: number | null; round: number | null; retired: { reason: string; at: string; was: string } | null; created_at: string }[];
  languages: PipelineLanguage[];
  /** Languages the pipeline can produce when asked for by name and this case has not started yet. */
  optional_languages: string[];
  ledger: LedgerRow[];
  cost_total_eur: number;
  calls_total?: number;
}

export interface PipelineEstimateLine {
  calls: number;
  stage: string;
  language: string | null;
  model: string;
  tokens_in: number;
  tokens_out: number;
  reasoning_tokens: number;
  eur: number;
}

export interface EstimateVsActual {
  stage: string;
  language: string | null;
  estimated_calls: number | null;
  estimated_eur: number | null;
  actual_calls: number | null;
  actual_eur: number | null;
  actual_tokens_in: number | null;
  actual_tokens_cached: number | null;
  actual_tokens_out: number | null;
  ratio: number | null;
}

export interface PipelineEstimate {
  vs_actual?: EstimateVsActual[];
  note: string;
  estimate: true;
  assumptions: string;
  large_calls: number;
  calls: number;
  lines: PipelineEstimateLine[];
  total_eur: number;
  total_tokens_in: number;
  total_tokens_out: number;
}

/** The Monitoring tab: one snapshot of what runs, what waits, what stopped and what the owner has to do. */
export interface MonitoringAction {
  label: string;
  kind: "tab" | "href" | "resume" | "cancel";
  target: string;
}

export interface MonitoringIssue {
  severity: "problem" | "attention" | "info";
  area: string;
  title: string;
  detail: string;
  actions: MonitoringAction[];
}

export interface MonitoringStage {
  name: string;
  status: string;
  attempts: number;
  seconds: number | null;
  error: string | null;
  tab: string;
}

/** A place where the run waits for the owner: what to do and where. */
export interface MonitoringOwnerGate {
  label: string;
  href: string;
}

export interface MonitoringPhase {
  key: string;
  label: string;
  group: string;
  state: "pending" | "waiting" | "running" | "done" | "degraded" | "failed" | "blocked" | "owner";
  owner?: MonitoringOwnerGate;
  done: number;
  total: number;
  stage: string | null;
  seconds: number | null;
  error: string | null;
  stages: { name: string; status: string; attempts: number; seconds: number | null; error: string | null }[];
}

export interface MonitoringProgress {
  shared: { phases: MonitoringPhase[] };
  languages: { language: string; phases: MonitoringPhase[]; current: string | null; needs_you: MonitoringOwnerGate | null; stuck: boolean; finished: boolean }[];
}

export interface MonitoringJob {
  id: number;
  case_id: number;
  case_title: string | null;
  status: string;
  stage: string | null;
  progress: number;
  languages: string[];
  error: string | null;
  next_action: string | null;
  worker_id: string | null;
  heartbeat_age_s: number | null;
  age_s: number | null;
  idle_s: number | null;
  stages: MonitoringStage[];
  phase_bars: MonitoringProgress;
  stage_counts: Record<string, number>;
  current_call: { stage: string; provider: string; call_number: number; elapsed_seconds?: number } | null;
  warnings: { stage: string | null; message: string | null }[];
}

export interface MonitoringService {
  name: string;
  state: "ok" | "idle" | "problem";
  detail: string;
}

export interface MonitoringSnapshot {
  generated_at: string;
  refresh_seconds: number;
  state: "problem" | "attention" | "running" | "idle";
  case: { id: number; title: string };
  issues: MonitoringIssue[];
  running: MonitoringJob[];
  queued: MonitoringJob[];
  latest_job: MonitoringJob | null;
  recent_jobs: { id: number; status: string; stage: string | null; progress: number; created_at: string }[];
  services: MonitoringService[];
  budget: { cap_eur: number; spent_eur: number; remaining_eur: number; used_fraction: number; status: string };
  providers: {
    window_minutes: number;
    hosts: { host: string; calls: number; errors: number; error_rate: number; avg_ms: number }[];
    recent_errors: { at: string; host: string; path: string; status: number | null }[];
  };
}

/** The Monitoring page: the whole app, not one case. */
export interface MonitoringAppSnapshot {
  generated_at: string;
  refresh_seconds: number;
  state: MonitoringSnapshot["state"];
  issues: MonitoringIssue[];
  running: MonitoringJob[];
  queued: MonitoringJob[];
  cases: { id: number; title: string; job: MonitoringJob | null }[];
  services: MonitoringService[];
  budgets: (MonitoringSnapshot["budget"] & { case_id: number; title: string })[];
  providers: MonitoringSnapshot["providers"];
}

/** The pencil portraits of a case: how many the planner needs, which photos, and how far the making has come. */
export interface DrawingPortrait {
  asset_id: number;
  code: string;
  priority: number | null;
  title: string | null;
  thumb_url: string;
  needed: boolean;
  status: "none" | "drawing" | "ready" | "failed";
  progress: number;
  error: string | null;
}

/** The check after the portraits are made: is their drawing time enough for the film? */
export interface DrawingCheck {
  enough: boolean;
  made: number;
  speed: number;
  ordered: string[];
  exhausted: boolean;
}

export interface DrawingOverview {
  planned: boolean;
  check: DrawingCheck | null;
  needed: number;
  speed: number | null;
  uncovered: { start: number; end: number }[];
  chosen: number;
  portraits: DrawingPortrait[];
  ready: number;
  drawing: number;
}

export interface BlockReviewWord {
  n: number;
  surface: string;
  corrected: boolean;
  was: string;
  finglish: string;
  pending: boolean;
}

export interface BlockReviewTake {
  take_no: number;
  source: "original" | "correction";
  active: boolean;
  duration_s: number | null;
  cost_eur: number;
  text: string;
  aliases: { string_to_replace: string; type: string; alias: string }[];
  created_at: string;
  voice: { speed: number | null; stability: number | null; post_speed: number };
  audio_url: string;
}

export interface BlockReviewBlock {
  block_id: string;
  position: number;
  canonical_text: string;
  voice_text: string;
  draft_text: string | null;
  text: string;
  edited: boolean;
  needs_sending: boolean;
  words: BlockReviewWord[];
  takes: BlockReviewTake[];
  /** An audio drama's line: who speaks, in which tone, with which voice, and whether the next voice cuts it off. */
  role?: string;
  tone?: string;
  voice?: string;
  narrator?: boolean;
  interrupted?: boolean;
  /** The audio tag that acts the line's tone (sent to the voice before the words; not one of them). */
  tag?: string;
  tag_mode?: string;
  voice_written?: string;
  /** What the voice is sent: the tag and the words (with the performance markers). */
  sent_text?: string;
  /** The words with their performance markers, as the screenplay has them. */
  marked?: string;
  /** Where the voice stands to the listening point (empty: its role's own place) and the segments the voice gets. */
  perspective?: string;
  default_perspective?: string;
  performance?: DramaSegment[];
}

export interface DramaSegment {
  kind: "speech" | "sound";
  delivery: string;
  text: string;
  speed: number;
  stability: number;
  style: number;
  gap_before_s: number;
}

export interface BlockReviewMissing {
  exists: false;
  version_id: number;
  can_open: boolean;
}

export interface DramaOptions {
  roles: string[];
  tags: string[];
  voices: { name: string; id: string }[];
  perspectives?: { name: string; description: string }[];
  deliveries?: Record<string, string>;
  sounds?: string[];
}

export interface DramaDeletedLine {
  block_id: string;
  role: string;
  tone: string;
  tag: string;
  voice: string;
  text: string;
}

export interface BlockReviewOverview {
  /** An audio drama's review offers these to a line and lists the lines taken out of the script. */
  options?: DramaOptions;
  deleted?: DramaDeletedLine[];
  exists: true;
  kind?: "host" | "drama";
  version_id: number;
  language: string;
  status: "open" | "assembled" | "approved";
  assembled_current: boolean;
  assembled_at: string | null;
  approved: boolean;
  corrected_blocks: number;
  to_send: number;
  assembled_audio_url: string | null;
  blocks: BlockReviewBlock[];
}

export type BlockReview = BlockReviewMissing | BlockReviewOverview;

export interface BlockReviewStatus {
  ready: boolean;
  version_id: number | null;
  language: string;
  approved: boolean;
  blink: boolean;
  review_open: boolean;
}

export interface BlockReviewReplaceMatch {
  block_id: string;
  position: number;
  count: number;
  before: string;
  after: string;
}

export type BlockReviewReplace = { applied: false; blocks_found: number; places_found: number; matches: BlockReviewReplaceMatch[] } |
  (BlockReviewOverview & { applied: true; blocks_found: number; places_found: number; matches: BlockReviewReplaceMatch[] });

export type CoverStatus = "proposed" | "open" | "approved" | "skipped";

export interface CoverItem {
  id: number;
  key: string;
  kind: "long" | "short";
  version: number;
  source: "agent" | "owner";
  status: CoverStatus;
  title: string;
  reason: string;
  validation: { issues?: { type: string; fix?: string }[] };
  preview_url: string | null;
  approved_url: string | null;
}

export interface CoversOverview {
  case_id: number;
  language: string;
  look: string;
  expected: number;
  covers: CoverItem[];
  platform_cover_ways: Record<string, string>;
  safe_zones: string;
}

export interface FilmOpeningView {
  language: string;
  kind: "master" | "native";
  status: string;
  version: number;
  created_at: string | null;
  hook: string;
  context: string;
  music: { mood?: string; prompt?: string };
  model: string | null;
  candidates: { text: string; kind: string; why: string; chosen: boolean }[];
  scenes: { text: string; picture_url: string | null }[];
  audio: { url: string; seconds: number | null; hook: [number, number] | null; context: [number, number] | null } | null;
  issues: { type: string; fix?: string; quote?: string }[];
}

export interface OpeningsOverview {
  case_id: number;
  languages: FilmOpeningView[];
}

export interface DescriptionIssue {
  type: string;
  severity: "error" | "warning";
  message: string;
}

export interface FilmDescription {
  language: string;
  status: "ok" | "no_plan" | "invalid" | "failed" | "no_render";
  reason: string | null;
  text: string;
  auto_text: string;
  edited: boolean;
  chars: number;
  max_chars: number;
  narrative: string;
  hook: string | null;
  issues: DescriptionIssue[];
  dropped: string[];
  plan_id: number | null;
  model: string | null;
  resolved_at: string | null;
  cost: { tokens_in?: number; tokens_out?: number; cost_eur?: number | null; estimate?: boolean; extra_llm_requests?: number };
}

export interface DescriptionsOverview {
  case_id: number;
  languages: FilmDescription[];
}

export interface TitleOption {
  id: string;
  angle: string;
  title: string;
  candidate_id: number;
  rank_score: number;
  selected: boolean;
}

export interface FilmTitles {
  language: string;
  title: string | null;
  youtube_title: string | null;
  source: "owner" | "auto" | "";
  approved: boolean;
  published: boolean;
  options: TitleOption[];
  hook: string | null;
  cover: { status: string; title: string; preview_url: string | null; approved_url: string | null } | null;
  validation: { ok: boolean; issues: string[] };
}

export interface TitlesOverview {
  case_id: number;
  languages: FilmTitles[];
}

export interface YoutubeChapter {
  start: number;
  time: string;
  title: string;
  beat: string;
  source: "writer" | "fallback";
}

export interface YoutubeChaptersView {
  language: string;
  status: "ok" | "omitted" | "no_plan" | "no_render" | "failed";
  reason: string | null;
  chapters: YoutubeChapter[];
  dropped: string[];
  text: string;
  duration_s: number | null;
  duration: string | null;
  plan_id: number | null;
  production_script_id: number | null;
  fingerprint: string | null;
  method: string | null;
  model: string | null;
  resolved_at: string | null;
  cost: { tokens_in?: number; tokens_out?: number; cost_eur?: number | null; estimate?: boolean; extra_llm_requests?: number };
}

export interface YoutubeChaptersOverview {
  case_id: number;
  languages: YoutubeChaptersView[];
  planned?: string[];
}

export interface TagItem {
  text: string;
  category: string;
  evidence: string[];
}

export interface TagIssue {
  type: string;
  severity: "error" | "warning";
  message: string;
  tag?: string;
}

export interface TagReport {
  ok: boolean;
  char_count: number;
  tag_count: number;
  issues: TagIssue[];
  fixes?: string[];
}

export interface TagCandidate {
  tags: TagItem[];
  text: string;
  report: TagReport;
  generated_at: string;
}

export interface TagSetView {
  language: string;
  locale: string;
  max_chars: number;
  tags: TagItem[];
  text: string;
  groups: { key: string; label: string; tags: string[] }[];
  origin: "ai" | "edited" | null;
  approval: "pending" | "approved" | "rejected";
  status: "none" | "running" | "interrupted" | "done" | "failed";
  error: string | null;
  stale: boolean;
  generated_at: string | null;
  generator_version: number | null;
  model: string | null;
  report: TagReport;
  fixes: string[];
  warnings: string[];
  candidate: TagCandidate | null;
}

export interface TagsOverview {
  case_id: number;
  max_chars: number;
  target_tags: number[];
  categories: { key: string; label: string }[];
  languages: TagSetView[];
}

export interface CoversSummary {
  expected_per_language: number;
  languages: Record<string, { proposed: number; open: number; approved: number; skipped: number; missing: number }>;
}

export interface CostRow {
  key: string | number | null;
  label: string;
  eur: number;
  estimated_eur: number;
  failed_eur: number;
  calls: number;
  tokens_in: number | null;
  tokens_out: number | null;
}

export interface CostCell {
  eur: number;
  estimated_eur: number;
  calls: number;
  allocated_eur?: number;
}

export interface CostMatrix {
  allocation: "none" | "even";
  languages: string[];
  columns: string[];
  labels: Record<string, string>;
  rows: { step: string; label: string; cells: Record<string, CostCell>; total_eur: number; total_estimated_eur: number }[];
  column_totals: Record<string, { eur: number; allocated_eur: number; estimated_eur: number }>;
  total_eur: number;
  total_estimated_eur: number;
}

export interface CostVendorMatrix {
  languages: string[];
  columns: string[];
  labels: Record<string, string>;
  rows: { vendor: string; label: string; cells: Record<string, CostCell>; total_eur: number; total_estimated_eur: number }[];
}

export interface CostTotals {
  real_eur: number;
  estimated_eur: number;
  gross_eur: number;
  repeats_eur: number;
  priced_calls: number;
  unlabelled_rows: number;
}

export interface CostBudget {
  cap_eur: number;
  counter_eur: number;
  remaining_eur: number;
  baseline_eur: number;
  status: string;
}

export interface CostReconciliation {
  vendor: string;
  label: string;
  period: string;
  ledger_eur: number;
  ledger_estimated_eur: number;
  invoice_id: number | null;
  invoice_eur: number | null;
  note: string | null;
  difference_eur: number | null;
}

export interface CostOverview {
  totals: CostTotals;
  by_vendor: CostRow[];
  by_step: CostRow[];
  by_language: CostRow[];
  cases: (CostRow & { case_id: number | null; title: string; exists: boolean })[];
  daily: CostRow[];
  accuracy: CostRow[];
  reconciliation: CostReconciliation[];
  vendors: { key: string; label: string }[];
}

export interface CostCaseSummary {
  case_id: number;
  title: string;
  totals: CostTotals;
  budget: CostBudget | null;
  matrix: CostMatrix;
  vendors: CostVendorMatrix;
  by_step: CostRow[];
  by_vendor: CostRow[];
  daily: CostRow[];
  accuracy: CostRow[];
}

export interface CostCall {
  id: number;
  created_at: string;
  step: string | null;
  language: string | null;
  vendor: string | null;
  host: string;
  model: string | null;
  stage: string | null;
  subject: string | null;
  units: number | null;
  tokens_in: number | null;
  tokens_out: number | null;
  tokens_cached: number | null;
  cost_eur: number | null;
  accuracy: string | null;
  cost_source: string | null;
  ok: boolean;
  error: string | null;
  request_id: string | null;
  duplicate_of: number | null;
  attribution: string | null;
  duration_ms: number;
}

export interface CostLive {
  calls: CostCall[];
  eur_per_minute: number;
  last_5_min_eur: number;
  last_hour_eur: number;
  last_id: number | null;
}

export interface CostAnalysis {
  pace: { eur_last_24h: number; eur_per_day_recent: number; days_until_cap: number | null };
  per_language: { language: string; own_eur: number; with_shared_eur: number; film_minutes: number | null; eur_per_film_minute: number | null }[];
  shorts: { clips_with_video: number; writing_and_covers_eur: number };
  waste: { failed_calls_eur: number; repair_calls_eur: number };
  top_calls: CostCall[];
  models: CostRow[];
  cache: { tokens_cached: number; tokens_in: number; share: number | null };
  spikes: { step: string; label: string; last_24h_eur: number; usual_per_day_eur: number }[];
  daily: CostRow[];
}

export type CostFilters = Partial<Record<"step" | "language" | "vendor" | "model" | "subject" | "accuracy" | "day", string>>;

export interface CostSeries {
  by: "vendor" | "step";
  bucket: "day" | "hour";
  timezone: string;
  labels: string[];
  series: { key: string; label: string; values: number[]; estimated: number[] }[];
}

export interface CostPhases {
  steps: { key: string; label: string; shared: boolean; total_eur: number; estimated_eur: number; vendors: Record<string, number>; languages: Record<string, Record<string, number>>;
    parts: { key: string; label: string; eur: number; vendors: Record<string, number>; languages: Record<string, number> }[] }[];
  languages: string[];
  vendors: { key: string; label: string }[];
}

/** A photo or video the owner added to the case, with what the app did with it so far. */
export interface UploadedMedia {
  id: number;
  asset_code: string;
  kind: "photo" | "video";
  title: string | null;
  caption: string | null;
  state: string;
  thumbnail_url: string;
  created_at: string;
}
