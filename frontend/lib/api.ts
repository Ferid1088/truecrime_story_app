import type {
  CostAnalysis,
  CostCall,
  CostCaseSummary,
  CostFilters,
  CostLive,
  CostOverview,
  CostPhases,
  CostReconciliation,
  CostRow,
  CostSeries,
  BlockReview,
  BlockReviewBlock,
  BlockReviewOverview,
  BlockReviewReplace,
  BlockReviewStatus,
  CoverItem,
  CoversOverview,
  CoversSummary,
  TagItem,
  YoutubeChaptersOverview,
  TitlesOverview,
  DescriptionsOverview,
  OpeningsOverview,
  TagReport,
  TagSetView,
  TagsOverview,
  DetectivePlan,
  CaseControlEvent,
  CaseControlView,
  CaseTombstone,
  GlobalStopState,
  MediaCoverage,
  TrashPreview,
  MediaLinkItem,
  HostMemoryItem,
  HostPlanRecord,
  HostSegmentsRecord,
  HostAppearanceItem,
  StoryPlan,
  StoryPlanPreview,
  ThumbnailOptions,
  ThumbnailRecord,
  CaseNaming,
  EpisodeIdentity,
  NamingLanguage,
  TitleCandidate,
  AgentRun,
  ApimasterStatus,
  ApproveFollowUpPayload,
  ArchiveFilter,
  ArchiveResponse,
  CaseAudit,
  CaseDetail,
  CaseCostPanel,
  CaseResolution,
  CreateCasePayload,
  CreatedCase,
  DuplicateConflict,
  Film,
  FilmListItem,
  ApprovalBundle,
  FollowUpCandidate,
  FollowUpState,
  MonitorRun,
  MonitorStatus,
  PublishFilmPayload,
  ResolutionFields,
  ResolutionStatus,
  SetStatusPayload,
  StatusCheck,
  SuggestionRecord,
  SuggestionState,
  CaseDossier,
  CaseListItem,
  MvpCandidate,
  MonitoringAppSnapshot,
  MonitoringSnapshot,
  DrawingOverview,
  MvpCandidateGroup,
  MvpGaps,
  RejectedMedia,
  ShortClipsOverview,
  RejectedMediaRemoved,
  MvpFilmReview,
  MvpPlan,
  ShortFormCaseItem,
  ClaimClusterItem,
  Contradiction,
  CorpusSearchResponse,
  DashboardResponse,
  DbOverview,
  ResearchProviderStatus,
  SearchEngineStatus,
  DiscoveryRequest,
  DiscoveryCostEstimate,
  DiscoveryCountry,
  Search,
  DynamicEQSettings,
  EQPreviewResponse,
  DocumentaryBatch,
  DocumentaryBatchRequest,
  DocumentaryBatchStart,
  DocumentaryJob,
  DocumentaryJobListItem,
  DocumentaryJobRequest,
  DocumentaryDryRunResult,
  DocumentaryOverview,
  DocumentaryScheduler,
  DocumentarySettings,
  HostSceneOutfit,
  HostSectionOutfits,
  HostScene,
  ChapterPlanRecord,
  StudioPatch,
  StudiosResponse,
  StudioValidation,
  Fact,
  JobStartResponse,
  BackgroundJob,
  GlossaryView,
  LanguagePipelineState,
  PipelineEstimate,
  PipelineStage,
  MusicTrack,
  NarrativeCapacity,
  Production,
  ResearchDepth,
  ResearchJob,
  ResearchQueryItem,
  ResearchLanguages,
  SourceDetail,
  SettingsStatus,
  Source,
  SourceChunk,
  SpeechStructure,
  StoryFull,
  StoryMeta,
  CaseStatus,
  VideoDetail,
  VideoSourceItem,
  VisualAsset,
  VisualFilters,
  VisualUpdate,
  VisualUpload,
  VoiceDynamics,
  VoiceManifest,
  VoicePerformance,
  VideoCostDetail,
  VideoCostSummary,
  StageControlAction,
  StageControlApplyResult,
  StageControlAuditEvent,
  StageControlOperationResult,
  StageControlPreview,
  StageControlState,
  CaseControlAction,
  CaseControlApplyResult,
  CaseControlPreview,
  ShortQueueItem,
} from "./types";

import { API_BASE } from "./config";

export class ApiError extends Error {
  status: number;
  /** The response's `detail` when it is structured (e.g. a 409 duplicate verdict). */
  data: unknown;
  constructor(status: number, detail: string, data?: unknown) {
    super(detail);
    this.status = status;
    this.data = data ?? null;
  }
}

export const caseCosts = (caseId: number) =>
  request<CaseCostPanel>(`/api/cases/${caseId}/costs`);
export const setCaseBudget = (caseId: number, cap_eur: number) =>
  patch<CaseCostPanel>(`/api/cases/${caseId}/budget`, { cap_eur });

/**
 * The duplicate checker's verdict when a create/investigate call was
 * refused with 409 because the same real-world case already exists —
 * null for any other error. Retry with `force` to create it anyway.
 */
export function duplicateConflict(e: unknown): DuplicateConflict | null {
  if (!(e instanceof ApiError) || e.status !== 409) return null;
  const d = e.data;
  if (d && typeof d === "object" && typeof (d as { reason?: unknown }).reason === "string") {
    return d as DuplicateConflict;
  }
  return null;
}

/**
 * Default client-side timeout. A hung backend must surface as an error state
 * with a retry — never an infinite skeleton. GETs are expected to resolve
 * quickly (provider-backed polling endpoints may take up to ~60s server-side),
 * so 45s is a safe ceiling. Mutations (story generation can run for many
 * minutes) opt out by passing `timeoutMs: 0`.
 */
const DEFAULT_GET_TIMEOUT_MS = 45_000;
const DEFAULT_MUTATION_TIMEOUT_MS = 10 * 60 * 1000;

/** The API says the session is missing or expired: send the browser to the login page. */
function redirectToLogin() {
  if (typeof window !== "undefined" && window.location.pathname !== "/login") {
    // Full reload on purpose: drops all in-memory state tied to the dead session.
    // eslint-disable-next-line @next/next/no-location-assign-relative-destination
    window.location.href = "/login";
  }
}

async function request<T>(
  path: string,
  init?: RequestInit & { timeoutMs?: number },
): Promise<T> {
  const { timeoutMs, ...rest } = init ?? {};
  const isMutation = rest.method != null && rest.method !== "GET" && rest.method !== "HEAD";
  const ms = timeoutMs ?? (isMutation ? DEFAULT_MUTATION_TIMEOUT_MS : DEFAULT_GET_TIMEOUT_MS);
  let res: Response;
  try {
    res = await fetch(`${API_BASE}${path}`, {
      headers: { "Content-Type": "application/json" },
      credentials: "include",
      ...rest,
      signal: ms > 0 ? AbortSignal.timeout(ms) : rest.signal,
    });
  } catch (e) {
    if (e instanceof DOMException && e.name === "TimeoutError") {
      throw new ApiError(
        0,
        `The API did not respond within ${Math.round(ms / 1000)}s. It may be busy — retry, or check that the backend is healthy.`,
      );
    }
    if (e instanceof DOMException && e.name === "AbortError") throw e;
    throw new ApiError(0, `Cannot reach API at ${API_BASE}. Is the backend running?`);
  }
  if (res.status === 401 && !path.startsWith("/api/auth/")) redirectToLogin();
  if (!res.ok) {
    let detail = `${res.status} ${res.statusText}`;
    let data: unknown = null;
    try {
      const body = await res.json();
      data = body?.detail ?? null;
      if (typeof body?.detail === "string") detail = body.detail;
      else if (typeof body?.detail?.message === "string")
        detail = body.detail.message;
      else if (Array.isArray(body?.detail))
        detail = body.detail.map((d: { msg?: string }) => d.msg).join("; ");
    } catch {
      /* keep default detail */
    }
    throw new ApiError(res.status, detail, data);
  }
  return res.json() as Promise<T>;
}

const post = <T>(path: string, body?: unknown) =>
  request<T>(path, { method: "POST", body: body === undefined ? "{}" : JSON.stringify(body) });

const patch = <T>(path: string, body: unknown) =>
  request<T>(path, { method: "PATCH", body: JSON.stringify(body) });

const put = <T>(path: string, body: unknown) =>
  request<T>(path, { method: "PUT", body: JSON.stringify(body) });

const jobQuery = (jobId?: number) => jobId == null ? "" : `?job_id=${jobId}`;

/** "?a=1&b=2" from the set values, "" when none is set. */
function query(params: Record<string, string | number | null | undefined>): string {
  const qs = new URLSearchParams();
  for (const [key, value] of Object.entries(params))
    if (value != null && value !== "") qs.set(key, String(value));
  const s = qs.toString();
  return s ? `?${s}` : "";
}

/** Absolute URL for a file path the API returns relative (`/api/...`). */
export const apiFileUrl = (path: string) => `${API_BASE}${path}`;

/** Resolve a 404 to null — for resources that simply do not exist yet. */
export function nullIfNotFound<T>(promise: Promise<T>): Promise<T | null> {
  return promise.catch((e: unknown) =>
    e instanceof ApiError && e.status === 404 ? null : Promise.reject(e),
  );
}

export interface AddSourcePayload {
  title: string;
  url: string;
  source_type: string;
  language: string;
  publisher?: string | null;
  raw_text?: string | null;
  notes?: string | null;
  reliability_score?: number;
  is_authorized_text?: boolean;
}

/** A Short that is written and voiced and waits for the owner's approval of its voice before it is filmed. */
export interface ShortVoiceWaiting {
  queue_id: number;
  language: string;
  clip_key: string;
  hook: string;
  body: string;
  cta: string;
  seconds: number | null;
  audio: string | null;
  /** Set when the owner's own words could not be voiced (for example too long): he corrects them. */
  error: string | null;
}

