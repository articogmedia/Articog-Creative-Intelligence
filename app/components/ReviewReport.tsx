"use client";

import {
  useEffect,
  useMemo,
  useRef,
  useState,
  type ChangeEvent,
  type ReactNode,
} from "react";
import Image from "next/image";
import FindingThumbnail from "./FindingThumbnail";
import FilmReviewPanel from "./FilmReviewPanel";
import ReviewFindingCards from "./ReviewFindingCards";
import ReviewReportHeader from "./ReviewReportHeader";
import ReviewSummaryRow from "./ReviewSummaryRow";
import TimelineMarkerTrack from "./TimelineMarkerTrack";
import { Tabs } from "./ui";
import {
  getProject,
  deleteProjectAssets,
  getAssetDeletionLog,
  getLabelRightsChecklist,
  getProjectVersionHistory,
  getSignedAssetUrl,
  compareReviewVersions,
  confirmVersionFindingMatch,
  approveReview,
  getReviewApproval,
  isDemoMode,
  updateProjectRetention,
  ReviewApiError,
  retryReviewJob,
  saveCreativeDirectorAssessment,
  startReviewJob,
  type CreativeDirectorCriterionMark,
  updateFindingDecision,
  updateFindingRegeneration,
  updateLanguageVerification,
  uploadRevisedVersion,
  validateVideoAsset,
  saveLabelRightsChecklist,
  getOutcomeRecords,
  getOutcomePredictionStatus,
  importOutcomeCsv,
  downloadFindingsExport,
  createClientReportLink,
  getClientReportLinks,
  getClientReportUrl,
  revokeClientReportLink,
  type AILabelGuidanceItem,
  type AssetDeletionLogResponse,
  type AIGeneratedComponent,
  type AIGeneratedContentStatus,
  type FindingResponse,
  type VersionFindingMatchResponse,
  type LabelRightsChecklistData,
  type ProjectResponse,
  type ReviewJobResponse,
  type TechnicalCheckResponse,
  type ReviewApprovalResponse,
  type RightsCheckStatus,
  type VersionSummaryResponse,
  type UserRole,
  type OutcomePredictionStatusResponse,
  type OutcomeRecordResponse,
  type ClientReportLinkResponse,
} from "../lib/api";
import { CREATIVE_DIRECTOR_RATING_OPTIONS } from "../reviews/rubrics";
import { getVideoTypeLabel, type VideoTypeId } from "../reviews/types";
import {
  deriveReviewStatus,
  deriveModeSpecificReviewStatus,
  formatNotVerifiedChecks,
  type ReviewStatus,
} from "../reviews/status";
import {
  buildVersionFindingChoices,
  findConfirmedVersionFindingCounterpart,
  formatEvidenceTimecode,
  getStoredEvidenceFrameUrl,
} from "../lib/version-evidence-comparison";
import {
  formatEvidenceClass,
  isEvidenceClass,
  type EvidenceClass,
} from "../reviews/evidence";

type VideoType = VideoTypeId;
type ReviewFindingStatus = FindingResponse["review_status"];
type FindingRegenerationDraft = {
  aiGeneratedShot: boolean;
  prompt: string;
};
type LanguageReviewItem = { index: number; text: string; timeLabel: string };
type YouTubeABCDCheck = {
  dimension: "A" | "B" | "C" | "D";
  label: string;
  status: "pass" | "fail" | "not_verified";
  message: string;
  timestamp_seconds: number | null;
  evidence_frame_seconds: number | null;
  evidence_class: "A" | "B";
};

function languageReviewItems(check: TechnicalCheckResponse): LanguageReviewItem[] {
  const key = check.check_id === "speech_transcription" ? "segments" : "text_blocks";
  const items = check.measured_values[key];
  if (!Array.isArray(items)) return [];
  return items.flatMap((item, index) => {
    if (typeof item !== "object" || item === null || !("text" in item) || typeof item.text !== "string") {
      return [];
    }
    const time = "start_seconds" in item && typeof item.start_seconds === "number"
      ? item.start_seconds
      : "timestamp_seconds" in item && typeof item.timestamp_seconds === "number"
        ? item.timestamp_seconds
        : null;
    return [{
      index,
      text: item.text,
      timeLabel: time === null ? `Text ${index + 1}` : `${time.toFixed(2)}s`,
    }];
  });
}
type CreativeAssessmentStatus =
  | "scored"
  | "not_applicable"
  | "awaiting_creative_director"
  | "unassessed";
type CreativeMoment = {
  start_seconds: number;
  end_seconds: number;
  observation: string;
};
const SECTION_3_SEVERITY_COLUMN: Partial<Record<VideoType, string>> = {
  meta_ad: "Reel or Meta ad",
  organic_reel: "Reel or Meta ad",
  ugc_ad: "Reel or Meta ad",
  youtube_ad: "Reel or Meta ad",
  product_demo: "Product video",
  brand_film: "Brand film",
};
type CreativeCriterionAssessment = {
  criterion_id: string;
  evidence_class: EvidenceClass;
  label: string;
  description: string;
  weight: number;
  creative_director_marks: boolean;
  applicable: boolean;
  not_applicable_reason: string | null;
  rating: number | null;
  assessment_status: CreativeAssessmentStatus;
  assessed_by: string | null;
  evidence: CreativeMoment[];
  suggested_fix: string | null;
  question: string | null;
  moments: CreativeMoment[];
  assessment_error: string | null;
};
type CreativeStopHoldFlag = {
  flag_id: string;
  label: string;
  issue: string;
  evidence: CreativeMoment[];
};
type CreativeEffectivenessAssessment = {
  evidence_class: EvidenceClass;
  rubric_id: string | null;
  rubric_version: number | null;
  objective_profile: string | null;
  score: number | null;
  coverage: {
    scored_weight: number;
    applicable_weight: number;
    percent: number;
  };
  criteria: CreativeCriterionAssessment[];
  stop_hold_flags: CreativeStopHoldFlag[];
  assessment_issues: string[];
};
type AttentionRiskNote = {
  evidence_class: "E";
  dimension: "hook_timing" | "information_density" | "repetitive_beats" | "payoff" | "share_rewatch";
  assessment: "attention_risk" | "potential_strength" | "unclear";
  start_seconds: number;
  end_seconds: number;
  observation: string;
};
type CreativeDirectorDraft = {
  rating: string;
  notApplicable: boolean;
  reason: string;
  suggestedFix: string;
};
type PendingVersionUpload = {
  file: File;
  filename: string;
  assetId: string | null;
  jobId: string | null;
  assetIdempotencyKey: string;
  jobIdempotencyKey: string;
  validated: boolean;
};

const CREATIVE_DIRECTOR_CRITERION_IDS = ["emotion", "craft"] as const;
const OUTCOME_CSV_COLUMNS = [
  "creative_version_hash",
  "platform_account",
  "goal",
  "metric_definition",
  "observation_horizon",
  "spend",
  "audience",
  "placements",
  "consent",
  "client_id",
  "media_hash",
  "version",
  "metric_name",
  "metric_value",
] as const;
const EMPTY_CREATIVE_DIRECTOR_DRAFTS: Record<"emotion" | "craft", CreativeDirectorDraft> = {
  emotion: { rating: "", notApplicable: false, reason: "", suggestedFix: "" },
  craft: { rating: "", notApplicable: false, reason: "", suggestedFix: "" },
};

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function evidenceLabel(evidence: FindingResponse["evidence"][number]): string {
  return formatEvidenceClass(evidence.evidence_class);
}

function verdictTitle(
  reviewState: ReviewStatus,
  approved: boolean,
):
  | "Ready for human approval"
  | "Fix first"
  | "Stop / hold"
  | "Review incomplete"
  | "In Progress"
  | "Checks failed"
  | "Triage only (not a release certificate)"
  | "Delivery checks passed"
  | "Delivery checks failed"
  | "Delivery checks incomplete"
  | "Final master: pass"
  | "Final master: hold"
  | "Final master: incomplete"
  | "Cancelled"
  | "Not started"
  | "Loading"
  | "Approved" {
  if (approved) return "Approved";
  if (reviewState === "Ready for human approval") return "Ready for human approval";
  if (reviewState === "Fix first") return "Fix first";
  if (reviewState === "Stop / hold") return "Stop / hold";
  return reviewState;
}

function parseCreativeMoments(value: unknown): CreativeMoment[] {
  if (!Array.isArray(value)) return [];
  return value.flatMap((item) => {
    if (
      !isRecord(item) ||
      typeof item.start_seconds !== "number" ||
      typeof item.end_seconds !== "number" ||
      typeof item.observation !== "string"
    ) {
      return [];
    }
    return [{
      start_seconds: item.start_seconds,
      end_seconds: item.end_seconds,
      observation: item.observation,
    }];
  });
}

function parseCreativeAssessment(value: unknown): CreativeEffectivenessAssessment | null {
  if (!isRecord(value) || !Array.isArray(value.criteria) || !isRecord(value.coverage)) return null;
  const score = value.score;
  const scoredWeight = value.coverage.scored_weight;
  const applicableWeight = value.coverage.applicable_weight;
  const coveragePercent = value.coverage.percent;
  if (
    (score !== null && typeof score !== "number") ||
    typeof scoredWeight !== "number" ||
    typeof applicableWeight !== "number" ||
    typeof coveragePercent !== "number"
  ) {
    return null;
  }

  const criteria: CreativeCriterionAssessment[] = [];
  for (const item of value.criteria) {
    const assessmentStatus = isRecord(item) ? item.assessment_status : null;
    if (
      !isRecord(item) ||
      typeof item.criterion_id !== "string" ||
      typeof item.label !== "string" ||
      typeof item.description !== "string" ||
      typeof item.weight !== "number" ||
      typeof item.creative_director_marks !== "boolean" ||
      typeof item.applicable !== "boolean" ||
      (assessmentStatus !== "scored" &&
        assessmentStatus !== "not_applicable" &&
        assessmentStatus !== "awaiting_creative_director" &&
        assessmentStatus !== "unassessed")
    ) {
      continue;
    }
    const rating = item.rating;
    if (rating !== null && typeof rating !== "number") continue;
    criteria.push({
      criterion_id: item.criterion_id,
      evidence_class: isEvidenceClass(item.evidence_class) ? item.evidence_class : "C",
      label: item.label,
      description: item.description,
      weight: item.weight,
      creative_director_marks: item.creative_director_marks,
      applicable: item.applicable,
      not_applicable_reason:
        typeof item.not_applicable_reason === "string" ? item.not_applicable_reason : null,
      rating,
      assessment_status: assessmentStatus,
      assessed_by: typeof item.assessed_by === "string" ? item.assessed_by : null,
      evidence: parseCreativeMoments(item.evidence),
      suggested_fix: typeof item.suggested_fix === "string" ? item.suggested_fix : null,
      question: typeof item.question === "string" ? item.question : null,
      moments: parseCreativeMoments(item.moments),
      assessment_error: typeof item.assessment_error === "string" ? item.assessment_error : null,
    });
  }

  const stopHoldFlags: CreativeStopHoldFlag[] = Array.isArray(value.stop_hold_flags)
    ? value.stop_hold_flags.flatMap((item) => {
        if (
          !isRecord(item) ||
          typeof item.flag_id !== "string" ||
          typeof item.label !== "string" ||
          typeof item.issue !== "string"
        ) {
          return [];
        }
        return [{
          flag_id: item.flag_id,
          label: item.label,
          issue: item.issue,
          evidence: parseCreativeMoments(item.evidence),
        }];
      })
    : [];
  const assessmentIssues = Array.isArray(value.assessment_issues)
    ? value.assessment_issues.filter((issue): issue is string => typeof issue === "string")
    : [];

  return {
    evidence_class: isEvidenceClass(value.evidence_class) ? value.evidence_class : "C",
    rubric_id: typeof value.rubric_id === "string" ? value.rubric_id : null,
    rubric_version:
      typeof value.rubric_version === "number" ? value.rubric_version : null,
    objective_profile:
      typeof value.objective_profile === "string" ? value.objective_profile : null,
    score,
    coverage: {
      scored_weight: scoredWeight,
      applicable_weight: applicableWeight,
      percent: coveragePercent,
    },
    criteria,
    stop_hold_flags: stopHoldFlags,
    assessment_issues: assessmentIssues,
  };
}

function parseAttentionRiskNotes(value: unknown): AttentionRiskNote[] {
  if (!isRecord(value) || !Array.isArray(value.notes)) return [];
  return value.notes.flatMap((item) => {
    if (
      !isRecord(item) ||
      !isAttentionDimension(item.dimension) ||
      !isAttentionAssessment(item.assessment) ||
      typeof item.start_seconds !== "number" ||
      !Number.isFinite(item.start_seconds) ||
      typeof item.end_seconds !== "number" ||
      !Number.isFinite(item.end_seconds) ||
      typeof item.observation !== "string"
    ) {
      return [];
    }
    return [{
      dimension: item.dimension,
      assessment: item.assessment,
      evidence_class: "E",
      start_seconds: item.start_seconds,
      end_seconds: item.end_seconds,
      observation: item.observation,
    }];
  });
}

function isAttentionDimension(value: unknown): value is AttentionRiskNote["dimension"] {
  return (
    value === "hook_timing" ||
    value === "information_density" ||
    value === "repetitive_beats" ||
    value === "payoff" ||
    value === "share_rewatch"
  );
}

function isAttentionAssessment(value: unknown): value is AttentionRiskNote["assessment"] {
  return value === "attention_risk" || value === "potential_strength" || value === "unclear";
}

function aiLabelStatusLabel(status: AILabelGuidanceItem["status"]): string {
  switch (status) {
    case "likely_needed":
      return "Likely needed";
    case "check_needed":
      return "Check needed";
    case "not_indicated":
      return "Not indicated";
  }
}

function parseCreativeDirectorDrafts(snapshot: string): Record<"emotion" | "craft", CreativeDirectorDraft> {
  const parsed: unknown = JSON.parse(snapshot);
  const drafts = { ...EMPTY_CREATIVE_DIRECTOR_DRAFTS };
  if (!Array.isArray(parsed)) return drafts;
  for (const item of parsed) {
    if (
      !isRecord(item) ||
      (item.criterion_id !== "emotion" && item.criterion_id !== "craft")
    ) {
      continue;
    }
    drafts[item.criterion_id] = {
      rating: typeof item.rating === "number" ? String(item.rating) : "",
      notApplicable: item.applicable === false,
      reason: typeof item.reason === "string" ? item.reason : "",
      suggestedFix: typeof item.suggested_fix === "string" ? item.suggested_fix : "",
    };
  }
  return drafts;
}

const REQUIRED_CHECKS = ["metadata", "black_frames", "frozen_frames", "silence", "loudness"];
const TECHNICAL_CHECK_LABELS: Record<string, string> = {
  metadata: "File metadata",
  black_frames: "Black frames",
  frozen_frames: "Frozen frames",
  silence: "Silent sections",
  loudness: "Audio loudness",
};
const SEVERITIES: FindingResponse["severity"][] = ["must_fix", "should_fix", "can_accept"];
const REVIEW_STATUSES: ReviewFindingStatus[] = ["open", "accepted", "rejected", "intentional"];
const AI_COMPONENTS: { value: AIGeneratedComponent; label: string }[] = [
  { value: "person", label: "Person" },
  { value: "voice", label: "Voice" },
  { value: "place", label: "Place" },
  { value: "product", label: "Product" },
  { value: "event", label: "Event" },
];

const RIGHTS_ITEMS: { key: keyof LabelRightsChecklistData; label: string }[] = [
  { key: "india_asci_label", label: "India: ASCI label" },
  { key: "india_it_rules_declaration", label: "India: IT Rules declaration" },
  { key: "new_york_ai_people_disclosure", label: "New York: AI people disclosure" },
  { key: "california_ai_performer_disclosure", label: "California: AI performer disclosure" },
  { key: "us_ftc_ai_testimonial", label: "United States: FTC AI testimonial disclosure" },
  { key: "music_license", label: "Music rights" },
  { key: "footage_license", label: "Footage rights" },
  { key: "trademark_permission", label: "Trademark permission" },
  { key: "voice_consent", label: "Voice consent" },
  { key: "likeness_consent", label: "Likeness consent" },
  { key: "stock_license", label: "Stock asset rights" },
  { key: "model_generated_asset_rights", label: "Model-generated asset rights" },
  { key: "approved_claim_evidence", label: "Evidence for claims" },
  { key: "platform_territory_limits", label: "Platform and territory limits" },
  { key: "client_sign_off", label: "Client sign-off" },
];

const EMPTY_CHECKLIST: LabelRightsChecklistData = {
  ai_generated_content: "not_checked",
  ai_generated_components: [],
  india_asci_label: "not_checked",
  india_it_rules_declaration: "not_checked",
  new_york_ai_people_disclosure: "not_checked",
  california_ai_performer_disclosure: "not_checked",
  us_ftc_ai_testimonial: "not_checked",
  music_license: "not_checked",
  footage_license: "not_checked",
  trademark_permission: "not_checked",
  voice_consent: "not_checked",
  likeness_consent: "not_checked",
  stock_license: "not_checked",
  model_generated_asset_rights: "not_checked",
  approved_claim_evidence: "not_checked",
  platform_territory_limits: "not_checked",
  client_sign_off: "not_checked",
};

const STATUS_OPTIONS: { value: RightsCheckStatus; label: string }[] = [
  { value: "not_checked", label: "Not checked" },
  { value: "confirmed", label: "Confirmed" },
  { value: "not_applicable", label: "Not applicable" },
  { value: "failed", label: "Failed / not cleared" },
];

function displayError(error: unknown, fallback: string): string {
  return error instanceof Error && error.message !== "Failed to fetch" ? error.message : fallback;
}

type ReportTab = "findings" | "score" | "checks" | "labels" | "project" | "versions";

const REPORT_TABS: { id: ReportTab; label: string }[] = [
  { id: "findings", label: "Findings" },
  { id: "score", label: "Score" },
  { id: "checks", label: "Checks" },
  { id: "labels", label: "Labels & rights" },
  { id: "project", label: "Project details" },
  { id: "versions", label: "Versions" },
];

function sentenceCaseLabel(value: string): string {
  const label = value.replaceAll("_", " ");
  return label.charAt(0).toUpperCase() + label.slice(1);
}

function allRequiredChecksComplete(job: ReviewJobResponse | null): boolean {
  if (!job || job.status !== "completed") return false;
  return REQUIRED_CHECKS.every((checkId) =>
    job.check_results_json.some((check) => check.check_id === checkId && check.status === "complete"),
  );
}

function versionStatusLabel(job: ReviewJobResponse | null): string {
  if (!job) return "Not checked";
  if (job.status === "failed") return "Checks failed";
  if (job.status === "incomplete") return "Review incomplete";
  if (job.status === "running" || job.status === "queued") return "Checks in progress";
  if (job.status === "cancelled") return "Cancelled";
  return job.check_results_json.some((check) => check.status === "incomplete")
    ? "Review incomplete"
    : "Checks complete";
}

function getCheck(job: ReviewJobResponse | null, checkId: string) {
  return job?.check_results_json.find((check) => check.check_id === checkId);
}

function getYouTubeABCDChecks(job: ReviewJobResponse | null): YouTubeABCDCheck[] {
  const rawChecks = getCheck(job, "youtube_abcd")?.measured_values.checks;
  if (!Array.isArray(rawChecks)) return [];
  return rawChecks.flatMap((value): YouTubeABCDCheck[] => {
    if (typeof value !== "object" || value === null) return [];
    if (
      !("dimension" in value) ||
      !("label" in value) ||
      !("status" in value) ||
      !("message" in value) ||
      !("evidence_class" in value) ||
      (value.dimension !== "A" && value.dimension !== "B" &&
        value.dimension !== "C" && value.dimension !== "D") ||
      typeof value.label !== "string" ||
      (value.status !== "pass" && value.status !== "fail" &&
        value.status !== "not_verified") ||
      typeof value.message !== "string" ||
      (value.evidence_class !== "A" && value.evidence_class !== "B")
    ) {
      return [];
    }
    return [{
      dimension: value.dimension,
      label: value.label,
      status: value.status,
      message: value.message,
      timestamp_seconds:
        "timestamp_seconds" in value &&
        typeof value.timestamp_seconds === "number" &&
        Number.isFinite(value.timestamp_seconds)
          ? value.timestamp_seconds
          : null,
      evidence_frame_seconds:
        "evidence_frame_seconds" in value &&
        typeof value.evidence_frame_seconds === "number" &&
        Number.isFinite(value.evidence_frame_seconds)
          ? value.evidence_frame_seconds
          : null,
      evidence_class: value.evidence_class,
    }];
  });
}

