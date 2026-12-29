import {
  getVideoTypeId,
  type AssetCategory,
  type ReviewFormData,
  type ReviewMode,
  type ReviewSubmission,
  type VideoType,
  type VideoTypeId,
} from "../reviews/types";
import { buildReviewEstimateQuery } from "../reviews/estimate";
import * as demoFixtures from "../demo/fixtures";

export type ProjectResponse = {
  id: string;
  name: string;
  video_type: VideoTypeId;
  objective: string;
  audience: string;
  platform_placement: string;
  territory: string;
  language: string;
  production_stage: string;
  creative_brief: string | null;
  retention_days: number;
  created_at: string;
};

export type UserRole =
  | "admin"
  | "producer"
  | "creative_director"
  | "editor"
  | "marketer"
  | "qc_lead"
  | "legal_reviewer"
  | "client"
  | "reviewer";

const USER_ROLE_LABELS: Record<UserRole, string> = {
  admin: "Administrator",
  producer: "Producer",
  creative_director: "Creative director",
  editor: "Editor",
  marketer: "Marketer",
  qc_lead: "QC lead",
  legal_reviewer: "Legal reviewer",
  client: "Client",
  reviewer: "Creative director",
};

export function getUserRoleLabel(role: UserRole): string {
  return USER_ROLE_LABELS[role];
}

export type AuthUserResponse = {
  id: string;
  email: string;
  display_name: string;
  workspace_id: string;
  role: UserRole;
};

export type ProjectListItem = {
  id: string;
  name: string;
  video_type: VideoTypeId;
  created_at: string;
  latest_job_id: string | null;
  latest_job_status: ReviewJobResponse["status"] | null;
  latest_job_review_mode: ReviewMode | null;
  latest_job_technical_status: ReviewJobResponse["technical_status"];
  latest_job_delivery_qc_state: "pass" | "fail" | "incomplete" | null;
  latest_job_has_must_fix: boolean;
  latest_job_must_fix_count: number | null;
  latest_job_ready_for_review: boolean;
  latest_job_check_statuses: Record<string, "complete" | "incomplete">;
  latest_job_creative_coverage: number | null;
  latest_job_creative_score_available: boolean;
  latest_job_creative_has_stop_hold: boolean;
  latest_job_not_verified_checks: string[];
  latest_job_label_rights_complete: boolean;
  latest_job_label_rights_failed: boolean;
  reference_count: number;
};

export type ProjectSummaryResponse = {
  total_reviews: number;
  fix_first: number;
  in_progress: number;
  failed: number;
  ready_for_review: number;
  must_fix_findings: number;
};

export type RightsCheckStatus = "not_checked" | "confirmed" | "not_applicable" | "failed";
export type AIGeneratedContentStatus = "not_checked" | "none" | "present";
export type AIGeneratedComponent = "person" | "voice" | "place" | "product" | "event";
export type AILabelGuidanceStatus = "likely_needed" | "check_needed" | "not_indicated";
export type AILabelGuidanceItem = {
  rule_id:
    | "india_asci"
    | "india_it_rules"
    | "new_york_ai_person"
    | "california_ai_performer"
    | "us_ftc_testimonial";
  label: string;
  status: AILabelGuidanceStatus;
  reason: string;
  note: string | null;
};

export type LabelRightsChecklistData = {
  ai_generated_content: AIGeneratedContentStatus;
  ai_generated_components: AIGeneratedComponent[];
  india_asci_label: RightsCheckStatus;
  india_it_rules_declaration: RightsCheckStatus;
  new_york_ai_people_disclosure: RightsCheckStatus;
  california_ai_performer_disclosure: RightsCheckStatus;
  us_ftc_ai_testimonial: RightsCheckStatus;
  music_license: RightsCheckStatus;
  footage_license: RightsCheckStatus;
  trademark_permission: RightsCheckStatus;
  voice_consent: RightsCheckStatus;
  likeness_consent: RightsCheckStatus;
  stock_license: RightsCheckStatus;
  model_generated_asset_rights: RightsCheckStatus;
  approved_claim_evidence: RightsCheckStatus;
  platform_territory_limits: RightsCheckStatus;
  client_sign_off: RightsCheckStatus;
};

export type LabelRightsChecklistResponse = {
  project_id: string;
  checklist: LabelRightsChecklistData;
  complete: boolean;
  guidance: AILabelGuidanceItem[];
};

export type AssetResponse = {
  id: string;
  project_id: string;
  category: string;
  original_filename: string;
  size_bytes: number;
  version: number;
  validated: boolean;
  created_at: string;
  deleted_at: string | null;
};

export type AssetDeletionLogResponse = {
  asset_id: string;
  asset_category: string;
  uploaded_at: string;
  deleted_at: string;
  retention_days: number;
  reason: "retention" | "manual";
  deleted_by_user_id: string | null;
};

export type AuditLogEventResponse = {
  id: string;
  actor_user_id: string | null;
  actor_email: string;
  action: string;
  entity_type: string;
  entity_id: string | null;
  details_json: Record<string, unknown>;
  created_at: string;
};

export type SignedAssetUrlResponse = {
  url: string;
  expires_at: string;
};

export type ReviewJobResponse = {
  id: string;
  project_id: string;
  main_asset_id: string;
  rubric_version: number;
  status: "queued" | "running" | "completed" | "incomplete" | "failed" | "cancelled";
  technical_status: "pass" | "conditional" | "fail" | "incomplete";
  audience_risk: "low" | "medium" | "high" | "not_assessed";
  progress: number;
  stage: string;
  error_code: string | null;
  cost_micros: number | null;
  cost_currency: string | null;
  estimated_cost_micros: number | null;
  estimated_duration_seconds: number | null;
  cost_limit_micros: number | null;
  check_results_json: TechnicalCheckResponse[];
  review_mode?: ReviewMode;
  delivery_qc_state?: "pass" | "fail" | "incomplete" | null;
  delivery_profile_id?: string | null;
  delivery_profile_json?: DeliveryQCProfileResponse | null;
  reference_master_asset_id?: string | null;
};