export const api = {
  caseCosts: (caseId: number) => request<CaseCostPanel>(`/api/cases/${caseId}/costs`),
  costsOverview: () => request<CostOverview>("/api/costs/overview"),
  costsCase: (caseId: number, allocation: "none" | "even") => request<CostCaseSummary>(`/api/costs/cases/${caseId}?allocation=${allocation}`),
  costsGroup: (caseId: number, by: string, filters: CostFilters) =>
    request<{ by: string; rows: CostRow[]; totals: { eur: number; estimated_eur: number; calls: number } }>(`/api/costs/cases/${caseId}/group${query({ by, ...filters })}`),
  costsCalls: (caseId: number, filters: CostFilters, offset = 0) =>
    request<{ total: number; calls: CostCall[] }>(`/api/costs/cases/${caseId}/calls${query({ ...filters, limit: 50, offset })}`),
  costsSeries: (by: "vendor" | "step", bucket: "day" | "hour", caseId: number | null) =>
    request<CostSeries>(`/api/costs/series${query({ by, bucket, case_id: caseId })}`),
  costsPhases: (caseId: number | null) => request<CostPhases>(`/api/costs/phases${query({ case_id: caseId })}`),
  costsLive: (caseId: number | null, afterId?: number | null) =>
    request<CostLive>(`${caseId == null ? "/api/costs/live" : `/api/costs/cases/${caseId}/live`}${query({ after_id: afterId })}`),
  costsAnalysis: (caseId: number) => request<CostAnalysis>(`/api/costs/cases/${caseId}/analysis`),
  saveInvoice: (body: { vendor: string; period: string; amount_eur: number; note?: string | null }) =>
    put<{ reconciliation: CostReconciliation[] }>("/api/costs/invoices", body),
  deleteInvoice: (id: number) => request<{ reconciliation: CostReconciliation[] }>(`/api/costs/invoices/${id}`, { method: "DELETE" }),
  setCaseBudget: (caseId: number, cap_eur: number) =>
    patch<CaseCostPanel>(`/api/cases/${caseId}/budget`, { cap_eur }),
  dashboard: () => request<DashboardResponse>("/api/dashboard"),
  shortFormSettings: () => request<unknown>("/api/short-form/settings"),
  shortFormMetrics: (caseId = 6) => request<unknown>(`/api/short-form/metrics?case_id=${caseId}`),
  shortFormWorkspace: (caseId?: number) =>
    request<unknown>(`/api/short-form/workspace${caseId == null ? "" : `?case_id=${caseId}`}`),
  shortFormQueue: (caseId: number) => request<ShortQueueItem[]>(`/api/short-form/${caseId}/queue`),
  createShorts: (caseId: number, payload: { film_job_id?: number; language?: string }) =>
    post<{ queue_id: number; film_job_id: number; status: string }>(`/api/short-form/${caseId}/create`, payload),
  retryShortsQueue: (caseId: number, queueId: number) =>
    post<{ id: number; language: string | null; status: string }>(`/api/short-form/${caseId}/queue/${queueId}/retry`),
  shortVoicesWaiting: (caseId: number, language: string) =>
    request<ShortVoiceWaiting[]>(`/api/short-form/${caseId}/voice-approval?language=${encodeURIComponent(language)}`),
  editShortWords: (caseId: number, queueId: number, payload: { hook: string; body: string }) =>
    post<{ id: number; status: string; language: string | null }>(`/api/short-form/${caseId}/voice-approval/${queueId}/edit`, payload),
  decideShortVoice: (caseId: number, queueId: number, decision: "approve" | "rewrite") =>
    post<{ id: number; status: string; language: string | null }>(`/api/short-form/${caseId}/voice-approval/${queueId}/${decision}`),
  shortFormCandidatePreview: (caseId: number, candidateId: number, payload: unknown) =>
    post<unknown>(`/api/short-form/${caseId}/candidates/${candidateId}/preview`, payload),
  shortFormRenderPreview: (caseId: number, renderId: number, payload: unknown) =>
    post<unknown>(`/api/short-form/${caseId}/renders/${renderId}/preview`, payload),
  shortFormOperationApply: (caseId: number, previewId: number) =>
    post<unknown>(`/api/short-form/${caseId}/operations/${previewId}/apply`),
  updateCaseShortFormSettings: (caseId: number, payload: unknown) =>
    patch<unknown>(`/api/short-form/${caseId}/settings`, payload),
  updateShortFormSettings: (payload: unknown) =>
    patch<unknown>("/api/short-form/settings", payload),

  discover: (payload: DiscoveryRequest) =>
    post<JobStartResponse>("/api/topics/discover", payload),
  discoveryCostEstimate: (count: number) =>
    request<DiscoveryCostEstimate>(`/api/discovery/cost-estimate${query({ count })}`),
  discoveryCountries: () => request<DiscoveryCountry[]>("/api/discovery/countries"),
  archiveCase: (id: number) => post<{ archived: boolean }>(`/api/cases/${id}/archive`),
  unarchiveCase: (id: number) => post<{ archived: boolean }>(`/api/cases/${id}/unarchive`),
  shortFormCases: () => request<ShortFormCaseItem[]>("/api/short-form/cases"),
  shortFormReleasePlan: (caseId: number) =>
    request<unknown>(`/api/short-form/${caseId}/release-plan`),
  saveShortFormReleasePlan: (caseId: number, payload: { included_candidate_ids: number[]; start_date?: string }) =>
    post<unknown>(`/api/short-form/${caseId}/release-plan`, payload),
  approveShortFormReleasePlan: (caseId: number, planId: number) =>
    post<unknown>(`/api/short-form/${caseId}/release-plan/${planId}/approve`),
  setShortPublished: (renderId: number, published: boolean) =>
    post<{ case_archived: boolean }>(`/api/short-form/renders/${renderId}/published`, { published }),
  /** 409 (see `duplicateConflict`) when the case already exists — `force` creates it anyway. */
  investigate: (candidateId: number, language = "fa", force = false) =>
    post<CreatedCase>(`/api/discovery/${candidateId}/investigate`, { language, force }),
  ignoreCandidate: (candidateId: number) =>
    post<{ id: number; rejected: boolean }>(`/api/discovery/${candidateId}/ignore`),
  /** Every stored suggestion — also the duplicates/filtered ones, with their reasons. */
  discoveryHistory: (state?: SuggestionState, discoveryJobId?: number) =>
    request<SuggestionRecord[]>(
      `/api/discovery/history${query({ state, discovery_job_id: discoveryJobId })}`,
    ),
  /** D2: every discovery run as a Search, newest first, with its live D3 counts. */
  searches: () => request<Search[]>("/api/discovery/searches"),
  renameSearch: (jobId: number, displayName: string | null) =>
    patch<ResearchJob>(`/api/research-jobs/${jobId}/name`, { display_name: displayName }),
  deleteSearch: (jobId: number) => post<{ id: number; deleted: boolean }>(`/api/discovery/searches/${jobId}/delete`),
  restoreSearch: (jobId: number) => post<{ id: number; deleted: boolean }>(`/api/discovery/searches/${jobId}/restore`),
  archiveCandidate: (candidateId: number) =>
    post<{ id: number; state: SuggestionState }>(`/api/discovery/${candidateId}/archive`),
  deleteCandidate: (candidateId: number) =>
    post<{ id: number; state: SuggestionState }>(`/api/discovery/${candidateId}/delete`),
  restoreCandidate: (candidateId: number) =>
    post<{ id: number; state: SuggestionState }>(`/api/discovery/${candidateId}/restore`),
  bulkCandidateAction: (action: "archive" | "delete" | "restore", candidateIds: number[]) =>
    post<{ succeeded: number[]; failed: { candidate_id: number; detail: string }[] }>(
      `/api/discovery/bulk/${action}`, { candidate_ids: candidateIds },
    ),

  listCases: (params?: { status?: string; q?: string; resolution?: ResolutionStatus | "ALL" | "" }) =>
    request<CaseListItem[]>(
      `/api/cases${query({ status: params?.status, q: params?.q, resolution: params?.resolution })}`,
    ),
  /** 409 (see `duplicateConflict`) when the case already exists — `force` creates it anyway. */
  createCase: (payload: CreateCasePayload) => post<CreatedCase>("/api/cases", payload),
  getCase: (id: number) => request<CaseDetail>(`/api/cases/${id}`),
  updateCase: (id: number, payload: { status?: CaseStatus }) =>
    patch<{ id: number; status: CaseStatus } & Partial<ResolutionFields>>(`/api/cases/${id}`, payload),

  // Case lifecycle: resolution status, monitor, films, archive, follow-ups, audit
  caseResolution: (caseId: number) => request<CaseResolution>(`/api/cases/${caseId}/status`),
  setCaseResolution: (caseId: number, payload: SetStatusPayload) =>
    put<CaseResolution>(`/api/cases/${caseId}/status`, payload),
  caseStatusChecks: (caseId: number) =>
    request<StatusCheck[]>(`/api/cases/${caseId}/status-checks`),
  caseAudit: (caseId: number) => request<CaseAudit>(`/api/cases/${caseId}/audit`),

  backgroundJob: (jobId: number) => request<BackgroundJob>(`/api/jobs/${jobId}`),
  retryBackgroundJob: (jobId: number) => post<BackgroundJob>(`/api/jobs/${jobId}/retry`),

  // Case naming + episode identity
  caseNaming: (caseId: number) => request<CaseNaming>(`/api/cases/${caseId}/naming`),
  generateNaming: async (caseId: number, languages?: NamingLanguage[]) => {
    const started = await post<JobStartResponse>(`/api/cases/${caseId}/naming/generate`, { languages: languages ?? null });
    return (await pollBackgroundJob(started.job_id, { timeoutMs: 120_000 })).result;
  },
  manualTitle: (caseId: number, language: NamingLanguage, title: string) =>
    post<TitleCandidate>(`/api/cases/${caseId}/naming/manual`, { language, title }),
  approveTitle: (caseId: number, candidateId: number, revise = false) =>
    post<EpisodeIdentity>(`/api/cases/${caseId}/naming/${candidateId}/approve`, { revise }),

  // Thumbnails
  thumbnails: (caseId: number, language: NamingLanguage) =>
    request<ThumbnailRecord[]>(`/api/cases/${caseId}/thumbnails${query({ language })}`),
  thumbnailOptions: (caseId: number, language: NamingLanguage) =>
    request<ThumbnailOptions>(`/api/cases/${caseId}/thumbnails/options${query({ language })}`),
  setThumbnailOutfit: (caseId: number, language: NamingLanguage, outfit_id: string) =>
    patch<{ case_id: number; language: NamingLanguage; outfit_id: string }>(`/api/cases/${caseId}/thumbnails/outfit`, { language, outfit_id }),
  composeThumbnail: (
    caseId: number,
    payload: {
      language: NamingLanguage;
      side?: "left" | "right";
      pose?: string;
      size?: "large" | "xl";
      primary_asset_id?: number;
      text?: string;
    },
  ) => post<ThumbnailRecord>(`/api/cases/${caseId}/thumbnails`, payload),
  decideThumbnail: (id: number, approve: boolean, override = false) =>
    post<ThumbnailRecord>(`/api/thumbnails/${id}/decision`, { approve, override }),

  monitorStatus: () => request<MonitorStatus>("/api/monitor"),
  /** Starts a monitor run in the background (202); follow it via `monitorStatus`. */
  runMonitor: () => post<{ started: boolean }>("/api/monitor/run"),
  monitorRun: (runId: number) =>
    request<MonitorRun & { checks: StatusCheck[] }>(`/api/monitor/runs/${runId}`),

  listFilms: (params?: { case_id?: number; state?: string; status?: string; language?: string }) =>
    request<FilmListItem[]>(
      `/api/films${query({
        case_id: params?.case_id,
        state: params?.state,
        status: params?.status,
        language: params?.language,
      })}`,
    ),
  getFilm: (videoId: number) =>
    request<FilmListItem & { follow_ups: Film[] }>(`/api/films/${videoId}`),
  publishFilm: (videoId: number, payload: PublishFilmPayload) =>
    post<FilmListItem & { follow_ups: Film[] }>(`/api/films/${videoId}/publish`, payload),
  archiveFilm: (videoId: number) =>
    post<FilmListItem & { follow_ups: Film[] }>(`/api/films/${videoId}/archive`),
  approvalBundles: (caseId: number) => request<ApprovalBundle[]>(`/api/cases/${caseId}/approval-bundles`),
  approvalBundle: (caseId: number, language: string) =>
    request<ApprovalBundle>(`/api/cases/${caseId}/approval-bundles/${language}`),
  decideApprovalBundleItem: (caseId: number, language: string, itemType: string, itemId: number, decision: string) =>
    post<ApprovalBundle>(`/api/cases/${caseId}/approval-bundles/${language}/items/${itemType}/${itemId}/${decision}`),
  approveApprovalBundle: (caseId: number, language: string) =>
    post<ApprovalBundle>(`/api/cases/${caseId}/approval-bundles/${language}/approve`),
  uploadApprovalBundle: (caseId: number, language: string, payload?: { visibility?: "private" | "draft"; release_now?: boolean }) =>
    post<{ bundle: ApprovalBundle; upload_id: string; visibility: string }>(`/api/cases/${caseId}/approval-bundles/${language}/upload`, payload ?? {}),
  archive: (status: ArchiveFilter = "ALL") =>
    request<ArchiveResponse>(`/api/archive${query({ status })}`),
  videoCostSummary: () => request<VideoCostSummary>("/api/costs/videos"),
  videoCostDetail: (videoId: number) => request<VideoCostDetail>(`/api/costs/videos/${videoId}`),

  followUps: (state: FollowUpState | "all" = "pending") =>
    request<FollowUpCandidate[]>(`/api/follow-ups${query({ state })}`),
  /** The user's yes: starts exactly one follow-up documentary job. */
  approveFollowUp: (id: number, payload: ApproveFollowUpPayload) =>
    post<{ follow_up: FollowUpCandidate; job: DocumentaryJob }>(`/api/follow-ups/${id}/approve`, payload),
  dismissFollowUp: (id: number) => post<FollowUpCandidate>(`/api/follow-ups/${id}/dismiss`),

  listSources: (caseId: number) => request<Source[]>(`/api/cases/${caseId}/sources`),
  research: (caseId: number) => request<{ safety?: { blocked?: Record<string, number>; dropped?: Record<string, number> }; research_error?: string | null }>(`/api/cases/${caseId}/research`),
  corpusSearch: (caseId: number, q: string, language?: string, limit = 10) => {
    const params = new URLSearchParams({ q, limit: String(limit) });
    if (language) params.set("language", language);
    return request<CorpusSearchResponse>(
      `/api/cases/${caseId}/corpus-search?${params.toString()}`,
      { timeoutMs: 120_000 },
    );
  },
  caseSource: (caseId: number, sourceId: number) =>
    request<SourceDetail>(`/api/cases/${caseId}/sources/${sourceId}`),
  addSource: (caseId: number, payload: AddSourcePayload) =>
    post<{ id: number }>(`/api/cases/${caseId}/sources`, payload),
  deleteSource: (caseId: number, sourceId: number) =>
    request<{ id: number; deleted: boolean }>(`/api/cases/${caseId}/sources/${sourceId}`, {
      method: "DELETE",
    }),

  runResearch: (caseId: number) =>
    post<JobStartResponse>(`/api/cases/${caseId}/research`),
  researchJob: (jobId: number) => request<ResearchJob>(`/api/research-jobs/${jobId}`),
  researchJobQueries: (jobId: number) =>
    request<ResearchQueryItem[]>(`/api/research-jobs/${jobId}/queries`),
  listResearchJobs: (caseId?: number) =>
    request<ResearchJob[]>(
      `/api/research-jobs${caseId != null ? `?case_id=${caseId}` : ""}`,
    ),
  researchProviderStatus: () =>
    request<ResearchProviderStatus>("/api/integrations/research/status"),
  searchEngineStatus: () =>
    request<SearchEngineStatus>("/api/integrations/research/status"),
  apimasterStatus: () =>
    request<ApimasterStatus>("/api/integrations/apimaster/status"),
  listFacts: (caseId: number) => request<Fact[]>(`/api/cases/${caseId}/facts`),
  listTimeline: (caseId: number) => request<Fact[]>(`/api/cases/${caseId}/timeline`),
  listContradictions: (caseId: number) =>
    request<Contradiction[]>(`/api/cases/${caseId}/contradictions`),

  listStories: (caseId: number) => request<StoryMeta[]>(`/api/cases/${caseId}/stories`),
  getStoryVersion: (caseId: number, versionId: number) =>
    request<StoryFull>(`/api/cases/${caseId}/stories/${versionId}`),

  researchLanguages: (caseId: number) =>
    request<ResearchLanguages>(`/api/cases/${caseId}/research/languages`),
  researchCapacity: (caseId: number, targetMinutes = 45) =>
    request<NarrativeCapacity>(
      `/api/cases/${caseId}/research/capacity?target_minutes=${targetMinutes}`,
    ),
  researchDepth: (caseId: number, targetMinutes = 45) =>
    request<ResearchDepth>(
      `/api/cases/${caseId}/research/depth?target_minutes=${targetMinutes}`,
    ),
  sourceChunks: (caseId: number, sourceId: number) =>
    request<SourceChunk[]>(`/api/cases/${caseId}/sources/${sourceId}/chunks`),
  researchFollowup: (caseId: number, targetMinutes = 45) =>
    request<{ job_id: number; gap_plan: unknown }>(
      `/api/cases/${caseId}/research/followup?target_minutes=${targetMinutes}`,
      { method: "POST" },
    ),
  languagePipeline: (caseId: number, text = false) =>
    request<LanguagePipelineState>(`/api/cases/${caseId}/language-pipeline${text ? "?text=true" : ""}`),
  languagePipelineEstimate: (caseId: number, requestedMinutes: number) =>
    request<PipelineEstimate>(
      `/api/cases/${caseId}/language-pipeline/estimate?requested_minutes=${requestedMinutes}`,
    ),
  runLanguagePipeline: (caseId: number, payload: { languages?: string[]; requested_minutes?: number; tone?: string }) =>
    post<{ job_id: number; status: string; languages: string[]; requested_minutes: number }>(
      `/api/cases/${caseId}/language-pipeline/run`,
      payload,
    ),
  improveFinal: (caseId: number, language: string, instruction: string, requestedMinutes?: number) =>
    post<{ job_id: number; status: string }>(
      `/api/cases/${caseId}/language-pipeline/${language}/improve`,
      { instruction, requested_minutes: requestedMinutes },
    ),
  glossary: (caseId: number) =>
    request<GlossaryView>(`/api/cases/${caseId}/language-pipeline/glossary`),
  proposeGlossary: (caseId: number) =>
    post<GlossaryView>(`/api/cases/${caseId}/language-pipeline/glossary/propose`),
  editGlossary: (caseId: number, language: string, entity: string, spellings: string[]) =>
    put<GlossaryView>(`/api/cases/${caseId}/language-pipeline/glossary/${language}`, { entity, spellings }),
  approveGlossary: (caseId: number, language: string, approvedBy = "operator") =>
    post<GlossaryView>(`/api/cases/${caseId}/language-pipeline/glossary/${language}/approve`, {
      approved_by: approvedBy,
    }),
  getFinal: (caseId: number, language: string) =>
    request<PipelineStage>(`/api/cases/${caseId}/language-pipeline/${language}/final`),
  approveFinal: (caseId: number, language: string, approvedBy = "operator") =>
    post<PipelineStage>(`/api/cases/${caseId}/language-pipeline/${language}/approve`, {
      approved_by: approvedBy,
    }),

  startVideoResearch: (caseId: number) =>
    post<JobStartResponse>(`/api/cases/${caseId}/video-research`),
  listVideos: (caseId: number) =>
    request<VideoSourceItem[]>(`/api/cases/${caseId}/videos`),
  getVideo: (caseId: number, videoId: number) =>
    request<VideoDetail>(`/api/cases/${caseId}/videos/${videoId}`),
  listClaimClusters: (caseId: number) =>
    request<ClaimClusterItem[]>(`/api/cases/${caseId}/claim-clusters`),
  getDossier: (caseId: number) =>
    request<CaseDossier>(`/api/cases/${caseId}/dossier`),

  caseAgentRuns: (caseId: number) => request<AgentRun[]>(`/api/cases/${caseId}/agent-runs`),
  allAgentRuns: () => request<AgentRun[]>("/api/agent-runs"),

  settingsStatus: () => request<SettingsStatus>("/api/settings/status"),
  dbOverview: () => request<DbOverview>("/api/db/overview"),

  // Documentary production
  documentarySettings: () => request<DocumentarySettings>("/api/documentary/settings"),
  studios: () => request<StudiosResponse>("/api/studios"),
  updateStudio: (language: string, payload: StudioPatch) =>
    patch<StudiosResponse & { validation: StudioValidation }>(`/api/studios/${language}`, payload),
  syncStudios: () =>
    post<{ changed: { id: string }[]; validation: Record<string, StudioValidation> }>(
      "/api/studios/sync",
    ),
  /** Chapter titles, film title and timeline labels (null before the first run). */
  chapters: (caseId: number, versionId?: number | null) =>
    nullIfNotFound(
      request<ChapterPlanRecord>(
        `/api/cases/${caseId}/documentary/chapters${query({ version_id: versionId ?? undefined })}`,
      ),
    ),
  hostScenes: (params: { case_id?: number; language?: string } = {}) =>
    request<HostScene[]>(`/api/host-scenes${query(params)}`),
  hostSceneOutfit: (sceneId: number) => request<HostSceneOutfit>(`/api/host-scenes/${sceneId}/outfit`),
  chooseSceneOutfit: (sceneId: number, body: { option_key: string | null; item_id?: number; create_host: boolean }) =>
    post<{ scene: HostScene; started: boolean; outfit: { id: number; name: string } | null }>(
      `/api/host-scenes/${sceneId}/outfit`, body),
  hostSectionOutfits: (caseId: number, language: string) =>
    request<HostSectionOutfits>(`/api/cases/${caseId}/host-section-outfits${query({ language })}`),
  chooseSectionOutfit: (caseId: number, body: { language: string; section: string; option_key: string | null; item_id?: number }) =>
    post<Omit<HostSectionOutfits, "options">>(`/api/cases/${caseId}/host-section-outfits`, body),
  runHostScene: (id: number, until: "voice" | "avatar") =>
    post<HostScene>(`/api/host-scenes/${id}/run`, { until }),
  blockReview: (versionId: number) => request<BlockReview>(`/api/documentary/versions/${versionId}/block-review`),
  openBlockReview: (versionId: number) => post<BlockReviewOverview>(`/api/documentary/versions/${versionId}/block-review/open`),
  editBlock: (versionId: number, blockId: string, body: { text?: string; words: { n: number; surface?: string; finglish?: string }[] }) =>
    put<BlockReviewBlock>(`/api/documentary/versions/${versionId}/block-review/blocks/${encodeURIComponent(blockId)}`, body),
  sendBlock: (versionId: number, blockId: string, again = false) =>
    request<BlockReviewBlock>(`/api/documentary/versions/${versionId}/block-review/blocks/${encodeURIComponent(blockId)}/send`,
      { method: "POST", body: JSON.stringify({ again }), timeoutMs: 600_000 }),
  removeBlock: (versionId: number, blockId: string) =>
    request<BlockReviewOverview>(`/api/documentary/versions/${versionId}/block-review/blocks/${encodeURIComponent(blockId)}`, { method: "DELETE" }),
  replaceInBlocks: (versionId: number, body: { find: string; replace: string; apply: boolean }) =>
    post<BlockReviewReplace>(`/api/documentary/versions/${versionId}/block-review/replace`, body),
  sendAllBlocks: (versionId: number) =>
    request<BlockReviewOverview & { sent: string[]; failed: { block_id: string; error: string }[] }>(
      `/api/documentary/versions/${versionId}/block-review/send-all`, { method: "POST", body: "{}", timeoutMs: 1_800_000 }),
  activateTake: (versionId: number, blockId: string, takeNo: number) =>
    post<BlockReviewBlock>(`/api/documentary/versions/${versionId}/block-review/blocks/${encodeURIComponent(blockId)}/takes/${takeNo}/activate`),
  assembleBlockReview: (versionId: number) =>
    request<BlockReviewOverview>(`/api/documentary/versions/${versionId}/block-review/assemble`, { method: "POST", body: "{}", timeoutMs: 2_400_000 }),
  approveBlockReview: (versionId: number, note?: string) =>
    request<BlockReviewOverview>(`/api/documentary/versions/${versionId}/block-review/approve`,
      { method: "POST", body: JSON.stringify({ note: note ?? null }), timeoutMs: 2_400_000 }),
  hostReview: (versionId: number) => request<BlockReview>(`/api/documentary/versions/${versionId}/host-voice-review`),
  openHostReview: (versionId: number) => post<BlockReviewOverview>(`/api/documentary/versions/${versionId}/host-voice-review/open`),
  editHostBlock: (versionId: number, blockId: string, body: { text?: string; words: { n: number; surface?: string; finglish?: string }[] }) =>
    put<BlockReviewBlock>(`/api/documentary/versions/${versionId}/host-voice-review/blocks/${encodeURIComponent(blockId)}`, body),
  sendHostBlock: (versionId: number, blockId: string, again = false) =>
    request<BlockReviewBlock>(`/api/documentary/versions/${versionId}/host-voice-review/blocks/${encodeURIComponent(blockId)}/send`,
      { method: "POST", body: JSON.stringify({ again }), timeoutMs: 600_000 }),
  replaceInHostBlocks: (versionId: number, body: { find: string; replace: string; apply: boolean }) =>
    post<BlockReviewReplace>(`/api/documentary/versions/${versionId}/host-voice-review/replace`, body),
  sendAllHostBlocks: (versionId: number) =>
    request<BlockReviewOverview & { sent: string[]; failed: { block_id: string; error: string }[] }>(
      `/api/documentary/versions/${versionId}/host-voice-review/send-all`, { method: "POST", body: "{}", timeoutMs: 1_800_000 }),
  activateHostTake: (versionId: number, blockId: string, takeNo: number) =>
    post<BlockReviewBlock>(`/api/documentary/versions/${versionId}/host-voice-review/blocks/${encodeURIComponent(blockId)}/takes/${takeNo}/activate`),
  openings: (caseId: number) => request<OpeningsOverview>(`/api/cases/${caseId}/openings`),
  filmDescriptions: (caseId: number) => request<DescriptionsOverview>(`/api/cases/${caseId}/descriptions`),
  refreshFilmDescriptions: (caseId: number) => request<DescriptionsOverview>(`/api/cases/${caseId}/descriptions/refresh`, { method: "POST", body: "{}" }),
  saveFilmDescription: (caseId: number, language: string, text: string | null) => put<DescriptionsOverview>(`/api/cases/${caseId}/descriptions/${language}`, { text }),
  regenerateFilmDescription: (caseId: number, language: string) =>
    request<DescriptionsOverview>(`/api/cases/${caseId}/descriptions/${language}/regenerate`, { method: "POST", body: "{}", timeoutMs: 600_000 }),
  filmTitles: (caseId: number) => request<TitlesOverview>(`/api/cases/${caseId}/titles`),
  youtubeChapters: (caseId: number) => request<YoutubeChaptersOverview>(`/api/cases/${caseId}/chapters/youtube`),
  refreshYoutubeChapters: (caseId: number) => request<YoutubeChaptersOverview>(`/api/cases/${caseId}/chapters/youtube/refresh`, { method: "POST", body: "{}" }),
  planYoutubeChapters: (caseId: number, languages: string[] | null) =>
    request<YoutubeChaptersOverview>(`/api/cases/${caseId}/chapters/youtube/plan`, { method: "POST", body: JSON.stringify({ languages }), timeoutMs: 900_000 }),
  tags: (caseId: number) => request<TagsOverview>(`/api/cases/${caseId}/tags`),
  generateTags: (caseId: number, languages: string[] | null, force: boolean) =>
    request<TagsOverview>(`/api/cases/${caseId}/tags/generate`, { method: "POST", body: JSON.stringify({ languages, force }), timeoutMs: 900_000 }),
  generateTagsFor: (caseId: number, language: string) =>
    request<TagSetView>(`/api/cases/${caseId}/tags/${language}/generate`, { method: "POST", body: "{}", timeoutMs: 600_000 }),
  checkTags: (caseId: number, language: string, tags: TagItem[]) =>
    request<TagReport>(`/api/cases/${caseId}/tags/${language}/check`, { method: "POST", body: JSON.stringify({ tags }) }),
  saveTags: (caseId: number, language: string, tags: TagItem[]) => put<TagSetView>(`/api/cases/${caseId}/tags/${language}`, { tags }),
  approveTags: (caseId: number, language: string) => request<TagSetView>(`/api/cases/${caseId}/tags/${language}/approve`, { method: "POST", body: "{}" }),
  rejectTags: (caseId: number, language: string) => request<TagSetView>(`/api/cases/${caseId}/tags/${language}/reject`, { method: "POST", body: "{}" }),
  useTagSuggestion: (caseId: number, language: string) => request<TagSetView>(`/api/cases/${caseId}/tags/${language}/candidate/use`, { method: "POST", body: "{}" }),
  dropTagSuggestion: (caseId: number, language: string) => request<TagSetView>(`/api/cases/${caseId}/tags/${language}/candidate/drop`, { method: "POST", body: "{}" }),
  coversSummary: (caseId: number) => request<CoversSummary>(`/api/cases/${caseId}/covers/summary`),
  covers: (caseId: number, language: string) => request<CoversOverview>(`/api/cases/${caseId}/covers/${language}`),
  changeCover: (caseId: number, language: string, key: string, body: { title: string }) =>
    put<CoverItem>(`/api/cases/${caseId}/covers/${language}/${key}`, body),
  skipCover: (caseId: number, language: string, key: string) => post<CoverItem>(`/api/cases/${caseId}/covers/${language}/${key}/skip`),
  openingReview: (versionId: number) => request<BlockReview>(`/api/documentary/versions/${versionId}/opening-voice-review`),
  openOpeningReview: (versionId: number) => post<BlockReviewOverview>(`/api/documentary/versions/${versionId}/opening-voice-review/open`),
  editOpeningBlock: (versionId: number, blockId: string, body: { text?: string; words: { n: number; surface?: string; finglish?: string }[] }) =>
    put<BlockReviewBlock>(`/api/documentary/versions/${versionId}/opening-voice-review/blocks/${encodeURIComponent(blockId)}`, body),
  sendOpeningBlock: (versionId: number, blockId: string, again = false) =>
    request<BlockReviewBlock>(`/api/documentary/versions/${versionId}/opening-voice-review/blocks/${encodeURIComponent(blockId)}/send`,
      { method: "POST", body: JSON.stringify({ again }), timeoutMs: 600_000 }),
  replaceInOpeningBlocks: (versionId: number, body: { find: string; replace: string; apply: boolean }) =>
    post<BlockReviewReplace>(`/api/documentary/versions/${versionId}/opening-voice-review/replace`, body),
  sendAllOpeningBlocks: (versionId: number) =>
    request<BlockReviewOverview & { sent: string[]; failed: { block_id: string; error: string }[] }>(
      `/api/documentary/versions/${versionId}/opening-voice-review/send-all`, { method: "POST", body: "{}", timeoutMs: 1_800_000 }),
  activateOpeningTake: (versionId: number, blockId: string, takeNo: number) =>
    post<BlockReviewBlock>(`/api/documentary/versions/${versionId}/opening-voice-review/blocks/${encodeURIComponent(blockId)}/takes/${takeNo}/activate`),
  clipsReview: (versionId: number) => request<BlockReview>(`/api/documentary/versions/${versionId}/clip-voice-review`),
  openClipsReview: (versionId: number) => post<BlockReviewOverview>(`/api/documentary/versions/${versionId}/clip-voice-review/open`),
  dramaReview: (versionId: number) => request<BlockReview>(`/api/documentary/versions/${versionId}/drama-voice-review`),
  openDramaReview: (versionId: number) => post<BlockReviewOverview>(`/api/documentary/versions/${versionId}/drama-voice-review/open`),
  editDramaBlock: (versionId: number, blockId: string, body: { text?: string; words: { n: number; surface?: string; finglish?: string }[] }) =>
    put<BlockReviewBlock>(`/api/documentary/versions/${versionId}/drama-voice-review/blocks/${encodeURIComponent(blockId)}`, body),
  sendDramaBlock: (versionId: number, blockId: string, again = false) =>
    request<BlockReviewBlock>(`/api/documentary/versions/${versionId}/drama-voice-review/blocks/${encodeURIComponent(blockId)}/send`,
      { method: "POST", body: JSON.stringify({ again }), timeoutMs: 600_000 }),
  replaceInDramaBlocks: (versionId: number, body: { find: string; replace: string; apply: boolean }) =>
    post<BlockReviewReplace>(`/api/documentary/versions/${versionId}/drama-voice-review/replace`, body),
  sendAllDramaBlocks: (versionId: number) =>
    request<BlockReviewOverview & { sent: string[]; failed: { block_id: string; error: string }[] }>(
      `/api/documentary/versions/${versionId}/drama-voice-review/send-all`, { method: "POST", body: "{}", timeoutMs: 1_800_000 }),
  activateDramaTake: (versionId: number, blockId: string, takeNo: number) =>
    post<BlockReviewBlock>(`/api/documentary/versions/${versionId}/drama-voice-review/blocks/${encodeURIComponent(blockId)}/takes/${takeNo}/activate`),
  editDramaLine: (versionId: number, blockId: string, body: { text?: string; tone?: string; tag?: string; role?: string; voice?: string; perspective?: string; interrupted?: boolean }) =>
    put<{ ok: boolean }>(`/api/documentary/versions/${versionId}/drama-voice-review/blocks/${encodeURIComponent(blockId)}/line`, body),
  deleteDramaLine: (versionId: number, blockId: string) =>
    request<{ ok: boolean }>(`/api/documentary/versions/${versionId}/drama-voice-review/blocks/${encodeURIComponent(blockId)}`, { method: "DELETE" }),
  restoreDramaLine: (versionId: number, blockId: string) =>
    post<{ ok: boolean }>(`/api/documentary/versions/${versionId}/drama-voice-review/blocks/${encodeURIComponent(blockId)}/restore`),
  addDramaLine: (versionId: number, blockId: string, body: { role: string; text: string; tone?: string; tag?: string; voice?: string }) =>
    post<{ ok: boolean; block_id: string }>(`/api/documentary/versions/${versionId}/drama-voice-review/blocks/${encodeURIComponent(blockId)}/after`, body),
  finishDramaReview: (versionId: number) => post<BlockReviewOverview>(`/api/documentary/versions/${versionId}/drama-voice-review/finish`),
  reopenDramaReview: (versionId: number) => post<BlockReviewOverview>(`/api/documentary/versions/${versionId}/drama-voice-review/reopen`),
  audioDrama: (caseId: number, language = "fa") => request<{ version_id: number; language: string; review_status: string | null }>(`/api/cases/${caseId}/audio-drama?language=${language}`),
  finishHostReview: (versionId: number) => post<BlockReviewOverview>(`/api/documentary/versions/${versionId}/host-voice-review/finish`),
  reopenHostReview: (versionId: number) => post<BlockReviewOverview>(`/api/documentary/versions/${versionId}/host-voice-review/reopen`),
  finishOpeningReview: (versionId: number) => post<BlockReviewOverview>(`/api/documentary/versions/${versionId}/opening-voice-review/finish`),
  reopenOpeningReview: (versionId: number) => post<BlockReviewOverview>(`/api/documentary/versions/${versionId}/opening-voice-review/reopen`),
  finishClipsReview: (versionId: number) => post<BlockReviewOverview>(`/api/documentary/versions/${versionId}/clip-voice-review/finish`),
  reopenClipsReview: (versionId: number) => post<BlockReviewOverview>(`/api/documentary/versions/${versionId}/clip-voice-review/reopen`),
  editClipsBlock: (versionId: number, blockId: string, body: { text?: string; words: { n: number; surface?: string; finglish?: string }[] }) =>
    put<BlockReviewBlock>(`/api/documentary/versions/${versionId}/clip-voice-review/blocks/${encodeURIComponent(blockId)}`, body),
  sendClipsBlock: (versionId: number, blockId: string, again = false) =>
    request<BlockReviewBlock>(`/api/documentary/versions/${versionId}/clip-voice-review/blocks/${encodeURIComponent(blockId)}/send`,
      { method: "POST", body: JSON.stringify({ again }), timeoutMs: 600_000 }),
  replaceInClipsBlocks: (versionId: number, body: { find: string; replace: string; apply: boolean }) =>
    post<BlockReviewReplace>(`/api/documentary/versions/${versionId}/clip-voice-review/replace`, body),
  sendAllClipsBlocks: (versionId: number) =>
    request<BlockReviewOverview & { sent: string[]; failed: { block_id: string; error: string }[] }>(
      `/api/documentary/versions/${versionId}/clip-voice-review/send-all`, { method: "POST", body: "{}", timeoutMs: 1_800_000 }),
  activateClipsTake: (versionId: number, blockId: string, takeNo: number) =>
    post<BlockReviewBlock>(`/api/documentary/versions/${versionId}/clip-voice-review/blocks/${encodeURIComponent(blockId)}/takes/${takeNo}/activate`),
  blockReviewStatus: (caseId: number, language?: string) =>
    request<BlockReviewStatus>(`/api/cases/${caseId}/voice-review-status${language ? `?language=${encodeURIComponent(language)}` : ""}`),
  documentaryOverview: (caseId: number, versionId?: number | null, language?: string | null) =>
    request<DocumentaryOverview>(
      `/api/cases/${caseId}/documentary${query({ version_id: versionId ?? undefined, language: language ?? undefined })}`,
    ),
  startDocumentaryJob: (caseId: number, payload: DocumentaryJobRequest) =>
    post<DocumentaryJob>(`/api/cases/${caseId}/documentary/jobs`, payload),
  caseDocumentaryJobs: (caseId: number) =>
    request<DocumentaryJob[]>(`/api/cases/${caseId}/documentary/jobs`),
  documentaryJob: (jobId: number) => request<DocumentaryJob>(`/api/documentary/jobs/${jobId}`),
  documentaryDryRun: (caseId: number, languages = ["en"], pilot_seconds?: number) =>
    post<DocumentaryDryRunResult>(`/api/cases/${caseId}/documentary/dry-run`, {
      languages,
      ...(pilot_seconds != null ? { pilot_seconds } : {}),
    }),
  stageControlState: (caseId: number, stage: string, jobId?: number) =>
    request<StageControlState>(
      `/api/documentary/${caseId}/stage-control/${encodeURIComponent(stage)}${jobQuery(jobId)}`,
    ),
  stageControlPreview: (
    caseId: number,
    payload: { stage: string; action: StageControlAction; prompt?: string; edit?: Record<string, unknown>; job_id?: number },
  ) => post<StageControlPreview>(`/api/documentary/${caseId}/stage-control/preview`, payload),
  stageControlApply: (caseId: number, previewId: number) =>
    post<StageControlApplyResult>(`/api/documentary/${caseId}/stage-control/apply`, { preview_id: previewId }),
  stageControlResult: (caseId: number, previewId: number) =>
    request<StageControlOperationResult>(
      `/api/documentary/${caseId}/stage-control/result/${previewId}`,
    ),
  stageControlAudit: (caseId: number, stage?: string, language?: string, jobId?: number) => {
    const params = new URLSearchParams();
    if (stage) params.set("stage", stage);
    if (language) params.set("language", language);
    if (jobId != null) params.set("job_id", String(jobId));
    const suffix = params.toString() ? `?${params}` : "";
    return request<StageControlAuditEvent[]>(
      `/api/documentary/${caseId}/stage-control/audit${suffix}`,
    );
  },
  caseControlPreview: (caseId: number, action: CaseControlAction, targetId: number) =>
    post<CaseControlPreview>(`/api/cases/${caseId}/control/preview`, {
      action,
      target_id: targetId,
    }),
  caseControlApply: (caseId: number, previewId: number) =>
    post<CaseControlApplyResult>(`/api/cases/${caseId}/control/apply`, { preview_id: previewId }),
  setStageAutomatic: (caseId: number, stage: string, enabled: boolean, jobId?: number) =>
    post<{ case_id: number; stage: string; automatic: boolean; mode: string }>(
      `/api/documentary/${caseId}/stage-control/automatic`,
      { stage, enabled, job_id: jobId },
    ),
  listDocumentaryJobs: (limit = 20) =>
    request<DocumentaryJobListItem[]>(`/api/documentary/jobs?limit=${limit}`),
  startDocumentaryBatch: (payload: DocumentaryBatchRequest) =>
    post<DocumentaryBatchStart>("/api/documentary/batch", payload),
  documentaryBatch: (batchId: string) =>
    request<DocumentaryBatch>(`/api/documentary/batches/${encodeURIComponent(batchId)}`),
  documentaryScheduler: () => request<DocumentaryScheduler>("/api/documentary/scheduler"),
  cancelDocumentaryJob: (jobId: number) =>
    post<DocumentaryJob>(`/api/documentary/jobs/${jobId}/cancel`),
  resumeDocumentaryJob: (jobId: number) =>
    post<DocumentaryJob>(`/api/documentary/jobs/${jobId}/resume`),
  documentaryProduction: (caseId: number, language: string, versionId?: number | null) =>
    request<Production>(
      `/api/cases/${caseId}/documentary/production/${language}` +
        (versionId != null ? `?version_id=${versionId}` : ""),
    ),
  musicLibrary: () => request<MusicTrack[]>("/api/documentary/music"),
  storyVoice: (caseId: number, versionId: number) =>
    request<VoiceManifest>(`/api/cases/${caseId}/stories/${versionId}/voice`),
  voiceDynamics: (caseId: number, versionId: number) =>
    request<VoiceDynamics>(`/api/cases/${caseId}/stories/${versionId}/voice/dynamics`),
  eqPreview: (
    caseId: number,
    versionId: number,
    payload: {
      enabled?: boolean;
      strength?: number;
      max_atten_db?: number;
      deesser_enabled?: boolean;
      deesser_strength?: number;
      seconds?: number;
    },
  ) =>
    post<EQPreviewResponse>(
      `/api/cases/${caseId}/stories/${versionId}/voice/eq-preview`,
      payload,
    ),
  updateDynamicEq: (payload: {
    enabled?: boolean;
    strength?: number;
    max_atten_db?: number;
    deesser_enabled?: boolean;
    deesser_strength?: number;
  }) =>
    request<{ dynamic_eq: DynamicEQSettings; note: string }>(
      "/api/documentary/settings/dynamic-eq",
      { method: "PATCH", body: JSON.stringify(payload) },
    ),
  voicePerformance: (versionId: number) =>
    request<VoicePerformance>(`/api/documentary/versions/${versionId}/voice-performance`),
  // Directs every requested sentence with the model (a whole film is many
  // calls): no client timeout, like story generation.
  directVoicePerformance: (versionId: number, beatIds: string[] | null) =>
    request<VoicePerformance>(`/api/documentary/versions/${versionId}/voice-performance`, {
      method: "POST",
      body: JSON.stringify({ beat_ids: beatIds }),
      timeoutMs: 0,
    }),
  speechStructure: (versionId: number) =>
    request<SpeechStructure>(`/api/documentary/versions/${versionId}/speech`),

  listVisuals: (caseId: number, filters: VisualFilters = {}) => {
    const qs = new URLSearchParams();
    for (const [key, value] of Object.entries(filters)) if (value) qs.set(key, value);
    const suffix = qs.toString() ? `?${qs}` : "";
    return request<VisualAsset[]>(`/api/cases/${caseId}/visuals${suffix}`);
  },
  updateVisual: (assetId: number, payload: VisualUpdate) =>
    patch<VisualAsset>(`/api/visuals/${assetId}`, payload),
  storyPlan: (caseId: number, language: string) =>
    request<StoryPlan>(`/api/cases/${caseId}/story-plan?language=${language}`),
  createStoryPlan: (caseId: number, payload: { target_minutes: number; language: string; instruction?: string }) =>
    request<StoryPlan>(`/api/cases/${caseId}/story-plan`, {
      method: "POST", body: JSON.stringify(payload), timeoutMs: 600_000,
    }),
  previewStoryPlan: (planId: number, payload: { action: "redo" | "edit"; instruction?: string }) =>
    post<StoryPlanPreview>(`/api/story-plans/${planId}/preview`, payload),
  redoStoryPlan: (planId: number, payload: { token: string; instruction: string }) =>
    request<StoryPlan>(`/api/story-plans/${planId}/redo`, {
      method: "POST", body: JSON.stringify(payload), timeoutMs: 600_000,
    }),
  approveStoryPlan: (planId: number, approvedBy: string) =>
    post<StoryPlan>(`/api/story-plans/${planId}/approve`, { approved_by: approvedBy }),
  hostPlan: (caseId: number) =>
    request<HostPlanRecord>(`/api/cases/${caseId}/documentary/host-plan`),
  hostSegments: (versionId: number) =>
    request<HostSegmentsRecord>(`/api/documentary/versions/${versionId}/host`),
  // case controls: pause / resume / stop (keep|delete) / restore + audit + global stop
  caseControl: (caseId: number) =>
    request<CaseControlView>(`/api/cases/${caseId}/control`),
  caseTrashPreview: (caseId: number) =>
    request<TrashPreview>(`/api/cases/${caseId}/control/trash-preview`),
  pauseCase: (caseId: number, payload: { languages?: string[]; reason?: string }) =>
    post<CaseControlView>(`/api/cases/${caseId}/pause`, payload),
  resumeCase: (caseId: number) =>
    post<CaseControlView>(`/api/cases/${caseId}/resume`, {}),
  stopCase: (caseId: number, payload: { mode: "keep" | "delete"; confirm_name?: string; reason?: string }) =>
    post<CaseControlView>(`/api/cases/${caseId}/stop`, payload),
  restoreCase: (caseId: number) =>
    post<CaseControlView>(`/api/cases/${caseId}/restore`, {}),
  caseControlEvents: (caseId: number) =>
    request<CaseControlEvent[]>(`/api/cases/${caseId}/control/events`),
  globalStop: () => request<GlobalStopState>("/api/control/global"),
  englishFilmHold: () => request<EnglishFilmHold>("/api/control/english-film-hold"),
  releaseEnglishFilmHold: () => post<EnglishFilmHold>("/api/control/english-film-hold/release", {}),
  setGlobalStop: (active: boolean) =>
    post<GlobalStopState>("/api/control/global", { active }),
  controlTombstones: () => request<CaseTombstone[]>("/api/control/tombstones"),
  hostAppearances: (channel?: string) =>
    request<HostAppearanceItem[]>(`/api/host-appearances${channel ? `?channel=${encodeURIComponent(channel)}` : ""}`),
  hostMemories: (caseId: number) =>
    request<HostMemoryItem[]>(`/api/documentary/host/memory?case_id=${caseId}`),
  addHostMemory: (payload: { case_id: number; kind: string; text: string }) =>
    post<HostMemoryItem>("/api/documentary/host/memory", payload),
  updateHostMemory: (id: number, payload: { active?: boolean; text?: string }) =>
    patch<HostMemoryItem>(`/api/documentary/host/memory/${id}`, payload),
  deleteHostMemory: (id: number) =>
    request<{ id: number; deleted: boolean }>(`/api/documentary/host/memory/${id}`, { method: "DELETE" }),
  mediaLinks: (caseId: number) =>
    request<MediaLinkItem[]>(`/api/cases/${caseId}/media-links`),
  setMediaLinkStatus: (linkId: number, status: "new" | "dismissed") =>
    patch<MediaLinkItem>(`/api/media-links/${linkId}`, { status }),
  mediaCoverage: (caseId: number, language: string) =>
    request<MediaCoverage>(`/api/cases/${caseId}/documentary/media-coverage/${language}`),
  /** Record who approved an editorial_review_required picture for use. */
  approveEditorial: (assetId: number, approvedBy: string) =>
    post<VisualAsset>(`/api/visuals/${assetId}/approve-editorial`, { approved_by: approvedBy }),
  revokeEditorial: (assetId: number) =>
    request<VisualAsset>(`/api/visuals/${assetId}/approve-editorial`, { method: "DELETE" }),
  /** Cut a kept video by meaning again (when the segmenter failed). */
  cutVideoAgain: (assetId: number) =>
    request<VisualAsset & { pieces: number }>(`/api/visuals/${assetId}/cut-again`, {
      method: "POST",
    }),
  casePersons: (caseId: number) => request<{ key: string; name: string }[]>(`/api/cases/${caseId}/mvp/persons`),
  setPhotoPeople: (caseId: number, assetId: number, people: string[]) =>
    put<{ people: string[]; offered_for: number }>(`/api/cases/${caseId}/mvp/assets/${assetId}/people`, { people }),
  uploadVisual: (caseId: number, upload: VisualUpload) => {
    const form = new FormData();
    form.set("file", upload.file);
    if (upload.title.trim()) form.set("title", upload.title.trim());
    if (upload.caption.trim()) form.set("caption", upload.caption.trim());
    form.set("role", upload.role);
    form.set("rights", upload.rights);
    if (upload.people?.length) form.set("people", upload.people.join(","));
    if (upload.start && upload.start > 0) form.set("start", String(upload.start));
    // Empty headers drop the JSON content type: the browser sets the
    // multipart boundary itself.
    return request<VisualAsset>(`/api/cases/${caseId}/visuals/upload`, {
      method: "POST",
      body: form,
      headers: {},
    });
  },
};