function getCreativeScore(job: ReviewJobResponse | null): number | null {
  const measuredValues = getCheck(job, "creative_effectiveness")?.measured_values;
  return isRecord(measuredValues) && typeof measuredValues.score === "number"
    ? measuredValues.score
    : null;
}

function getMetaObjectiveProfile(objective: string, objectiveProfile: string | null): string {
  if (objectiveProfile === "awareness") return "Awareness";
  if (objectiveProfile === "sales") return "Sales";
  if (objectiveProfile === "retargeting") return "Retargeting";
  if (objectiveProfile === "app_install") return "App install";
  if (objectiveProfile === "leads") return "Leads (default)";
  const normalized = objective.trim().toLowerCase();
  if (normalized === "awareness" || normalized === "brand awareness") return "Awareness";
  if (normalized.includes("sales")) return "Sales";
  if (normalized === "retargeting") return "Retargeting";
  if (normalized.includes("app install")) return "App install";
  return "Leads (default)";
}

function findingTime(finding: FindingResponse): string {
  const evidence = finding.evidence[0];
  return evidence
    ? `${evidence.start_seconds.toFixed(2)}–${evidence.end_seconds.toFixed(2)}s`
    : "Time unavailable";
}

function findingStart(finding: FindingResponse): number | null {
  return finding.evidence[0]?.start_seconds ?? null;
}

function formatCheckLabel(checkId: string): string {
  return sentenceCaseLabel(checkId.replaceAll("_", " ").replace(/\bocr\b/gi, "OCR"));
}

function csvEscape(value: unknown): string {
  const raw = value === null || value === undefined ? "" : String(value);
  const safe = /^[=+\-@]/.test(raw) ? `'${raw}` : raw;
  return `"${safe.replaceAll('"', '""')}"`;
}