export type LanguageTextCorrection = {
  index: number;
  text: string;
};

export type LanguageVerificationUpdate = {
  check_id?: "speech_transcription" | "on_screen_text";
  finding_id?: string;
  corrections?: LanguageTextCorrection[];
  correction_text?: string | null;
};

export type FilmSceneResponse = {
  scene_id: string;
  story_order: number;
  story_time: string | null;
  screen_time_start_seconds: number | null;
  screen_time_end_seconds: number | null;
  source_pts_start_seconds: number | null;
  source_pts_end_seconds: number | null;
  source_timecode_start: string | null;
  source_timecode_end: string | null;
  frame_rate: number | null;
  source_take: string | null;
  shot_ids: string[];
  characters: string[];
  costume: string[];
  props: string[];
  injuries: string[];
  location: string | null;
  time_of_day: string | null;
  weather: string | null;
  screen_direction: string | null;
  action_state: Record<string, string>;
  narrative_knowledge: string[];
  reference_ids: string[];
  evidence_frames: { source_time_seconds: number; reference: string; note: string | null }[];
  approved_exceptions: string[];
  continuity_start: Record<string, string>;
  continuity_end: Record<string, string>;
  summary: string;
  timecode_mode: "drop_frame" | "non_drop_frame";
  decision: "keep" | "discuss" | "fix";
  content_hash: string;
  intentional_reason: string | null;
  updated_at: string;
};

export type FilmScreenplayParseResponse = {
  extraction_method: "deterministic_text_mentions";
  scenes: {
    scene_id: string;
    heading: string;
    location: string;
    props: string[];
    costume: string[];
  }[];
};

export type FilmDailyFootageResponse = {
  scene_id: string;
  takes: {
    asset_id: string;
    scene_id: string;
    take_number: number;
    original_filename: string;
    observations: {
      props: string[] | null;
      hair: string | null;
      costume: string[] | null;
      eye_line: string | null;
      screen_direction: string | null;
      dialogue: string | null;
    };
    created_at: string;
  }[];
  differences: {
    field: "props" | "hair" | "costume" | "eye_line" | "screen_direction" | "dialogue";
    previous_take_number: number | null;
    take_number: number;
    previous_value: string;
    current_value: string;
    status: "complete" | "incomplete";
    needs_visual_review: boolean;
    decision: "discuss" | "fix";
  }[];
  checks: {
    field: "props" | "hair" | "costume" | "eye_line" | "screen_direction" | "dialogue";
    status: "complete" | "incomplete";
    message: string;
  }[];
  visual_reviews: {
    previous_take_number: number | null;
    take_number: number;
    assessments: {
      field: "props" | "hair" | "costume" | "eye_line" | "screen_direction";
      decision: "consistent" | "difference";
      note: string | null;
    }[];
    reviewer_id: string;
    reviewer_name: string;
    reviewed_at: string;
  }[];
};

export type FilmContinuityConflictResponse = {
  continuity_key: string;
  previous_scene_id: string;
  current_scene_id: string;
  previous_end_state: string;
  current_start_state: string;
  evidence_frames: FilmSceneResponse["evidence_frames"];
  status: "needs_discussion";
};

export type FilmReviewGuidanceResponse = {
  schema_version: number;
  genres: Record<string, {
    emphasis: string[];
    do_not_penalize_automatically: string[];
  }>;
  rough_cut_areas: { area: string; who_decides: string }[];
};

export type FilmSceneInput = Omit<
  FilmSceneResponse,
  "scene_id" | "content_hash" | "intentional_reason" | "updated_at"
>;

export type FilmSceneSplitRequest = {
  source_format: "edl" | "otio" | "timecode_mapping";
  source_text: string;
  frame_rate: number | null;
  timecode_mode: "drop_frame" | "non_drop_frame";
};

export type FilmSceneFileSplitRequest = Omit<FilmSceneSplitRequest, "source_text">;

export type FilmSceneSplitSegment = {
  scene_id: string;
  timeline_order: number;
  screen_time_start_seconds: number;
  screen_time_end_seconds: number;
  source_pts_start_seconds: number;
  source_pts_end_seconds: number;
  source_timecode_start: string | null;
  source_timecode_end: string | null;
  frame_rate: number;
  timecode_mode: "drop_frame" | "non_drop_frame";
};

export type FilmSceneSplitResponse = {
  project_id: string;
  source_format: FilmSceneSplitRequest["source_format"];
  story_order_assigned: false;
  message: string;
  segments: FilmSceneSplitSegment[];
};

export type DeliveryQCProfileResponse = {
  profile_id: string;
  buyer: string;
  name: string;
  version: string | null;
  profile_version: number | null;
  workspace_managed: boolean;
  example_only: boolean;
  notice: string | null;
  video: {
    container: string | null;
    codec: string | null;
    frame_rate_fps: number | null;
    width_px: number | null;
    height_px: number | null;
    aspect_ratio: string | null;
    color_space: string | null;
    color_primaries: string | null;
    color_transfer: string | null;
    hdr_metadata: string | null;
  };
  audio: {
    codec: string | null;
    channels: number | null;
    integrated_loudness_lkfs: number | null;
    loudness_tolerance_lu: number | null;
    true_peak_max_db_tp: number | null;
  };
  subtitles: { format: string | null; sync_tolerance_ms: number | null };
  captions: { format: string | null; sync_tolerance_ms: number | null };
  tests: {
    black_frames: {
      maximum_interval_seconds: number | null;
      pixel_threshold: number | null;
      picture_threshold: number | null;
    };
    freeze_frames: {
      maximum_interval_seconds: number | null;
      minimum_detection_seconds: number | null;
      noise_db: number | null;
    };
    flashing_image_test_required: boolean | null;
    photosensitivity_certification_required: boolean | null;
  };
  delivery: {
    credits_required: boolean | null;
    localized_versions: string[] | null;
    required_reports: string[] | null;
    specialist_inspection_required: boolean | null;
  };
};