export interface PollOptions {
  intervalMs?: number;
  timeoutMs?: number;
  /** Called on every poll cycle with the latest job snapshot. */
  onUpdate?: (job: ResearchJob) => void;
  /** Abort the polling loop (e.g. on component unmount). */
  signal?: AbortSignal;
}

export async function pollResearchJob(
  jobId: number,
  { intervalMs = 4000, timeoutMs = 15 * 60 * 1000, onUpdate, signal }: PollOptions = {},
): Promise<ResearchJob> {
  const deadline = Date.now() + timeoutMs;
  for (;;) {
    if (signal?.aborted) throw new DOMException("Aborted", "AbortError");
    const job = await api.researchJob(jobId);
    onUpdate?.(job);
    if (job.status === "completed" || job.status === "failed") return job;
    if (Date.now() > deadline) {
      throw new ApiError(0, "Research job timed out. Check the Research page for its status.");
    }
    await new Promise((r, reject) => {
      const t = setTimeout(r, intervalMs);
      signal?.addEventListener(
        "abort",
        () => {
          clearTimeout(t);
          reject(new DOMException("Aborted", "AbortError"));
        },
        { once: true },
      );
    });
  }
}

export interface BackgroundPollOptions {
  intervalMs?: number;
  timeoutMs?: number;
  onUpdate?: (job: BackgroundJob) => void;
}