function downloadText(filename: string, mimeType: string, content: string): void {
  const url = URL.createObjectURL(new Blob([content], { type: mimeType }));
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function downloadBlob(filename: string, blob: Blob): void {
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function fileSafeName(value: string): string {
  return value.trim().replace(/[^a-z0-9-_]+/gi, "-").replace(/^-+|-+$/g, "") || "review";
}

export default function ReviewReport({
  projectId,
  videoType,
  job,
  findings,
  findingsLoaded,
  findingsError,
  videoUrl,
  videoDuration,
  playerPanel,
  projectDetails,
  onSeek,
  onFindingDecisionSaved,
  onFindingRegenerationSaved,
  onReviewJobStarted,
  onCreativeAssessmentUpdated,
  currentUserRole,
  clientId,
  onProjectAssetsDeleted,
  onRetryFindings,
}: {
  projectId: string;
  videoType: VideoType;
  job: ReviewJobResponse | null;
  findings: FindingResponse[];
  findingsLoaded: boolean;
  findingsError: string;
  videoUrl: string | null;
  videoDuration: number | null;
  playerPanel: ReactNode;
  projectDetails: ReactNode;
  onSeek: (seconds: number) => void;
  onFindingDecisionSaved: (
    findingId: string,
    status: ReviewFindingStatus,
    comment: string | null,
  ) => void;
  onFindingRegenerationSaved: (
    findingId: string,
    aiGeneratedShot: boolean,
    prompt: string | null,
  ) => void;
  onReviewJobStarted: (job: ReviewJobResponse) => void;
  onCreativeAssessmentUpdated: (job: ReviewJobResponse) => void;
  currentUserRole: UserRole | null;
  clientId: string | null;
  onProjectAssetsDeleted: () => void;
  onRetryFindings: () => void;
}) {
  const [activeReportTab, setActiveReportTab] = useState<ReportTab>("findings");
  const [findingPresentation, setFindingPresentation] = useState<"summary" | "manage">("summary");
  const [selectedFindingId, setSelectedFindingId] = useState<string | null>(null);
  const [passedChecksExpanded, setPassedChecksExpanded] = useState(false);
  const [demoMode, setDemoMode] = useState(false);
  const [project, setProject] = useState<ProjectResponse | null>(null);
  const [projectState, setProjectState] = useState<"loading" | "loaded" | "error">("loading");
  const [projectError, setProjectError] = useState("");
  const [rights, setRights] = useState<LabelRightsChecklistData>(EMPTY_CHECKLIST);
  const [rightsGuidance, setRightsGuidance] = useState<AILabelGuidanceItem[]>([]);
  const [rightsLoadState, setRightsLoadState] = useState<"loading" | "loaded" | "error">("loading");
  const [rightsError, setRightsError] = useState("");
  const [rightsSaving, setRightsSaving] = useState(false);
  const [rightsDirty, setRightsDirty] = useState(false);
  const [rightsSaveMessage, setRightsSaveMessage] = useState("");
  const [versions, setVersions] = useState<VersionSummaryResponse[]>([]);
  const [versionsState, setVersionsState] = useState<"loading" | "loaded" | "error">("loading");
  const [versionsError, setVersionsError] = useState("");
  const [outcomes, setOutcomes] = useState<OutcomeRecordResponse[]>([]);
  const [outcomesState, setOutcomesState] = useState<"loading" | "loaded" | "error">("loading");
  const [outcomesError, setOutcomesError] = useState("");
  const [predictionStatus, setPredictionStatus] =
    useState<OutcomePredictionStatusResponse | null>(null);
  const [outcomeCsvText, setOutcomeCsvText] = useState("");
  const [outcomeCsvFilename, setOutcomeCsvFilename] = useState("");
  const [outcomeConsent, setOutcomeConsent] = useState(false);
  const [outcomeImporting, setOutcomeImporting] = useState(false);
  const [outcomeImportError, setOutcomeImportError] = useState("");
  const [outcomeImportMessage, setOutcomeImportMessage] = useState("");
  const [loadAttempt, setLoadAttempt] = useState(0);
  const [versionsRefresh, setVersionsRefresh] = useState(0);
  const [approvalRefresh, setApprovalRefresh] = useState(0);
  const [approval, setApproval] = useState<ReviewApprovalResponse | null>(null);
  const [approvalState, setApprovalState] = useState<"loading" | "loaded" | "error">("loading");
  const [approvalError, setApprovalError] = useState("");
  const [approvalSaving, setApprovalSaving] = useState(false);
  const [decisionSaving, setDecisionSaving] = useState<string | null>(null);
  const [decisionError, setDecisionError] = useState("");
  const [decisionStatuses, setDecisionStatuses] = useState<Record<string, ReviewFindingStatus>>({});
  const [decisionDraftStatuses, setDecisionDraftStatuses] = useState<Record<string, ReviewFindingStatus>>({});
  const [decisionComments, setDecisionComments] = useState<Record<string, string>>({});
  const [decisionSaved, setDecisionSaved] = useState<Record<string, boolean>>({});
  const [regenerationDrafts, setRegenerationDrafts] =
    useState<Record<string, FindingRegenerationDraft>>({});
  const [regenerationSaving, setRegenerationSaving] = useState<string | null>(null);
  const [regenerationError, setRegenerationError] = useState("");
  const [languageCorrectionDrafts, setLanguageCorrectionDrafts] =
    useState<Record<string, string>>({});
  const [languageVerificationSaving, setLanguageVerificationSaving] = useState<string | null>(null);
  const [languageVerificationError, setLanguageVerificationError] = useState("");
  const [languageVerificationMessage, setLanguageVerificationMessage] = useState("");
  const [versionUploadState, setVersionUploadState] = useState<
    "idle" | "uploading" | "validating" | "starting" | "queued" | "retryable"
  >("idle");
  const [versionUploadProgress, setVersionUploadProgress] = useState(0);
  const [versionUploadFilename, setVersionUploadFilename] = useState("");
  const [versionUploadError, setVersionUploadError] = useState("");
  const pendingVersionUploadRef = useRef<PendingVersionUpload | null>(null);
  const [severityFilters, setSeverityFilters] = useState<FindingResponse["severity"][]>(SEVERITIES);
  const [statusFilters, setStatusFilters] = useState<ReviewFindingStatus[]>(REVIEW_STATUSES);
  const [comparisonSelection, setComparisonSelection] = useState({ beforeId: "", afterId: "" });
  const [versionFindingSelection, setVersionFindingSelection] = useState("");
  const [versionEvidenceIndices, setVersionEvidenceIndices] = useState({ before: 0, after: 0 });
  const [versionVideoUrls, setVersionVideoUrls] = useState<Record<string, string>>({});
  const [versionVideoErrors, setVersionVideoErrors] = useState<Record<string, string>>({});
  const [confirmedVersionMatches, setConfirmedVersionMatches] = useState<VersionFindingMatchResponse[]>([]);
  const [versionComparisonStatuses, setVersionComparisonStatuses] = useState<
    Record<string, NonNullable<FindingResponse["version_comparison"]>>
  >({});
  const [versionMatchDrafts, setVersionMatchDrafts] = useState<Record<string, string>>({});
  const [versionMatchLoading, setVersionMatchLoading] = useState(false);
  const [versionMatchSaving, setVersionMatchSaving] = useState<string | null>(null);
  const [versionMatchError, setVersionMatchError] = useState("");
  const [creativeDirectorDrafts, setCreativeDirectorDrafts] = useState(EMPTY_CREATIVE_DIRECTOR_DRAFTS);
  const [creativeSaving, setCreativeSaving] = useState(false);
  const [creativeSaveError, setCreativeSaveError] = useState("");
  const [creativeSaveMessage, setCreativeSaveMessage] = useState("");
  const [retentionDaysDraft, setRetentionDaysDraft] = useState("30");
  const [retentionSaving, setRetentionSaving] = useState(false);
  const [retentionError, setRetentionError] = useState("");
  const [retentionMessage, setRetentionMessage] = useState("");
  const [deletionLog, setDeletionLog] = useState<AssetDeletionLogResponse[]>([]);
  const [deletionLogState, setDeletionLogState] = useState<"loading" | "loaded" | "error">("loading");
  const [deletionLogError, setDeletionLogError] = useState("");
  const [deletionLogRefresh, setDeletionLogRefresh] = useState(0);
  const [manualDeleteConfirmOpen, setManualDeleteConfirmOpen] = useState(false);
  const [manualDeleteConfirmation, setManualDeleteConfirmation] = useState("");
  const [manualDeleteSaving, setManualDeleteSaving] = useState(false);
  const [manualDeleteError, setManualDeleteError] = useState("");
  const [manualDeleteMessage, setManualDeleteMessage] = useState("");
  const [pdfExporting, setPdfExporting] = useState(false);
  const [pdfExportError, setPdfExportError] = useState("");
  const [exportError, setExportError] = useState("");
  const [clientReportLinks, setClientReportLinks] = useState<ClientReportLinkResponse[]>([]);
  const [clientLinksRefresh, setClientLinksRefresh] = useState(0);
  const [clientLinksLoading, setClientLinksLoading] = useState(false);
  const [clientLinkCreating, setClientLinkCreating] = useState(false);
  const [clientLinkBusyId, setClientLinkBusyId] = useState<string | null>(null);
  const [clientLinkError, setClientLinkError] = useState("");
  const [clientLinkMessage, setClientLinkMessage] = useState("");
  const [createdClientReport, setCreatedClientReport] = useState<{
    id: string;
    jobId: string;
    url: string;
  } | null>(null);

  useEffect(() => {
    setDemoMode(isDemoMode());
  }, []);

  useEffect(() => {
    let active = true;
    if (
      !job?.id ||
      !currentUserRole ||
      !["admin", "producer", "creative_director"].includes(currentUserRole) ||
      demoMode ||
      isDemoMode()
    ) {
      setClientReportLinks([]);
      setClientLinksLoading(false);
      return () => {
        active = false;
      };
    }

    setClientLinksLoading(true);
    setClientReportLinks([]);
    setClientLinkError("");
    getClientReportLinks(job.id)
      .then((response) => {
        if (active) setClientReportLinks(response.links);
      })
      .catch((error: unknown) => {
        if (active) setClientLinkError(displayError(error, "Could not load client links."));
      })
      .finally(() => {
        if (active) setClientLinksLoading(false);
      });
    return () => {
      active = false;
    };
  }, [job?.id, currentUserRole, demoMode, clientLinksRefresh]);

  useEffect(() => {
    let active = true;
    setProject(null);
    setProjectState("loading");
    setProjectError("");
    setRights(EMPTY_CHECKLIST);
    setRightsGuidance([]);
    setRightsLoadState("loading");
    setRightsError("");
    setRightsDirty(false);
    setRightsSaveMessage("");
    getProject(projectId)
      .then((response) => {
        if (!active) return;
        setProject(response);
        setRetentionDaysDraft(String(response.retention_days));
        setProjectState("loaded");
      })
      .catch((error: unknown) => {
        if (!active) return;
        setProjectState("error");
        setProjectError(displayError(error, "Could not load review context. Try again."));
      });

    getLabelRightsChecklist(projectId)
      .then((response) => {
        if (!active) return;
        setRights(response.checklist);
        setRightsGuidance(response.guidance);
        setRightsLoadState("loaded");
      })
      .catch((error: unknown) => {
        if (!active) return;
        setRightsLoadState("error");
        setRightsError(displayError(error, "Could not load label and rights checks. Try again."));
      });

    return () => {
      active = false;
    };
  }, [loadAttempt, projectId]);

  useEffect(() => {
    if (currentUserRole !== "admin") {
      setDeletionLog([]);
      setDeletionLogState("loaded");
      return;
    }
    let active = true;
    setDeletionLogState("loading");
    setDeletionLogError("");
    getAssetDeletionLog(projectId)
      .then((response) => {
        if (!active) return;
        setDeletionLog(response.deletions);
        setDeletionLogState("loaded");
      })
      .catch((error: unknown) => {
        if (!active) return;
        setDeletionLogState("error");
        setDeletionLogError(displayError(error, "Could not load the asset deletion log."));
      });
    return () => {
      active = false;
    };
  }, [currentUserRole, deletionLogRefresh, projectId]);

  useEffect(() => {
    let active = true;
    setVersions([]);
    setVersionsState("loading");
    setVersionsError("");

    getProjectVersionHistory(projectId)
      .then((response) => {
        if (!active) return;
        const ordered = [...response.versions].sort((a, b) => a.asset.version - b.asset.version);
        setVersions(ordered);
        setComparisonSelection({
          beforeId: ordered.length > 1 ? ordered[ordered.length - 2].asset.id : "",
          afterId: ordered.length ? ordered[ordered.length - 1].asset.id : "",
        });
        setVersionsState("loaded");
      })
      .catch((error: unknown) => {
        if (!active) return;
        setVersionsState("error");
        setVersionsError(displayError(error, "Could not load version history. Try again."));
      });

    return () => {
      active = false;
    };
  }, [projectId, versionsRefresh]);

  useEffect(() => {
    let active = true;
    if (demoMode) {
      setOutcomes([]);
      setOutcomesState("loaded");
      setPredictionStatus(null);
      return () => {
        active = false;
      };
    }
    setOutcomesState("loading");
    setOutcomesError("");
    Promise.all([getOutcomeRecords(projectId), getOutcomePredictionStatus(projectId)])
      .then(([records, status]) => {
        if (!active) return;
        setOutcomes(records);
        setPredictionStatus(status);
        setOutcomesState("loaded");
      })
      .catch((error: unknown) => {
        if (!active) return;
        setOutcomesState("error");
        setOutcomesError(displayError(error, "Could not load outcome records."));
      });
    return () => {
      active = false;
    };
  }, [demoMode, projectId, versionsRefresh]);

  useEffect(() => {
    let active = true;
    setApproval(null);
    setApprovalState("loading");
    setApprovalError("");
    getReviewApproval(projectId)
      .then((response) => {
        if (!active) return;
        setApproval(response);
        setApprovalState("loaded");
      })
      .catch((error: unknown) => {
        if (!active) return;
        setApprovalState("error");
        setApprovalError(displayError(error, "Could not load human approval."));
      });

    return () => {
      active = false;
    };
  }, [approvalRefresh, findings, job?.id, projectId, versionsRefresh]);

  useEffect(() => {
    let active = true;
    const selectedVersions = [comparisonSelection.beforeId, comparisonSelection.afterId]
      .map((id) => versions.find((version) => version.asset.id === id))
      .filter((version): version is VersionSummaryResponse => Boolean(version));
    setVersionVideoUrls({});
    setVersionVideoErrors({});
    if (!selectedVersions.length) return;
    if (demoMode) {
      setVersionVideoErrors(
        Object.fromEntries(
          selectedVersions.map((version) => [
            version.asset.id,
            "Invented sample data: video playback is not available in demo mode.",
          ]),
        ),
      );
      return;
    }

    Promise.all(
      selectedVersions.map(async (version) => {
        try {
          const signed = await getSignedAssetUrl(version.asset.id);
          return { id: version.asset.id, url: signed.url, error: "" };
        } catch (error) {
          return {
            id: version.asset.id,
            url: "",
            error: displayError(error, "Could not load this version preview."),
          };
        }
      }),
    ).then((results) => {
      if (!active) return;
      setVersionVideoUrls(
        Object.fromEntries(results.filter((item) => item.url).map((item) => [item.id, item.url])),
      );
      setVersionVideoErrors(
        Object.fromEntries(results.filter((item) => item.error).map((item) => [item.id, item.error])),
      );
    });

    return () => {
      active = false;
    };
  }, [comparisonSelection.afterId, comparisonSelection.beforeId, demoMode, versions]);

  useEffect(() => {
    setDecisionStatuses(
      Object.fromEntries(findings.map((finding) => [finding.id, finding.review_status])),
    );
    setDecisionDraftStatuses(
      Object.fromEntries(findings.map((finding) => [finding.id, finding.review_status])),
    );
    setDecisionComments(
      Object.fromEntries(findings.map((finding) => [finding.id, finding.review_comment ?? ""])),
    );
    setRegenerationDrafts(
      Object.fromEntries(
        findings.map((finding) => [
          finding.id,
          {
            aiGeneratedShot: finding.ai_generated_shot ?? false,
            prompt: finding.regeneration_prompt ?? "",
          },
        ]),
      ),
    );
  }, [findings]);

  const creativeCheck = getCheck(job, "creative_effectiveness");
  const creativeAssessment = parseCreativeAssessment(creativeCheck?.measured_values);
  const attentionRiskCheck = getCheck(job, "attention_risk");
  const attentionRiskNotes = parseAttentionRiskNotes(attentionRiskCheck?.measured_values);
  const creativeDirectorMarkSnapshot = JSON.stringify(
    creativeAssessment?.criteria
      .filter((criterion) => criterion.creative_director_marks)
      .map((criterion) => ({
        criterion_id: criterion.criterion_id,
        rating: criterion.rating,
        applicable: criterion.applicable,
        reason: criterion.not_applicable_reason,
        suggested_fix: criterion.suggested_fix,
      })) ?? [],
  );
  useEffect(() => {
    setCreativeDirectorDrafts(parseCreativeDirectorDrafts(creativeDirectorMarkSnapshot));
    setCreativeSaveError("");
  }, [job?.id, creativeDirectorMarkSnapshot]);

  const sortedFindings = useMemo(
    () =>
      [...findings].sort((a, b) => {
        const order = { must_fix: 0, should_fix: 1, can_accept: 2 };
        return order[a.severity] - order[b.severity] || (findingStart(a) ?? 0) - (findingStart(b) ?? 0);
      }),
    [findings],
  );
  const counts = {
    must_fix: findings.filter(
      (finding) =>
        finding.severity === "must_fix" &&
      !["rejected", "intentional"].includes(
          decisionStatuses[finding.id] ?? finding.review_status,
        ),
    ).length,
    should_fix: findings.filter((finding) => finding.severity === "should_fix").length,
    can_accept: findings.filter((finding) => finding.severity === "can_accept").length,
  };
  const requiredAiReviewIds = [
    "visual_country_details",
    "order_of_events",
    "speech_lip_sync",
    "attention_risk",
  ];
  const aiReviewChecksComplete = requiredAiReviewIds.every(
    (checkId) => getCheck(job, checkId)?.status === "complete",
  );
  const incompleteAiReviewCheck = requiredAiReviewIds
    .map((checkId) => getCheck(job, checkId))
    .find((check) => check?.status !== "complete");
  const technicalChecksComplete = allRequiredChecksComplete(job);
  const visualCheck = job ? getCheck(job, "visual_review") : null;
  const notVerifiedChecks = (job?.check_results_json ?? [])
    .filter((check) =>
      (
        (check.check_id.startsWith("visual_") ||
          ["order_of_events", "speech_lip_sync"].includes(check.check_id)) &&
        check.measured_values.verification_status === "not_verified"
      ) ||
      (
        ["speech_transcription", "on_screen_text"].includes(check.check_id) &&
        check.measured_values.human_verification_required === true
      ),
    )
    .map((check) => check.check_id);
  const rightsComplete =
    rightsLoadState === "loaded" &&
    rights.ai_generated_content !== "not_checked" &&
    RIGHTS_ITEMS.every(({ key }) => rights[key] !== "not_checked");
  const rightsFailed =
    rightsLoadState === "loaded" &&
    RIGHTS_ITEMS.some(({ key }) => rights[key] === "failed");
  const rightsValid =
    rights.ai_generated_content !== "present" || rights.ai_generated_components.length > 0;
  const hasMustFix = counts.must_fix > 0;
  const hasCreativeStopHold = Boolean(creativeAssessment?.stop_hold_flags.length);
  const creativeReady =
    creativeCheck?.status === "complete" &&
    creativeAssessment?.coverage.percent === 100 &&
    !hasCreativeStopHold &&
    !rightsFailed &&
    notVerifiedChecks.length === 0 &&
    aiReviewChecksComplete;
  const creativeScoreStatus = rightsFailed || hasCreativeStopHold
    ? "Stop / hold"
    : hasMustFix
      ? "Fix first"
      : notVerifiedChecks.length > 0
        ? "Not verified"
      : creativeCheck?.status !== "complete" || !creativeAssessment
        ? "Incomplete coverage"
        : creativeAssessment.score === null
          ? "No score"
          : creativeAssessment.score >= 85
            ? technicalChecksComplete &&
                visualCheck?.status === "complete" &&
                creativeReady &&
                rightsComplete
              ? "Ready candidate"
              : "85+ · other checks incomplete"
            : creativeAssessment.score >= 70
              ? "Targeted revision"
              : "Deeper review";
  const reviewState: ReviewStatus = job?.status === "completed" &&
    !findingsLoaded &&
    (!job.review_mode || job.review_mode === "standard")
    ? "Loading"
    : deriveReviewStatus({
        jobStatus: job?.status ?? null,
        reviewMode: job?.review_mode,
        deliveryQcState: job?.delivery_qc_state,
      requiresSafeZone: project?.video_type === "meta_ad",
      technicalStatus: job?.technical_status,
        mustFixCount: findingsLoaded ? counts.must_fix : null,
        checkStatuses: Object.fromEntries(
          (job?.check_results_json ?? []).map((check) => [check.check_id, check.status]),
        ),
        creativeCoverage: creativeAssessment?.coverage.percent ?? null,
        creativeScoreAvailable: typeof creativeAssessment?.score === "number",
        creativeStopHold: hasCreativeStopHold,
        notVerifiedChecks,
        labelRightsComplete: rightsComplete,
        labelRightsFailed: rightsFailed,
      });
  const reportVerdictTitle = verdictTitle(reviewState, Boolean(approval));
  const reportInstruction =
    reportVerdictTitle === "Fix first" && counts.must_fix > 0
      ? `Fix ${counts.must_fix} serious ${counts.must_fix === 1 ? "problem" : "problems"} before publishing.`
      : reportVerdictTitle === "Stop / hold"
        ? "Resolve the stop or hold issue before publishing."
        : reportVerdictTitle === "Approved"
          ? "Review the recorded approval before sharing this video."
          : reportVerdictTitle.toLowerCase().includes("incomplete")
            ? "Complete the missing checks before deciding whether to publish."
            : reportVerdictTitle === "Loading" || reportVerdictTitle === "In Progress"
              ? "Wait for the review to finish, then check the results before publishing."
              : reportVerdictTitle === "Checks failed"
                ? "Retry the failed checks before making a publishing decision."
                : reportVerdictTitle === "Ready for human approval"
                  ? "Review the results and ask a person to approve before publishing."
                  : reportVerdictTitle === "Not started"
                    ? "Start the review checks before deciding whether to publish."
                    : "Review the results and ask a person to decide before publishing.";
  const recordedCheckIds = new Set((job?.check_results_json ?? []).map((check) => check.check_id));
  const missingTechnicalChecks = job
    ? REQUIRED_CHECKS
        .filter((checkId) => !recordedCheckIds.has(checkId))
        .map((checkId) => ({
          checkId,
          label: TECHNICAL_CHECK_LABELS[checkId] ?? checkId,
          result: "Not checked",
          message: "This check did not run.",
        }))
    : [];
  const reportCheckResults = [
    ...(job?.check_results_json ?? []).map((check) => ({
      checkId: check.check_id,
      label: formatCheckLabel(check.check_id),
      result: notVerifiedChecks.includes(check.check_id)
        ? "Not verified"
        : check.status === "complete"
          ? "Passed"
          : "Incomplete",
      message: check.message,
    })),
    ...missingTechnicalChecks,
    ...(job && !recordedCheckIds.has("attention_risk")
      ? [{
          checkId: "attention_risk",
          label: "Estimated attention risk",
          result: "Not checked",
          message: "This check did not run.",
        }]
      : []),
  ];
  const passedCheckResults = reportCheckResults.filter((check) => check.result === "Passed");
  const attentionCheckResults = reportCheckResults.filter((check) => check.result !== "Passed");
  const verdictExplanation = job?.status === "failed"
      ? "Checks failed. Resolve the error and run them again."
      : job?.status === "incomplete"
        ? job.error_code === "COST_LIMIT_EXCEEDED"
          ? "The configured per-job cost limit was reached. Further paid calls were stopped; review is incomplete."
          : job.review_mode === "quick_scan"
            ? "Quick scan is triage only and is not a release certificate. Review the remaining checks before making a decision."
          : job.review_mode === "delivery_qc"
            ? "Delivery checks are incomplete or not verified against the pinned buyer profile."
          : job.review_mode === "film"
            ? "The final master has incomplete deterministic checks. Scene judgements still require human review."
          : "Paid-call usage could not be verified, so further paid calls were stopped and the review is incomplete."
      : job?.status === "cancelled"
        ? "Checks were cancelled and have not completed."
        : rightsFailed
          ? "A label or rights check failed or has not been cleared. Resolve it before human review."
        : job?.review_mode === "quick_scan"
          ? "Triage only (not a release certificate). Review all remaining checks before any release decision."
        : job?.review_mode === "delivery_qc"
          ? job.delivery_qc_state === "pass"
            ? "Measured delivery checks passed against the pinned buyer profile. This is not approval."
            : job.delivery_qc_state === "fail"
              ? "One or more measured delivery checks failed against the pinned buyer profile. Resolve them before delivery."
              : "Delivery checks are incomplete or not verified against the pinned buyer profile."
        : job?.review_mode === "film"
          ? `Final master: ${job.technical_status === "pass" ? "pass" : job.technical_status === "fail" || job.technical_status === "conditional" ? "hold" : "incomplete"}. Scene decisions are individual human judgements; no aggregate score or automated approval is produced.`
        : hasMustFix
          ? "Must-fix findings block a ready candidate, regardless of the creative score."
          : hasCreativeStopHold
            ? "A Meta Ad stop/hold condition was identified. Resolve it before human review."
            : notVerifiedChecks.length > 0
              ? "Required scripts or project-territory details are missing; the related checks are not verified and block ready status."
            : !technicalChecksComplete
              ? "One or more technical checks are incomplete."
              : visualCheck?.status !== "complete"
                ? visualCheck?.message || "Visual review is incomplete."
                : !aiReviewChecksComplete
                  ? incompleteAiReviewCheck?.message || "A required AI review is incomplete."
                : !creativeReady
                  ? creativeCheck?.message || "Creative effectiveness is incomplete; unassessed criteria block a ready candidate."
                  : !rightsComplete
                    ? "Confirm the label and rights checklist before a human reviewer decides."
                    : "All available checks are recorded. A human reviewer must make the final decision.";
  const filteredFindings = sortedFindings.filter(
    (finding) =>
      severityFilters.includes(finding.severity) &&
      statusFilters.includes(decisionStatuses[finding.id] ?? finding.review_status),
  );
  const groupedFindings: {
    id: FindingResponse["severity"];
    title: string;
    description: string;
    findings: FindingResponse[];
  }[] = [
    {
      id: "must_fix",
      title: "Must fix",
      description: "Resolve these before a person approves the video.",
      findings: filteredFindings.filter((finding) => finding.severity === "must_fix"),
    },
    {
      id: "should_fix",
      title: "Should fix",
      description: "Review these improvements before the next cut.",
      findings: filteredFindings.filter((finding) => finding.severity === "should_fix"),
    },
    {
      id: "can_accept",
      title: "Can accept",
      description: "These are lower-priority notes that may be acceptable.",
      findings: filteredFindings.filter((finding) => finding.severity === "can_accept"),
    },
  ];
  const comparisonBefore = versions.find(
    (version) => version.asset.id === comparisonSelection.beforeId,
  );
  const comparisonAfter = versions.find(
    (version) => version.asset.id === comparisonSelection.afterId,
  );
  const versionFindingChoices = useMemo(
    () => buildVersionFindingChoices(comparisonBefore, comparisonAfter),
    [comparisonAfter, comparisonBefore],
  );
  useEffect(() => {
    setVersionFindingSelection((current) =>
      versionFindingChoices.some((choice) => choice.key === current)
        ? current
        : versionFindingChoices[0]?.key ?? "",
    );
    setVersionEvidenceIndices({ before: 0, after: 0 });
  }, [versionFindingChoices]);
  const selectedVersionFinding = versionFindingChoices.find(
    (choice) => choice.key === versionFindingSelection,
  );
  useEffect(() => {
    let active = true;
    if (!comparisonBefore || !comparisonAfter) {
      setConfirmedVersionMatches([]);
      setVersionComparisonStatuses({});
      setVersionMatchDrafts({});
      setVersionMatchError("");
      return () => {
        active = false;
      };
    }
    if (comparisonBefore.asset.version >= comparisonAfter.asset.version) {
      setConfirmedVersionMatches([]);
      setVersionComparisonStatuses({});
      setVersionMatchDrafts({});
      setVersionMatchError("Choose an earlier version first, then a later version.");
      return () => {
        active = false;
      };
    }

    setVersionMatchLoading(true);
    setVersionComparisonStatuses({});
    setVersionMatchError("");
    compareReviewVersions(
      projectId,
      comparisonBefore.asset.version,
      comparisonAfter.asset.version,
    )
      .then((response) => {
        if (!active) return;
        const confirmed = response.confirmed_matches;
        setConfirmedVersionMatches(confirmed);
        setVersionComparisonStatuses(
          Object.fromEntries(
            [...response.before.findings, ...response.after.findings]
              .flatMap((finding) =>
                finding.version_comparison
                  ? [[finding.id, finding.version_comparison] as const]
                  : [],
              ),
          ),
        );
        const draftMatches: Record<string, string> = {};
        const assignedAfter = new Set(confirmed.map((match) => match.after_finding_id));
        for (const match of confirmed) {
          draftMatches[match.before_finding_id] = match.after_finding_id;
        }
        for (const beforeFinding of comparisonBefore.findings) {
          if (draftMatches[beforeFinding.id]) continue;
          const suggestion = comparisonAfter.findings.find(
            (afterFinding) =>
              !assignedAfter.has(afterFinding.id) &&
              afterFinding.comparison_key === beforeFinding.comparison_key,
          );
          if (suggestion) draftMatches[beforeFinding.id] = suggestion.id;
        }
        setVersionMatchDrafts(draftMatches);
      })
      .catch((error: unknown) => {
        if (!active) return;
        setVersionMatchError(displayError(error, "Could not load confirmed version matches."));
      })
      .finally(() => {
        if (active) setVersionMatchLoading(false);
      });

    return () => {
      active = false;
    };
  }, [
    comparisonAfter,
    comparisonBefore,
    projectId,
    versionsRefresh,
  ]);
  const confirmedBeforeIds = new Set(
    confirmedVersionMatches.map((match) => match.before_finding_id),
  );
  const confirmedAfterIds = new Set(
    confirmedVersionMatches.map((match) => match.after_finding_id),
  );
  const confirmedComparisonCounterpart = selectedVersionFinding
    ? findConfirmedVersionFindingCounterpart(
        selectedVersionFinding,
        confirmedVersionMatches,
        comparisonBefore,
        comparisonAfter,
      )
    : null;
  const comparisonBeforeFinding = selectedVersionFinding
    ? selectedVersionFinding.side === "before"
      ? selectedVersionFinding.finding
      : confirmedComparisonCounterpart
    : null;
  const comparisonAfterFinding = selectedVersionFinding
    ? selectedVersionFinding.side === "after"
      ? selectedVersionFinding.finding
      : confirmedComparisonCounterpart
    : null;
  function versionFindingStatus(
    finding: FindingResponse,
    isBefore: boolean,
  ): NonNullable<FindingResponse["version_comparison"]> {
    const assigned = versionComparisonStatuses[finding.id] ?? finding.version_comparison;
    if (assigned) return assigned;
    if (finding.human_decision === "intentional" || finding.review_status === "intentional") {
      return "intentional";
    }
    if (isBefore) return confirmedBeforeIds.has(finding.id) ? "remaining" : "resolved";
    return confirmedAfterIds.has(finding.id) ? "remaining" : "new";
  }
  const versionResolvedFindings =
    comparisonBefore?.findings.filter((finding) => versionFindingStatus(finding, true) === "resolved") ?? [];
  const versionStillOpenFindings =
    comparisonBefore?.findings.filter((finding) => versionFindingStatus(finding, true) === "remaining") ?? [];
  const versionNewFindings =
    comparisonAfter?.findings.filter((finding) => versionFindingStatus(finding, false) === "new") ?? [];
  const versionIntentionalFindings = [
    ...(comparisonBefore?.findings.filter((finding) =>
      versionFindingStatus(finding, true) === "intentional",
    ) ?? []),
    ...(comparisonAfter?.findings.filter(
      (finding) =>
        versionFindingStatus(finding, false) === "intentional" &&
        !confirmedAfterIds.has(finding.id),
    ) ?? []),
  ];
  const currentVersion =
    versions.find((version) => version.asset.id === job?.main_asset_id) ?? null;

  async function selectOutcomeCsv(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    event.target.value = "";
    setOutcomeImportError("");
    setOutcomeImportMessage("");
    if (!file) return;
    setOutcomeCsvFilename(file.name);
    try {
      setOutcomeCsvText(await file.text());
    } catch {
      setOutcomeCsvText("");
      setOutcomeImportError("Could not read the CSV file.");
    }
  }

  async function importOutcomes() {
    if (!currentVersion || !clientId || !outcomeConsent || !outcomeCsvText) {
      setOutcomeImportError(
        "Select a creative version, choose a CSV file, and confirm consent.",
      );
      return;
    }
    setOutcomeImporting(true);
    setOutcomeImportError("");
    setOutcomeImportMessage("");
    try {
      const response = await importOutcomeCsv(
        projectId,
        currentVersion.asset.id,
        clientId,
        outcomeCsvText,
        true,
      );
      setOutcomes((current) => [...response.records, ...current]);
      setOutcomeImportMessage(`${response.imported_count} outcome record(s) imported.`);
      setOutcomeCsvText("");
      setOutcomeCsvFilename("");
      setOutcomeConsent(false);
      const status = await getOutcomePredictionStatus(projectId);
      setPredictionStatus(status);
    } catch (error: unknown) {
      setOutcomeImportError(displayError(error, "Could not import outcome records."));
    } finally {
      setOutcomeImporting(false);
    }
  }

  const measuredDuration = job?.check_results_json.find((check) => check.check_id === "metadata")
    ?.measured_values.duration_seconds;
  const timelineDuration =
    videoDuration ?? (typeof measuredDuration === "number" ? measuredDuration : null);

  function updateRights<K extends keyof LabelRightsChecklistData>(
    key: K,
    value: LabelRightsChecklistData[K],
  ) {
    setRights((current) => ({ ...current, [key]: value }));
    setRightsDirty(true);
    setRightsSaveMessage("");
  }

  function updateCreativeDirectorDraft(
    criterionId: "emotion" | "craft",
    update: Partial<CreativeDirectorDraft>,
  ) {
    setCreativeDirectorDrafts((current) => ({
      ...current,
      [criterionId]: { ...current[criterionId], ...update },
    }));
    setCreativeSaveError("");
    setCreativeSaveMessage("");
  }

  async function saveCreativeDirectorMarks() {
    if (!job) return;
    const invalidReason = CREATIVE_DIRECTOR_CRITERION_IDS.some((criterionId) => {
      const mark = creativeDirectorDrafts[criterionId];
      return mark.notApplicable && !mark.reason.trim();
    });
    if (invalidReason) {
      setCreativeSaveError("Add a reason for each criterion marked not applicable.");
      return;
    }
    const marks: CreativeDirectorCriterionMark[] = CREATIVE_DIRECTOR_CRITERION_IDS.map(
      (criterionId) => {
        const draft = creativeDirectorDrafts[criterionId];
        if (draft.notApplicable) {
          return {
            criterion_id: criterionId,
            rating: null,
            not_applicable: true,
            reason: draft.reason.trim(),
          };
        }
        return {
          criterion_id: criterionId,
          rating: draft.rating === "" ? null : Number(draft.rating),
          not_applicable: false,
          suggested_fix: draft.rating === "" ? null : draft.suggestedFix.trim(),
        };
      },
    );
    setCreativeSaving(true);
    setCreativeSaveError("");
    setCreativeSaveMessage("");
    try {
      const updatedJob = await saveCreativeDirectorAssessment(job.id, marks);
      onCreativeAssessmentUpdated(updatedJob);
      setApprovalRefresh((current) => current + 1);
      setCreativeSaveMessage("Creative director marks saved. Human review remains required.");
    } catch (error) {
      setCreativeSaveError(displayError(error, "Could not save creative director marks. Try again."));
    } finally {
      setCreativeSaving(false);
    }
  }

  async function saveVersionFindingMatch(beforeFindingId: string) {
    if (!comparisonBefore || !comparisonAfter) return;
    const afterFindingId = versionMatchDrafts[beforeFindingId];
    if (!afterFindingId) return;
    setVersionMatchSaving(beforeFindingId);
    setVersionMatchError("");
    try {
      const saved = await confirmVersionFindingMatch(
        projectId,
        comparisonBefore.asset.version,
        comparisonAfter.asset.version,
        beforeFindingId,
        afterFindingId,
      );
      setConfirmedVersionMatches((current) => [
        ...current.filter(
          (match) =>
            match.before_finding_id !== saved.before_finding_id &&
            match.after_finding_id !== saved.after_finding_id,
        ),
        saved,
      ]);
    } catch (error) {
      setVersionMatchError(displayError(error, "Could not confirm this finding match. Try again."));
    } finally {
      setVersionMatchSaving(null);
    }
  }

  function setAIGeneratedStatus(status: AIGeneratedContentStatus) {
    setRights((current) => ({
      ...current,
      ai_generated_content: status,
      ai_generated_components:
        status === "present" ? current.ai_generated_components : [],
    }));
    setRightsDirty(true);
    setRightsSaveMessage("");
  }

  function toggleAIComponent(component: AIGeneratedComponent, checked: boolean) {
    const components = new Set(rights.ai_generated_components);
    if (checked) components.add(component);
    else components.delete(component);
    updateRights("ai_generated_components", [...components]);
  }

  async function saveRights() {
    setRightsSaving(true);
    setRightsError("");
    setRightsSaveMessage("");
    try {
      const response = await saveLabelRightsChecklist(projectId, rights);
      setRights(response.checklist);
      setRightsGuidance(response.guidance);
      setApprovalRefresh((current) => current + 1);
      setRightsDirty(false);
      setRightsSaveMessage("Label and rights checks saved.");
    } catch (error) {
      setRightsError(displayError(error, "Could not save label and rights checks. Try again."));
    } finally {
      setRightsSaving(false);
    }
  }

  async function saveFindingDecision(
    findingId: string,
    status: ReviewFindingStatus,
    comment?: string,
  ) {
    setDecisionSaving(findingId);
    setDecisionError("");
    try {
      const saved = await updateFindingDecision(findingId, status, comment);
      setDecisionStatuses((current) => ({ ...current, [findingId]: status }));
      setDecisionDraftStatuses((current) => ({ ...current, [findingId]: status }));
      setDecisionComments((current) => ({ ...current, [findingId]: saved.comment ?? "" }));
      setDecisionSaved((current) => ({ ...current, [findingId]: true }));
      setApproval(null);
      setApprovalRefresh((current) => current + 1);
      onFindingDecisionSaved(findingId, status, saved.comment);
    } catch (error) {
      setDecisionError(displayError(error, "Could not save this finding status. Try again."));
    } finally {
      setDecisionSaving(null);
    }
  }

  async function saveFindingRegeneration(
    findingId: string,
    draftOverride?: FindingRegenerationDraft,
  ) {
    const draft = draftOverride ?? regenerationDrafts[findingId];
    if (!draft) return;
    setRegenerationSaving(findingId);
    setRegenerationError("");
    try {
      const saved = await updateFindingRegeneration(
        findingId,
        draft.aiGeneratedShot,
        draft.aiGeneratedShot ? draft.prompt.trim() || null : null,
      );
      const prompt = saved.regeneration_prompt;
      setRegenerationDrafts((current) => ({
        ...current,
        [findingId]: {
          aiGeneratedShot: saved.ai_generated_shot,
          prompt: prompt ?? "",
        },
      }));
      onFindingRegenerationSaved(
        findingId,
        saved.ai_generated_shot,
        prompt,
      );
    } catch (error) {
      setRegenerationError(displayError(error, "Could not save this regeneration prompt."));
    } finally {
      setRegenerationSaving(null);
    }
  }

  async function saveLanguageCheckVerification(check: TechnicalCheckResponse) {
    if (!job) return;
    const items = languageReviewItems(check);
    const corrections = items.flatMap((item) => {
      const key = `${check.check_id}:${item.index}`;
      const text = languageCorrectionDrafts[key];
      return text !== undefined && text !== item.text
        ? [{ index: item.index, text: text.trim() }]
        : [];
    });
    if (corrections.some((correction) => !correction.text)) {
      setLanguageVerificationError("Corrected text cannot be blank.");
      return;
    }
    setLanguageVerificationSaving(check.check_id);
    setLanguageVerificationError("");
    setLanguageVerificationMessage("");
    try {
      const updated = await updateLanguageVerification(job.id, {
        check_id: check.check_id as "speech_transcription" | "on_screen_text",
        corrections,
      });
      onCreativeAssessmentUpdated(updated);
      setApproval(null);
      setApprovalRefresh((current) => current + 1);
      setLanguageVerificationMessage("Transcript/OCR text was verified and saved.");
    } catch (error) {
      setLanguageVerificationError(
        displayError(error, "Could not save language verification. Try again."),
      );
    } finally {
      setLanguageVerificationSaving(null);
    }
  }

  async function saveLanguageFindingVerification(finding: FindingResponse) {
    if (!job) return;
    setLanguageVerificationSaving(finding.id);
    setLanguageVerificationError("");
    setLanguageVerificationMessage("");
    try {
      const correction = languageCorrectionDrafts[finding.id]?.trim();
      const updated = await updateLanguageVerification(job.id, {
        finding_id: finding.id,
        correction_text: correction || undefined,
      });
      onCreativeAssessmentUpdated(updated);
      onRetryFindings();
      setApproval(null);
      setApprovalRefresh((current) => current + 1);
      setLanguageVerificationMessage("Human review was recorded for the finding.");
    } catch (error) {
      setLanguageVerificationError(
        displayError(error, "Could not save human verification. Try again."),
      );
    } finally {
      setLanguageVerificationSaving(null);
    }
  }

  async function approveCurrentReview() {
    if (
      !job ||
      reviewState !== "Ready for human approval" ||
      !["admin", "creative_director"].includes(currentUserRole ?? "")
    ) return;
    setApprovalSaving(true);
    setApprovalError("");
    try {
      const saved = await approveReview(job.id);
      setApproval(saved);
      setApprovalState("loaded");
    } catch (error) {
      setApprovalState("error");
      setApprovalError(
        error instanceof ReviewApiError &&
          error.code === "REVIEW_NOT_READY" &&
          error.incompleteChecks.length > 0
          ? `Review not ready. Incomplete checks: ${error.incompleteChecks.join(", ")}.`
          : displayError(error, "Could not save human approval. Try again."),
      );
    } finally {
      setApprovalSaving(false);
    }
  }

  async function saveRetentionSettings() {
    const retentionDays = Number(retentionDaysDraft);
    if (!Number.isInteger(retentionDays) || retentionDays < 1 || retentionDays > 3650) {
      setRetentionError("Choose a retention period from 1 to 3650 days.");
      return;
    }
    setRetentionSaving(true);
    setRetentionError("");
    setRetentionMessage("");
    try {
      const updatedProject = await updateProjectRetention(projectId, retentionDays);
      setProject(updatedProject);
      setRetentionDaysDraft(String(updatedProject.retention_days));
      setRetentionMessage("Retention period saved.");
    } catch (error) {
      setRetentionError(displayError(error, "Could not save the retention period."));
    } finally {
      setRetentionSaving(false);
    }
  }

  async function deleteProjectFileContent() {
    if (!project || manualDeleteConfirmation !== project.name) {
      setManualDeleteError("Enter the exact project name to confirm deletion.");
      return;
    }
    setManualDeleteSaving(true);
    setManualDeleteError("");
    setManualDeleteMessage("");
    try {
      const result = await deleteProjectAssets(projectId, manualDeleteConfirmation);
      setManualDeleteMessage(
        result.deleted_count === 1
          ? "Deleted content for 1 uploaded file."
          : `Deleted content for ${result.deleted_count} uploaded files.`,
      );
      setManualDeleteConfirmation("");
      setManualDeleteConfirmOpen(false);
      setDeletionLogRefresh((current) => current + 1);
      setVersionsRefresh((current) => current + 1);
      setVersionVideoUrls({});
      onProjectAssetsDeleted();
    } catch (error) {
      setManualDeleteError(displayError(error, "Could not delete project files."));
    } finally {
      setManualDeleteSaving(false);
    }
  }

  async function uploadNewVersion(file: File) {
    const extension = file.name.slice(file.name.lastIndexOf(".")).toLowerCase();
    if (![".mp4", ".mov", ".webm", ".m4v"].includes(extension) ||
      (file.type && !file.type.startsWith("video/"))) {
      setVersionUploadError("Choose an MP4, MOV, WebM, or M4V video.");
      return;
    }
    if (file.size === 0 || file.size > 2 * 1024 * 1024 * 1024) {
      setVersionUploadError(file.size === 0 ? "Empty video files cannot be uploaded." : "The video exceeds the 2 GB size limit.");
      return;
    }

    pendingVersionUploadRef.current = {
      file,
      filename: file.name,
      assetId: null,
      jobId: null,
      assetIdempotencyKey: crypto.randomUUID(),
      jobIdempotencyKey: crypto.randomUUID(),
      validated: false,
    };
    await continueVersionUpload();
  }

  async function continueVersionUpload() {
    const pending = pendingVersionUploadRef.current;
    if (!pending) return;
    setVersionUploadFilename(pending.filename);
    setVersionUploadProgress(0);
    setVersionUploadError("");
    setVersionUploadState("uploading");
    try {
      if (!pending.assetId) {
        const asset = await uploadRevisedVersion(
          projectId,
          pending.file,
          pending.assetIdempotencyKey,
          setVersionUploadProgress,
        );
        pending.assetId = asset.id;
        setVersionsRefresh((current) => current + 1);
      }
      if (!pending.validated) {
        setVersionUploadState("validating");
        await validateVideoAsset(pending.assetId);
        pending.validated = true;
      }
      setVersionUploadState("starting");
      let newJob: ReviewJobResponse;
      if (pending.jobId) {
        newJob = await retryReviewJob(pending.jobId);
      } else {
        try {
          newJob = await startReviewJob(
            projectId,
            pending.assetId,
            pending.jobIdempotencyKey,
          );
        } catch (error) {
          if (error instanceof ReviewApiError && error.resourceId) {
            pending.jobId = error.resourceId;
          }
          throw error;
        }
      }
      if (newJob.status === "failed") {
        pending.jobId = newJob.id;
        throw new Error("The new review job could not be started.");
      }
      onReviewJobStarted(newJob);
      setVersionUploadState("queued");
      setVersionsRefresh((current) => current + 1);
      pendingVersionUploadRef.current = null;
    } catch (error) {
      setVersionUploadError(displayError(error, "Could not upload this video version. Try again."));
      setVersionUploadState("retryable");
    }
  }

  async function exportReviewJson() {
    setExportError("");
    if (!isDemoMode() && job?.id) {
      try {
        const content = await downloadFindingsExport(job.id, "json");
        downloadBlob(
          `${fileSafeName(project?.name ?? "review")}-findings.json`,
          content,
        );
      } catch (error) {
        setExportError(displayError(error, "Could not export findings. Please try again."));
      }
      return;
    }

    downloadText(
      `${fileSafeName(project?.name ?? "review")}-report.json`,
      "application/json",
      JSON.stringify(
        {
          project: project
            ? {
                name: project.name,
                video_type: project.video_type,
                objective: project.objective,
                audience: project.audience,
                platform_placement: project.platform_placement,
                territory: project.territory,
                language: project.language,
                production_stage: project.production_stage,
                creative_brief: project.creative_brief,
              }
            : null,
          video_version: currentVersion
            ? {
                version: currentVersion.asset.version,
                filename: currentVersion.asset.original_filename,
              }
            : null,
          job_status: job?.status ?? null,
          review_mode: job?.review_mode ?? "standard",
          review_mode_status:
            deriveModeSpecificReviewStatus(
              job?.review_mode,
              job?.technical_status,
              job?.delivery_qc_state,
            ),
          delivery_qc_state: job?.delivery_qc_state ?? null,
          approval: approval
            ? {
                reviewer_id: approval.reviewer_id,
                approved_at: approval.approved_at,
                asset_version: approval.asset_version,
              }
            : null,
          checks: (job?.check_results_json ?? []).filter(
            (check) =>
              job?.review_mode !== "film" ||
              check.check_id !== "creative_effectiveness",
          ),
          findings: findings.map((finding) => ({
            ...finding,
            finding_id: finding.id,
            time_ranges: finding.evidence.map((evidence) => ({
              start_seconds: evidence.start_seconds,
              end_seconds: evidence.end_seconds,
              evidence_class: evidence.evidence_class,
            })),
            human_decision:
              decisionStatuses[finding.id] ??
              finding.human_decision ??
              finding.review_status,
            human_decision_reason:
              decisionComments[finding.id] ?? finding.review_comment,
            status: decisionStatuses[finding.id] ?? finding.review_status,
          })),
          label_rights_checklist: rights,
          ai_label_guidance: rightsGuidance,
        },
        null,
        2,
      ),
    );
  }

  function exportVersionComparison(format: "json" | "csv") {
    if (!comparisonBefore || !comparisonAfter) return;
    const records = [
      ...comparisonBefore.findings.map((finding) => ({
        version: comparisonBefore.asset.version,
        finding,
        comparison_status: versionFindingStatus(finding, true),
      })),
      ...comparisonAfter.findings.map((finding) => ({
        version: comparisonAfter.asset.version,
        finding,
        comparison_status: versionFindingStatus(finding, false),
      })),
    ];
    const filename = `${fileSafeName(project?.name ?? "review")}-v${comparisonBefore.asset.version}-to-v${comparisonAfter.asset.version}-comparison`;
    if (format === "json") {
      downloadText(
        `${filename}.json`,
        "application/json",
        JSON.stringify(
          {
            project_id: projectId,
            before_version: comparisonBefore.asset.version,
            after_version: comparisonAfter.asset.version,
            findings: records.map(({ version, finding, comparison_status }) => ({
              version,
              finding_id: finding.id,
              comparison_status,
              code: finding.code,
              category: finding.category,
              severity: finding.severity,
              confidence: finding.confidence,
              evidence_coverage_count: finding.evidence_coverage_count,
              title: finding.title,
              description: finding.description,
              human_decision: finding.human_decision,
            })),
          },
          null,
          2,
        ),
      );
      return;
    }

    const header = [
      "version",
      "finding_id",
      "comparison_status",
      "code",
      "category",
      "severity",
      "confidence",
      "evidence_coverage_count",
      "title",
      "description",
      "human_decision",
    ];
    const rows = records.map(({ version, finding, comparison_status }) => [
      version,
      finding.id,
      comparison_status,
      finding.code,
      finding.category,
      finding.severity,
      finding.confidence,
      finding.evidence_coverage_count,
      finding.title,
      finding.description,
      finding.human_decision,
    ]);
    const content = [header, ...rows]
      .map((row) => row.map(csvEscape).join(","))
      .join("\r\n");
    downloadText(`${filename}.csv`, "text/csv;charset=utf-8", content);
  }

  async function exportReviewCsv() {
    setExportError("");
    if (!isDemoMode() && job?.id) {
      try {
        const content = await downloadFindingsExport(job.id, "csv");
        downloadBlob(
          `${fileSafeName(project?.name ?? "review")}-findings.csv`,
          content,
        );
      } catch (error) {
        setExportError(displayError(error, "Could not export findings. Please try again."));
      }
      return;
    }

    const header = [
      "review_mode",
      "review_mode_status",
      "delivery_qc_state",
      "finding_id",
      "category",
      "severity",
      "time_start_seconds",
      "time_end_seconds",
      "evidence_class",
      "confidence",
      "description",
      "suggested_fix",
      "ai_generated_shot",
      "regeneration_prompt",
      "human_decision",
      "human_decision_reason",
      "status",
    ];
    const rows = findings.flatMap((finding) => {
      const status = decisionStatuses[finding.id] ?? finding.review_status;
      const decision =
        decisionStatuses[finding.id] ??
        finding.human_decision ??
        finding.review_status;
      const evidence = finding.evidence.length ? finding.evidence : [null];
      return evidence.map((item) => [
        job?.review_mode ?? "standard",
        deriveModeSpecificReviewStatus(
          job?.review_mode,
          job?.technical_status,
          job?.delivery_qc_state,
        ) ?? "",
        job?.delivery_qc_state ?? "",
        finding.id,
        finding.category,
        finding.severity,
        item?.start_seconds,
        item?.end_seconds,
        item?.evidence_class,
        finding.confidence,
        finding.description,
        finding.suggested_fix,
        finding.ai_generated_shot ?? false,
        finding.ai_generated_shot ? finding.regeneration_prompt : "",
        decision,
        decisionComments[finding.id] ?? finding.review_comment,
        status,
      ]);
    });
    const content = [header, ...rows].map((row) => row.map(csvEscape).join(",")).join("\r\n");
    downloadText(`${fileSafeName(project?.name ?? "review")}-findings.csv`, "text/csv;charset=utf-8", content);
  }

  async function createClientLink() {
    if (
      !job ||
      isDemoMode() ||
      !["admin", "producer", "creative_director"].includes(currentUserRole ?? "")
    ) {
      return;
    }
    setClientLinkError("");
    setClientLinkMessage("");
    setClientLinkCreating(true);
    try {
      const link = await createClientReportLink(job.id);
      setCreatedClientReport({
        id: link.id,
        jobId: job.id,
        url: new URL(getClientReportUrl(link.token), window.location.origin).toString(),
      });
      setClientLinkMessage(`Link created. It expires ${new Date(link.expires_at).toLocaleString()}.`);
      setClientLinksRefresh((value) => value + 1);
    } catch (error) {
      setClientLinkError(displayError(error, "Could not create a client link."));
    } finally {
      setClientLinkCreating(false);
    }
  }

  async function copyClientLink() {
    if (!createdClientReport || createdClientReport.jobId !== job?.id) return;
    setClientLinkError("");
    try {
      await navigator.clipboard.writeText(createdClientReport.url);
      setClientLinkMessage("Client link copied.");
    } catch (error) {
      setClientLinkError(displayError(error, "Could not copy the client link. Select and copy the URL instead."));
    }
  }

  async function revokeClientLink(linkId: string) {
    if (
      !job ||
      isDemoMode() ||
      !["admin", "producer", "creative_director"].includes(currentUserRole ?? "")
    ) {
      return;
    }
    setClientLinkError("");
    setClientLinkMessage("");
    setClientLinkBusyId(linkId);
    try {
      await revokeClientReportLink(job.id, linkId);
      if (createdClientReport?.id === linkId) setCreatedClientReport(null);
      setClientLinkMessage("Client link revoked.");
      setClientLinksRefresh((value) => value + 1);
    } catch (error) {
      setClientLinkError(displayError(error, "Could not revoke the client link."));
    } finally {
      setClientLinkBusyId(null);
    }
  }

  async function exportReviewPdf() {
    if (projectState !== "loaded") return;
    setPdfExportError("");
    setPdfExporting(true);
    try {
      const { jsPDF } = await import("jspdf");
      const pdf = new jsPDF({ unit: "pt", format: "a4" });
      const pageWidth = pdf.internal.pageSize.getWidth();
      const pageHeight = pdf.internal.pageSize.getHeight();
      const left = 42;
      const right = 42;
      const contentWidth = pageWidth - left - right;
      let y = 44;

      const clean = (value: unknown): string =>
        String(value ?? "")
          .replaceAll("\u2013", "-")
          .replaceAll("\u2014", "-")
          .replaceAll("\u2018", "'")
          .replaceAll("\u2019", "'")
          .replaceAll("\u2026", "...");

      const ensureSpace = (height: number) => {
        if (y + height <= pageHeight - 44) return;
        pdf.addPage();
        y = 44;
      };

      const writeText = (text: string, size = 10, bold = false, indent = 0) => {
        pdf.setFont("helvetica", bold ? "bold" : "normal");
        pdf.setFontSize(size);
        const lines = pdf.splitTextToSize(clean(text), contentWidth - indent) as string[];
        ensureSpace(lines.length * (size * 1.35));
        pdf.text(lines, left + indent, y, { lineHeightFactor: 1.35 });
        y += lines.length * (size * 1.35) + 4;
      };

      const writeHeading = (text: string) => {
        ensureSpace(26);
        pdf.setDrawColor(210);
        pdf.setFillColor(244, 246, 248);
        pdf.roundedRect(left, y - 15, contentWidth, 24, 3, 3, "FD");
        pdf.setTextColor(35, 45, 55);
        pdf.setFont("helvetica", "bold");
        pdf.setFontSize(12);
        pdf.text(clean(text), left + 8, y + 2);
        y += 30;
      };

      pdf.setTextColor(25, 35, 45);
      pdf.setFont("helvetica", "bold");
      pdf.setFontSize(18);
      pdf.text(clean(project?.name ?? "Review report"), left, y);
      y += 24;
      pdf.setFont("helvetica", "normal");
      pdf.setFontSize(9);
      pdf.setTextColor(90, 100, 110);
      pdf.text(`Generated ${new Date().toLocaleString()}`, left, y);
      y += 18;

      writeHeading("Review summary");
      writeText(`Verdict: ${reportVerdictTitle}`);
      writeText(`Technical job status: ${job?.status ?? "Unavailable"}`);
      writeText(`Technical status: ${job?.technical_status ?? "incomplete"}`);
      writeText(`Review mode: ${job?.review_mode ?? "standard"}`);
      if (job?.review_mode && job.review_mode !== "standard") {
        writeText(
          `Mode-specific status: ${
            deriveModeSpecificReviewStatus(
              job.review_mode,
              job.technical_status,
              job.delivery_qc_state,
            ) ?? "incomplete"
          }`,
        );
      }
      if (job?.review_mode === "delivery_qc") {
        writeText(`Delivery QC state: ${job.delivery_qc_state ?? "incomplete"}`);
      }
      writeText(`Audience risk: ${job?.audience_risk ?? "not_assessed"}`);
      writeText(verdictExplanation);
      writeText(
        "Disclaimer: This report is not an approval and is not legal advice. A person makes the final decision.",
      );
      writeText(`Must fix: ${counts.must_fix}  |  Should fix: ${counts.should_fix}  |  Can accept: ${counts.can_accept}`);
      if (approval) {
        writeText(
          `Approved by ${approval.reviewer_name ?? approval.reviewer_email ?? approval.reviewer_id} on ${new Date(approval.approved_at).toLocaleString()} for version ${approval.asset_version}.`,
        );
      }
      if (demoMode) writeText("Invented sample report. No real video was uploaded or reviewed.");

      writeHeading("Project");
      const projectLines = [
        ["Video type", project ? getVideoTypeLabel(project.video_type) : "Unavailable"],
        ["Version", currentVersion ? `v${currentVersion.asset.version} - ${currentVersion.asset.original_filename}` : "Unavailable"],
        ["Job status", job?.status ?? "Unavailable"],
        ["Objective", project?.objective],
        ["Audience", project?.audience],
        ["Platform placement", project?.platform_placement],
        ["Territory", project?.territory],
        ["Language", project?.language],
        ["Production stage", project?.production_stage],
        ["Creative brief", project?.creative_brief],
      ] as const;
      projectLines.forEach(([label, value]) => {
        if (value !== null && value !== undefined && String(value).trim()) {
          writeText(`${label}: ${String(value).trim()}`);
        }
      });

      writeHeading("Check results");
      if ((job?.check_results_json ?? []).length === 0) {
        writeText("No check results are available.");
      } else {
        (job?.check_results_json ?? []).forEach((check) => {
          writeText(`${check.check_id}: ${check.status}${check.message ? ` - ${check.message}` : ""}`);
        });
      }

      if (comparisonBefore && comparisonAfter) {
        writeHeading(
          `Version comparison: v${comparisonBefore.asset.version} to v${comparisonAfter.asset.version}`,
        );
        [
          ...comparisonBefore.findings.map((finding) => ({
            version: comparisonBefore.asset.version,
            finding,
            isBefore: true,
          })),
          ...comparisonAfter.findings.map((finding) => ({
            version: comparisonAfter.asset.version,
            finding,
            isBefore: false,
          })),
        ].forEach(({ version, finding, isBefore }) => {
          writeText(
            `v${version} · ${versionFindingStatus(finding, isBefore)} · ${finding.title}`,
          );
        });
      }

      writeHeading("Cost and coverage notes");
      const formatCost = (micros: number | null): string =>
        micros === null ? "Unavailable" : `$${(micros / 1_000_000).toFixed(6)} USD`;
      writeText(`Actual metered cost: ${formatCost(job?.cost_micros ?? null)}`);
      writeText(`Estimated cost: ${formatCost(job?.estimated_cost_micros ?? null)}`);
      writeText(`Per-job cost limit: ${formatCost(job?.cost_limit_micros ?? null)}`);
      if (job?.review_mode !== "film") {
        writeText(
          creativeAssessment
            ? `Creative coverage: ${creativeAssessment.coverage.percent.toFixed(1)}% (${creativeAssessment.coverage.scored_weight}/${creativeAssessment.coverage.applicable_weight} applicable weight).`
            : "Creative coverage: unavailable.",
        );
      }
      writeText(
        "Cost estimates are planning guidance, not a provider quote. Coverage is the share of applicable rubric weight that was scored.",
      );

      writeHeading("Findings");
      if (sortedFindings.length === 0) {
        writeText(findingsLoaded ? "No findings were recorded." : "Findings are not loaded yet.");
      } else {
        const severityGroups: Array<{
          severity: FindingResponse["severity"];
          label: string;
        }> = [
          { severity: "must_fix", label: "Must fix" },
          { severity: "should_fix", label: "Should fix" },
          { severity: "can_accept", label: "Can accept" },
        ];
        severityGroups.forEach(({ severity, label }) => {
          const group = sortedFindings.filter((finding) => finding.severity === severity);
          if (group.length === 0) return;
          writeHeading(`${label} (${group.length})`);
          group.forEach((finding, index) => {
            ensureSpace(70);
            writeText(`${index + 1}. ${finding.title}`, 11, true);
            const decision =
              decisionStatuses[finding.id] ??
              finding.human_decision ??
              finding.review_status;
            writeText(`Category: ${finding.category} | Human decision: ${decision}`);
            writeText(`Description: ${finding.description}`);
            writeText(`Suggested fix: ${finding.suggested_fix || "Unavailable"}`);
            if (finding.ai_generated_shot && finding.regeneration_prompt) {
              writeText(`Optional regeneration prompt: ${finding.regeneration_prompt}`);
            }
            const decisionReason =
              decisionComments[finding.id] ?? finding.review_comment;
            writeText(
              `Human decision reason: ${decisionReason?.trim() || "No reason recorded."}`,
            );
            if (finding.confidence !== null && finding.confidence !== undefined) {
              writeText(`Confidence: ${Math.round(finding.confidence * 100)}%`);
            }
            writeText(
              `Evidence coverage: ${finding.evidence_coverage_count} time-coded evidence item(s).`,
            );
            if (finding.evidence.length) {
              finding.evidence.forEach((evidence, evidenceIndex) => {
                const timing =
                  evidence.start_seconds !== null && evidence.end_seconds !== null
                    ? `${evidence.start_seconds.toFixed(2)}-${evidence.end_seconds.toFixed(2)}s`
                    : "Time unavailable";
                writeText(
                  `Evidence ${evidenceIndex + 1}${evidence.reviewer ? ` · ${evidence.reviewer}` : ""} (${timing}; evidence class ${evidence.evidence_class}): ${evidence.quote_or_observation}`,
                  9,
                  false,
                  12,
                );
              });
            }
            y += 6;
          });
        });
      }

      if (job?.review_mode !== "film") {
      writeHeading("Creative effectiveness");
      if (!creativeAssessment) {
        writeText("No creative effectiveness assessment is available.");
      } else {
        writeText(
          `Weighted score: ${creativeAssessment.score === null ? "Not scored" : `${creativeAssessment.score.toFixed(1)} / 100`} | Coverage: ${creativeAssessment.coverage.percent.toFixed(1)}% (${creativeAssessment.coverage.scored_weight}/${creativeAssessment.coverage.applicable_weight} applicable weight)`,
        );
        if (creativeAssessment.rubric_version !== null) {
          writeText(`Rubric version: ${creativeAssessment.rubric_version}`);
        }
        creativeAssessment.stop_hold_flags.forEach((flag) => {
          writeText(`Stop / hold - ${flag.label}: ${flag.issue}`, 10, true);
          flag.evidence.forEach((moment) => {
            writeText(`${moment.start_seconds.toFixed(2)}-${moment.end_seconds.toFixed(2)}s: ${moment.observation}`, 9, false, 12);
          });
        });
        creativeAssessment.criteria.forEach((criterion) => {
          const rating = criterion.assessment_status === "not_applicable"
            ? "Not applicable"
            : criterion.rating !== null
              ? `${criterion.rating}/4`
              : criterion.assessment_status.replaceAll("_", " ");
          writeText(`${criterion.label} (${criterion.weight}%): ${rating}`, 10, true);
          if (criterion.description) writeText(criterion.description, 9, false, 12);
          if (criterion.not_applicable_reason) writeText(`Reason: ${criterion.not_applicable_reason}`, 9, false, 12);
          if (criterion.suggested_fix) writeText(`Suggested fix: ${criterion.suggested_fix}`, 9, false, 12);
          criterion.evidence.forEach((moment) => {
            writeText(`${moment.start_seconds.toFixed(2)}-${moment.end_seconds.toFixed(2)}s: ${moment.observation}`, 9, false, 12);
          });
        });
      }

      }
      writeHeading("Attention risk");
      if (attentionRiskNotes.length === 0) {
        writeText(attentionRiskCheck?.message ?? "No attention-risk notes are available.");
      } else {
        attentionRiskNotes.forEach((note) => {
          writeText(
            `${note.dimension.replaceAll("_", " ")} (${note.assessment.replaceAll("_", " ")}) ${note.start_seconds.toFixed(2)}-${note.end_seconds.toFixed(2)}s: ${note.observation}`,
          );
        });
      }

      writeHeading("Label and rights");
      writeText(`Checklist status: ${rightsLoadState === "loaded" ? (rightsComplete ? "Confirmed" : "Needs confirmation") : rightsLoadState}`);
      writeText(`AI-made content: ${rights.ai_generated_content.replaceAll("_", " ")}`);
      if (rights.ai_generated_components.length) {
        writeText(`AI-made components: ${rights.ai_generated_components.join(", ")}`);
      }
      RIGHTS_ITEMS.forEach(({ key, label }) => {
        const status = rights[key];
        writeText(`${label}: ${typeof status === "string" ? status.replaceAll("_", " ") : "Not checked"}`);
      });
      rightsGuidance.forEach((item) => {
        writeText(`${item.label}: ${item.status.replaceAll("_", " ")} - ${item.reason}${item.note ? ` ${item.note}` : ""}`, 9);
      });

      const pageCount = pdf.getNumberOfPages();
      for (let page = 1; page <= pageCount; page += 1) {
        pdf.setPage(page);
        pdf.setFont("helvetica", "normal");
        pdf.setFontSize(8);
        pdf.setTextColor(120, 120, 120);
        pdf.text(
          `${project?.name ?? "Review report"} | ${page} / ${pageCount}`,
          pageWidth - right,
          pageHeight - 24,
          { align: "right" },
        );
      }

      pdf.save(`${fileSafeName(project?.name ?? "review")}-report.pdf`);
    } catch (error) {
      console.error("Could not export review PDF", error);
      setPdfExportError("Could not create the PDF. Please try again.");
    } finally {
      setPdfExporting(false);
    }
  }

  const canManageClientLinks =
    projectState === "loaded" &&
    Boolean(job) &&
    !demoMode &&
    !isDemoMode() &&
    ["admin", "producer", "creative_director"].includes(currentUserRole ?? "");
  const activeClientReportLinks = clientReportLinks.filter(
    (link) => !link.revoked_at && Date.parse(link.expires_at) > Date.now(),
  );
  const createdClientReportForJob =
    createdClientReport?.jobId === job?.id ? createdClientReport : null;
  const summaryWarnings = [
    ...(notVerifiedChecks.length > 0 ? [formatNotVerifiedChecks(notVerifiedChecks)] : []),
    ...(job && (!technicalChecksComplete || job.status === "incomplete")
      ? [`Checks are incomplete. ${verdictExplanation}`]
      : []),
  ];

  return (
    <div className={`review-report${projectState === "loading" ? " is-loading" : ""}`}>
      {projectState === "loading" && (
        <div className="report-loading-skeleton" role="status">
          <span className="sr-only">Loading review report. Please wait.</span>
          <div className="report-skeleton-heading">
            <span className="skeleton-block report-skeleton-title" />
            <span className="skeleton-block report-skeleton-subtitle" />
          </div>
          <div className="report-skeleton-summary" aria-hidden="true">
            {Array.from({ length: 5 }, (_, index) => (
              <span className="skeleton-block report-skeleton-metric" key={index} />
            ))}
          </div>
          <div className="report-skeleton-tabs" aria-hidden="true">
            {Array.from({ length: 6 }, (_, index) => (
              <span className="skeleton-block report-skeleton-tab" key={index} />
            ))}
          </div>
          <div className="report-skeleton-columns" aria-hidden="true">
            <div className="report-skeleton-panel">
              <span className="skeleton-block report-skeleton-media" />
              <span className="skeleton-block report-skeleton-line" />
              <span className="skeleton-block report-skeleton-line report-skeleton-line-short" />
            </div>
            <div className="report-skeleton-panel">
              {Array.from({ length: 3 }, (_, index) => (
                <div className="report-skeleton-finding" key={index}>
                  <span className="skeleton-block report-skeleton-line report-skeleton-line-short" />
                  <span className="skeleton-block report-skeleton-line" />
                  <span className="skeleton-block report-skeleton-line" />
                </div>
              ))}
            </div>
          </div>
        </div>
      )}
      <ReviewReportHeader
        title={project?.name ?? "Review report"}
        version={
          projectState === "loading"
            ? "Loading version details…"
            : `${project ? getVideoTypeLabel(project.video_type) : "Video type unavailable"} · ${
                currentVersion ? `Version ${currentVersion.asset.version}` : "Video version unavailable"
              }`
        }
        status={reportVerdictTitle}
        instruction={reportInstruction}
        loading={projectState !== "loaded"}
        error={projectState === "error" ? projectError : ""}
        demoMode={demoMode}
        pdfExporting={pdfExporting}
        onRetry={() => setLoadAttempt((value) => value + 1)}
        onPrint={() => window.print()}
        onExportPdf={() => void exportReviewPdf()}
        onExportJson={() => void exportReviewJson()}
        onExportCsv={() => void exportReviewCsv()}
      />
      {(exportError || pdfExportError) && (
        <p className="error-message" role="alert">{exportError || pdfExportError}</p>
      )}
      {canManageClientLinks && (
        <div className="report-client-links" aria-label="Read-only client report links">
          <span className="small muted">Read-only links expire after 7 days.</span>
          <button
            type="button"
            className="btn ghost"
            disabled={clientLinkCreating}
            onClick={() => void createClientLink()}
          >
            {clientLinkCreating ? "Creating link…" : "Create client link"}
          </button>
          {activeClientReportLinks.map((link) => (
            <button
              type="button"
              className="btn ghost"
              key={link.id}
              disabled={clientLinkBusyId === link.id}
              onClick={() => void revokeClientLink(link.id)}
            >
              {clientLinkBusyId === link.id ? "Revoking…" : "Revoke link"}
              {" · "}
              {new Date(link.expires_at).toLocaleDateString()}
            </button>
          ))}
          {clientLinksLoading && <span className="small muted">Loading links…</span>}
          {createdClientReportForJob && (
            <>
              <a
                className="btn ghost"
                href={createdClientReportForJob.url}
                target="_blank"
                rel="noreferrer"
              >
                Open client report
              </a>
              <button type="button" className="btn ghost" onClick={() => void copyClientLink()}>
                Copy client link
              </button>
            </>
          )}
          {clientLinkError && <span className="error-message" role="alert">{clientLinkError}</span>}
          {clientLinkMessage && <span className="small muted" role="status">{clientLinkMessage}</span>}
        </div>
      )}
      <ReviewSummaryRow
        mustFix={counts.must_fix}
        shouldFix={counts.should_fix}
        canAccept={counts.can_accept}
        score={
          job?.review_mode === "film"
            ? "No aggregate score"
            : creativeAssessment?.score === null || creativeAssessment?.score === undefined
              ? "Not scored"
              : `${creativeAssessment.score.toFixed(1)} / 100`
        }
        coverage={
          creativeAssessment
            ? `${creativeAssessment.coverage.percent.toFixed(1)}%`
            : job?.review_mode === "film"
              ? "Scene review"
              : "Unavailable"
        }
        warnings={summaryWarnings}
      />
      <Tabs
        id="report"
        label="Report details"
        items={REPORT_TABS.map((tab) => ({ ...tab, content: null }))}
        selectedId={activeReportTab}
        onChange={setActiveReportTab}
        renderPanels={false}
      />
      <div
        className="report-tab-panel"
        id="report-panel-findings"
        role="tabpanel"
        aria-labelledby="report-tab-findings"
        tabIndex={0}
        hidden={activeReportTab !== "findings"}
      >
      <div className="report-main-grid">
        <aside className="report-player-column" aria-label="Video and timeline">
          {playerPanel}
          <section className="report-timeline" aria-label="Video timeline">
            <div className="section-heading">
              <h2 className="section-title">Finding timeline</h2>
              {timelineDuration !== null && Number.isFinite(timelineDuration) && (
                <span className="small muted">{timelineDuration.toFixed(2)}s</span>
              )}
            </div>
            {sortedFindings.length === 0 ? (
              <p className="small muted">
                {findingsLoaded
                  ? "No findings are available to mark on the timeline."
                  : "Timeline markers will appear when findings are available."}
              </p>
            ) : timelineDuration && timelineDuration > 0 ? (
              <TimelineMarkerTrack
                duration={timelineDuration}
                label="Finding positions in the video"
                selectedMarkerId={selectedFindingId}
                markers={sortedFindings.flatMap((finding) => {
                  const start = findingStart(finding);
                  return start === null ? [] : [{
                    id: finding.id,
                    time: start,
                    tone: finding.severity,
                    label: `${sentenceCaseLabel(finding.severity)} · ${start.toFixed(2)}s`,
                    detail: finding.title,
                    onSelect: () => {
                      onSeek(start);
                      setSelectedFindingId(finding.id);
                    },
                  }];
                })}
              />
            ) : (
              <p className="small muted">The video duration is not available, so timeline positions cannot be shown.</p>
            )}
          </section>
        </aside>
        {findingPresentation === "summary" ? (
          <ReviewFindingCards
            findings={sortedFindings}
            selectedFindingId={selectedFindingId}
            onSeek={onSeek}
            onFindingSelected={setSelectedFindingId}
            onManage={() => {
              setActiveReportTab("checks");
              setFindingPresentation("manage");
            }}
          />
        ) : (
          <section className="finding-management-notice" aria-live="polite">
            <p>Finding decisions are open under Checks.</p>
            <button
              type="button"
              className="btn ghost"
              onClick={() => {
                setFindingPresentation("summary");
                setActiveReportTab("findings");
              }}
            >
              Return to finding summary
            </button>
          </section>
        )}
      </div>
      </div>
      <div
        className="report-tab-panel"
        id="report-panel-checks"
        role="tabpanel"
        aria-labelledby="report-tab-checks"
        tabIndex={0}
        hidden={activeReportTab !== "checks"}
      >
          {project?.video_type === "feature_film" && (
            <FilmReviewPanel
              projectId={project.id}
              jobId={job?.id ?? null}
              mainAssetId={job?.main_asset_id ?? null}
              checkResults={job?.check_results_json ?? []}
              onSyncUpdated={(updatedJobId, checks, status) => {
                if (job?.id !== updatedJobId) return;
                onCreativeAssessmentUpdated({
                  ...job,
                  check_results_json: checks,
                  technical_status: status,
                });
              }}
              currentUserRole={currentUserRole}
              demoMode={demoMode}
              reviewMode={job?.review_mode}
              technicalStatus={job?.technical_status ?? "incomplete"}
            />
          )}

          <section className="report-verdict" aria-label="Human decision">
            <div>
              <h2 className="section-title">Human decision</h2>
              <p>
                {approval
                  ? "Human approval is recorded for this video version."
                  : verdictExplanation}
              </p>
              <p className="verdict-human-rule">
                {job?.review_mode === "film"
                  ? "A person decides each scene and the final master; no aggregate score is calculated."
                  : "A score never approves a video. A person decides."}
              </p>
              {approval && (
                <p className="review-approval-status" role="status">
                  Approved by {approval.reviewer_name ?? approval.reviewer_email ?? approval.reviewer_id} on{" "}
                  {new Date(approval.approved_at).toLocaleString()}
                  {" "}for version {approval.asset_version}.
                </p>
              )}
              {approvalState === "error" && (
                <p className="error-message" role="alert">
                  {approvalError}{" "}
                  <button
                    type="button"
                    className="btn ghost"
                    onClick={() => setApprovalRefresh((value) => value + 1)}
                  >
                    Retry
                  </button>
                </p>
              )}
              {reviewState === "Ready for human approval" &&
                ["admin", "creative_director"].includes(currentUserRole ?? "") &&
                !approval &&
                approvalState !== "error" && (
                <button
                  type="button"
                  className="btn primary"
                  disabled={demoMode || approvalSaving || approvalState !== "loaded"}
                  onClick={approveCurrentReview}
                >
                  {demoMode ? "Not available in demo" : approvalSaving ? "Saving approval…" : "Approve"}
                </button>
              )}
            </div>
          </section>

      {findingPresentation === "manage" && <section className="report-findings" aria-label="Findings">
        <div className="section-heading">
          <h3 className="section-title">Finding decisions</h3>
          <button
            type="button"
            className="btn ghost"
            onClick={() => {
              setFindingPresentation("summary");
              setActiveReportTab("findings");
            }}
          >
            Return to finding summary
          </button>
        </div>
        {decisionError && <p className="error-message" role="alert">{decisionError}</p>}
        {demoMode && (
          <p className="small demo-sample-note" role="status">
            Finding decisions are not saved in demo mode.
          </p>
        )}
        {!findingsLoaded ? (
          <div className="small muted" role={findingsError ? "alert" : "status"}>
            <p>
              {findingsError
                ? findingsError
                : job?.status === "queued" || job?.status === "running"
                  ? "Checks are still running. Findings may appear when they finish."
                  : job?.status === "failed"
                    ? "Checks failed. No complete finding set is available."
                    : job?.status === "incomplete"
                      ? "The review stopped incomplete. Loading any findings recorded before it stopped…"
                    : job?.status === "cancelled"
                      ? "Checks were cancelled. No complete finding set is available."
                      : "Loading findings…"}
            </p>
            {findingsError && (
              <button type="button" className="btn ghost" onClick={onRetryFindings}>
                Try again
              </button>
            )}
          </div>
        ) : (
          <>
            <div className="finding-filter-groups" aria-label="Filter findings">
              <fieldset>
                <legend>Severity</legend>
                {SEVERITIES.map((severity) => (
                  <label key={severity}>
                    <input
                      type="checkbox"
                      checked={severityFilters.includes(severity)}
                      onChange={(event) =>
                        setSeverityFilters((current) =>
                          event.target.checked
                            ? [...current, severity]
                            : current.filter((value) => value !== severity),
                        )
                      }
                    />
                    {severity === "must_fix"
                      ? "Must fix"
                      : severity === "should_fix"
                        ? "Should fix"
                        : "Can accept"}
                  </label>
                ))}
              </fieldset>
              <fieldset>
                <legend>Review status</legend>
                {REVIEW_STATUSES.map((status) => (
                  <label key={status}>
                    <input
                      type="checkbox"
                      checked={statusFilters.includes(status)}
                      onChange={(event) =>
                        setStatusFilters((current) =>
                          event.target.checked
                            ? [...current, status]
                            : current.filter((value) => value !== status),
                        )
                      }
                    />
                    {status}
                  </label>
                ))}
              </fieldset>
            </div>
            {findings.length === 0 ? (
              <p className="small muted">
                {job?.status === "failed"
                  ? "Checks failed. No findings are available."
                  : job?.status === "cancelled"
                    ? "Checks were cancelled. No findings are available."
                    : job?.status === "queued" || job?.status === "running"
                      ? "Checks are still running. No findings are available yet."
                      : technicalChecksComplete
                        ? "No technical or visual findings were recorded by the completed checks. Creative effectiveness results are shown below."
                        : "No findings were recorded, but checks are incomplete. This is not a pass."}
              </p>
            ) : filteredFindings.length === 0 ? (
              <p className="small muted">No findings match the selected filters.</p>
            ) : null}
            {groupedFindings.map((group) => (
              <section className="finding-group" key={group.id} aria-label={group.title}>
                <div className="section-heading">
                  <h4>{group.title}</h4>
                </div>
                <p className="small muted">{group.description}</p>
                {group.findings.length === 0 ? (
                  <p className="small muted">No findings in this group.</p>
                ) : (
                  <div className="table-scroll" role="region" aria-label={`${group.title} findings`} tabIndex={0}>
                    <table className="table findings-table">
                      <thead>
                        <tr>
                          <th>Time</th>
                          <th>Frame</th>
                          <th>Severity</th>
                          <th>Finding</th>
                          <th>Why it matters</th>
                          <th>Suggested fix</th>
                          <th>Confidence</th>
                          <th>Evidence coverage</th>
                          <th>Status</th>
                        </tr>
                      </thead>
                      <tbody>
                        {group.findings.map((finding) => {
                          const start = findingStart(finding);
                          const regenerationDraft = regenerationDrafts[finding.id] ?? {
                            aiGeneratedShot: finding.ai_generated_shot ?? false,
                            prompt: finding.regeneration_prompt ?? "",
                          };
                          const canEditRegeneration =
                            !demoMode &&
                            ["admin", "editor", "creative_director", "legal_reviewer"].includes(currentUserRole ?? "");
                          return (
                            <tr key={finding.id}>
                              <td>
                                {start === null ? (
                                  "Time unavailable"
                                ) : (
                                  <button
                                    type="button"
                                    className="finding-time-button"
                                    onClick={() => {
                                      onSeek(start);
                                      setSelectedFindingId(finding.id);
                                    }}
                                    aria-label={`Jump video to ${start.toFixed(2)} seconds`}
                                  >
                                    {findingTime(finding)}
                                  </button>
                                )}
                              </td>
                              <td>
                                <FindingThumbnail src={videoUrl} seconds={start} title={finding.title} />
                              </td>
                              <td>
                                <span className={`finding-severity ${finding.severity}`}>
                                  {sentenceCaseLabel(finding.severity)}
                                </span>
                              </td>
                              <td className="finding-problem">
                                <button
                                  type="button"
                                  className="finding-select-button"
                                  onClick={() => {
                                    if (start !== null) onSeek(start);
                                    setSelectedFindingId(finding.id);
                                  }}
                                >
                                  {finding.title}
                                </button>
                                {finding.verification_status === "disagreed" && (
                                  <p className="small muted">
                                    Reviewers disagreed. Their individual assessments are retained below.
                                  </p>
                                )}
                                {(finding.reviewer_assessments?.length ?? 0) > 1 && (
                                  <details className="reviewer-assessment-details">
                                    <summary>
                                      Reviewer assessments ({finding.reviewer_assessments?.length})
                                    </summary>
                                    <ul>
                                      {finding.reviewer_assessments?.map((assessment, index) => (
                                        <li key={`${assessment.reviewer}-${assessment.start_seconds}-${index}`}>
                                          <strong>{assessment.reviewer}</strong>
                                          {" · "}
                                          {sentenceCaseLabel(assessment.severity)}
                                          {" · "}
                                          {Math.round(assessment.confidence * 100)}% confidence
                                          <p>{assessment.description}</p>
                                          <p className="small muted">
                                            {assessment.start_seconds.toFixed(2)}–{assessment.end_seconds.toFixed(2)}s
                                            {" · "}
                                            Suggested fix: {assessment.suggested_fix}
                                          </p>
                                        </li>
                                      ))}
                                    </ul>
                                  </details>
                                )}
                                {finding.human_verification_required && (
                                  <div className="field">
                                    <p className="small muted">
                                      Human verification is required before this finding can be cleared or the review approved.
                                    </p>
                                    <label htmlFor={`language-correction-${finding.id}`}>Reviewer note or correction</label>
                                    <textarea
                                      id={`language-correction-${finding.id}`}
                                      className="textarea"
                                      maxLength={3000}
                                      value={languageCorrectionDrafts[finding.id] ?? finding.description}
                                      onChange={(event) =>
                                        setLanguageCorrectionDrafts((current) => ({
                                          ...current,
                                          [finding.id]: event.target.value,
                                        }))
                                      }
                                    />
                                    <button
                                      type="button"
                                      className="button"
                                      disabled={languageVerificationSaving === finding.id}
                                      onClick={() => void saveLanguageFindingVerification(finding)}
                                    >
                                      {languageVerificationSaving === finding.id
                                        ? "Saving..."
                                        : "Confirm human review"}
                                    </button>
                                  </div>
                                )}
                                <label className="small muted">
                                  <input
                                    type="checkbox"
                                    checked={regenerationDraft.aiGeneratedShot}
                                    disabled={!canEditRegeneration || regenerationSaving === finding.id}
                                    onChange={(event) => {
                                      setRegenerationDrafts((current) => ({
                                        ...current,
                                        [finding.id]: {
                                          aiGeneratedShot: event.target.checked,
                                          prompt: event.target.checked
                                            ? regenerationDraft.prompt
                                            : "",
                                        },
                                      }));
                                      setRegenerationError("");
                                      if (!event.target.checked) {
                                        void saveFindingRegeneration(finding.id, {
                                          aiGeneratedShot: false,
                                          prompt: "",
                                        });
                                      }
                                    }}
                                  />{" "}
                                  Finding is on an AI-generated shot
                                </label>
                                {regenerationDraft.aiGeneratedShot && (
                                  <div className="field">
                                    <label htmlFor={`regeneration-prompt-${finding.id}`}>
                                      Optional regeneration prompt
                                    </label>
                                    <textarea
                                      id={`regeneration-prompt-${finding.id}`}
                                      className="textarea"
                                      maxLength={4000}
                                      value={regenerationDraft.prompt}
                                      disabled={!canEditRegeneration || regenerationSaving === finding.id}
                                      placeholder={"Model: Seedance (if known)\nReference assets: names of supplied assets\nConstraints: preserve required details\nPrompt: optional direction"}
                                      onChange={(event) => {
                                        setRegenerationDrafts((current) => ({
                                          ...current,
                                          [finding.id]: {
                                            ...regenerationDraft,
                                            prompt: event.target.value,
                                          },
                                        }));
                                        setRegenerationError("");
                                      }}
                                    />
                                    <p className="small muted">
                                      If useful, include the generation model, reference asset names, and constraints.
                                      This is optional guidance, not an instruction to regenerate.
                                    </p>
                                    {canEditRegeneration && (
                                      <button
                                        type="button"
                                        className="btn ghost"
                                        disabled={regenerationSaving === finding.id}
                                        onClick={() => void saveFindingRegeneration(finding.id)}
                                      >
                                        {regenerationSaving === finding.id ? "Saving…" : "Save prompt"}
                                      </button>
                                    )}
                                  </div>
                                )}
                                {regenerationError && (
                                  <p className="error-message" role="alert">{regenerationError}</p>
                                )}
                              </td>
                              <td className="finding-why">
                                <p>{finding.description || "The reason for this finding is unavailable."}</p>
                                <ul className="finding-evidence">
                                  {finding.evidence.length ? finding.evidence.map((evidence) => (
                                    <li key={evidence.id ?? `${finding.id}-${evidence.start_seconds}`}>
                                      {evidence.start_seconds.toFixed(2)}–{evidence.end_seconds.toFixed(2)}s · {evidenceLabel(evidence)}:{" "}
                                      {evidence.reviewer ? `${evidence.reviewer}: ` : ""}
                                      {evidence.quote_or_observation}
                                    </li>
                                  )) : <li>Evidence is unavailable.</li>}
                                </ul>
                              </td>
                              <td>{finding.suggested_fix || "Suggested fix unavailable."}</td>
                              <td>
                                {finding.confidence !== null && finding.confidence !== undefined
                                  ? `${Math.round(finding.confidence * 100)}%`
                                  : "Unavailable"}
                              </td>
                              <td>
                                {finding.evidence_coverage_count > 0
                                  ? `${finding.evidence_coverage_count} time-coded item(s)`
                                  : "No evidence attached"}
                              </td>
                              <td>
                                <label className="visually-hidden" htmlFor={`finding-status-${finding.id}`}>
                                  Status for {finding.title}
                                </label>
                                <select
                                  id={`finding-status-${finding.id}`}
                                  className="select finding-status-select"
                                  value={
                                    decisionDraftStatuses[finding.id] ??
                                    decisionStatuses[finding.id] ??
                                    finding.review_status
                                  }
                                  disabled={demoMode || decisionSaving === finding.id}
                                  onChange={(event) => {
                                    setDecisionSaved((current) => ({ ...current, [finding.id]: false }));
                                    const status = event.target.value as ReviewFindingStatus;
                                    setDecisionDraftStatuses((current) => ({ ...current, [finding.id]: status }));
                                    if (status !== "rejected" && status !== "intentional") {
                                      void saveFindingDecision(finding.id, status);
                                    }
                                  }}
                                >
                                  <option value="open">Open</option>
                                  <option value="accepted">Accept</option>
                                  <option value="rejected">Reject</option>
                                  <option value="intentional">Mark intentional</option>
                                </select>
                                <span className="finding-status-print">
                                  {decisionStatuses[finding.id] ?? finding.review_status}
                                </span>
                                {["rejected", "intentional"].includes(
                                  decisionDraftStatuses[finding.id] ?? decisionStatuses[finding.id] ?? finding.review_status,
                                ) && (
                                  <div className="finding-review-reason">
                                    <label htmlFor={`finding-reason-${finding.id}`}>Reason (required)</label>
                                    <textarea
                                      id={`finding-reason-${finding.id}`}
                                      className="textarea"
                                      rows={2}
                                      maxLength={2000}
                                      value={decisionComments[finding.id] ?? finding.review_comment ?? ""}
                                      disabled={demoMode || decisionSaving === finding.id}
                                      onChange={(event) =>
                                        setDecisionComments((current) => ({
                                          ...current,
                                          [finding.id]: event.target.value,
                                        }))
                                      }
                                    />
                                    <button
                                      type="button"
                                      className="btn ghost"
                                      disabled={
                                        decisionSaving === finding.id ||
                                        demoMode ||
                                        !(decisionComments[finding.id] ?? finding.review_comment ?? "").trim()
                                      }
                                      onClick={() =>
                                        void saveFindingDecision(
                                          finding.id,
                                          decisionDraftStatuses[finding.id] ?? decisionStatuses[finding.id] ?? finding.review_status,
                                          decisionComments[finding.id] ?? finding.review_comment ?? "",
                                        )
                                      }
                                    >
                                      Save decision
                                    </button>
                                  </div>
                                )}
                                <span className="small muted decision-save-state" role="status">
                                  {decisionSaving === finding.id
                                    ? "Saving…"
                                    : decisionSaved[finding.id]
                                      ? "Saved"
                                      : ""}
                                </span>
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                )}
              </section>
            ))}
          </>
        )}
      </section>}

      <section className="report-checks" aria-label="Review checks">
        {job?.review_mode === "quick_scan" && (
          <div className="detail-notice" role="note">
            <strong>Fast triage — not a release certificate.</strong>
            <p>
              Quick scan runs technical checks and one attention-risk pass only. Remaining checks
              are incomplete; a person must review the video before any decision.
            </p>
          </div>
        )}
        {job?.review_mode === "delivery_qc" && (
          <div className="detail-notice" role="note">
            <strong>
              Delivery QC — buyer-specific checks on the supplied master; not approval.
            </strong>
            <p>
              {job.delivery_profile_json?.buyer ?? "Buyer profile unavailable"}
              {job.delivery_profile_json?.name
                ? ` · ${job.delivery_profile_json.name}`
                : ""}
              {job.delivery_profile_json?.version
                ? ` · profile ${job.delivery_profile_json.version}`
                : ""}
            </p>
            {job.delivery_profile_json?.example_only && (
              <p>
                Example only. Replace this profile with the buyer&apos;s current sheet;
                these results cannot verify current buyer compliance.
              </p>
            )}
            {job.delivery_profile_json?.notice && <p>{job.delivery_profile_json.notice}</p>}
            <p>
              Unknown or unsupported requirements are not verified. A VLM flag is not a
              photosensitivity certification; a person makes the final decision.
              {job.reference_master_asset_id
                ? " VMAF was requested against the supplied reference master."
                : " VMAF was not run because no reference master was supplied."}
            </p>
          </div>
        )}
        {job?.review_mode === "film" && (
          <div className="detail-notice" role="note">
            <strong>Film scene review — no aggregate score or automated approval.</strong>
            <p>
              Scene summaries and continuity data are organized for review, but the story and
              original-frame passes remain incomplete until a person reviews them. Directors and
              writers adjudicate narrative findings; technical, rights, safety, and delivery
              blockers are not dismissed by a scene-level Keep decision.
            </p>
          </div>
        )}
        <h3 className="section-title">Check results</h3>
        <div className="check-results-overview" aria-label="Check results">
          {!job ? (
            <p className="small muted" role="status">Check results will appear when the review loads.</p>
          ) : (
            <>
              {passedCheckResults.length > 0 && (
                <section className="passed-checks">
                  <button
                    type="button"
                    className="passed-checks-toggle"
                    aria-expanded={passedChecksExpanded}
                    aria-controls="passed-check-details"
                    onClick={() => setPassedChecksExpanded((expanded) => !expanded)}
                  >
                    <span>Passed checks ({passedCheckResults.length})</span>
                    <span className="passed-checks-action">
                      {passedChecksExpanded ? "Hide details" : "View details"}
                    </span>
                  </button>
                  <div
                    id="passed-check-details"
                    className="passed-checks-content"
                    data-expanded={passedChecksExpanded}
                    aria-hidden={!passedChecksExpanded}
                    inert={!passedChecksExpanded}
                  >
                    <ul className="check-detail-list">
                      {passedCheckResults.map((check) => (
                        <li key={check.checkId}>
                          <strong>{check.label}</strong>
                          <span className="check-state checked">{check.result}</span>
                          <p>{check.message}</p>
                        </li>
                      ))}
                    </ul>
                  </div>
                </section>
              )}
              {attentionCheckResults.length > 0 ? (
                <ul className="check-detail-list">
                  {attentionCheckResults.map((check) => (
                    <li key={check.checkId}>
                      <strong>{check.label}</strong>
                      <span className={`check-state ${
                        check.result === "Not checked" ? "not-checked" : "incomplete"
                      }`}>
                        {check.result}
                      </span>
                      <p>{check.message}</p>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="small muted">All recorded checks have passed.</p>
              )}
            </>
          )}
        </div>
        {project?.video_type === "youtube_ad" && (
          <section className="report-rubric" aria-label="YouTube ABCD review">
            <h3 className="section-title">YouTube ABCD checks</h3>
            <p className="small muted">
              Public Attract, Brand, Connect, and Direct definitions only. These observations do not approve the ad.
            </p>
            {getYouTubeABCDChecks(job).length > 0 ? (
              <ul className="check-detail-list">
                {getYouTubeABCDChecks(job).map((check) => (
                  <li key={check.dimension}>
                    <strong>{check.dimension} — {check.label}</strong>
                    <span className={`check-state ${
                      check.status === "pass"
                        ? "checked"
                        : check.status === "fail"
                          ? "failed"
                          : "incomplete"
                    }`}>
                      {check.status === "not_verified"
                        ? "Not verified"
                        : check.status === "pass"
                          ? "Pass"
                          : "Fail"}
                    </span>
                    <p>{check.message}</p>
                    <p className="small muted">
                      {check.timestamp_seconds === null
                        ? "Timestamp not available"
                        : `Timestamp ${check.timestamp_seconds.toFixed(2)}s`}
                      {" · "}
                      {check.evidence_frame_seconds === null
                        ? "Evidence frame not available"
                        : `Frame ${check.evidence_frame_seconds.toFixed(2)}s`}
                      {` · ${formatEvidenceClass(check.evidence_class)}`}
                    </p>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="small muted" role="status">
                Not verified: YouTube ABCD checks have not run for this review.
              </p>
            )}
          </section>
        )}
        {(job?.check_results_json ?? [])
          .filter((check) =>
            check.measured_values.human_verification_required === true &&
            ["speech_transcription", "on_screen_text"].includes(check.check_id),
          )
          .map((check) => (
                <div className="report-rubric" key={`language-${check.check_id}`}>
                  <h4>Human language verification</h4>
                  <p className="small muted">
                    Telugu, Hindi, Hinglish, and accent-derived text may be incorrect. Confirm or correct the
                    transcript/OCR text before Ready status is available.
                  </p>
                  {languageReviewItems(check).map((item) => (
                    <label className="field" key={`${check.check_id}-${item.index}`}>
                      <span>{item.timeLabel}</span>
                      <input
                        type="text"
                        value={
                          languageCorrectionDrafts[`${check.check_id}:${item.index}`] ??
                          item.text
                        }
                        onChange={(event) =>
                          setLanguageCorrectionDrafts((current) => ({
                            ...current,
                            [`${check.check_id}:${item.index}`]: event.target.value,
                          }))
                        }
                      />
                    </label>
                  ))}
                  <button
                    type="button"
                    className="button"
                    disabled={languageVerificationSaving === check.check_id}
                    onClick={() => void saveLanguageCheckVerification(check)}
                  >
                    {languageVerificationSaving === check.check_id
                      ? "Saving..."
                      : "Confirm or correct"}
                  </button>
                  {languageVerificationError && <p className="small muted">{languageVerificationError}</p>}
                  {languageVerificationMessage && <p className="small muted">{languageVerificationMessage}</p>}
                </div>
          ))}
      </section>

      {attentionRiskNotes.length > 0 && <section className="report-rubric attention-risk-panel" aria-label="Estimated attention risk">
        <div className="attention-risk-heading">
          <h3 className="section-title">Attention risk (estimated)</h3>
        </div>
        <p className="small muted">
          Qualitative, time-coded notes on hook timing, information density, repetitive beats, payoff, and share/rewatch potential. This is not a virality score, probability, or view prediction.
        </p>
        <ul className="attention-risk-notes">
          {attentionRiskNotes.map((note, index) => (
            <li className="attention-risk-note" key={`${note.dimension}-${note.start_seconds}-${index}`}>
              <div className="attention-risk-heading">
                <h4>{note.dimension === "share_rewatch" ? "Share / rewatch" : sentenceCaseLabel(note.dimension)}</h4>
                <span className={`attention-risk-assessment ${note.assessment}`}>
                  {sentenceCaseLabel(note.assessment)}
                </span>
              </div>
              <button
                type="button"
                className="finding-time-button"
                onClick={() => onSeek(note.start_seconds)}
                aria-label={`Jump video to ${note.start_seconds.toFixed(2)} seconds`}
              >
                {note.start_seconds.toFixed(2)}–{note.end_seconds.toFixed(2)}s
              </button>
              <p>{formatEvidenceClass(note.evidence_class)}: {note.observation}</p>
            </li>
          ))}
        </ul>
      </section>
      }

      </div>
      <div
        className="report-tab-panel"
        id="report-panel-score"
        role="tabpanel"
        aria-labelledby="report-tab-score"
        tabIndex={0}
        hidden={activeReportTab !== "score"}
      >
      {job?.review_mode === "film" && (
        <p className="small muted">
          Film reviews do not use an aggregate score. Review scene decisions in Checks.
        </p>
      )}
      {job?.review_mode !== "film" && (
      <section className="report-rubric creative-effectiveness" aria-label="Creative effectiveness">
        <div className="section-heading">
          <h3 className="section-title">Creative effectiveness</h3>
        </div>
        <p className="small muted">
          {videoType === "meta_ad"
            ? `Meta ad · Objective: ${project?.objective ?? "unavailable"} · Active profile: ${getMetaObjectiveProfile(project?.objective ?? "", creativeAssessment?.objective_profile ?? null)}`
            : `${getVideoTypeLabel(videoType)} · Purpose-fit rubric`}
        </p>
        {SECTION_3_SEVERITY_COLUMN[videoType] && (
          <p className="small muted">
            Severity mapping: {SECTION_3_SEVERITY_COLUMN[videoType]}. Listed consistency faults use this severity; other faults keep their finding severity.
          </p>
        )}
        <div className="creative-score-summary">
          <div>
            <span className="small muted">Purpose-fit score</span>
            <strong>
              {creativeAssessment?.score === null || creativeAssessment?.score === undefined
                ? "Not scored"
                : `${creativeAssessment.score.toFixed(1)} / 100`}
            </strong>
          </div>
          <div>
            <span className="small muted">How much was checked</span>
            <strong>
              {creativeAssessment
                ? `${creativeAssessment.coverage.percent.toFixed(1)}% (${creativeAssessment.coverage.scored_weight}/${creativeAssessment.coverage.applicable_weight} applicable weight)`
                : "Not available"}
            </strong>
          </div>
          <span className="rubric-score-status">{creativeScoreStatus}</span>
        </div>
        <p className="small muted">
          Ratings are 0 (unacceptable/absent) to 4 (excellent). Score uses scored criteria only; coverage shows scored weight against applicable weight. A score is not approval. Must-fix findings and stop/hold flags take precedence.
        </p>
        <p className="small muted">
          Pilot bands: 85+ ready candidate, 70–84 targeted revision, below 70 deeper review. Human review is always required.
        </p>
        <p className="small muted" aria-label="Evidence class definitions">
          Evidence classes: A measured; B verified visual or transcript observation; C subjective rubric judgment;
          D validated statistical prediction (not available until validated); E hypothesis.
        </p>
        {creativeCheck?.message && <p className="small muted" role="status">{creativeCheck.message}</p>}
        {creativeAssessment?.stop_hold_flags.length ? (
          <div className="creative-stop-hold" role="alert">
            <strong>Stop / hold</strong>
            {creativeAssessment.stop_hold_flags.map((flag) => (
              <article key={flag.flag_id}>
                <h4>{flag.label}</h4>
                <p>{flag.issue}</p>
                <ul className="creative-evidence-list">
                  {flag.evidence.map((moment, index) => (
                    <li key={`${flag.flag_id}-${moment.start_seconds}-${index}`}>
                      <button type="button" className="creative-time-link" onClick={() => onSeek(moment.start_seconds)}>
                        {moment.start_seconds.toFixed(2)}–{moment.end_seconds.toFixed(2)}s
                      </button>
                      <span>{moment.observation}</span>
                    </li>
                  ))}
                </ul>
              </article>
            ))}
          </div>
        ) : null}
        {rightsFailed && (
          <div className="creative-stop-hold" role="alert">
            <strong>Stop / hold</strong>
            <p>A label or rights check failed or has not been cleared.</p>
          </div>
        )}
        <div className="creative-criteria-list">
          {(creativeAssessment?.rubric_version ?? job?.rubric_version) !== undefined && (
              <p className="small muted">
                Rubric version {creativeAssessment?.rubric_version ?? job?.rubric_version}
              </p>
            )}
          {creativeAssessment?.criteria.map((criterion) => {
            const directorId =
              criterion.criterion_id === "emotion" || criterion.criterion_id === "craft"
                ? criterion.criterion_id
                : null;
            const isDirectorCriterion = criterion.creative_director_marks && directorId !== null;
            const directorDraft = directorId ? creativeDirectorDrafts[directorId] : null;
            const statusText = criterion.assessment_status === "scored"
              ? `Rated ${criterion.rating}/4${criterion.assessed_by ? ` · ${criterion.assessed_by === "ai" ? "AI" : "Creative director"}` : ""}`
              : criterion.assessment_status === "not_applicable"
                ? "Not applicable"
                : isDirectorCriterion
                  ? "Creative director mark required"
                  : "Not assessed";

            return (
              <article className="creative-criterion" key={criterion.criterion_id}>
                <div className="creative-criterion-heading">
                  <div>
                    <h4>{criterion.label}</h4>
                    <p>{criterion.description}</p>
                  </div>
                  <div className="creative-criterion-meta">
                    <span>{criterion.weight}%</span>
                    <span className="small muted">{formatEvidenceClass(criterion.evidence_class)}</span>
                    <span className={`check-state ${criterion.assessment_status === "scored" || criterion.assessment_status === "not_applicable" ? "checked" : "incomplete"}`}>
                      {statusText}
                    </span>
                  </div>
                </div>
                {criterion.assessment_status === "not_applicable" && criterion.not_applicable_reason && (
                  <p className="small muted">Not applicable: {criterion.not_applicable_reason}</p>
                )}
                {criterion.rating !== null && (
                  <p className="creative-rating">Rating: <strong>{criterion.rating}/4</strong></p>
                )}
                {criterion.assessment_error && (
                  <p className="small muted">{criterion.assessment_error}</p>
                )}
                {criterion.evidence.length ? (
                  <ul className="creative-evidence-list">
                    {criterion.evidence.map((moment, index) => (
                      <li key={`${criterion.criterion_id}-evidence-${moment.start_seconds}-${index}`}>
                        <button type="button" className="creative-time-link" onClick={() => onSeek(moment.start_seconds)}>
                          {moment.start_seconds.toFixed(2)}–{moment.end_seconds.toFixed(2)}s
                        </button>
                        <span>{moment.observation}</span>
                      </li>
                    ))}
                  </ul>
                ) : null}
                {criterion.suggested_fix && (
                  <p className="creative-suggested-fix"><strong>Suggested fix:</strong> {criterion.suggested_fix}</p>
                )}
                {isDirectorCriterion && (
                  <div className="creative-director-input">
                      {demoMode && <p className="small demo-sample-note">Not available in demo.</p>}
                    {criterion.question ? (
                      <p><strong>Creative director question:</strong> {criterion.question}</p>
                    ) : (
                      <p className="small muted">AI guidance is unavailable; the creative director can still add a mark after reviewing the video.</p>
                    )}
                    {criterion.moments.length ? (
                      <ul className="creative-evidence-list">
                        {criterion.moments.map((moment, index) => (
                          <li key={`${criterion.criterion_id}-moment-${moment.start_seconds}-${index}`}>
                            <button type="button" className="creative-time-link" onClick={() => onSeek(moment.start_seconds)}>
                              {moment.start_seconds.toFixed(2)}–{moment.end_seconds.toFixed(2)}s
                            </button>
                            <span>{moment.observation}</span>
                          </li>
                        ))}
                      </ul>
                    ) : null}
                    <label htmlFor={`creative-director-${criterion.criterion_id}`}>Creative director mark</label>
                    <select
                      id={`creative-director-${criterion.criterion_id}`}
                      className="select creative-director-select"
                      value={directorDraft?.notApplicable ? "not_applicable" : directorDraft?.rating ?? ""}
                      disabled={demoMode || creativeSaving || job?.status !== "completed"}
                      onChange={(event) => {
                        if (!directorId) return;
                        if (event.target.value === "not_applicable") {
                          updateCreativeDirectorDraft(directorId, {
                            rating: "",
                            notApplicable: true,
                          });
                        } else {
                          updateCreativeDirectorDraft(directorId, {
                            rating: event.target.value,
                            notApplicable: false,
                          });
                        }
                      }}
                    >
                      <option value="">Not marked</option>
                      {CREATIVE_DIRECTOR_RATING_OPTIONS.map((option) => (
                        <option key={option.value} value={option.value}>{option.label}</option>
                      ))}
                      <option value="not_applicable">Not applicable</option>
                    </select>
                    {directorDraft?.notApplicable && (
                      <label className="creative-na-reason">
                        Reason (required)
                        <textarea
                          className="textarea"
                          rows={2}
                          maxLength={1000}
                          value={directorDraft.reason}
                          disabled={creativeSaving}
                          onChange={(event) =>
                            directorId && updateCreativeDirectorDraft(directorId, { reason: event.target.value })
                          }
                        />
                      </label>
                    )}
                    {directorDraft && !directorDraft.notApplicable && (
                      <label className="creative-na-reason">
                        Creative director suggested fix
                        <textarea
                          className="textarea"
                          rows={2}
                          maxLength={2000}
                          value={directorDraft.suggestedFix}
                          disabled={creativeSaving || !directorDraft.rating}
                          onChange={(event) => {
                            if (directorId) {
                              updateCreativeDirectorDraft(directorId, {
                                suggestedFix: event.target.value,
                              });
                            }
                          }}
                        />
                      </label>
                    )}
                  </div>
                )}
              </article>
            );
          })}
        </div>
        {creativeAssessment?.assessment_issues.map((issue, index) => (
          <p className="error-message" role="status" key={`creative-issue-${index}`}>{issue}</p>
        ))}
        {videoType === "brand_film" && (
          <div className="creative-director-actions">
            {creativeSaveError && <p className="error-message" role="alert">{creativeSaveError}</p>}
            {creativeSaveMessage && <p className="small muted" role="status">{creativeSaveMessage}</p>}
            <button
              type="button"
              className="btn primary"
              disabled={
                demoMode ||
                creativeSaving ||
                job?.status !== "completed" ||
                CREATIVE_DIRECTOR_CRITERION_IDS.some((criterionId) =>
                  creativeDirectorDrafts[criterionId].notApplicable &&
                  !creativeDirectorDrafts[criterionId].reason.trim(),
                ) ||
                CREATIVE_DIRECTOR_CRITERION_IDS.some((criterionId) => {
                  const mark = creativeDirectorDrafts[criterionId];
                  return mark.rating !== "" && !mark.suggestedFix.trim();
                })
              }
              onClick={() => void saveCreativeDirectorMarks()}
            >
            {demoMode ? "Not available in demo" : creativeSaving ? "Saving marks…" : "Save creative director marks"}
            </button>
          </div>
        )}
      </section>
      )}

      </div>
      <div
        className="report-tab-panel"
        id="report-panel-labels"
        role="tabpanel"
        aria-labelledby="report-tab-labels"
        tabIndex={0}
        hidden={activeReportTab !== "labels"}
      >
      <section className="report-rights" aria-label="Label and rights checks">
        <div className="section-heading">
          <h3 className="section-title">Label and rights checks</h3>
          <span className="small muted">
            {rightsLoadState === "loaded"
              ? rightsComplete
                ? "Confirmed"
                : "Needs confirmation"
              : rightsLoadState === "error"
                ? "Unavailable"
                : "Loading"}
          </span>
        </div>
        <p className="small muted">
          AI-label guidance is based on the saved AI-made components, territory and checklist. This is not legal advice; counsel must confirm applicability and wording.
        </p>
        {rightsLoadState === "error" ? (
          <div className="error-message" role="alert">
            <p>{rightsError}</p>
            <button type="button" className="btn ghost" onClick={() => setLoadAttempt((value) => value + 1)}>
              Try again
            </button>
          </div>
        ) : rightsLoadState === "loading" ? (
          <p className="small muted" role="status">Loading saved checks…</p>
        ) : (
          <>
            <div className="ai-label-guidance" aria-label="AI label guidance">
              <h4>AI label guidance</h4>
              {rightsDirty && (
                <p className="small muted" role="status">
                  Showing guidance from the last saved checklist. Save changes to refresh it.
                </p>
              )}
              <ul>
                {rightsGuidance.map((item) => (
                  <li key={item.rule_id}>
                    <div className="ai-label-guidance-heading">
                      <strong>{item.label}</strong>
                      <span className={`ai-guidance-status ${item.status}`}>
                        {aiLabelStatusLabel(item.status)}
                      </span>
                    </div>
                    <p>{item.reason}</p>
                    {item.note && <p className="small muted">{item.note}</p>}
                  </li>
                ))}
              </ul>
              <p className="small muted">
                These are triage prompts, not legal conclusions. Have counsel confirm requirements and final disclosures.
              </p>
            </div>
            <div className="rights-ai-row">
              <label htmlFor="ai-generated-content">AI-made people, voices, places, products or events</label>
              <select
                id="ai-generated-content"
                className="select"
                value={rights.ai_generated_content}
                disabled={demoMode}
                onChange={(event) => setAIGeneratedStatus(event.target.value as AIGeneratedContentStatus)}
              >
                <option value="not_checked">Not checked</option>
                <option value="none">None</option>
                <option value="present">Present</option>
              </select>
            </div>
            {rights.ai_generated_content === "present" && (
              <fieldset className="ai-component-fieldset">
                <legend>Which components are AI-made?</legend>
                <div className="ai-component-options">
                  {AI_COMPONENTS.map(({ value, label }) => (
                    <label key={value}>
                      <input
                        type="checkbox"
                        checked={rights.ai_generated_components.includes(value)}
                        disabled={demoMode}
                        onChange={(event) => toggleAIComponent(value, event.target.checked)}
                      />
                      {label}
                    </label>
                  ))}
                </div>
              </fieldset>
            )}
            <div className="rights-list">
              {RIGHTS_ITEMS.map(({ key, label }) => (
                <label className="rights-item" key={key}>
                  <span>{label}</span>
                  <select
                    className="select"
                    value={rights[key] as RightsCheckStatus}
                    disabled={demoMode}
                    onChange={(event) =>
                      updateRights(key, event.target.value as RightsCheckStatus)
                    }
                  >
                    {STATUS_OPTIONS.map((option) => (
                      <option key={option.value} value={option.value}>
                        {option.label}
                      </option>
                    ))}
                  </select>
                </label>
              ))}
            </div>
            {rightsError && <p className="error-message" role="alert">{rightsError}</p>}
            {!rightsValid && (
              <p className="small muted" role="status">Select at least one AI-made component before saving.</p>
            )}
            {rightsSaveMessage && <p className="small" role="status">{rightsSaveMessage}</p>}
            <button
              type="button"
              className="btn ghost"
              disabled={demoMode || !rightsDirty || rightsSaving || !rightsValid}
              onClick={() => void saveRights()}
            >
              {demoMode ? "Not available in demo" : rightsSaving ? "Saving…" : "Save checklist"}
            </button>
          </>
        )}
      </section>

      </div>
      <div
        className="report-tab-panel"
        id="report-panel-project"
        role="tabpanel"
        aria-labelledby="report-tab-project"
        tabIndex={0}
        hidden={activeReportTab !== "project"}
      >
          {projectDetails}
      </div>
      <div
        className="report-tab-panel"
        id="report-panel-versions"
        role="tabpanel"
        aria-labelledby="report-tab-versions"
        tabIndex={0}
        hidden={activeReportTab !== "versions"}
      >
      <section className="report-versions" aria-label="Version history">
        <div className="section-heading">
          <h3 className="section-title">Version history</h3>
          <label className="btn ghost upload-version-button">
          {demoMode ? "Not available in demo" : versionUploadState === "uploading" ? "Uploading…" : "Upload new version"}
            <input
              className="visually-hidden"
              type="file"
              accept=".mp4,.mov,.webm,.m4v,video/mp4,video/quicktime,video/webm"
              disabled={
                demoMode ||
                versionUploadState === "uploading" ||
                versionUploadState === "validating" ||
                versionUploadState === "starting" ||
                versionUploadState === "retryable"
              }
              onChange={(event) => {
                const file = event.target.files?.[0];
                event.target.value = "";
                if (file) void uploadNewVersion(file);
              }}
            />
          </label>
        </div>
        {demoMode && (
          <p className="small demo-sample-note" role="status">
            Demo mode does not accept uploads or start reviews. Sample version comparisons are invented.
          </p>
        )}
        {versionUploadState !== "idle" && (
          <div className="version-upload-progress" role="status">
            <p className="small">
              {versionUploadState === "uploading"
                ? `Uploading ${versionUploadFilename} (${versionUploadProgress}%)…`
                : versionUploadState === "validating"
                  ? `Validating ${versionUploadFilename}…`
                  : versionUploadState === "starting"
                    ? "Starting review…"
                    : versionUploadState === "retryable"
                      ? `The version ${versionUploadFilename} is saved. Retry continues validation or review setup for the same version.`
                    : `Review started for ${versionUploadFilename}. Progress is shown above.`}
            </p>
            {versionUploadState === "uploading" && (
              <progress className="submission-progress-bar" max={100} value={versionUploadProgress} />
            )}
          </div>
        )}
        {versionUploadState === "retryable" && (
          <div className="version-upload-retry-actions">
            <button type="button" className="btn primary" onClick={() => void continueVersionUpload()}>
              Retry same version
            </button>
            <button
              type="button"
              className="btn ghost"
              onClick={() => {
                pendingVersionUploadRef.current = null;
                setVersionUploadState("idle");
                setVersionUploadError("");
              }}
            >
              Choose a different video (creates a separate version)
            </button>
          </div>
        )}
        {versionUploadError && <p className="error-message" role="alert">{versionUploadError}</p>}
        {versionsState === "loading" ? (
          <p className="small muted" role="status">Loading versions…</p>
        ) : versionsState === "error" ? (
          <div className="error-message" role="alert">
            <p>{versionsError}</p>
            <button type="button" className="btn ghost" onClick={() => setVersionsRefresh((value) => value + 1)}>
              Try again
            </button>
          </div>
        ) : versions.length === 0 ? (
          <p className="small muted">No video versions are available.</p>
        ) : (
          <ol className="version-list">
            {versions.map((version) => (
              <li key={version.asset.id}>
                <div className="version-heading">
                  <strong>v{version.asset.version}</strong>
                  <span>{version.asset.original_filename}</span>
                  <span className="small muted">{versionStatusLabel(version.job)}</span>
                </div>
              </li>
            ))}
          </ol>
        )}
        {versionsState === "loaded" && versions.length > 1 && (
          <div className="version-comparisons">
            <h4>Compare versions</h4>
            <div className="version-selectors">
              <label>
                Earlier version
                <select
                  className="select"
                  value={comparisonSelection.beforeId}
                  onChange={(event) =>
                    setComparisonSelection((current) => ({ ...current, beforeId: event.target.value }))
                  }
                >
                  {versions.map((version) => (
                    <option
                      key={version.asset.id}
                      value={version.asset.id}
                      disabled={
                        version.asset.id === comparisonSelection.afterId ||
                        (comparisonAfter !== undefined && version.asset.version >= comparisonAfter.asset.version)
                      }
                    >
                      v{version.asset.version}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                Later version
                <select
                  className="select"
                  value={comparisonSelection.afterId}
                  onChange={(event) =>
                    setComparisonSelection((current) => ({ ...current, afterId: event.target.value }))
                  }
                >
                  {versions.map((version) => (
                    <option
                      key={version.asset.id}
                      value={version.asset.id}
                      disabled={
                        version.asset.id === comparisonSelection.beforeId ||
                        (comparisonBefore !== undefined && version.asset.version <= comparisonBefore.asset.version)
                      }
                    >
                      v{version.asset.version}
                    </option>
                  ))}
                </select>
              </label>
            </div>
            {comparisonBefore && comparisonAfter ? (
              <>
                <p className="small muted">
                  Every finding is classified as resolved, remaining, new, or intentional. Confirm suggested matches to record findings that remain; a person decides which changes are intentional.
                </p>
                <div className="report-export-actions" aria-label="Version comparison exports">
                  <button
                    type="button"
                    className="btn ghost"
                    onClick={() => exportVersionComparison("json")}
                  >
                    Export comparison JSON
                  </button>
                  <button
                    type="button"
                    className="btn ghost"
                    onClick={() => exportVersionComparison("csv")}
                  >
                    Export comparison CSV
                  </button>
                </div>
                {comparisonBefore.job?.review_mode !== "film" &&
                  comparisonAfter.job?.review_mode !== "film" && (
                    <p className="version-score-comparison">
                      Creative score: {getCreativeScore(comparisonBefore.job) ?? "Not scored"} →{" "}
                      {getCreativeScore(comparisonAfter.job) ?? "Not scored"}
                      <span className="small muted"> · A score is not approval.</span>
                    </p>
                  )}
                <div className="version-change-summary" aria-label="Finding changes between versions">
                  <div>
                    <strong>Resolved</strong>
                    <span>{versionResolvedFindings.length}</span>
                    <p>Before-version findings with no confirmed match in the later version.</p>
                    <ul>
                      {versionResolvedFindings.slice(0, 3).map((finding) => (
                        <li key={finding.id}>{finding.title}</li>
                      ))}
                    </ul>
                  </div>
                  <div>
                    <strong>Remaining</strong>
                    <span>{versionStillOpenFindings.length}</span>
                    <p>Earlier findings confirmed to remain in the later version.</p>
                    <ul>
                      {versionStillOpenFindings.slice(0, 3).map((finding) => (
                        <li key={finding.id}>{finding.title}</li>
                      ))}
                    </ul>
                  </div>
                  <div>
                    <strong>New issues</strong>
                    <span>{versionNewFindings.length}</span>
                    <p>Later-version findings with no confirmed match in the earlier version.</p>
                    <ul>
                      {versionNewFindings.slice(0, 3).map((finding) => (
                        <li key={finding.id}>{finding.title}</li>
                      ))}
                    </ul>
                  </div>
                  <div>
                    <strong>Intentional</strong>
                    <span>{versionIntentionalFindings.length}</span>
                    <p>Findings a person has marked intentional.</p>
                    <ul>
                      {versionIntentionalFindings.slice(0, 3).map((finding) => (
                        <li key={finding.id}>{finding.title}</li>
                      ))}
                    </ul>
                  </div>
                </div>
                <section className="version-evidence-comparison" aria-labelledby="version-evidence-comparison-title">
                  <h4 id="version-evidence-comparison-title">Side-by-side frame comparison</h4>
                  {versionFindingChoices.length ? (
                    <>
                      <label className="version-evidence-finding-selector" htmlFor="version-evidence-finding">
                        Finding
                        <select
                          id="version-evidence-finding"
                          className="select"
                          value={versionFindingSelection}
                          onChange={(event) => {
                            setVersionFindingSelection(event.target.value);
                            setVersionEvidenceIndices({ before: 0, after: 0 });
                          }}
                        >
                          {versionFindingChoices.map((choice) => (
                            <option key={choice.key} value={choice.key}>
                              v{choice.version} · {choice.finding.title}
                            </option>
                          ))}
                        </select>
                      </label>
                      {selectedVersionFinding && (
                        <p className="small muted" aria-live="polite">
                          Finding status:{" "}
                          {versionFindingStatus(
                            selectedVersionFinding.finding,
                            selectedVersionFinding.side === "before",
                          )}
                        </p>
                      )}
                      <div className="version-evidence-frame-grid">
                        {[
                          {
                            side: "before" as const,
                            version: comparisonBefore,
                            finding: comparisonBeforeFinding,
                          },
                          {
                            side: "after" as const,
                            version: comparisonAfter,
                            finding: comparisonAfterFinding,
                          },
                        ].map(({ side, version, finding }) => {
                          const evidence = finding?.evidence ?? [];
                          const evidenceIndex = Math.min(
                            versionEvidenceIndices[side],
                            Math.max(evidence.length - 1, 0),
                          );
                          const selectedEvidence = evidence[evidenceIndex] ?? null;
                          const frameUrl = getStoredEvidenceFrameUrl(selectedEvidence);
                          const findingStatus = finding
                            ? versionFindingStatus(finding, side === "before")
                            : null;

                          return (
                            <article className="version-evidence-frame-card" key={side}>
                              <h5>
                                {side === "before" ? "Earlier" : "Later"} version · v{version.asset.version}
                              </h5>
                              {finding ? (
                                <>
                                  <p className="version-evidence-finding-title">{finding.title}</p>
                                  <p className="small muted">
                                    Finding status: {findingStatus}
                                  </p>
                                  {evidence.length > 0 ? (
                                    <label className="version-evidence-time-selector">
                                      Evidence time
                                      <select
                                        className="select"
                                        aria-label={`Evidence time for version ${version.asset.version}`}
                                        value={String(evidenceIndex)}
                                        onChange={(event) =>
                                          setVersionEvidenceIndices((current) => ({
                                            ...current,
                                            [side]: Number(event.target.value),
                                          }))
                                        }
                                      >
                                        {evidence.map((item, index) => (
                                          <option key={item.id ?? index} value={index}>
                                            {formatEvidenceTimecode(item.start_seconds)}
                                            {item.end_seconds > item.start_seconds
                                              ? ` – ${formatEvidenceTimecode(item.end_seconds)}`
                                              : ""}
                                          </option>
                                        ))}
                                      </select>
                                    </label>
                                  ) : (
                                    <p className="small muted">No timestamped evidence.</p>
                                  )}
                                  {selectedEvidence && (
                                    <p className="small muted">
                                      Timecode: {formatEvidenceTimecode(selectedEvidence.start_seconds)}
                                    </p>
                                  )}
                                </>
                              ) : (
                                <p className="small muted">No confirmed matching finding in this version.</p>
                              )}
                              {frameUrl ? (
                                <Image
                                  className="version-evidence-frame"
                                  src={frameUrl}
                                  alt={`Stored evidence frame for version ${version.asset.version}`}
                                  width={640}
                                  height={360}
                                  unoptimized
                                />
                              ) : (
                                <div className="version-evidence-frame-unavailable" role="status">
                                  frame not available
                                </div>
                              )}
                            </article>
                          );
                        })}
                      </div>
                    </>
                  ) : (
                    <p className="small muted">No findings are available for the selected versions.</p>
                  )}
                </section>
                {versionMatchLoading && <p className="small muted" role="status">Loading confirmed matches…</p>}
                {versionMatchError && <p className="error-message" role="alert">{versionMatchError}</p>}
                <div className="version-preview-grid">
                  {[comparisonBefore, comparisonAfter].map((version) => (
                    <article className="version-preview" key={version.asset.id}>
                      <div className="version-heading">
                        <strong>v{version.asset.version}</strong>
                        <span>{version.asset.original_filename}</span>
                        <span className="small muted">{versionStatusLabel(version.job)}</span>
                      </div>
                      {versionVideoErrors[version.asset.id] ? (
                        <p className="error-message" role="alert">{versionVideoErrors[version.asset.id]}</p>
                      ) : versionVideoUrls[version.asset.id] ? (
                        <video
                          className="version-preview-video"
                          src={versionVideoUrls[version.asset.id]}
                          controls
                          playsInline
                          preload="metadata"
                          aria-label={`Preview video version ${version.asset.version}`}
                        />
                      ) : (
                        <p className="small muted" role="status">Loading video preview…</p>
                      )}
                      {version.findings.length > 0 ? (
                        <ul className="version-finding-list">
                          {version.findings.map((finding) => {
                            const isBefore = version.asset.id === comparisonBefore.asset.id;
                            const confirmedMatch = isBefore
                              ? confirmedVersionMatches.find(
                                  (match) => match.before_finding_id === finding.id,
                                )
                              : confirmedVersionMatches.find(
                                  (match) => match.after_finding_id === finding.id,
                                );
                            const matchStatus = versionFindingStatus(finding, isBefore);
                            const draftAfterId = versionMatchDrafts[finding.id] ?? "";
                            const selectedAfterIsConfirmed = confirmedVersionMatches.some(
                              (match) =>
                                match.before_finding_id === finding.id &&
                                match.after_finding_id === draftAfterId,
                            );
                            return (
                              <li key={finding.id} className="version-finding-item">
                                <span className={`finding-severity ${finding.severity}`}>
                                  {sentenceCaseLabel(finding.severity)}
                                </span>
                                <span className="version-finding-title">{finding.title}</span>
                                <span className="small muted">{finding.review_status}</span>
                                <span className="version-match-status">
                                  {matchStatus === "remaining" && confirmedMatch
                                    ? "Remaining · match confirmed"
                                    : matchStatus.replace(/^\w/, (letter) => letter.toUpperCase())}
                                </span>
                                {isBefore && (
                                  <div className="version-match-controls">
                                    <label htmlFor={`match-${finding.id}`}>
                                      Confirm as still open in v{comparisonAfter.asset.version}
                                    </label>
                                    <select
                                      id={`match-${finding.id}`}
                                      className="select"
                                      value={draftAfterId}
                                      disabled={demoMode || versionMatchLoading || versionMatchSaving === finding.id}
                                      onChange={(event) =>
                                        setVersionMatchDrafts((current) => ({
                                          ...current,
                                          [finding.id]: event.target.value,
                                        }))
                                      }
                                    >
                                      <option value="">No match</option>
                                      {comparisonAfter.findings.map((candidate) => {
                                        const usedByAnother = confirmedVersionMatches.some(
                                          (match) =>
                                            match.after_finding_id === candidate.id &&
                                            match.before_finding_id !== finding.id,
                                        );
                                        return (
                                          <option
                                            key={candidate.id}
                                            value={candidate.id}
                                            disabled={usedByAnother}
                                          >
                                            {candidate.title}
                                          </option>
                                        );
                                      })}
                                    </select>
                                    <button
                                      type="button"
                                      className="btn ghost"
                                      disabled={
                                        !draftAfterId ||
                                        demoMode ||
                                        selectedAfterIsConfirmed ||
                                        versionMatchLoading ||
                                        versionMatchSaving === finding.id
                                      }
                                      onClick={() => void saveVersionFindingMatch(finding.id)}
                                    >
                                      {versionMatchSaving === finding.id
                                        ? "Saving match…"
                                        : demoMode
                                          ? "Not available in demo"
                                        : selectedAfterIsConfirmed
                                          ? "Match confirmed"
                                          : "Confirm match"}
                                    </button>
                                  </div>
                                )}
                              </li>
                            );
                          })}
                        </ul>
                      ) : (
                        <p className="small muted">
                          {(version.job?.status === "completed" || version.job?.status === "incomplete") &&
                          version.job.check_results_json.some((check) => check.status === "incomplete")
                            ? "No findings recorded; some checks remain incomplete."
                            : version.job?.status === "completed" || version.job?.status === "incomplete"
                              ? "No findings recorded for this version."
                            : "Findings are unavailable until checks complete."}
                        </p>
                      )}
                    </article>
                  ))}
                </div>
              </>
            ) : (
              <p className="small muted">Choose two different versions to preview them side by side.</p>
            )}
          </div>
        )}
      </section>

      <section className="report-rubric outcome-record-panel" aria-label="Posted outcome records">
        <div className="section-heading">
          <h3 className="section-title">Posted outcome records</h3>
          <span className="small muted">Exact creative version required</span>
        </div>
        <p className="small muted">
          Import authorized manual exports with consent. Each record is linked to the selected
          creative version hash, media hash, project, client and version. No virality score,
          probability or view prediction is generated.
        </p>
        <div className="outcome-prediction-status" role="status">
          <strong>Prediction unavailable</strong>
          <span className="small muted">
            {predictionStatus
              ? `${predictionStatus.posted_videos_with_outcomes} of ${predictionStatus.required_posted_videos} posted videos with outcomes`
              : "Loading posted-video outcome count…"}
          </span>
        </div>
        <p className="small muted">
          Required CSV columns: {OUTCOME_CSV_COLUMNS.join(", ")}.
        </p>
        <div className="outcome-import-controls">
          <label className="btn ghost upload-version-button">
            {outcomeCsvFilename || "Choose outcome CSV"}
            <input
              className="visually-hidden"
              type="file"
              accept=".csv,text/csv"
              disabled={demoMode || outcomeImporting || !currentVersion}
              onChange={(event) => void selectOutcomeCsv(event)}
            />
          </label>
          <label className="outcome-consent">
            <input
              type="checkbox"
              checked={outcomeConsent}
              disabled={demoMode || outcomeImporting}
              onChange={(event) => setOutcomeConsent(event.target.checked)}
            />
            I have consent to import these authorized outcome records.
          </label>
          <button
            type="button"
            className="btn primary"
            disabled={
              demoMode ||
              outcomeImporting ||
              !currentVersion ||
              !clientId ||
              !outcomeConsent ||
              !outcomeCsvText
            }
            onClick={() => void importOutcomes()}
          >
            {outcomeImporting ? "Importing…" : "Import outcomes"}
          </button>
        </div>
        {outcomeImportError && <p className="error-message" role="alert">{outcomeImportError}</p>}
        {outcomeImportMessage && <p className="small muted" role="status">{outcomeImportMessage}</p>}
        {outcomesState === "loading" ? (
          <p className="small muted" role="status">Loading outcome records…</p>
        ) : outcomesState === "error" ? (
          <p className="error-message" role="alert">{outcomesError}</p>
        ) : outcomes.length === 0 ? (
          <p className="small muted">No posted outcome records have been imported.</p>
        ) : (
          <div className="outcome-record-table-wrapper">
            <table className="outcome-record-table">
              <thead>
                <tr>
                  <th>Version</th>
                  <th>Platform / account</th>
                  <th>Goal</th>
                  <th>Metric</th>
                  <th>Observation horizon</th>
                  <th>Consent</th>
                  <th>Creative version hash</th>
                </tr>
              </thead>
              <tbody>
                {outcomes.map((record) => (
                  <tr key={record.id}>
                    <td>v{record.version}</td>
                    <td>{record.platform_account}</td>
                    <td>{record.goal}</td>
                    <td>{record.metric_name}</td>
                    <td>{record.observation_horizon}</td>
                    <td>{record.consent ? "Confirmed" : "Missing"}</td>
                    <td className="hash-cell">{record.creative_version_hash}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <section className="report-rubric retention-panel" aria-label="Project data retention">
        <div className="section-heading">
          <h3 className="section-title">Project data retention</h3>
          <span className="small muted">
            {project?.retention_days ?? 30} days after each upload
          </span>
        </div>
        <p className="small muted">
          Video and reference file contents are automatically removed after this period. Temporary review extracts are cleaned up when processing ends. Review results and the deletion log remain available.
        </p>
        {currentUserRole === "admin" ? (
          <>
            <div className="retention-settings">
              <label htmlFor="project-retention-days">
                Retain uploaded files for (days)
                <input
                  id="project-retention-days"
                  className="input"
                  type="number"
                  min={1}
                  max={3650}
                  step={1}
                  value={retentionDaysDraft}
                  onChange={(event) => setRetentionDaysDraft(event.target.value)}
                />
              </label>
              <button
                type="button"
                className="btn ghost"
                disabled={
                  retentionSaving ||
                  projectState !== "loaded" ||
                  Number(retentionDaysDraft) === project?.retention_days
                }
                onClick={() => void saveRetentionSettings()}
              >
                {retentionSaving ? "Saving…" : "Save retention"}
              </button>
            </div>
            {retentionError && <p className="error-message" role="alert">{retentionError}</p>}
            {retentionMessage && <p className="small muted" role="status">{retentionMessage}</p>}

            <div className="retention-manual-delete">
              <p className="small muted">
                Delete all uploaded videos and references now. This cannot be undone; active reviews must be cancelled or finished first.
              </p>
              {!manualDeleteConfirmOpen ? (
                <button
                  type="button"
                  className="btn ghost"
                  onClick={() => {
                    setManualDeleteError("");
                    setManualDeleteMessage("");
                    setManualDeleteConfirmation("");
                    setManualDeleteConfirmOpen(true);
                  }}
                >
                  Delete project files…
                </button>
              ) : (
                <div className="retention-confirmation">
                  <label htmlFor="delete-project-confirmation">
                    Type <strong>{project?.name}</strong> to confirm
                    <input
                      id="delete-project-confirmation"
                      className="input"
                      value={manualDeleteConfirmation}
                      onChange={(event) => setManualDeleteConfirmation(event.target.value)}
                    />
                  </label>
                  <button
                    type="button"
                    className="btn danger"
                    disabled={manualDeleteSaving || manualDeleteConfirmation !== project?.name}
                    onClick={() => void deleteProjectFileContent()}
                  >
                    {manualDeleteSaving ? "Deleting…" : "Delete files permanently"}
                  </button>
                  <button
                    type="button"
                    className="btn ghost"
                    disabled={manualDeleteSaving}
                    onClick={() => {
                      setManualDeleteConfirmOpen(false);
                      setManualDeleteConfirmation("");
                    }}
                  >
                    Cancel
                  </button>
                </div>
              )}
              {manualDeleteError && <p className="error-message" role="alert">{manualDeleteError}</p>}
              {manualDeleteMessage && <p className="small muted" role="status">{manualDeleteMessage}</p>}
            </div>

            <div className="retention-deletion-log">
              <div className="section-heading">
                <h4>Deletion log</h4>
                {deletionLogState === "error" && (
                  <button
                    type="button"
                    className="btn ghost"
                    onClick={() => setDeletionLogRefresh((current) => current + 1)}
                  >
                    Retry
                  </button>
                )}
              </div>
              {deletionLogState === "loading" ? (
                <p className="small muted">Loading deletion history…</p>
              ) : deletionLogState === "error" ? (
                <p className="error-message" role="alert">{deletionLogError}</p>
              ) : deletionLog.length ? (
                <ul>
                  {deletionLog.map((entry) => (
                    <li key={`${entry.asset_id}-${entry.deleted_at}`}>
                      <strong>{entry.asset_category.replaceAll("_", " ")}</strong>
                      <span>
                        {entry.reason === "retention" ? "Automatic retention" : "Manual deletion"} ·{" "}
                        {new Date(entry.deleted_at).toLocaleString()}
                      </span>
                      <span className="small muted">
                        Uploaded {new Date(entry.uploaded_at).toLocaleString()} · retained for {entry.retention_days} days
                      </span>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="small muted">No files have been deleted for this project.</p>
              )}
            </div>
          </>
        ) : (
          <p className="small muted">Only workspace admins can change retention settings or delete project files.</p>
        )}
      </section>
      <p className="report-disclaimer">
        This report is informational only. The tool does not approve a video or provide legal advice. A human reviewer decides; counsel must confirm legal applicability.
      </p>
      </div>
    </div>
  );
}