export type ReviewEstimateResponse = {
  estimated_cost_micros: number;
  cost_limit_micros: number;
  estimated_duration_seconds: number;
  cost_currency: string;
};

export type RubricProfileResponse = {
  rubric_id: VideoTypeId;
  version: number;
  criteria: {
    id: string;
    label: string;
    question: string;
    weight: number;
    creative_director_marks: boolean;
  }[];
  stop_hold_rules: { id: string; label: string }[];
  objective_weights: Record<string, Record<string, number>>;
  evidence_requirements?: string[];
  profile_guidance?: string[];
};

export function saveRubricVersion(
  rubric: RubricProfileResponse,
): Promise<RubricProfileResponse> {
  if (isDemoMode()) return demoUnavailable();
  return requestJson(
    `/rubrics/${rubric.rubric_id}/versions`,
    "POST",
    rubric,
  );
}

export function getDeliveryQCProfiles(): Promise<DeliveryQCProfileResponse[]> {
  if (isDemoMode()) return demoUnavailable();
  return requestJson("/delivery-profiles", "GET");
}

export function createDeliveryQCProfile(
  profile: DeliveryQCProfileResponse,
): Promise<DeliveryQCProfileResponse> {
  if (isDemoMode()) return demoUnavailable();
  return requestJson("/delivery-profiles", "POST", profile);
}

export function updateDeliveryQCProfile(
  profileId: string,
  profile: DeliveryQCProfileResponse,
): Promise<DeliveryQCProfileResponse> {
  if (isDemoMode()) return demoUnavailable();
  return requestJson(
    `/delivery-profiles/${encodeURIComponent(profileId)}`,
    "PUT",
    profile,
  );
}

export async function archiveDeliveryQCProfile(profileId: string): Promise<void> {
  if (isDemoMode()) throw new ReviewApiError(DEMO_UNAVAILABLE_MESSAGE, 501, "DEMO_UNAVAILABLE");
  const response = await fetch(
    `${API_PREFIX}/delivery-profiles/${encodeURIComponent(profileId)}`,
    { method: "DELETE", cache: "no-store" },
  );
  await parseResponse<unknown>(response);
}

export type ReviewApprovalResponse = {
  project_id: string;
  job_id: string;
  asset_id: string;
  asset_version: number;
  reviewer_id: string;
  reviewer_name: string | null;
  reviewer_email: string | null;
  approved_at: string;
};

export type OutcomeRecordResponse = {
  id: string;
  project_id: string;
  asset_id: string | null;
  creative_version_hash: string;
  platform_account: string;
  goal: string;
  metric_definition: string;
  observation_horizon: string;
  spend: string;
  audience: string;
  placements: string;
  consent: boolean;
  client_id: string;
  media_hash: string;
  version: number;
  metric_name: string;
  metric_value: Record<string, unknown>;
  pre_release_findings: Array<Record<string, unknown>>;
  observed_at: string;
};

export type OutcomePredictionStatusResponse = {
  posted_videos_with_outcomes: number;
  required_posted_videos: number;
  prediction_available: boolean;
};

export type TechnicalCheckResponse = {
  check_id: string;
  status: "complete" | "incomplete";
  message: string;
  measured_values: Record<string, unknown>;
  error_code: string | null;
};

export type CreativeDirectorCriterionMark = {
  criterion_id: "emotion" | "craft";
  rating: number | null;
  not_applicable: boolean;
  reason?: string | null;
  suggested_fix?: string | null;
};

export type SubmissionProgress = {
  filename: string;
  percent: number;
  uploadedCount: number;
  totalCount: number;
};

export type IdempotencyKeys = {
  project: string;
  job: string;
  asset: (assetId: string) => string;
};

export type SubmissionResult = {
  project: ProjectResponse;
  job: ReviewJobResponse;
};

export class ReviewApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
    readonly code: string,
    readonly resourceId?: string,
    readonly incompleteChecks: string[] = [],
  ) {
    super(message);
    this.name = "ReviewApiError";
  }
}

export class ReviewSubmissionError extends ReviewApiError {
  constructor(
    message: string,
    status: number,
    code: string,
    readonly projectId: string,
    readonly mainAssetId?: string,
    readonly jobId?: string,
  ) {
    super(message, status, code, jobId);
    this.name = "ReviewSubmissionError";
  }
}

const API_PREFIX = "/api/backend/api/v1";
const DEMO_UNAVAILABLE_MESSAGE = "Not available in demo.";

export function isDemoMode(): boolean {
  return typeof document !== "undefined" &&
    document.documentElement.dataset.demoMode === "true";
}

function demoUnavailable<T>(): Promise<T> {
  return Promise.reject(new ReviewApiError(DEMO_UNAVAILABLE_MESSAGE, 501, "DEMO_UNAVAILABLE"));
}

function demoValue<T>(value: T | undefined): Promise<T> {
  if (value === undefined) {
    return Promise.reject(new ReviewApiError("This sample item is not available in demo.", 404, "DEMO_NOT_FOUND"));
  }
  return Promise.resolve(value);
}

export function getApiHealth(): Promise<{ status: string; service: string; processing: string }> {
  if (isDemoMode()) {
    return Promise.resolve({ status: "ok", service: "articog-demo", processing: "fixtures-only" });
  }
  return fetch("/api/backend/health", { cache: "no-store" }).then((response) =>
    parseResponse<{ status: string; service: string; processing: string }>(response),
  );
}

export function getRubrics(): Promise<RubricProfileResponse[]> {
  if (isDemoMode()) return Promise.resolve(demoFixtures.demoRubrics);
  return requestJson("/rubrics", "GET");
}