export async function pollBackgroundJob(
  jobId: number | null | undefined,
  { intervalMs = 1000, timeoutMs = 10 * 60 * 1000, onUpdate }: BackgroundPollOptions = {},
): Promise<BackgroundJob> {
  if (jobId == null) throw new ApiError(0, "The server did not return a background job id.");
  const deadline = Date.now() + timeoutMs;
  for (;;) {
    const job = await api.backgroundJob(jobId);
    onUpdate?.(job);
    if (job.status === "done") return job;
    if (job.status === "failed") {
      throw new ApiError(500, job.error ?? "Background job failed.", job);
    }
    if (Date.now() > deadline) throw new ApiError(0, "Background job timed out. Retry it from the job status.");
    await new Promise((resolve) => setTimeout(resolve, intervalMs));
  }
}


export type AuthSession = { authenticated: boolean; auth_required: boolean };

export const authApi = {
  session: () => request<AuthSession>("/api/auth/session"),
  login: (token: string) =>
    request<AuthSession>("/api/auth/login", { method: "POST", body: JSON.stringify({ token }) }),
  logout: () => request<AuthSession>("/api/auth/logout", { method: "POST" }),
};

export type OpsProvider = {
  host: string;
  calls: number;
  errors: number;
  tokens_in: number;
  tokens_out: number;
  cost_usd: number;
  p50_ms: number;
  p95_ms: number;
};
export type OpsSummary = {
  window_hours: number;
  total_calls: number;
  total_errors: number;
  total_cost_usd: number;
  providers: OpsProvider[];
  jobs: Record<string, number>;
};
export type OpsCall = {
  id: number;
  at: string | null;
  host: string;
  method: string;
  path: string;
  status: number | null;
  ok: boolean;
  duration_ms: number;
  tokens_in: number | null;
  tokens_out: number | null;
  cost_usd: number | null;
  error: string | null;
  request_id: string | null;
};