export function loginUser(email: string, password: string): Promise<{ user: AuthUserResponse }> {
  if (isDemoMode()) return demoUnavailable();
  return requestJson("/auth/login", "POST", { email, password });
}

export async function loginDemoUser(email: string, password: string): Promise<void> {
  const response = await fetch("/api/demo-login", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ email, password }),
    cache: "no-store",
  });
  await parseResponse<unknown>(response);
}

export function getCurrentUser(): Promise<AuthUserResponse> {
  if (isDemoMode()) return Promise.resolve(demoFixtures.demoUser);
  return requestJson("/auth/me", "GET");
}

export async function logoutUser(): Promise<void> {
  if (isDemoMode()) {
    const response = await fetch("/api/demo-login", {
      method: "DELETE",
      cache: "no-store",
    });
    if (!response.ok) await parseResponse<never>(response);
    return;
  }
  const response = await fetch(`${API_PREFIX}/auth/logout`, {
    method: "POST",
    cache: "no-store",
  });
  if (!response.ok) await parseResponse<never>(response);
}

function toApiVideoType(videoType: VideoType): VideoTypeId {
  return getVideoTypeId(videoType);
}

function toApiAssetCategory(category: AssetCategory | "Reference master"): string {
  return category
    .replaceAll(" ", "_")
    .replaceAll("-", "_")
    .toLowerCase();
}

async function requestJson<T>(
  path: string,
  method: "GET" | "POST" | "PATCH" | "PUT",
  body?: unknown,
  idempotencyKey?: string,
): Promise<T> {
  const headers = new Headers();
  if (body !== undefined) headers.set("Content-Type", "application/json");
  if (idempotencyKey) headers.set("Idempotency-Key", idempotencyKey);
  const response = await fetch(`${API_PREFIX}${path}`, {
    method,
    headers,
    body: body === undefined ? undefined : JSON.stringify(body),
    cache: "no-store",
  });
  return parseResponse<T>(response);
}

async function parseResponse<T>(response: Response): Promise<T> {
  const body: unknown = await response.json().catch(() => null);
  if (!response.ok) {
    const detail =
      typeof body === "object" && body !== null && "detail" in body
        ? (body as { detail: unknown }).detail
        : null;
    const code =
      typeof detail === "object" && detail !== null && "code" in detail
        ? String((detail as { code: unknown }).code)
        : "REQUEST_FAILED";
    const resourceId =
      typeof detail === "object" && detail !== null && "job_id" in detail
        ? String((detail as { job_id: unknown }).job_id)
        : undefined;
    const incompleteChecks =
      typeof detail === "object" &&
      detail !== null &&
      "incomplete_checks" in detail &&
      Array.isArray((detail as { incomplete_checks: unknown }).incomplete_checks)
        ? (detail as { incomplete_checks: unknown[] }).incomplete_checks
            .filter((check): check is string => typeof check === "string")
        : [];
    const message =
      typeof detail === "object" && detail !== null && "message" in detail
        ? String((detail as { message: unknown }).message)
        : typeof detail === "string"
          ? detail
          : "The review request could not be completed.";
    throw new ReviewApiError(
      message,
      response.status,
      code,
      resourceId,
      incompleteChecks,
    );
  }
  return body as T;
}

function uploadAsset(
  projectId: string,
  category: AssetCategory | "Reference master",
  file: File,
  idempotencyKey: string,
  onProgress: (percent: number) => void,
  endpoint = `/projects/${projectId}/assets`,
): Promise<AssetResponse> {
  if (isDemoMode()) return demoUnavailable();
  return new Promise((resolve, reject) => {
    const formData = new FormData();
    formData.set("category", toApiAssetCategory(category));
    formData.set("upload", file, file.name);
    const request = new XMLHttpRequest();
    request.open("POST", `${API_PREFIX}${endpoint}`);
    request.setRequestHeader("Idempotency-Key", idempotencyKey);
    request.upload.onprogress = (event) => {
      if (event.lengthComputable) onProgress(Math.round((event.loaded / event.total) * 100));
    };
    request.onerror = () => reject(new ReviewApiError("The asset upload failed.", 0, "UPLOAD_FAILED"));
    request.onabort = () => reject(new ReviewApiError("The asset upload was cancelled.", 0, "UPLOAD_CANCELLED"));
    request.onload = async () => {
      try {
        const response = new Response(request.responseText, {
          status: request.status,
          headers: { "Content-Type": request.getResponseHeader("Content-Type") ?? "application/json" },
        });
        resolve(await parseResponse<AssetResponse>(response));
      } catch (error) {
        reject(error);
      }
    };
    request.send(formData);
  });
}

export async function validateVideoAsset(assetId: string): Promise<void> {
  if (isDemoMode()) throw new ReviewApiError(DEMO_UNAVAILABLE_MESSAGE, 501, "DEMO_UNAVAILABLE");
  const response = await fetch(`${API_PREFIX}/assets/${assetId}/validate-video`, {
    method: "POST",
    cache: "no-store",
  });
  await parseResponse<unknown>(response);
}

export function getFilmScenes(projectId: string): Promise<FilmSceneResponse[]> {
  return requestJson(`/projects/${projectId}/film-scenes`, "GET");
}

export async function parseFilmScreenplay(
  projectId: string,
  screenplay: File,
): Promise<FilmScreenplayParseResponse> {
  if (isDemoMode()) return demoUnavailable();
  const form = new FormData();
  form.set("screenplay", screenplay);
  const response = await fetch(
    `${API_PREFIX}/projects/${projectId}/film-screenplay/parse`,
    { method: "POST", body: form, cache: "no-store" },
  );
  return parseResponse<FilmScreenplayParseResponse>(response);
}

export function getFilmTakes(
  projectId: string,
  sceneId: string,
): Promise<FilmDailyFootageResponse> {
  return requestJson(
    `/projects/${projectId}/film-scenes/${encodeURIComponent(sceneId)}/takes`,
    "GET",
  );
}