export const opsApi = {
  summary: (hours = 24) => request<OpsSummary>(`/api/ops/summary?hours=${hours}`),
  searchStatus: () => request<SearchEngineStatus>("/api/integrations/research/status"),
  calls: (opts: { onlyErrors?: boolean; limit?: number } = {}) =>
    request<OpsCall[]>(
      `/api/ops/provider-calls?limit=${opts.limit ?? 50}${opts.onlyErrors ? "&only_errors=true" : ""}`,
    ),
  overrides: () => request<OverrideRecord[]>("/api/overrides"),
};

/** `override_dict` of app/api/serializers.py — one human override of an
 * automated decision (the audit log). */
export interface OverrideRecord {
  id: number;
  created_at: string;
  actor: string | null;
  scope_type: string | null;
  scope_id: string | null;
  field: string | null;
  old_value: unknown;
  new_value: unknown;
  reason: string | null;
  reverted_at: string | null;
  reverted_by: string | null;
}

export type BackupSettings = {
  enabled: boolean;
  dir: string;
  every_hours: number;
  start_time: string;
  keep_last: number;
};
export type BackupRunRow = {
  id: number;
  started_at: string;
  finished_at: string | null;
  trigger: "manual" | "scheduled";
  status: "running" | "ok" | "failed";
  dest_dir: string;
  file_path: string | null;
  size_bytes: number | null;
  error: string | null;
};
export type ScriptBackup = {
  file_name: string;
  file_path: string;
  size_bytes: number;
  sha256: string;
  created_at: string;
};
export type BackupOverview = {
  settings: BackupSettings;
  database: string;
  script_backup_dir: string;
  folder_backups: ScriptBackup[];
  next_run_at: string | null;
  running: boolean;
  last_ok_at: string | null;
  runs: BackupRunRow[];
};

export const backupApi = {
  overview: () => request<BackupOverview>("/api/backup"),
  saveSettings: (s: BackupSettings) => put<BackupSettings>("/api/backup/settings", s),
  runNow: (dir: string) => request<BackupRunRow>("/api/backup/run", { method: "POST", body: JSON.stringify({ dir }) }),
};

export type MusicSourceMode = "create" | "library" | "create_if_missing";

export type MusicGroup = {
  kind: string;
  mood: string;
  tracks: number;
  never_used: number;
  uses: number;
  target: number | null;
  light: "green" | "amber" | "red" | null;
};

export type MusicMiss = {
  kind: string;
  mood: string;
  count: number;
  created: number;
  films: string[];
  situations: string[];
};

export type MusicSource = {
  mode: MusicSourceMode;
  modes: MusicSourceMode[];
  groups: MusicGroup[];
  misses: MusicMiss[];
  films_covered: number;
};

export type MusicTrackRow = {
  id: string;
  kind: string;
  mood: string;
  situation: string;
  tags: string[];
  usage_count: number;
  films_count: number;
  generated: boolean;
};

export type ClosingEstimate = {
  characters: number;
  voice_eur: number;
  seconds: number;
  avatar_eur: number;
  total_eur: number;
};

export type ClosingClipRow = {
  id: number;
  outfit: string;
  position: string;
  seconds: number;
  cost_eur: number;
  times_used: number;
  last_used_at: string | null;
  created_at: string;
};

export type ClosingLanguage = {
  target: number;
  variants: number;
  approved_looks: number;
  missing: number;
  sentences: string[];
  estimate_per_variant: ClosingEstimate;
  /** What a channel still lacks (voice, spoken wording) before a closing clip can be made for it. */
  not_configured?: string[];
  clips: ClosingClipRow[];
};

export type ClosingOverview = {
  settings: { use_stored: boolean; create_new: boolean };
  closing_order: "cta_then_identity" | "identity_then_cta";
  languages: Record<string, ClosingLanguage>;
};

export type ClosingCreateResult = {
  estimate: { variants: number; per_variant: ClosingEstimate; total_eur: number };
  created: { id: number; outfit: string; position: string; seconds: number; cost_eur: number }[];
  actual_eur?: number;
};

export const closingApi = {
  overview: () => request<ClosingOverview>("/api/closing-clips"),
  setSettings: (payload: { use_stored?: boolean; create_new?: boolean }) =>
    put<ClosingOverview["settings"]>("/api/closing-clips/settings", payload),
  createMissing: (language: string, caseId: number, confirm: boolean) =>
    post<ClosingCreateResult>("/api/closing-clips/create-missing", {
      language,
      case_id: caseId,
      confirm,
    }),
};

export const musicApi = {
  source: () => request<MusicSource>("/api/documentary/music/source"),
  tracks: () => request<MusicTrackRow[]>("/api/documentary/music"),
  setSource: (mode: MusicSourceMode) => put<{ mode: MusicSourceMode }>("/api/documentary/music/source", { mode }),
};

export type YouTubeClipsOverview = {
  enabled: boolean;
  max_clip_seconds: number;
  max_share: number;
  max_source_seconds: number;
};

export const youtubeClipsApi = {
  overview: () => request<YouTubeClipsOverview>("/api/documentary/visuals/youtube-clips"),
  setEnabled: (enabled: boolean) => put<{ enabled: boolean }>("/api/documentary/visuals/youtube-clips", { enabled }),
};

export const monitoringApi = {
  snapshot: (caseId: number) => request<MonitoringSnapshot>(`/api/cases/${caseId}/monitoring`),
  app: () => request<MonitoringAppSnapshot>("/api/monitoring"),
};

export const drawingApi = {
  overview: (caseId: number) => request<DrawingOverview>(`/api/cases/${caseId}/drawing`),
  create: (caseId: number) => post<DrawingOverview>(`/api/cases/${caseId}/drawing/create`, {}),
};

export const shortClipsApi = {
  overview: (caseId: number) => request<ShortClipsOverview>(`/api/cases/${caseId}/short-clips`),
};

export type VisualApproval = {
  state: "none" | "awaiting_owner" | "changed" | "approved"; open: boolean; reason?: string; approved_at?: string; note?: string | null;
  /** Pictures and clips added after the approval: they stay out of every film until the owner approves again. */
  unseen_items?: number; unseen_item_codes?: string[];
};

export type FilmItem = {
  asset_id: number; asset_code: string; kind: "photo" | "video" | "reconstruction"; asset_type: string; title: string | null; description: string | null; provider: string;
  source_name: string | null; source_url: string | null; source_title: string | null; parent_code: string | null;
  rights: string; rights_reason: string | null; licence: string | null; verification: string;
  relevance: { provably_about_the_case: boolean; why: string } | null;
  clip_start: number | null; clip_end: number | null; duration_seconds: number | null;
  moments: { beat_id: string; beat: string; requirement: string; function: string; need: string }[]; moment_count: number;
  unseen: boolean; film_state: string; film_state_reason: string;
  reconstruction: { category: string; transparency_class: string; label: string | null; continuity_key: string | null } | null;
  thumb_url: string; file_url: string;
};
export type FilmItems = { state: string; photos: FilmItem[]; videos: FilmItem[]; reconstructions: FilmItem[]; unseen: string[]; refused_videos?: string[] };
export type FilmItemShots = { script_id: number | null; shots: number; mapped: number; unmapped: { asset: string; start: number; kind: string; title: string | null }[] };

export const mvpApi = {
  visualApproval: (caseId: number) => request<VisualApproval>(`/api/cases/${caseId}/mvp/visual-approval`),
  filmItems: (caseId: number) => request<FilmItems>(`/api/cases/${caseId}/mvp/film-items`),
  filmItemShots: (caseId: number, scriptId?: number) => request<FilmItemShots>(`/api/cases/${caseId}/mvp/film-items/shots${scriptId ? `?script_id=${scriptId}` : ""}`),
  uploads: (caseId: number) => request<import("./types").UploadedMedia[]>(`/api/cases/${caseId}/mvp/uploads`),
  approveVisualPackage: (caseId: number, note?: string) => post<VisualApproval>(`/api/cases/${caseId}/mvp/visual-approval`, { note: note ?? null }),
  withdrawVisualApproval: (caseId: number) => request<VisualApproval>(`/api/cases/${caseId}/mvp/visual-approval`, { method: "DELETE" }),
  plan: (caseId: number) => request<MvpPlan>(`/api/cases/${caseId}/mvp/plan`),
  candidates: (caseId: number, status = "needs_review", beat?: string, cutOnly = false) =>
    request<MvpCandidateGroup[]>(
      `/api/cases/${caseId}/mvp/candidates?status=${status}&group=true&limit=5000${beat ? `&beat=${encodeURIComponent(beat)}` : ""}${cutOnly ? "&cut_only=true" : ""}`,
    ),
  saveSelection: (caseId: number, assetId: number, selection: { must_use?: boolean; draw_priority?: number | null; cover_photo?: boolean }) =>
    put<{ asset_id: number; must_use: boolean; draw_priority: number | null; cover_photo: boolean }>(
      `/api/cases/${caseId}/mvp/assets/${assetId}/selection`, selection),
  saveNote: (caseId: number, assetId: number, note: string) =>
    put<{ asset_id: number; owner_note: string | null }>(`/api/cases/${caseId}/mvp/assets/${assetId}/note`, { note }),
  decideGroup: (caseId: number, candidateIds: number[], decision: "approve" | "reject", overrideRights = false,
    note?: string) =>
    post<{ decided: number; skipped: number[]; decision: string }>(`/api/cases/${caseId}/mvp/candidates/decision`, {
      candidate_ids: candidateIds, decision, note, override_rights: overrideRights,
    }),
  gaps: (caseId: number, language = "en") =>
    request<MvpGaps>(`/api/cases/${caseId}/mvp/gaps?language=${language}`),
  rejectedMedia: (caseId: number) => request<RejectedMedia>(`/api/cases/${caseId}/mvp/rejected-media`),
  deleteRejectedMedia: (caseId: number, kind: "photo" | "video") =>
    request<RejectedMediaRemoved>(`/api/cases/${caseId}/mvp/rejected-media/${kind}`, { method: "DELETE" }),
  decideNeighbourCover: (caseId: number, approved: boolean) =>
    post<{ approved: boolean }>(`/api/cases/${caseId}/mvp/neighbour-cover`, { approved }),
  decideCandidate: (candidateId: number, decision: "approve" | "reject", note?: string) =>
    post<MvpCandidate>(`/api/mvp/candidates/${candidateId}/decision`, { decision, note }),
  reviews: (caseId: number) => request<MvpFilmReview[]>(`/api/cases/${caseId}/mvp/reviews`),
  decideFilm: (reviewId: number, decision: "APPROVED" | "REVISION_REQUIRED" | "REJECTED",
    renderSha256: string, note?: string, acceptFindings = false) =>
    post<MvpFilmReview>(`/api/mvp/reviews/${reviewId}/decision`, {
      decision, note, render_sha256: renderSha256, accept_findings: acceptFindings,
    }),
};

export const detectiveApi = {
  plan: (caseId: number) => request<DetectivePlan>(`/api/cases/${caseId}/detective/plan`),
  correctClaim: (caseId: number, claimKey: string, reason: string, newText?: string) =>
    post<{ claim_key: string; invalidated_scenes: string[] }>(
      `/api/cases/${caseId}/detective/claims/${encodeURIComponent(claimKey)}/correct`,
      { reason, new_text: newText },
    ),
  reset: (caseId: number) =>
    post<{ graph_id: number; removed: Record<string, number> }>(`/api/cases/${caseId}/detective/reset`, {}),
  repairScene: (caseId: number, sceneKey: string, issues: string[]) =>
    post<{ agent_run_id: number; counts: Record<string, number> }>(
      `/api/cases/${caseId}/detective/scenes/${encodeURIComponent(sceneKey)}/repair`,
      { issues },
    ),
};

export interface AutopilotEstimate {
  languages: string[];
  cap_eur: number;
  estimated_eur: number;
  visual_research_eur: number;
  range_eur: { low: number; high: number };
  pricing_last_verified: string;
  price_warnings: { stage: string; reason: string }[];
}

export interface AutopilotOutfitOption {
  key: string;
  name: string;
  ref: string | null;
  source: "case" | "library";
  status: string;
  selected: boolean;
  photos: {
    id: number;
    situation: string;
    stance: string;
    status: string;
    selected: boolean;
  }[];
}

export interface AutopilotOutfitLanguage {
  language: string;
  selected: string | null;
  options: AutopilotOutfitOption[];
}

export interface AutopilotNeed {
  key: string;
  kind: string;
  message: string;
  language: string | null;
  blocking: boolean;
}

export interface AutopilotStep {
  name: string;
  status: "pending" | "running" | "waiting" | "done";
  detail: string | null;
  at: string | null;
}

export interface AutopilotHealth {
  phase: string;
  light: "green" | "amber" | "red" | "grey";
  reason: string | null;
  attempts: number;
  can_retry: boolean;
}

export interface AutopilotRunView {
  id: number;
  status: "running" | "waiting_owner" | "completed" | "cancelled";
  stage: string | null;
  error: string | null;
  created_at: string;
  updated_at: string;
  completed_at: string | null;
  case: { id: number; title: string };
  estimate: Partial<AutopilotEstimate>;
  budget: { cap_eur: number; spent_eur: number };
  steps: AutopilotStep[];
  health: AutopilotHealth[];
  needs_you: AutopilotNeed[];
  languages: Record<
    string,
    {
      film_job: { id: number; status: string; progress: number; stage: string | null; error: string | null } | null;
      titles: { id: number; title: string; selected: boolean }[];
    }
  >;
  publish_requests: number;
}

export interface CaseProduction {
  case_id: number;
  name: { approved: boolean; title: string };
  allowed_languages: string[];
  required_language: string;
  languages: string[];
  saved: boolean;
  outfits: AutopilotOutfitLanguage[];
  estimate: AutopilotEstimate | null;
  blockers: string[];
  run: AutopilotRunView | null;
}

export interface OrchestratorProvider {
  active: number;
  configured: number;
  limit: number;
  throttled: boolean;
}

export interface OrchestratorView {
  worker_alive: boolean;
  updated_at: string | null;
  host: { free_gb: number; total_gb: number; load_per_core: number; cores: number } | null;
  host_limits: { min_free_memory_gb: number; job_memory_gb: number; max_load_per_core: number } | null;
  running: number;
  cap: number;
  decision: { allowed: boolean; code: string; reason: string } | null;
  providers: Record<string, OrchestratorProvider>;
  events: { at: number; code: string; reason: string }[];
  jobs: { id: number; case_id: number; case_title: string | null; status: string; languages: string[]; stage: string | null;
          progress: number; waiting_because: string | null }[];
  runs: { id: number; status: string; stage: string | null; case: { id: number; title: string };
          languages: Record<string, string | null>; needs_you: AutopilotNeed[] }[];
}

export const orchestratorApi = {
  view: () => request<OrchestratorView>("/api/orchestrator"),
};

export interface PublishRequestRow {
  id: number;
  language: string;
  platform: string;
  kind: "film" | "short";
  short_id: number | null;
  status: string;
  scheduled_for: string;
  request: Record<string, unknown>;
}