export function reviewFilmTakeVisualContinuity(
  projectId: string,
  sceneId: string,
  takeNumber: number,
  payload: {
    previous_take_number: number | null;
    assessments: {
      field: "props" | "hair" | "costume" | "eye_line" | "screen_direction";
      decision: "consistent" | "difference";
      note?: string | null;
    }[];
  },
): Promise<FilmDailyFootageResponse> {
  if (isDemoMode()) return demoUnavailable();
  return requestJson(
    `/projects/${projectId}/film-scenes/${encodeURIComponent(sceneId)}/takes/${takeNumber}/visual-review`,
    "POST",
    payload,
  );
}

export function verifyFilmMasterCheck(
  jobId: string,
  checkId:
    | "film_subtitle_audio_sync"
    | "film_caption_audio_sync"
    | "film_credits_presence"
    | "film_cut_continuity",
  verified: boolean,
  note: string | null,
  cutReviews: {
    timestamp_seconds: number;
    decision: "no_issue" | "continuity_issue";
    note?: string | null;
  }[] = [],
): Promise<{
  job_id: string;
  check_id: string;
  check_results: ReviewJobResponse["check_results_json"];
  technical_status: ReviewJobResponse["technical_status"];
}> {
  if (isDemoMode()) return demoUnavailable();
  return requestJson(
    `/jobs/${jobId}/film-master-checks/${checkId}/verification`,
    "POST",
    { verified, note, cut_reviews: cutReviews },
  );
}

export async function uploadFilmTake(
  projectId: string,
  sceneId: string,
  takeNumber: number,
  video: File,
  observationsJson: string,
): Promise<FilmDailyFootageResponse> {
  if (isDemoMode()) return demoUnavailable();
  const form = new FormData();
  form.set("scene_id", sceneId);
  form.set("take_number", String(takeNumber));
  form.set("observations_json", observationsJson);
  form.set("upload", video);
  const response = await fetch(
    `${API_PREFIX}/projects/${projectId}/film-takes`,
    {
      method: "POST",
      headers: { "Idempotency-Key": crypto.randomUUID() },
      body: form,
      cache: "no-store",
    },
  );
  return parseResponse<FilmDailyFootageResponse>(response);
}

export function getFilmReviewGuidance(): Promise<FilmReviewGuidanceResponse> {
  return requestJson("/film-review-guidance", "GET");
}

export function getFilmContinuityLedger(projectId: string): Promise<FilmContinuityConflictResponse[]> {
  return requestJson(`/projects/${projectId}/film-ledger`, "GET");
}

export function splitFilmScenes(
  projectId: string,
  request: FilmSceneSplitRequest,
): Promise<FilmSceneSplitResponse> {
  return requestJson(`/projects/${projectId}/film-scenes/split`, "POST", request);
}

export async function uploadFilmSceneTimeline(
  projectId: string,
  file: File,
  request: FilmSceneFileSplitRequest,
): Promise<FilmSceneSplitResponse> {
  if (isDemoMode()) return demoUnavailable();
  const form = new FormData();
  form.set("timeline_file", file, file.name);
  form.set("source_format", request.source_format);
  form.set("timecode_mode", request.timecode_mode);
  if (request.frame_rate !== null) form.set("frame_rate", String(request.frame_rate));
  const response = await fetch(
    `${API_PREFIX}/projects/${encodeURIComponent(projectId)}/film-scenes/split-upload`,
    { method: "POST", body: form, cache: "no-store" },
  );
  return parseResponse<FilmSceneSplitResponse>(response);
}

export function saveFilmScene(
  projectId: string,
  sceneId: string,
  scene: FilmSceneInput,
): Promise<FilmSceneResponse> {
  return requestJson(
    `/projects/${projectId}/film-scenes/${encodeURIComponent(sceneId)}`,
    "PUT",
    scene,
  );
}

export function updateFilmSceneDecision(
  projectId: string,
  sceneId: string,
  decision: "keep" | "discuss" | "fix",
  reason?: string,
): Promise<FilmSceneResponse> {
  return requestJson(
    `/projects/${projectId}/film-scenes/${encodeURIComponent(sceneId)}/decision`,
    "PATCH",
    { decision, reason },
  );
}

export function getFilmSceneExportPath(projectId: string, format: "json" | "csv" | "markers"): string {
  const query = new URLSearchParams({ format });
  return `${API_PREFIX}/projects/${projectId}/film-export?${query.toString()}`;
}

export function startReviewJob(
  projectId: string,
  assetId: string,
  idempotencyKey: string,
  reviewMode: ReviewMode = "standard",
  deliveryProfileId?: string,
  referenceMasterAssetId?: string,
): Promise<ReviewJobResponse> {
  if (isDemoMode()) return demoUnavailable();
  return requestJson(
    `/projects/${projectId}/jobs`,
    "POST",
    {
      main_asset_id: assetId,
      review_mode: reviewMode,
      delivery_profile_id: deliveryProfileId ?? null,
      reference_master_asset_id: referenceMasterAssetId ?? null,
    },
    idempotencyKey,
  );
}

export function getReviewEstimate(
  videoType: VideoTypeId,
  durationSeconds: number,
  reviewMode: ReviewMode = "standard",
  filmSceneCount?: number,
): Promise<ReviewEstimateResponse> {
  if (isDemoMode()) return demoUnavailable();
  const query = buildReviewEstimateQuery(
    videoType,
    durationSeconds,
    reviewMode,
    filmSceneCount,
  );
  return requestJson(`/jobs/estimate?${query.toString()}`, "GET");
}

export async function submitReview(
  data: ReviewFormData,
  keys: IdempotencyKeys,
  onProgress: (progress: SubmissionProgress) => void,
): Promise<SubmissionResult> {
  if (isDemoMode()) {
    throw new ReviewApiError(DEMO_UNAVAILABLE_MESSAGE, 501, "DEMO_UNAVAILABLE");
  }
  if (!data.videoType) throw new ReviewApiError("Choose a video type before submitting.", 400, "INVALID_SETUP");
  if (data.reviewMode === "delivery_qc" && !data.deliveryProfileId) {
    throw new ReviewApiError("Choose a buyer delivery profile.", 400, "DELIVERY_PROFILE_REQUIRED");
  }
  const submission: ReviewSubmission = {
    ...data,
    videoType: data.videoType,
    referenceMaster: data.referenceMaster?.map(({ file }) => file),
    assets: Object.fromEntries(
      Object.entries(data.assets).map(([category, assets]) => [
        category,
        assets.map(({ file }) => file),
      ]),
    ) as Record<AssetCategory, File[]>,
  };
  const { projectName, objective, audience, platform, country, language, productionStage, creativeBrief } =
    submission;
  const project = await requestJson<ProjectResponse>(
    "/projects",
    "POST",
    {
      name: projectName,
      video_type: toApiVideoType(data.videoType),
      objective,
      audience,
      platform_placement: platform,
      territory: country,
      language,
      production_stage: productionStage,
      creative_brief: creativeBrief || null,
    },
    keys.project,
  );

  const files: { id: string; category: AssetCategory | "Reference master"; file: File }[] = Object.entries(data.assets).flatMap(([category, categoryAssets]) =>
    categoryAssets.map(({ id, file }) => ({ id, category: category as AssetCategory, file })),
  );
  if (data.reviewMode === "delivery_qc") {
    files.push(
      ...(data.referenceMaster ?? []).map(({ id, file }) => ({
        id,
        category: "Reference master" as const,
        file,
      })),
    );
  }
  let uploadedCount = 0;
  let mainAsset: AssetResponse | null = null;
  let referenceMasterAsset: AssetResponse | null = null;
  try {
    if (data.reviewMode === "film") {
      await requestJson(
        `/projects/${project.id}/film-consent`,
        "PUT",
        {
          footage_destination: data.filmConsent.footageDestination.trim(),
          retention_period: data.filmConsent.retentionPeriod.trim(),
          authorized_viewers: data.filmConsent.authorizedViewers
            .split(",")
            .map((viewer) => viewer.trim())
            .filter(Boolean),
          written_consent: data.filmConsent.writtenConsent.trim(),
        },
      );
    }
    for (const { id, category, file } of files) {
      const asset = await uploadAsset(
        project.id,
        category,
        file,
        keys.asset(id),
        (percent) =>
          onProgress({
            filename: file.name,
            percent,
            uploadedCount,
            totalCount: files.length,
          }),
      );
      uploadedCount += 1;
      onProgress({
        filename: file.name,
        percent: 100,
        uploadedCount,
        totalCount: files.length,
      });
      if (category === "Main video") {
        mainAsset = asset;
        await validateVideoAsset(asset.id);
      } else if (category === "Reference master") {
        referenceMasterAsset = asset;
        await validateVideoAsset(asset.id);
      }
    }
    if (!mainAsset) throw new ReviewApiError("A main video is required.", 400, "MAIN_VIDEO_REQUIRED");

    const job = await startReviewJob(
      project.id,
      mainAsset.id,
      keys.job,
      data.reviewMode,
      data.deliveryProfileId,
      referenceMasterAsset?.id,
    );
    if (job.status === "failed") {
      throw new ReviewApiError("The review job was not queued.", 503, job.error_code ?? "JOB_FAILED", job.id);
    }
    return { project, job };
  } catch (error) {
    if (error instanceof ReviewApiError) {
      throw new ReviewSubmissionError(
        error.message,
        error.status,
        error.code,
        project.id,
        mainAsset?.id,
        error.resourceId,
      );
    }
    throw error;
  }
}

export function getProject(projectId: string): Promise<ProjectResponse> {
  if (isDemoMode()) return demoValue(demoFixtures.getDemoProject(projectId));
  return requestJson(`/projects/${projectId}`, "GET");
}

export function getProjects(): Promise<ProjectListItem[]> {
  if (isDemoMode()) return Promise.resolve(demoFixtures.demoProjects);
  return requestJson("/projects?limit=100", "GET");
}

export function getProjectSummary(): Promise<ProjectSummaryResponse> {
  if (isDemoMode()) return Promise.resolve(demoFixtures.demoProjectSummary);
  return requestJson("/projects/summary", "GET");
}

export function getAuditLog(): Promise<{ events: AuditLogEventResponse[] }> {
  if (isDemoMode()) return demoUnavailable();
  return requestJson("/audit-logs?limit=100", "GET");
}

export function updateProjectContext(
  projectId: string,
  context: Partial<{
    name: string;
    objective: string;
    audience: string;
    platform_placement: string;
    territory: string;
    language: string;
    production_stage: string;
    creative_brief: string | null;
  }>,
): Promise<ProjectResponse> {
  if (isDemoMode()) return demoUnavailable();
  return requestJson(`/projects/${projectId}/context`, "PATCH", context);
}

export function updateProjectRetention(
  projectId: string,
  retentionDays: number,
): Promise<ProjectResponse> {
  if (isDemoMode()) return demoUnavailable();
  return requestJson(`/projects/${projectId}/retention`, "PATCH", {
    retention_days: retentionDays,
  });
}

export function getAssetDeletionLog(
  projectId: string,
): Promise<{ project_id: string; deletions: AssetDeletionLogResponse[] }> {
  if (isDemoMode()) return Promise.resolve({ project_id: projectId, deletions: [] });
  return requestJson(`/projects/${projectId}/deletion-log`, "GET");
}

export function deleteProjectAssets(
  projectId: string,
  confirmation: string,
): Promise<{ project_id: string; deleted_count: number }> {
  if (isDemoMode()) return demoUnavailable();
  return requestJson(`/projects/${projectId}/delete-assets`, "POST", { confirmation });
}