export interface ChannelSettingRow {
  language: string;
  platform: string;
  handle: string;
  connected: boolean;
}

export const autopilotApi = {
  /** Add a photo to an outfit of a language (a new outfit when the name is new). */
  addOutfitPhoto: (language: string, outfit: string, situation: string, photo: File) => {
    const form = new FormData();
    form.set("outfit", outfit);
    form.set("situation", situation);
    form.set("photo", photo);
    return request<{ id: number; ref: string; situation: string; stance: string; issues: string[] }>(
      `/api/outfit-library/${language}/photos`,
      { method: "POST", body: form, headers: {} },
    );
  },
  /** The case page's production settings: languages, outfits, what blocks the Autopilot button, the latest run. */
  production: (caseId: number) => request<CaseProduction>(`/api/cases/${caseId}/production`),
  saveProduction: (caseId: number, languages: string[], outfits: Record<string, string>,
                   outfitPhotos: Record<string, number[]>) =>
    put<CaseProduction>(`/api/cases/${caseId}/production`, { languages, outfits, outfit_photos: outfitPhotos }),
  startCaseAutopilot: (caseId: number) => post<AutopilotRunView>(`/api/cases/${caseId}/production/autopilot`),
  runs: () => request<{ runs: AutopilotRunView[] }>("/api/autopilot/runs"),
  run: (runId: number) => request<AutopilotRunView>(`/api/autopilot/runs/${runId}`),
  cancel: (runId: number) => post<AutopilotRunView>(`/api/autopilot/runs/${runId}/cancel`),
  retryPhase: (runId: number, phase: string) =>
    post<AutopilotRunView>(`/api/autopilot/runs/${runId}/phases/${phase}/retry`),
  publishRequests: (runId: number) =>
    request<{ sent: number; requests: PublishRequestRow[] }>(`/api/autopilot/runs/${runId}/publish-requests`),
  channels: () => request<{ channels: ChannelSettingRow[] }>("/api/channel-settings"),
  setHandle: (language: string, platform: string, handle: string) =>
    put<ChannelSettingRow>(`/api/channel-settings/${language}/${platform}`, { handle }),
};

export type MetaStep = { name: string; status: "ok" | "failed" | "skipped" | "planned"; detail: string };
export type MetaOperation = {
  id: number; clip_key: string; language: string; status: string; container_id: string | null; media_id: string | null;
  permalink: string | null; error: string | null; content_hash: string; updated_at: string | null;
};
export type MetaClip = {
  clip_key: string; file: string | null; seconds: number | null; verdict: "PASS" | "WARNING" | "FAIL"; error: string | null;
  failing: { name: string; actual: string; expected: string; action: string | null }[];
};
export type MetaStatus = {
  case_id: number; language: string; account: { ig_account_id: string; username: string; brand: string };
  default_mode: "DRY_RUN" | "UPLOAD_ONLY" | "PUBLISH"; live_enabled: boolean; token: { configured: boolean; source: string | null };
  clips: MetaClip[]; operations: MetaOperation[]; confirmation_template: string;
};
export type MetaReport = { mode: string; clip_key: string; steps: MetaStep[]; manual_steps: { action: string; where: string; reason: string }[] };

export type InstagramConnection = {
  language: string; brand: string; expected_account: { id: string; username: string }; app_configured: boolean; live_enabled: boolean; publishing_live_enabled: boolean;
  token_source: string | null; connected: boolean; verified: boolean; connected_at: string | null; expires_at: string | null; days_left: number | null; expired: boolean; expiring_soon: boolean;
  last_test: { ok: boolean; at: string; error: string | null } | null; required_permissions: string[]; missing_for_publishing: string[]; redirect_uri: string;
};
export type InstagramTest = { ok: boolean; account: { id: string; username: string }; permissions: string[]; missing_for_publishing: string[]; quota_usage: number | null; checked_at: string };

const languageQuery = (language?: string) => (language ? `?language=${encodeURIComponent(language)}` : "");

/** The owner's connection and test interface of the Instagram accounts (one per language). */
export const metaPublishingApi = {
  connection: (language?: string) => request<InstagramConnection>(`/api/meta-publishing/connection${languageQuery(language)}`),
  connect: (returnTo: string, language?: string) => post<{ authorization_url: string }>(`/api/meta-publishing/connection/connect${languageQuery(language)}`, { return_to: returnTo }),
  testConnection: (language?: string) => post<InstagramTest>(`/api/meta-publishing/connection/test${languageQuery(language)}`),
  disconnect: (language?: string) => post<{ disconnected: boolean; still_set_by_environment: boolean }>(`/api/meta-publishing/connection/disconnect${languageQuery(language)}`),
  status: () => request<MetaStatus>("/api/meta-publishing/status"),
  authorization: () => post<{ steps: MetaStep[] }>("/api/meta-publishing/authorization"),
  dryRun: (clipKey: string) =>
    post<MetaReport>("/api/meta-publishing/operations", { clip_key: clipKey, language: "fa", mode: "DRY_RUN" }),
  start: (clipKey: string, mode: "UPLOAD_ONLY" | "PUBLISH", confirm?: string) =>
    post<{ started: boolean }>("/api/meta-publishing/operations", { clip_key: clipKey, language: "fa", mode, confirm }),
};

export type PublicationLink = {
  id: number; target: string; method: string; status: string; url: string | null; evidence_note: string;
  verified_at: string | null; automatable: boolean; note: string;
};
export type PublicationView = {
  id: number; platform: string; kind: string; asset_key: string; revision: number; status: string; visibility: string; mode: string; caption: string;
  scheduled_at: string | null; scheduled_local: string | null; window_ends_at: string | null; content_approved_at: string | null;
  publication_approved_at: string | null; approval_valid: boolean; content_approved: boolean;
  eligibility: { edit: boolean; approve_content: boolean; approve_publication: boolean; schedule: boolean; withdraw: boolean }; approval_expires_at: string | null; blockers: string[]; warnings: string[];
  schedule_blockers: string[]; remote_url: string | null; error: string | null; content_hash: string; publication_hash: string;
  cover: { ref: string | null; approved: boolean }; file: string; prepared_copy: boolean; links: PublicationLink[];
  metadata: PublicationMetadata; metadata_source: "default" | "ai" | "owner"; sequence: number | null; limit: MetadataLimit;
  metadata_findings: { severity: "error" | "warning"; type: string; message: string }[]; suggestion: (PublicationMetadata & { text: string }) | null;
};
export type PublicationMetadata = {
  title: string; hashtags: string[]; keywords: string[]; chapters: { time: string; title: string }[]; cta: string; routing_note: string; facts_used: string[];
};
export type MetadataLimit = {
  title_max: number; title_required: boolean; text_max: number; hashtags_max: number; hashtags_recommended: number; keywords_max_chars: number; chapters: boolean;
  evidence: "confirmed" | "unverified"; note: string;
};
export type StudioAsset = {
  kind: "film" | "short"; key: string; label: string; file: string | null; bytes: number | null; video_id: number | null; state: string | null;
  cover_state: string; cover_ref: string | null; preview_url: string | null; cover_url: string | null; publications: PublicationView[];
};
export type StudioSnapshot = {
  case_id: number; language: string; scheduled: boolean; schedule: { timezone: string; publish_time_local: string } | null;
  approval_max_age_days: number; missed_window_minutes: number; default_start: string | null; planned: boolean;
  accounts: { platform: string; external_id: string; display_name: string; status: string; auto_eligible: boolean }[];
  assets: StudioAsset[];
};

/** The Publishing Studio of a case and language: plan, edits, approvals and routing links. Nothing here uploads or publishes. */
export type LampState = "published" | "incomplete" | "waiting" | "failed" | "uncertain" | "unscheduled";
export type PublicationLamp = { id: number; language: string; platform: string; kind: string; asset_key: string; status: string; state: LampState; scheduled_at: string | null; error: string | null; revision: number; missing: string | null; unchecked: boolean; manual: { state: "running" | "failed"; reason: string } | null };

export type CoverShapeKey = "reel" | "feed" | "grid" | "film";
export type CoverVariantView = {
  id: number; shape: CoverShapeKey; label: string; version: number; status: "proposed" | "approved" | "rejected" | "superseded"; title: string; highlight: string; subject: string | null; photo_asset_id: number | null;
  width: number; height: number; problems: string[]; evidence: { title_status?: string; title_confidence?: number | null; plate?: string; measured?: { host_sharpness: number; title_contrast: number; title_px: number };
    photo?: { code: string; authorized: boolean; why: string; rights_status: string; license: string | null; credit: string | null; source: string | null; copyright_note: string }; paid_calls?: number };
  image_url: string; approved_by: string | null; approved_at: string | null; created_at: string | null;
};
export type CoverFace = { faces: number; face_is: "female" | "male" | "unclear" | "none"; ok: boolean; why: string };
export type CoverPerson = { entity_key: string; name: string; photos: { asset_id: number; code: string; authorized: boolean; why: string; rights_status: string; license: string | null; credit: string | null; source: string | null; width: number | null; height: number | null; editorial_approved_by: string | null; face: CoverFace | null; image_url: string }[] };
export type CoverShapes = {
  case_id: number; language: string; key: string; rights_note: string; can_render: boolean; people: CoverPerson[];
  shapes: Record<CoverShapeKey, { label: string; newest: CoverVariantView | null; approved: CoverVariantView | null; history: CoverVariantView[] }>;
  platforms: { destination: string; takes: string; candidate_shape: CoverShapeKey | null; uploaded_now: string; preview_only: CoverShapeKey[] }[];
  hook: { title: string | null; status: string | null; confidence: number | null; reason: string | null }; plate: { available: boolean; outfit: string | null; problem: string | null };
};
export type TextReviewItem = { kind: "film_title" | "cover_text" | "short_title"; key: string; label: string; text: string; id: string; theme: "ok" | "refused" | "unjudged" | "empty"; withheld: string | null; proposed?: string | null };
export type TextEnforceResult = { language: string; judged: number; refused: number; rewritten: string[]; failed: string[]; state: TextReviewState };
export type TextReviewState = { language: string; required: boolean; released: boolean; changed_since_release: boolean; released_by: string | null; released_at: string | null; items: TextReviewItem[] };
export const textReviewApi = {
  status: (caseId: number, language: string) => request<TextReviewState>(`/api/cases/${caseId}/texts/${language}`),
  edit: (caseId: number, language: string, kind: string, key: string, text: string, revisePublished = false) =>
    request<TextReviewState>(`/api/cases/${caseId}/texts/${language}/${kind}/${key}`, { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ text, revise_published: revisePublished }) }),
  enforce: (caseId: number, language: string) => post<TextEnforceResult>(`/api/cases/${caseId}/texts/${language}/enforce`, {}),
  release: (caseId: number, language: string) => post<TextReviewState & { covers?: { made: number; skipped: { key: string; reason: string }[] } | null }>(`/api/cases/${caseId}/texts/${language}/release`, { approved_by: "owner" }),
  withdraw: (caseId: number, language: string) => request<TextReviewState>(`/api/cases/${caseId}/texts/${language}/release`, { method: "DELETE" }),
};
export type CoverPhotosState = { finished: boolean; approved_by: string | null; assignment: Record<string, number>; override: number[]; photo_ids: number[]; finished_at: string | null; made?: number; skipped?: { language: string; key: string; reason: string }[] };
export const coverPhotosApi = {
  status: (caseId: number) => request<CoverPhotosState>(`/api/cases/${caseId}/cover-photos/finished`),
  check: (caseId: number) => post<{ photos: (CoverFace & { asset_id: number; code: string })[] }>(`/api/cases/${caseId}/cover-photos/check`, {}),
  finish: (caseId: number, assignment: Record<string, number>, override: number[]) => post<CoverPhotosState>(`/api/cases/${caseId}/cover-photos/finished`, { approved_by: "owner", assignment, override }),
  withdraw: (caseId: number) => request<CoverPhotosState>(`/api/cases/${caseId}/cover-photos/finished`, { method: "DELETE" }),
};
export type TitleReviewState = "approved" | "waiting" | "changed";
export type TitleReviewCase = { id: number; title: string; status: string; review: TitleReviewState };
export type TitleCover = { key: string; label: string; title: TextReviewItem | null; cover_text: TextReviewItem | null; photo_asset_id: number | null };
export type TitlePhoto = { asset_id: number; person: string; code: string; image_url: string; width: number; height: number; face_ok: boolean; face_note: string | null };
export type TextsFromSource = {
  state: string; languages?: string[]; done?: string[]; written?: Record<string, number>; error?: string | null;
  locked?: { language: string; label: string; proposed: string }[];
  refused?: { language: string; text: string; proposed: string; why: string }[];
  failed?: { language: string; text?: string; why: string }[];
};
export type TitleReview = { case: { id: number; title: string; status: string }; language: string; review: TitleReviewState; released_at: string | null; covers: TitleCover[]; photos: TitlePhoto[]; propagation: TextsFromSource };
export const titleReviewApi = {
  cases: (q: string) => request<{ cases: TitleReviewCase[] }>(`/api/title-review/cases?q=${encodeURIComponent(q)}`),
  review: (caseId: number) => request<TitleReview>(`/api/cases/${caseId}/title-review`),
  photos: (caseId: number, assignment: Record<string, number>) =>
    request<CoverPhotosState>(`/api/cases/${caseId}/title-review/photos`, { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ assignment }) }),
  approve: (caseId: number) => post<{ released: boolean; covers: { made: number; skipped: { key: string; reason: string }[] } | null; propagation: { state: string } }>(`/api/cases/${caseId}/title-review/approve`, {}),
};
export const coverShapesApi = {
  overview: (caseId: number, language: string, key: string) => request<CoverShapes>(`/api/cases/${caseId}/covers/${language}/${key}/shapes`),
  render: (caseId: number, language: string, key: string, body: { shapes?: CoverShapeKey[]; highlight?: string; subject_entity?: string; use_photo?: boolean; photo_asset_id?: number; subject_name?: string }) =>
    post<CoverShapes>(`/api/cases/${caseId}/covers/${language}/${key}/shapes`, body),
  approve: (id: number) => post<CoverVariantView>(`/api/cover-variants/${id}/approve`, {}),
  reject: (id: number) => post<CoverVariantView>(`/api/cover-variants/${id}/reject`),
  approveEditorial: (assetId: number, approvedBy: string) => post<unknown>(`/api/visuals/${assetId}/approve-editorial`, { approved_by: approvedBy }),
};