export function getReviewJob(jobId: string): Promise<ReviewJobResponse> {
  if (isDemoMode()) return demoValue(demoFixtures.demoJobs[jobId]);
  return requestJson(`/jobs/${jobId}`, "GET");
}

export function getSignedAssetUrl(
  assetId: string,
  inline = false,
): Promise<SignedAssetUrlResponse> {
  if (isDemoMode()) {
    return Promise.resolve({ url: "#demo-sample", expires_at: "2099-01-01T00:00:00.000Z" });
  }
  const query = inline ? "?inline=true" : "";
  return requestJson<SignedAssetUrlResponse>(
    `/assets/${assetId}/signed-url${query}`,
    "GET",
  ).then((response) => ({
    ...response,
    url: response.url.startsWith("/api/v1/")
      ? `/api/backend${response.url}`
      : response.url,
  }));
}

export function cancelReviewJob(jobId: string): Promise<ReviewJobResponse> {
  if (isDemoMode()) return demoUnavailable();
  return requestJson(`/jobs/${jobId}/cancel`, "POST", {});
}

export function retryReviewJob(jobId: string): Promise<ReviewJobResponse> {
  if (isDemoMode()) return demoUnavailable();
  return requestJson(`/jobs/${jobId}/retry`, "POST", {});
}

export function saveCreativeDirectorAssessment(
  jobId: string,
  criteria: CreativeDirectorCriterionMark[],
): Promise<ReviewJobResponse> {
  if (isDemoMode()) return demoUnavailable();
  return requestJson(`/jobs/${jobId}/creative-effectiveness`, "PATCH", { criteria });
}

export type FindingResponse = {
  id: string;
  job_id: string;
  comparison_key: string;
  human_decision?:
    | "open"
    | "accepted"
    | "rejected"
    | "intentional"
    | "needs_revision"
    | "dismissed"
    | "needs_discussion"
    | null;
  review_status: "open" | "accepted" | "rejected" | "intentional";
  review_comment: string | null;
  reviewer_id: string | null;
  reviewer_name: string | null;
  reviewer_email: string | null;
  code: string;
  category: "technical" | "visual" | "review";
  severity: "must_fix" | "should_fix" | "can_accept";
  title: string;
  description: string;
  suggested_fix: string;
  ai_generated_shot?: boolean;
  regeneration_prompt?: string | null;
  confidence: number;
  evidence_coverage_count: number;
  version_comparison?: "resolved" | "remaining" | "new" | "intentional" | null;
  rubric_version: number;
  human_verification_required: boolean;
  speech_language?: "telugu" | "hindi" | "hinglish" | "other" | "unknown" | null;
  reviewer_assessments?: Array<{
    reviewer: string;
    code: string;
    severity: "must_fix" | "should_fix" | "can_accept";
    confidence: number;
    title: string;
    description: string;
    suggested_fix: string;
    start_seconds: number;
    end_seconds: number;
    verification_source: "original" | "second_pass";
  }>;
  verification_status?: "not_required" | "verified" | "disagreed" | "incomplete";
  evidence: Array<{
    id: string | null;
    asset_id: string | null;
    start_seconds: number;
    end_seconds: number;
    evidence_type: string;
    evidence_class: "A" | "B" | "C" | "D" | "E";
    quote_or_observation: string;
    reviewer?: string | null;
  }>;
};

export type ClientReportLinkResponse = {
  id: string;
  expires_at: string;
  revoked_at: string | null;
  created_at: string;
};

export type ClientReportLinkCreatedResponse = {
  id: string;
  token: string;
  expires_at: string;
};

export function getClientReportUrl(token: string): string {
  return `${API_PREFIX}/client-reports/${encodeURIComponent(token)}`;
}

export function getClientReportLinks(jobId: string): Promise<{ links: ClientReportLinkResponse[] }> {
  if (isDemoMode()) return demoUnavailable();
  return requestJson(`/jobs/${encodeURIComponent(jobId)}/client-links`, "GET");
}

export function createClientReportLink(
  jobId: string,
): Promise<ClientReportLinkCreatedResponse> {
  if (isDemoMode()) return demoUnavailable();
  return requestJson(`/jobs/${encodeURIComponent(jobId)}/client-links`, "POST", {});
}

export async function revokeClientReportLink(jobId: string, linkId: string): Promise<void> {
  if (isDemoMode()) throw new ReviewApiError(DEMO_UNAVAILABLE_MESSAGE, 501, "DEMO_UNAVAILABLE");
  const response = await fetch(
    `${API_PREFIX}/jobs/${encodeURIComponent(jobId)}/client-links/${encodeURIComponent(linkId)}`,
    { method: "DELETE", cache: "no-store" },
  );
  if (!response.ok) {
    await parseResponse<never>(response);
    throw new ReviewApiError(
      "Could not revoke the client link.",
      response.status,
      "CLIENT_LINK_REVOKE_FAILED",
    );
  }
}

export function getFindings(jobId: string): Promise<{ job_id: string; findings: FindingResponse[] }> {
  if (isDemoMode()) return demoValue(demoFixtures.demoFindingsByJob[jobId]).then((findings) => ({ job_id: jobId, findings }));
  return requestJson(`/jobs/${jobId}/findings`, "GET");
}

export async function downloadFindingsExport(
  jobId: string,
  format: "json" | "csv",
): Promise<Blob> {
  if (isDemoMode()) {
    throw new ReviewApiError(DEMO_UNAVAILABLE_MESSAGE, 501, "DEMO_UNAVAILABLE");
  }
  const response = await fetch(
    `${API_PREFIX}/jobs/${encodeURIComponent(jobId)}/findings/export.${format}`,
    { cache: "no-store" },
  );
  if (!response.ok) {
    await parseResponse<never>(response);
    throw new ReviewApiError("Could not export findings.", response.status, "EXPORT_FAILED");
  }
  return response.blob();
}