export type Propagation = { changed: { id: number; platform: string; kind: string; fields: string[] }[]; skipped: { id: number; platform: string; kind: string; reason: string }[]; pieces: { old: string; new: string }[]; unplaced: number };

export type ConnectionState = "verified" | "known_not_authenticated" | "not_created" | "awaiting_creation" | "auth_failed" | "needs_owner_authorization";
export type AccountConnection = {
  language: string; platform: "youtube" | "instagram" | "facebook"; brand: string; account_id: string | null; identity_verified: boolean; credentials_valid: boolean | null; state: ConnectionState;
  last_verified: string | null; last_error: string | null; owner_action: string | null; missing_permissions: string[]; testable: boolean;
};

export const publishingApi = {
  connections: () => request<{ connections: AccountConnection[] }>("/api/publishing/connections"),
  overview: (caseId: number) => request<{ publications: PublicationLamp[] }>(`/api/cases/${caseId}/publishing-overview`),
  studio: (caseId: number, language: string) => request<StudioSnapshot>(`/api/cases/${caseId}/publishing/${language}`),
  plan: (caseId: number, language: string, body: { start_date?: string; reset_schedule?: boolean }) =>
    post<StudioSnapshot>(`/api/cases/${caseId}/publishing/${language}/plan`, body),
  edit: (id: number, body: { caption?: string; scheduled_local?: string; clear_schedule?: boolean; visibility?: string; metadata?: Partial<PublicationMetadata> }) =>
    patch<PublicationView & { propagation: Propagation }>(`/api/publications/${id}`, body),
  publishNow: (caseId: number, language: string, body: { platform: string; kind: string; asset_key: string }) =>
    post<{ publication_id: number; status: string }>(`/api/cases/${caseId}/publishing/${language}/publish-now`, body),
  approveContent: (id: number) => post<PublicationView>(`/api/publications/${id}/content-approval`),
  approvePublication: (id: number) => post<PublicationView>(`/api/publications/${id}/publication-approval`),
  revoke: (id: number) => post<PublicationView>(`/api/publications/${id}/revoke`),
  schedule: (id: number) => post<PublicationView>(`/api/publications/${id}/schedule`),
  routing: (linkId: number, body: { status: string; evidence_note?: string }) =>
    patch<PublicationView>(`/api/routing-links/${linkId}`, body),
};

export type AiStep = { step: string; label: string; status: "pending" | "running" | "done" | "failed"; detail: string };
export type AiClip = {
  clip_key: string; scores: Record<string, number>; platform_fit: Record<string, number>; strengths: string; risks: string;
};
export type AiRunResult = {
  fingerprint: string; plan_start: string;
  analysis: { clips: AiClip[]; sequences: Record<string, { clip_key: string; reason: string }[]>; routing: Record<string, { method: string; reason: string }>; warnings: string[]; notes: string[] };
  schedule: { slots: { destination: string; asset: string; local_date: string; local_time: string; reason: string; moved: string | null }[]; summary: string; assumptions: string[]; notice: string };
  metadata: Record<string, { item: PublicationMetadata & { text: string }; findings: { severity: string; type: string; message: string }[] }>;
  platform_errors: Record<string, string>; unresolved: Record<string, string[]>;
  models: { planner: string | null; writers: Record<string, string | null> };
  usage: AiUsage;
};
export type AiUsage = { calls: number; failed_calls: number; input_tokens: number; output_tokens: number; cost_usd: number; cost_eur: number; priced_calls: number; models: string[]; agent_run_ids: number[] };
export type AiRun = {
  id: number; status: "running" | "done" | "failed" | "interrupted"; started_at: string; finished_at: string | null; progress: AiStep[]; error: string | null; usage: AiUsage | null;
  applied: { applied?: number[]; kept?: { id: number; destination: string; asset: string; why: string }[] }; result: AiRunResult | null;
};
export type AiState = {
  language: string; scheduled: boolean; latest: AiRun | null; running: AiRun | null; failed: AiRun | null; emergency_stop: boolean; stale: boolean; up_to_date?: boolean; reason: string | null;
  data_notice: string; estimate: { calls: number; eur_low: number; eur_high: number; models: Record<string, string>; basis: string } | null;
};
export type PlanApprovalRow = { id: number; platform: string; kind: string; asset_key: string; status: string; scheduled_local: string | null; reasons: string[]; notes: string[] };
export type PlanApproval = { stopped: boolean; approve: PlanApprovalRow[]; excluded: PlanApprovalRow[]; already_approved: PlanApprovalRow[] };
export type PlanApprovalResult = { approved: PlanApprovalRow[]; excluded: PlanApprovalRow[]; already_approved: PlanApprovalRow[] };

/** The AI publishing plan: reading never calls a model; `generate` is the owner's click and the only paid step. */
export type ProofreadResult = { checked: number; changed: { id: number; destination: string; changes: { field: string; old: string; new: string; why: string }[] }[]; refused: { id: number; destination: string; why: string }[]; usage: { calls: number; cost_eur: number } };
export const publishingAiApi = {
  proofread: (caseId: number, language: string) => post<ProofreadResult>(`/api/cases/${caseId}/publishing/${language}/proofread`),
  state: (caseId: number, language: string) => request<AiState>(`/api/cases/${caseId}/publishing/${language}/ai`),
  generate: (caseId: number, language: string, force = false) => post<AiRun>(`/api/cases/${caseId}/publishing/${language}/ai/generate`, { force }),
  run: (caseId: number, language: string, runId: number) => request<AiRun>(`/api/cases/${caseId}/publishing/${language}/ai/runs/${runId}`),
  order: (caseId: number, language: string, platform: string, order: string[]) => post<StudioSnapshot>(`/api/cases/${caseId}/publishing/${language}/order`, { platform, order }),
  approvalPreview: (caseId: number, language: string) => request<PlanApproval>(`/api/cases/${caseId}/publishing/${language}/approve-plan`),
  approvePlan: (caseId: number, language: string) => post<PlanApprovalResult>(`/api/cases/${caseId}/publishing/${language}/approve-plan`),
  useSuggestion: (id: number) => post<PublicationView>(`/api/publications/${id}/use-suggestion`),
};

export type YouTubeChannel = {
  language: string; label: string; name: string; registered: boolean; live_enabled: boolean; client_configured: boolean; connected: boolean; expected_channel_id: string | null;
  channel_id: string | null; channel_title: string | null; channel_matches: boolean; scopes_ok: boolean; connected_at: string | null; redirect_uri: string; privacy: string;
};
export type YouTubeChannels = { channels: YouTubeChannel[]; live_enabled: boolean; privacy: string };
export type YouTubeSession = {
  id: number; status: string; bytes_sent: number; total_bytes: number; percent: number; video_id: string | null; privacy: string; upload_status: string | null;
  processing_status: string | null; processing_percent: number | null; thumbnail: string; captions: string; error: string | null; required_action: string | null; updated_at: string | null;
};
export type YouTubeUploads = {
  channel_id: string | null; live_enabled: boolean;
  uploads: Record<string, { publication_id: number; asset_key: string; kind: string; confirmation: string | null; session: YouTubeSession | null; remote_url: string | null; studio_url: string | null }>;
};
export type FacebookConnection = {
  language: string; brand: string; page: { id: string; name: string }; linked_instagram_id: string; token_source: string | null; token_shared_with: string; connected: boolean; verified: boolean;
  last_test: { ok: boolean; at: string; error: string | null } | null; live_enabled: boolean; connection_live_enabled: boolean; allow_public_publish: boolean; required_permissions: string[];
  granted_permissions: string[]; tasks: string[]; upload_limits: { length: number; size: number } | null; upload_ready: boolean; upload_blockers: string[]; checked_at: string | null;
  cover_ready: boolean; cover_missing_permissions: string[];
};
export type FacebookTest = {
  ok: boolean; page: { id: string; name: string }; linked_instagram: { id: string; username: string | null }; permissions: string[]; tasks: string[]; page_token: string;
  upload_limits: { length: number; size: number }; checked_at: string;
};
export type FacebookSession = {
  id: number; kind: string; status: string; bytes_sent: number; total_bytes: number; percent: number; video_id: string | null; video_status: string | null; requested: "public" | "draft" | null;
  error: string | null; required_action: string | null; updated_at: string | null;
};
export type FacebookMode = "UPLOAD_ONLY" | "SAVE_DRAFT" | "PUBLISH";
export type FacebookUploads = {
  page_id: string; live_enabled: boolean; allow_public_publish: boolean; automatic_publishing: boolean;
  uploads: Record<string, { publication_id: number; asset_key: string; kind: string; confirmations: Record<FacebookMode, string>; readiness: string[]; session: FacebookSession | null; remote_url: string | null; text_stale: boolean }>;
};
export type FacebookThumbnails = { video_id: string; checked_at: string; preferred_id: string | null; thumbnails: { id: string; uri: string | null; width: number | null; height: number | null; is_preferred: boolean }[] };
export const facebookApi = {
  thumbnails: (publicationId: number) => request<FacebookThumbnails>(`/api/facebook-publishing/publications/${publicationId}/thumbnails`),
  setCover: (publicationId: number, variantId: number) => post<FacebookThumbnails & { variant_id: number }>(`/api/facebook-publishing/publications/${publicationId}/cover`, { variant_id: variantId }),
  connection: (language?: string) => request<FacebookConnection>(`/api/facebook-publishing/connection${languageQuery(language)}`),
  testConnection: (language?: string) => post<FacebookTest>(`/api/facebook-publishing/connection/test${languageQuery(language)}`),
  uploads: (caseId: number, language: string) => request<FacebookUploads>(`/api/facebook-publishing/cases/${caseId}/${language}/uploads`),
  upload: (publicationId: number, mode: FacebookMode, confirm: string | null) => post<{ started: boolean }>(`/api/facebook-publishing/publications/${publicationId}/upload`, { mode, confirm }),
  checkProcessing: (publicationId: number) => post<{ session: FacebookSession | null }>(`/api/facebook-publishing/publications/${publicationId}/check-processing`),
  cancel: (publicationId: number) => post<{ session: FacebookSession | null }>(`/api/facebook-publishing/publications/${publicationId}/cancel`),
};
export const youtubeApi = {
  channels: () => request<YouTubeChannels>("/api/youtube-publishing/channels"),
  register: (language: string, channelId: string) => post<YouTubeChannel>(`/api/youtube-publishing/channels/${language}/register`, { channel_id: channelId }),
  connect: (language: string, returnTo: string, discover = false) => post<{ authorization_url: string }>(`/api/youtube-publishing/channels/${language}/connect`, { return_to: returnTo, discover }),
  test: (language: string) => post<{ ok: boolean; language: string; channel_id: string; channel_title: string; scopes: string[]; checked_at: string }>(`/api/youtube-publishing/channels/${language}/test`),
  disconnect: (language: string) => post<{ disconnected: boolean; language: string; revoked: boolean; kept_connected: string[] }>(`/api/youtube-publishing/channels/${language}/disconnect`),
  uploads: (caseId: number, language: string) => request<YouTubeUploads>(`/api/youtube-publishing/cases/${caseId}/${language}/uploads`),
  upload: (publicationId: number, confirm: string) => post<{ started: boolean }>(`/api/youtube-publishing/publications/${publicationId}/upload`, { confirm }),
  checkProcessing: (publicationId: number) => post<{ session: YouTubeSession | null }>(`/api/youtube-publishing/publications/${publicationId}/check-processing`),
};

export type EnglishFilmHold = { state: "armed" | "held" | "released" | null; holding: boolean; message: string | null; case_id?: number; job_id?: number; held_at?: string };