export function updateFindingDecision(
  findingId: string,
  decision:
    | "open"
    | "accepted"
    | "rejected"
    | "intentional"
    | "needs_revision"
    | "dismissed"
    | "needs_discussion",
  comment?: string,
): Promise<{
  finding_id: string;
  decision: string;
  comment: string | null;
  reviewer_id: string;
  reviewer_name: string | null;
  reviewer_email: string | null;
  created_at: string;
}> {
  if (isDemoMode()) return demoUnavailable();
  return requestJson(`/findings/${findingId}/decision`, "PATCH", { decision, comment });
}

export function updateFindingRegeneration(
  findingId: string,
  aiGeneratedShot: boolean,
  regenerationPrompt: string | null,
): Promise<{
  finding_id: string;
  ai_generated_shot: boolean;
  regeneration_prompt: string | null;
}> {
  if (isDemoMode()) return demoUnavailable();
  return requestJson(`/findings/${findingId}/regeneration`, "PATCH", {
    ai_generated_shot: aiGeneratedShot,
    regeneration_prompt: regenerationPrompt,
  });
}

export function updateLanguageVerification(
  jobId: string,
  payload: LanguageVerificationUpdate,
): Promise<ReviewJobResponse> {
  if (isDemoMode()) return demoUnavailable();
  return requestJson(
    `/jobs/${encodeURIComponent(jobId)}/language-verification`,
    "POST",
    payload,
  );
}

export function getLabelRightsChecklist(projectId: string): Promise<LabelRightsChecklistResponse> {
  if (isDemoMode()) return demoValue(demoFixtures.getDemoRights(projectId));
  return requestJson(`/projects/${projectId}/label-rights-checklist`, "GET");
}

export function saveLabelRightsChecklist(
  projectId: string,
  checklist: LabelRightsChecklistData,
): Promise<LabelRightsChecklistResponse> {
  if (isDemoMode()) return demoUnavailable();
  return requestJson(`/projects/${projectId}/label-rights-checklist`, "PATCH", checklist);
}

export function getReviewApproval(projectId: string): Promise<ReviewApprovalResponse | null> {
  if (isDemoMode()) return Promise.resolve(null);
  return requestJson(`/projects/${projectId}/approval`, "GET");
}

export function approveReview(jobId: string): Promise<ReviewApprovalResponse> {
  if (isDemoMode()) return demoUnavailable();
  return requestJson(`/jobs/${jobId}/approval`, "POST");
}

export type VersionSummaryResponse = {
  asset: AssetResponse;
  job: ReviewJobResponse | null;
  findings: FindingResponse[];
};

export type VersionHistoryResponse = {
  project_id: string;
  versions: VersionSummaryResponse[];
};

export type VersionComparisonResponse = {
  project_id: string;
  before: VersionSummaryResponse;
  after: VersionSummaryResponse;
  confirmed_matches: VersionFindingMatchResponse[];
};

export type VersionFindingMatchResponse = {
  before_version: number;
  after_version: number;
  before_finding_id: string;
  after_finding_id: string;
  reviewer_id: string;
  created_at: string;
};

export function getProjectVersionHistory(projectId: string): Promise<VersionHistoryResponse> {
  if (isDemoMode()) return demoValue(demoFixtures.getDemoVersions(projectId));
  return requestJson(`/projects/${projectId}/versions`, "GET");
}

export function getOutcomeRecords(projectId: string): Promise<OutcomeRecordResponse[]> {
  if (isDemoMode()) return demoUnavailable();
  return requestJson(`/projects/${projectId}/outcomes`, "GET");
}

export function getOutcomePredictionStatus(
  projectId: string,
): Promise<OutcomePredictionStatusResponse> {
  if (isDemoMode()) return demoUnavailable();
  return requestJson(`/projects/${projectId}/outcomes/prediction-status`, "GET");
}

export function importOutcomeCsv(
  projectId: string,
  assetId: string,
  clientId: string,
  csvText: string,
  consent: boolean,
): Promise<{ imported_count: number; records: OutcomeRecordResponse[] }> {
  if (isDemoMode()) return demoUnavailable();
  return requestJson(`/projects/${projectId}/outcomes/import`, "POST", {
    asset_id: assetId,
    client_id: clientId,
    csv_text: csvText,
    consent,
  });
}

export function compareReviewVersions(
  projectId: string,
  before: number,
  after: number,
): Promise<VersionComparisonResponse> {
  if (isDemoMode()) {
    return demoValue(demoFixtures.getDemoVersions(projectId)).then((history) => {
      const beforeVersion = history.versions.find((version) => version.asset.version === before);
      const afterVersion = history.versions.find((version) => version.asset.version === after);
      if (!beforeVersion || !afterVersion) {
        throw new ReviewApiError("This sample version comparison is not available in demo.", 404, "DEMO_NOT_FOUND");
      }
      return { project_id: projectId, before: beforeVersion, after: afterVersion, confirmed_matches: [] };
    });
  }
  return requestJson(`/projects/${projectId}/versions/compare?before=${before}&after=${after}`, "GET");
}

export function confirmVersionFindingMatch(
  projectId: string,
  beforeVersion: number,
  afterVersion: number,
  beforeFindingId: string,
  afterFindingId: string,
): Promise<VersionFindingMatchResponse> {
  if (isDemoMode()) return demoUnavailable();
  return requestJson(`/projects/${projectId}/versions/matches`, "PUT", {
    before_version: beforeVersion,
    after_version: afterVersion,
    before_finding_id: beforeFindingId,
    after_finding_id: afterFindingId,
  });
}

export function uploadRevisedVersion(
  projectId: string,
  file: File,
  idempotencyKey: string,
  onProgress: (percent: number) => void,
): Promise<AssetResponse> {
  if (isDemoMode()) return demoUnavailable();
  return uploadAsset(
    projectId,
    "Main video",
    file,
    idempotencyKey,
    onProgress,
    `/projects/${projectId}/versions`,
  );
}
