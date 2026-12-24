"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import Image from "next/image";
import {
  Activity,
  ArrowRight,
  BarChart3,
  BookOpen,
  ChevronRight,
  CircleAlert,
  FileVideo,
  FolderOpen,
  Menu,
  Plus,
  ScanEye,
  SlidersHorizontal,
  ShieldCheck,
  Workflow,
  X,
  type LucideIcon,
} from "lucide-react";
import ReviewWizard from "./components/ReviewWizard";
import ReviewReport from "./components/ReviewReport";
import AdminAuditLog from "./components/AdminAuditLog";
import RubricEditor from "./components/RubricEditor";
import DeliveryProfileEditor from "./components/DeliveryProfileEditor";
import FindingThumbnail from "./components/FindingThumbnail";
import {
  getCurrentUser,
  getUserRoleLabel,
  getFindings,
  getProject,
  getProjectVersionHistory,
  isDemoMode,
  getProjects,
  getProjectSummary,
  getReviewJob,
  getSignedAssetUrl,
  logoutUser,
  type FindingResponse,
  type AuthUserResponse,
  type ProjectListItem,
  type ProjectResponse,
  type ProjectSummaryResponse,
  type ReviewJobResponse,
  type VersionHistoryResponse,
} from "./lib/api";
import {
  createInitialReviewFormData,
  getVideoTypeLabel,
  VIDEO_TYPES,
  type ReviewFormData,
  type VideoType,
  type VideoTypeId,
} from "./reviews/types";
import {
  deriveReviewStatus,
  formatNotVerifiedChecks,
  type ReviewStatus,
} from "./reviews/status";

type Page = "Dashboard" | "New Review" | "Projects" | "Review Details" | "Rubrics" | "Delivery Profiles";

type Review = {
  id: string;
  name: string;
  type: string;
  videoTypeId: VideoTypeId;
  createdAt: string;
  latestJobId: string | null;
  reviewMode: ProjectListItem["latest_job_review_mode"];
  deliveryQcState: ProjectListItem["latest_job_delivery_qc_state"];
  technicalStatus: ProjectListItem["latest_job_technical_status"];
  status: ReviewStatus;
  mustFixCount: number | null;
  readyForReview: boolean;
  notVerifiedChecks: string[];
  checkStatuses: Record<string, string>;
  creativeCoverage: number | null;
  creativeScoreAvailable: boolean;
  creativeStopHold: boolean;
  labelRightsComplete: boolean;
  labelRightsFailed: boolean;
  references: number;
};

type DashboardStatusFilter = "all" | "ready" | "must-fix" | "failed" | "incomplete";
type ReviewTypeFilter = "all" | VideoType;
type ProjectStatusFilter = "all" | "fix" | "hold" | "ready" | "incomplete" | "in_progress";
type EstimatedAttentionNote = {
  dimension:
    | "hook_timing"
    | "information_density"
    | "repetitive_beats"
    | "payoff"
    | "share_rewatch";
  assessment: "attention_risk" | "potential_strength" | "unclear";
  start_seconds: number;
  end_seconds: number;
  observation: string;
};

function isVideoTypeLabel(value: string): value is VideoType {
  return VIDEO_TYPES.some((type) => type.label === value);
}

function parseEstimatedAttentionNotes(value: unknown): EstimatedAttentionNote[] {
  if (
    typeof value !== "object" ||
    value === null ||
    !("notes" in value) ||
    !Array.isArray(value.notes)
  ) {
    return [];
  }
  return value.notes.flatMap((item) => {
    if (
      typeof item !== "object" ||
      item === null ||
      !("dimension" in item) ||
      !("assessment" in item) ||
      !("start_seconds" in item) ||
      !("end_seconds" in item) ||
      !("observation" in item) ||
      typeof item.start_seconds !== "number" ||
      typeof item.end_seconds !== "number" ||
      typeof item.observation !== "string"
    ) {
      return [];
    }
    if (
      item.dimension !== "hook_timing" &&
      item.dimension !== "information_density" &&
      item.dimension !== "repetitive_beats" &&
      item.dimension !== "payoff" &&
      item.dimension !== "share_rewatch"
    ) {
      return [];
    }
    if (
      item.assessment !== "attention_risk" &&
      item.assessment !== "potential_strength" &&
      item.assessment !== "unclear"
    ) {
      return [];
    }
    return [{
      dimension: item.dimension,
      assessment: item.assessment,
      start_seconds: item.start_seconds,
      end_seconds: item.end_seconds,
      observation: item.observation,
    }];
  });
}

const navigation: {
  name: "Dashboard" | "New Review" | "Projects";
  icon: LucideIcon;
}[] = [
  { name: "Dashboard", icon: BarChart3 },
  { name: "New Review", icon: Plus },
  { name: "Projects", icon: FolderOpen },
];
const SELECTED_PROJECT_STORAGE_KEY = "articog.selectedProject";
const pipeline = [
  {
    number: "01",
    title: "Technical quality",
    description: "File, picture and audio checks.",
    icon: Activity,
    status: "Available",
  },
  {
    number: "02",
    title: "Visual consistency",
    description: "Characters, products, objects and references.",
    icon: ScanEye,
    status: "Not checked",
  },
  {
    number: "03",
    title: "Creative effectiveness",
    description: "Purpose-specific story and performance rubric.",
    icon: Workflow,
    status: "Not checked",
  },
];

function StatusBadge({ status }: { status: ReviewStatus }) {
  const statusClass = {
    "Fix first": "fix",
    "Stop / hold": "failed",
    "Review incomplete": "technical",
    "Ready for human approval": "technical",
    "Triage only (not a release certificate)": "technical",
    "Delivery checks passed": "technical",
    "Delivery checks failed": "failed",
    "Delivery checks incomplete": "technical",
    "Final master: pass": "technical",
    "Final master: hold": "failed",
    "Final master: incomplete": "technical",
    "In Progress": "in-progress",
    "Checks failed": "failed",
    Cancelled: "cancelled",
    "Not started": "not-started",
    Loading: "loading",
  }[status];

  return <span className={`status ${statusClass}`}>{status}</span>;
}

function mapProjectStatus(project: ProjectListItem): ReviewStatus {
  return deriveReviewStatus({
    jobStatus: project.latest_job_status,
    reviewMode: project.latest_job_review_mode,
    deliveryQcState: project.latest_job_delivery_qc_state,
    technicalStatus: project.latest_job_technical_status,
    requiresSafeZone: project.video_type === "meta_ad",
    mustFixCount: project.latest_job_must_fix_count,
    checkStatuses: project.latest_job_check_statuses,
    creativeCoverage: project.latest_job_creative_coverage,
    creativeScoreAvailable: project.latest_job_creative_score_available,
    creativeStopHold: project.latest_job_creative_has_stop_hold,
    notVerifiedChecks: project.latest_job_not_verified_checks,
    labelRightsComplete: project.latest_job_label_rights_complete,
    labelRightsFailed: project.latest_job_label_rights_failed,
  });
}

function EmptyState({ title, description }: { title: string; description: string }) {
  return (
    <div className="empty-state">
      <FolderOpen size={18} aria-hidden="true" />
      <h3>{title}</h3>
      <p className="small muted">{description}</p>
    </div>
  );
}

function MetricCard({
  label,
  value,
  note,
  icon: Icon,
  active,
  onClick,
}: {
  label: string;
  value: string;
  note: string;
  icon: LucideIcon;
  active: boolean;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      className={`card metric-card ${active ? "active" : ""}`}
      aria-pressed={active}
      onClick={onClick}
    >
      <span className="metric-heading">
        <span className="small">{label}</span>
        <span className="metric-icon" aria-hidden="true">
          <Icon size={16} />
        </span>
      </span>
      <span className="stat-value">{value}</span>
      <span className="small muted">{note}</span>
    </button>
  );
}

function ReviewTable({
  reviews,
  onOpen,
}: {
  reviews: Review[];
  onOpen: (reviewId: string) => void;
}) {
  if (reviews.length === 0) {
    return (
      <EmptyState
        title="No reviews yet"
        description="New reviews will appear here."
      />
    );
  }

  return (
    <div className="table-scroll" role="region" aria-label="Reviews" tabIndex={0}>
      <table className="table">
        <thead>
          <tr>
            <th>Name</th>
            <th>Type</th>
            <th>Status</th>
            <th>Must-fix count</th>
            <th>Date</th>
          </tr>
        </thead>
        <tbody>
          {reviews.map((review) => (
            <tr
              key={review.id}
              className="review-row"
              role="link"
              tabIndex={0}
              aria-label={`Open review: ${review.name}`}
              onClick={() => onOpen(review.id)}
              onKeyDown={(event) => {
                if (event.key === "Enter" || event.key === " ") {
                  event.preventDefault();
                  onOpen(review.id);
                }
              }}
            >
              <td className="project-name">{review.name}</td>
              <td>{review.type}</td>
              <td>
                <StatusBadge status={review.status} />
                {review.notVerifiedChecks.length > 0 && (
                  <span className="not-verified-status" role="note">
                    {formatNotVerifiedChecks(review.notVerifiedChecks)}
                  </span>
                )}
              </td>
              <td>{review.mustFixCount ?? "—"}</td>
              <td>
                {new Date(review.createdAt).toLocaleString(undefined, {
                  dateStyle: "medium",
                })}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function ProjectList({
  reviews,
  currentUser,
  onOpen,
  onNewReview,
}: {
  reviews: Review[];
  currentUser: AuthUserResponse | null;
  onOpen: (reviewId: string) => void;
  onNewReview: () => void;
}) {
  if (reviews.length === 0) {
    return (
      <div className="empty-state project-empty-state">
        <FolderOpen size={18} aria-hidden="true" />
        <h3>No projects match these filters</h3>
        <p className="small muted">Clear the filters or start a new review.</p>
        <button type="button" className="btn ghost" onClick={onNewReview}>
          <Plus size={14} aria-hidden="true" /> New review
        </button>
      </div>
    );
  }

  return (
    <div className="project-card-grid" aria-label="Projects">
      {reviews.map((review) => (
        <article className="project-card" key={review.id}>
          <div className="project-card-heading">
            <div>
              <span className="small muted">{review.type}</span>
              <h3>{review.name}</h3>
            </div>
            <StatusBadge status={review.status} />
          </div>
          <dl className="project-card-details">
            <div>
              <dt>Coverage</dt>
              <dd>
                {review.creativeCoverage === null
                  ? "Unavailable"
                  : `${review.creativeCoverage.toFixed(0)}%`}
              </dd>
            </div>
            <div>
              <dt>Open must-fix</dt>
              <dd>{review.mustFixCount ?? "Unavailable"}</dd>
            </div>
            <div>
              <dt>Created</dt>
              <dd>
                {new Date(review.createdAt).toLocaleString(undefined, {
                  dateStyle: "medium",
                })}
              </dd>
            </div>
          </dl>
          <div className="project-card-person">
            <span className="small muted">People involved</span>
            <strong>
              {currentUser
                ? `${currentUser.display_name} · ${getUserRoleLabel(currentUser.role)}`
                : "Workspace account unavailable"}
            </strong>
          </div>
          <button type="button" className="btn ghost project-open-button" onClick={() => onOpen(review.id)}>
            Open project <ChevronRight size={14} aria-hidden="true" />
          </button>
        </article>
      ))}
    </div>
  );
}

export default function Home() {
  const [currentUser, setCurrentUser] = useState<AuthUserResponse | null>(null);
  const [demoMode, setDemoMode] = useState(false);
  const [accountError, setAccountError] = useState("");
  const [logoutError, setLogoutError] = useState("");
  const [page, setPage] = useState<Page>("Dashboard");
  const [step, setStep] = useState(1);
  const [reviewForm, setReviewForm] = useState<ReviewFormData>(createInitialReviewFormData);
  const [reviews, setReviews] = useState<Review[]>([]);
  const [projectsLoaded, setProjectsLoaded] = useState(false);
  const [projectsError, setProjectsError] = useState("");
  const [projectSummary, setProjectSummary] = useState<ProjectSummaryResponse | null>(null);
  const [loadAttempt, setLoadAttempt] = useState(0);
  const [dashboardStatusFilter, setDashboardStatusFilter] = useState<DashboardStatusFilter>("all");
  const [reviewTypeFilter, setReviewTypeFilter] = useState<ReviewTypeFilter>("all");
  const [reviewSearch, setReviewSearch] = useState("");
  const [projectTypeFilter, setProjectTypeFilter] = useState<ReviewTypeFilter>("all");
  const [projectStatusFilter, setProjectStatusFilter] = useState<ProjectStatusFilter>("all");
  const [projectSearch, setProjectSearch] = useState("");
  const [selectedReviewId, setSelectedReviewId] = useState<string | null>(null);
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const [detailJob, setDetailJob] = useState<ReviewJobResponse | null>(null);
  const [detailProject, setDetailProject] = useState<ProjectResponse | null>(null);
  const [detailProjectState, setDetailProjectState] = useState<
    "loading" | "loaded" | "error"
  >("loading");
  const [detailProjectError, setDetailProjectError] = useState("");
  const [detailVersionHistory, setDetailVersionHistory] =
    useState<VersionHistoryResponse | null>(null);
  const [detailVersionsState, setDetailVersionsState] = useState<
    "loading" | "loaded" | "error"
  >("loading");
  const [detailVersionsError, setDetailVersionsError] = useState("");
  const [detailFindings, setDetailFindings] = useState<FindingResponse[]>([]);
  const [detailRightsComplete, setDetailRightsComplete] = useState(false);
  const [detailRightsFailed, setDetailRightsFailed] = useState(false);
  const handleRightsChecklistState = useCallback((complete: boolean, failed: boolean) => {
    setDetailRightsComplete(complete);
    setDetailRightsFailed(failed);
  }, []);
  const [findingsLoaded, setFindingsLoaded] = useState(false);
  const [detailError, setDetailError] = useState("");
  const [detailRetry, setDetailRetry] = useState(0);
  const [selectedFindingId, setSelectedFindingId] = useState<string | null>(null);
  const [videoUrl, setVideoUrl] = useState<string | null>(null);
  const [videoError, setVideoError] = useState("");
  const [videoDuration, setVideoDuration] = useState<number | null>(null);
  const videoRef = useRef<HTMLVideoElement>(null);
  const pendingSeekRef = useRef<number | null>(null);
  const handleProjectAssetsDeleted = useCallback(() => {
    setVideoUrl(null);
    setVideoDuration(null);
    setVideoError("Uploaded video content has been deleted.");
  }, []);

  useEffect(() => {
    setDemoMode(isDemoMode());
    let active = true;
    getCurrentUser()
      .then((user) => {
        if (active) setCurrentUser(user);
      })
      .catch(() => {
        if (active) {
          setCurrentUser(null);
          setAccountError("Could not load the signed-in account details.");
        }
      });
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    const projectId = window.sessionStorage.getItem(SELECTED_PROJECT_STORAGE_KEY);
    if (projectId) {
      setSelectedReviewId(projectId);
      setPage("Review Details");
    }
  }, []);

  useEffect(() => {
    if (!["Dashboard", "Projects", "Review Details"].includes(page)) return;
    let active = true;
    setProjectsLoaded(false);
    setProjectsError("");
    setProjectSummary(null);
    const projectsRequest = getProjects();
    const summaryRequest =
      page === "Dashboard" ? getProjectSummary() : Promise.resolve(null);
    Promise.all([projectsRequest, summaryRequest])
      .then(([projects, summary]) => {
        if (!active) return;
        setReviews(
          projects.map((project) => ({
            id: project.id,
            name: project.name,
            type: getVideoTypeLabel(project.video_type),
            videoTypeId: project.video_type,
            createdAt: project.created_at,
            latestJobId: project.latest_job_id,
            reviewMode: project.latest_job_review_mode,
            deliveryQcState: project.latest_job_delivery_qc_state,
            technicalStatus: project.latest_job_technical_status,
            status: mapProjectStatus(project),
            mustFixCount: project.latest_job_must_fix_count,
            readyForReview: project.latest_job_ready_for_review,
            notVerifiedChecks: project.latest_job_not_verified_checks,
            checkStatuses: project.latest_job_check_statuses,
            creativeCoverage: project.latest_job_creative_coverage,
            creativeScoreAvailable: project.latest_job_creative_score_available,
            creativeStopHold: project.latest_job_creative_has_stop_hold,
            labelRightsComplete: project.latest_job_label_rights_complete,
            labelRightsFailed: project.latest_job_label_rights_failed,
            references: project.reference_count,
          })),
        );
        setProjectSummary(summary);
        setProjectsError("");
      })
      .catch((error: unknown) => {
        if (!active) return;
        const message = error instanceof Error ? error.message : "";
        setProjectsError(
          message &&
            message !== "Failed to fetch" &&
            message !== "The review request could not be completed."
            ? message
            : "Could not load reviews. Check your connection, then try again.",
        );
      })
      .finally(() => {
        if (active) setProjectsLoaded(true);
      });
    return () => {
      active = false;
    };
  }, [page, loadAttempt]);

  useEffect(() => {
    if (page !== "Review Details" || !selectedReviewId) {
      setDetailProject(null);
      setDetailProjectState("loading");
      setDetailProjectError("");
      setDetailVersionHistory(null);
      setDetailVersionsState("loading");
      setDetailVersionsError("");
      return;
    }

    let active = true;
    setDetailProject(null);
    setDetailProjectState("loading");
    setDetailProjectError("");
    setDetailVersionHistory(null);
    setDetailVersionsState("loading");
    setDetailVersionsError("");

    getProject(selectedReviewId)
      .then((project) => {
        if (!active) return;
        setDetailProject(project);
        setDetailProjectState("loaded");
      })
      .catch((error: unknown) => {
        if (!active) return;
        setDetailProjectState("error");
        setDetailProjectError(
          error instanceof Error
            ? error.message
            : "Could not load project details.",
        );
      });

    getProjectVersionHistory(selectedReviewId)
      .then((history) => {
        if (!active) return;
        setDetailVersionHistory(history);
        setDetailVersionsState("loaded");
      })
      .catch((error: unknown) => {
        if (!active) return;
        setDetailVersionsState("error");
        setDetailVersionsError(
          error instanceof Error
            ? error.message
            : "Could not load version history.",
        );
      });

    return () => {
      active = false;
    };
  }, [loadAttempt, page, selectedReviewId]);

  const selectedReview = reviews.find((review) => review.id === selectedReviewId);
  const filteredProjects = reviews.filter((review) => {
    const searchMatches =
      !projectSearch.trim() ||
      review.name.toLowerCase().includes(projectSearch.trim().toLowerCase());
    const typeMatches =
      projectTypeFilter === "all" || review.type === projectTypeFilter;
    const statusMatches =
      projectStatusFilter === "all" ||
      (projectStatusFilter === "fix" && review.status === "Fix first") ||
      (projectStatusFilter === "hold" &&
        ["Stop / hold", "Delivery checks failed", "Final master: hold"].includes(review.status)) ||
      (projectStatusFilter === "ready" && review.status === "Ready for human approval") ||
      (projectStatusFilter === "incomplete" &&
        [
          "Review incomplete",
          "Triage only (not a release certificate)",
          "Delivery checks incomplete",
          "Final master: incomplete",
        ].includes(review.status)) ||
      (projectStatusFilter === "in_progress" && review.status === "In Progress");
    return searchMatches && typeMatches && statusMatches;
  });
  const latestDetailVersion = detailVersionHistory?.versions.reduce(
    (latest, version) =>
      latest === null || version.asset.version > latest.asset.version
        ? version
        : latest,
    null as VersionHistoryResponse["versions"][number] | null,
  );
  const selectedJobId = selectedReview?.latestJobId ?? null;
  useEffect(() => {
    if (page !== "Review Details" || !selectedJobId) {
      setDetailJob(null);
      setDetailFindings([]);
      setDetailRightsComplete(false);
      setDetailRightsFailed(false);
      setFindingsLoaded(false);
      setDetailError("");
      setSelectedFindingId(null);
      return;
    }

    const jobId = selectedJobId;
    let active = true;
    let timer: ReturnType<typeof setTimeout> | undefined;
    setDetailJob(null);
    setDetailFindings([]);
    setDetailRightsComplete(false);
    setDetailRightsFailed(false);
    setFindingsLoaded(false);
    setDetailError("");
    setSelectedFindingId(null);

    async function pollJob() {
      try {
        const job = await getReviewJob(jobId);
        if (!active) return;
        setDetailJob(job);
        if (job.status === "completed" || job.status === "incomplete") {
          const result = await getFindings(jobId);
          if (!active) return;
          setDetailFindings(result.findings);
          setFindingsLoaded(true);
          setSelectedFindingId(result.findings[0]?.id ?? null);
          return;
        }
        setDetailFindings([]);
        setFindingsLoaded(false);
        if (job.status === "failed" || job.status === "cancelled") return;
        timer = setTimeout(() => void pollJob(), 1500);
      } catch {
        if (active) {
          setDetailError("Could not load this review. Return to Projects and try again.");
        }
      }
    }

    void pollJob();
    return () => {
      active = false;
      if (timer !== undefined) clearTimeout(timer);
    };
  }, [detailRetry, page, selectedJobId]);

  const selectedFinding = detailFindings.find((finding) => finding.id === selectedFindingId) ?? null;

  useEffect(() => {
    const assetId = page === "Review Details" ? detailJob?.main_asset_id : undefined;
    if (!assetId) {
      setVideoUrl(null);
      setVideoError("");
      setVideoDuration(null);
      pendingSeekRef.current = null;
      return;
    }

    let active = true;
    setVideoUrl(null);
    setVideoError("");
    setVideoDuration(null);
    pendingSeekRef.current = null;
    if (demoMode) {
      setVideoError("Invented sample data: video playback is not available in demo mode.");
      return () => {
        active = false;
      };
    }
    getSignedAssetUrl(assetId)
      .then(({ url }) => {
        if (active) setVideoUrl(url);
      })
      .catch(() => {
        if (active) setVideoError("Could not load the video. Return to Projects and try again.");
      });
    return () => {
      active = false;
    };
  }, [demoMode, page, detailJob?.main_asset_id]);

  const detailCheckStatuses = Object.fromEntries(
    (detailJob?.check_results_json ?? []).map((check) => [check.check_id, check.status]),
  );
  const detailCreativeCheck = detailJob?.check_results_json.find(
    (check) => check.check_id === "creative_effectiveness",
  );
  const attentionRiskCheck = detailJob?.check_results_json.find(
    (check) => check.check_id === "attention_risk",
  );
  const estimatedAttentionNotes = parseEstimatedAttentionNotes(
    attentionRiskCheck?.measured_values,
  );
  const creativeMeasuredValues = detailCreativeCheck?.measured_values;
  const creativeCoverageValue =
    typeof creativeMeasuredValues === "object" && creativeMeasuredValues !== null &&
    "coverage" in creativeMeasuredValues
      ? creativeMeasuredValues.coverage
      : null;
  const detailCreativeCoverage =
    typeof creativeCoverageValue === "object" && creativeCoverageValue !== null &&
    "percent" in creativeCoverageValue && typeof creativeCoverageValue.percent === "number"
      ? creativeCoverageValue.percent
      : null;
  const detailCreativeScoreAvailable =
    typeof creativeMeasuredValues === "object" &&
    creativeMeasuredValues !== null &&
    "score" in creativeMeasuredValues &&
    typeof creativeMeasuredValues.score === "number";
  const detailCreativeStopHold =
    typeof creativeMeasuredValues === "object" && creativeMeasuredValues !== null &&
    "stop_hold_flags" in creativeMeasuredValues &&
    Array.isArray(creativeMeasuredValues.stop_hold_flags) &&
    creativeMeasuredValues.stop_hold_flags.length > 0;
  const detailNotVerifiedChecks = (detailJob?.check_results_json ?? [])
    .filter((check) =>
      (
        check.check_id.startsWith("visual_") &&
        typeof check.measured_values.verification_status === "string" &&
        check.measured_values.verification_status === "not_verified"
      ) ||
      (
        ["speech_transcription", "on_screen_text"].includes(check.check_id) &&
        check.measured_values.human_verification_required === true
      ),
    )
    .map((check) => check.check_id);
  const detailMustFixCount = detailFindings.filter(
    (finding) =>
      finding.severity === "must_fix" &&
      finding.review_status !== "rejected" &&
      finding.review_status !== "intentional",
  ).length;
  const detailStatus: ReviewStatus = !detailJob && selectedReview?.latestJobId
    ? "Loading"
    : deriveReviewStatus({
        jobStatus: detailJob?.status ?? null,
        reviewMode: detailJob?.review_mode,
        deliveryQcState: detailJob?.delivery_qc_state,
        requiresSafeZone: selectedReview?.type === "meta_ad",
        technicalStatus:
          detailJob?.technical_status ?? selectedReview?.technicalStatus,
        mustFixCount: findingsLoaded ? detailMustFixCount : selectedReview?.mustFixCount ?? null,
        checkStatuses: detailCheckStatuses,
        creativeCoverage: detailCreativeCoverage,
        creativeScoreAvailable: detailCreativeScoreAvailable,
        creativeStopHold: detailCreativeStopHold,
        notVerifiedChecks: detailNotVerifiedChecks,
        labelRightsComplete: detailRightsComplete,
        labelRightsFailed: detailRightsFailed,
      });

  const pageTitle: Record<Page, string> = {
    Dashboard: "Your creative quality, at a glance",
    "New Review": "New review",
    Projects: "Projects",
    "Review Details": "Review details",
    Rubrics: "Rubric editor",
    "Delivery Profiles": "Buyer delivery profiles",
  };

  async function signOut() {
    setLogoutError("");
    try {
      await logoutUser();
      window.location.assign("/login");
    } catch {
      setLogoutError("Could not sign out. Please try again.");
    }
  }

  function navigateTo(nextPage: Page) {
    if (nextPage !== "Review Details") {
      window.sessionStorage.removeItem(SELECTED_PROJECT_STORAGE_KEY);
    }
    setPage(nextPage);
    setMobileMenuOpen(false);
    if (nextPage === "New Review") setStep(1);
  }

  function openReview(reviewId: string) {
    window.sessionStorage.setItem(SELECTED_PROJECT_STORAGE_KEY, reviewId);
    setSelectedReviewId(reviewId);
    navigateTo("Review Details");
  }

  function startNewReview(videoType?: VideoType) {
    setReviewForm({
      ...createInitialReviewFormData(),
      videoType: videoType ?? null,
    });
    setStep(1);
    navigateTo("New Review");
  }

  function cancelReviewSetup() {
    setReviewForm(createInitialReviewFormData());
    setStep(1);
    navigateTo("Dashboard");
  }

  function completeReviewSetup() {
    setReviewForm(createInitialReviewFormData());
    setStep(1);
    navigateTo("Dashboard");
  }

  const filteredDashboardReviews = reviews.filter((review) => {
    const matchesStatus =
      dashboardStatusFilter === "all" ||
      (dashboardStatusFilter === "ready" && review.readyForReview) ||
      (dashboardStatusFilter === "must-fix" && (review.mustFixCount ?? 0) > 0) ||
      (dashboardStatusFilter === "failed" &&
        ["Checks failed", "Stop / hold", "Delivery checks failed", "Final master: hold"].includes(review.status)) ||
      (dashboardStatusFilter === "incomplete" &&
        [
          "Review incomplete",
          "Triage only (not a release certificate)",
          "Delivery checks incomplete",
          "Final master: incomplete",
        ].includes(review.status));
    const matchesType = reviewTypeFilter === "all" || review.type === reviewTypeFilter;
    const matchesSearch = review.name.toLocaleLowerCase().includes(reviewSearch.trim().toLocaleLowerCase());
    return matchesStatus && matchesType && matchesSearch;
  });
  const dashboardSummaryItems: {
    label: string;
    value: number | undefined;
    filter: DashboardStatusFilter;
    note: string;
    icon: LucideIcon;
  }[] = [
    {
      label: "Reviews run",
      value: projectSummary?.total_reviews,
      filter: "all",
      note: "Across this workspace",
      icon: FileVideo,
    },
    {
      label: "Open must-fix",
      value: projectSummary?.must_fix_findings,
      filter: "must-fix",
      note: "Requires attention before a decision",
      icon: ScanEye,
    },
    {
      label: "Awaiting human approval",
      value: projectSummary?.ready_for_review,
      filter: "ready",
      note: "A score never approves a video",
      icon: ShieldCheck,
    },
    {
      label: "Checks incomplete",
      value: projectSummary
        ? reviews.filter((review) =>
            [
              "Review incomplete",
              "Triage only (not a release certificate)",
              "Delivery checks incomplete",
              "Final master: incomplete",
            ].includes(review.status),
          ).length
        : undefined,
      filter: "incomplete",
      note: "A missing required check blocks readiness",
      icon: CircleAlert,
    },
  ];
  const incompleteChecks =
    detailJob?.check_results_json.filter((check) => check.status === "incomplete") ?? [];
  const checkStateMessage = !selectedReview?.latestJobId
    ? "No technical checks have run. Submit this review to start them."
    : detailJob?.status === "queued" || detailJob?.status === "running"
      ? `Technical checks are still running (${detailJob.progress}% complete).`
      : detailJob?.status === "failed"
        ? "Technical checks could not finish. Check that the video is playable, then start a new review."
        : detailJob?.status === "incomplete"
          ? `The review stopped incomplete${detailJob.error_code === "COST_LIMIT_EXCEEDED" ? " because it reached its configured cost limit" : ""}.`
        : detailJob?.status === "cancelled"
          ? "Technical checks were cancelled. Start a new review to run them again."
          : detailJob?.status === "completed" && incompleteChecks.length > 0
            ? `Some checks could not run: ${incompleteChecks.map((check) => check.check_id.replaceAll("_", " ")).join(", ")}. Check the video or audio track and try again.`
            : detailJob?.status === "completed"
              ? "Technical checks are complete."
              : "Loading technical checks…";

  function seekToFinding(seconds: number) {
    const video = videoRef.current;
    if (!video || video.readyState < 1) {
      pendingSeekRef.current = seconds;
      return;
    }
    video.currentTime = seconds;
  }

  function applyPendingSeek() {
    const duration = videoRef.current?.duration;
    if (duration && Number.isFinite(duration)) setVideoDuration(duration);
    const seconds = pendingSeekRef.current;
    if (seconds === null || !videoRef.current) return;
    videoRef.current.currentTime = seconds;
    pendingSeekRef.current = null;
  }

  function onFindingDecisionSaved(
    findingId: string,
    status: FindingResponse["review_status"],
    comment: string | null,
  ) {
    setDetailFindings((current) =>
      current.map((finding) =>
        finding.id === findingId
          ? { ...finding, review_status: status, review_comment: comment }
          : finding,
      ),
    );
  }

  function onFindingRegenerationSaved(
    findingId: string,
    aiGeneratedShot: boolean,
    prompt: string | null,
  ) {
    setDetailFindings((current) =>
      current.map((finding) =>
        finding.id === findingId
          ? {
              ...finding,
              ai_generated_shot: aiGeneratedShot,
              regeneration_prompt: prompt,
            }
          : finding,
      ),
    );
  }

  function onReviewJobStarted(job: ReviewJobResponse) {
    setReviews((current) =>
      current.map((review) =>
        review.id === job.project_id
          ? {
              ...review,
              latestJobId: job.id,
              reviewMode: job.review_mode ?? "standard",
              deliveryQcState: job.delivery_qc_state ?? null,
              technicalStatus: job.technical_status,
              status: deriveReviewStatus({
                jobStatus: job.status,
                reviewMode: job.review_mode ?? "standard",
                deliveryQcState: job.delivery_qc_state,
                requiresSafeZone: review.type === "meta_ad",
                technicalStatus: job.technical_status,
                mustFixCount: review.mustFixCount,
                checkStatuses: Object.fromEntries(
                  job.check_results_json.map((check) => [check.check_id, check.status]),
                ),
                creativeCoverage: review.creativeCoverage,
                creativeScoreAvailable: review.creativeScoreAvailable,
                creativeStopHold: review.creativeStopHold,
                notVerifiedChecks: review.notVerifiedChecks,
                labelRightsComplete: review.labelRightsComplete,
                labelRightsFailed: review.labelRightsFailed,
              }),
              mustFixCount: job.status === "completed" ? review.mustFixCount : 0,
              readyForReview: false,
            }
          : review,
      ),
    );
  }

  return (
    <div className="app-shell">
      {mobileMenuOpen && (
        <button
          className="sidebar-backdrop"
          aria-label="Close navigation"
          onClick={() => setMobileMenuOpen(false)}
        />
      )}
      <aside className={`sidebar ${mobileMenuOpen ? "open" : ""}`} aria-label="Main navigation">
        <div className="brand">
          <Image src="/articog-logo-white.png" alt="Articog" width={128} height={128} priority />
        </div>
        <nav className="nav-group" aria-label="Primary">
          <div className="nav-label">Workspace</div>
          {navigation.map(({ name, icon: Icon }) => (
            <button
              key={name}
              className={`nav-item ${page === name || (name === "Projects" && page === "Review Details") ? "active" : ""}`}
              aria-current={page === name ? "page" : undefined}
              onClick={() => name === "New Review" ? startNewReview() : navigateTo(name)}
            >
              <Icon size={16} aria-hidden="true" />
              {name}
            </button>
          ))}
          {!demoMode && ["admin", "creative_director"].includes(currentUser?.role ?? "") && (
            <button
              type="button"
              className={`nav-item ${page === "Rubrics" ? "active" : ""}`}
              aria-current={page === "Rubrics" ? "page" : undefined}
              onClick={() => navigateTo("Rubrics")}
            >
              <BookOpen size={16} aria-hidden="true" />
              Rubrics
            </button>
          )}
          {!demoMode && ["admin", "qc_lead"].includes(currentUser?.role ?? "") && (
            <button
              type="button"
              className={`nav-item ${page === "Delivery Profiles" ? "active" : ""}`}
              aria-current={page === "Delivery Profiles" ? "page" : undefined}
              onClick={() => navigateTo("Delivery Profiles")}
            >
              <SlidersHorizontal size={16} aria-hidden="true" />
              Delivery Profiles
            </button>
          )}
        </nav>
        <div className="sidebar-bottom">
          <div className="eyebrow">Workspace status</div>
          {demoMode ? (
            <>
              <span className="workspace-status-badge">Demo workspace</span>
              <div className="small muted">
                Sample data only. Nothing is uploaded or saved.
              </div>
            </>
          ) : (
            <>
              <div className="sidebar-status">Internal preview</div>
              <div className="small muted">
                Human decisions remain separate from automated checks.
              </div>
            </>
          )}
        </div>
        <div className="small muted sidebar-footnote">
          ARTICOG CREATIVE INTELLIGENCE
          <br />
          Purpose-aware video review
        </div>
      </aside>

      <main className={`main ${page === "Dashboard" ? "dashboard-main" : ""}`}>
        <div className="topbar">
          <button
            className="mobile-menu-button"
            aria-label={mobileMenuOpen ? "Close navigation" : "Open navigation"}
            aria-expanded={mobileMenuOpen}
            onClick={() => setMobileMenuOpen((isOpen) => !isOpen)}
          >
            <span className="sr-only">{mobileMenuOpen ? "Close navigation" : "Open navigation"}</span>
            {mobileMenuOpen ? <X size={18} aria-hidden="true" /> : <Menu size={18} aria-hidden="true" />}
          </button>
          <div className="crumb">
            ARTICOG <span className="crumb-divider">/</span> {page}
          </div>
          <details className="topbar-profile user-menu">
            <summary
              aria-label={
                currentUser
                  ? `Account menu for ${currentUser.display_name}, ${getUserRoleLabel(currentUser.role)}`
                  : "Account menu"
              }
            >
              <span className="user-menu-name">{currentUser?.display_name ?? "Account"}</span>
              <span className="small muted user-menu-role">
                {currentUser
                  ? getUserRoleLabel(currentUser.role)
                  : accountError
                    ? "Unavailable"
                    : "Loading"}
              </span>
            </summary>
            <div className="user-menu-panel">
              <strong>{currentUser?.display_name ?? "Account"}</strong>
              <span className="small muted">
                {currentUser ? getUserRoleLabel(currentUser.role) : "Account details unavailable"}
              </span>
              <button type="button" className="btn ghost" onClick={() => void signOut()}>
                Sign out
              </button>
            </div>
          </details>
        </div>
        {(accountError || logoutError) && (
          <p className="error-message" role="alert">{accountError || logoutError}</p>
        )}

        {page === "Dashboard" ? (
          <div className="heading-row dashboard-heading-row">
            <div className="heading-copy">
              <div className="eyebrow">Creative intelligence workspace</div>
              <h1 className="h1">{pageTitle[page]}</h1>
              <p className="sub">
                Purpose-aware video evaluation, creative feedback and production quality assurance.
              </p>
            </div>
            <button className="btn heading-action" onClick={() => startNewReview()}>
              <Plus size={15} aria-hidden="true" /> New video review
            </button>
          </div>
        ) : (
          <div className="heading-row">
            <div>
              <h1 className="h1">{pageTitle[page]}</h1>
              {page === "Projects" && (
                <p className="page-purpose">
                  Find a project, see its latest status and open the review.
                </p>
              )}
              {page === "Review Details" && (
                <p className="page-purpose">
                  Project context, people, versions and the latest review in one place.
                </p>
              )}
              {page === "Rubrics" && (
                <p className="page-purpose">
                  Adjust rubric weights and publish a new version without changing existing reviews.
                </p>
              )}
              {page === "Delivery Profiles" && (
                <p className="page-purpose">
                  Versioned buyer requirements for delivery QC. Existing reviews keep their selected profile snapshot.
                </p>
              )}
            </div>
            {page !== "New Review" && (
              <button className="btn heading-action" onClick={() => startNewReview()}>
                New review
              </button>
            )}
          </div>
        )}

        {page === "Dashboard" && (
          <div className="dashboard-page">
            {projectsError && (
              <div className="dashboard-load-error dashboard-load-error-top" role="alert">
                <p>{projectsError}</p>
                <button
                  className="btn ghost"
                  type="button"
                  onClick={() => setLoadAttempt((attempt) => attempt + 1)}
                >
                  Retry
                </button>
              </div>
            )}
            <section className="grid stats" aria-label="Review summary">
              {dashboardSummaryItems.map((item) => (
                <MetricCard
                  key={item.label}
                  label={item.label}
                  value={
                    projectsError
                      ? "Unavailable"
                      : projectsLoaded
                        ? String(item.value ?? "—")
                        : "Loading"
                  }
                  note={item.note}
                  icon={item.icon}
                  active={dashboardStatusFilter === item.filter}
                  onClick={() => setDashboardStatusFilter(item.filter)}
                />
              ))}
            </section>

            <section className="action-card" aria-label="Start a review">
              <div>
                <div className="eyebrow">Start a new quality review</div>
                <h2>Make every frame accountable.</h2>
                <p className="small muted">
                  Upload a video, add approved references and review evidence-led findings.
                </p>
              </div>
              <button className="btn" onClick={() => startNewReview()}>
                Start a review <ArrowRight size={15} aria-hidden="true" />
              </button>
            </section>

            <div className="grid split">
              <section className="card recent-reviews-card" aria-label="Recent reviews">
                <div className="section-heading">
                  <div>
                    <h2 className="section-title">Recent reviews</h2>
                    <p className="small muted section-caption">Latest activity in your workspace</p>
                  </div>
                  <button className="btn ghost view-all-button" onClick={() => navigateTo("Projects")}>
                    View all <ChevronRight size={14} aria-hidden="true" />
                  </button>
                </div>
                {projectsLoaded && !projectsError && reviews.length > 0 && (
                  <div className="dashboard-filters">
                    <label className="dashboard-search">
                      <span className="sr-only">Search by name</span>
                      <input
                        className="input"
                        type="search"
                        value={reviewSearch}
                        placeholder="Search by name"
                        onChange={(event) => setReviewSearch(event.target.value)}
                      />
                    </label>
                    <label className="dashboard-type-filter">
                      <span className="sr-only">Filter by type</span>
                      <select
                        className="select"
                        value={reviewTypeFilter}
                        onChange={(event) => {
                          const value = event.target.value;
                          setReviewTypeFilter(
                            isVideoTypeLabel(value) ? value : "all",
                          );
                        }}
                      >
                        <option value="all">All types</option>
                        {VIDEO_TYPES.map((type) => (
                          <option key={type.id} value={type.label}>{type.label}</option>
                        ))}
                      </select>
                    </label>
                  </div>
                )}
                {projectsError ? (
                  <p className="small muted" role="status">Recent reviews are unavailable until loading succeeds.</p>
                ) : !projectsLoaded ? (
                  <p className="small muted" role="status">Loading</p>
                ) : reviews.length === 0 ? (
                  <div className="empty-state review-empty-state">
                    <FolderOpen size={18} aria-hidden="true" />
                    <h3>No reviews yet</h3>
                    <p className="small muted">Create a review to see its status and activity here.</p>
                    <ol>
                      <li>Upload a video.</li>
                      <li>Run the technical checks.</li>
                      <li>Fix any measured issues.</li>
                    </ol>
                    <button className="btn ghost" type="button" onClick={() => startNewReview()}>
                      <Plus size={14} aria-hidden="true" /> New review
                    </button>
                  </div>
                ) : filteredDashboardReviews.length === 0 ? (
                  <EmptyState
                    title="No reviews match these filters"
                    description="Try a different name, type or status."
                  />
                ) : (
                  <ReviewTable
                    reviews={filteredDashboardReviews.slice(0, 5)}
                    onOpen={openReview}
                  />
                )}
              </section>

              <section className="card pipeline-card" aria-label="Review pipeline">
                <h2 className="section-title">Review pipeline</h2>
                <p className="small muted pipeline-intro">One workflow. Three coordinated review groups.</p>
                <ol className="pipeline-list">
                  {pipeline.map(({ number, title, description, icon: Icon, status }) => (
                    <li className="pipeline-stage" key={number}>
                      <span className="pipeline-number">{number}</span>
                      <div className="pipeline-copy">
                        <div className="pipeline-title">
                          <Icon size={14} aria-hidden="true" />
                          {title}
                          <span className="pipeline-status">{status}</span>
                        </div>
                        <p className="small muted">{description}</p>
                      </div>
                    </li>
                  ))}
                </ol>
              </section>
            </div>
            {currentUser?.role === "admin" && <AdminAuditLog />}
            <p className="footer-note">
              ARTICOG CREATIVE INTELLIGENCE · INTERNAL PRODUCT PREVIEW · HUMAN REVIEW REMAINS THE FINAL AUTHORITY
            </p>
          </div>
        )}

        {page === "New Review" && (
          <ReviewWizard
            step={step}
            data={reviewForm}
            onStepChange={setStep}
            onDataChange={setReviewForm}
            onCancel={cancelReviewSetup}
            onComplete={completeReviewSetup}
          />
        )}

        {page === "Review Details" && (
          <section className="detail-page">
            {projectsError ? (
              <p className="error-message" role="alert">{projectsError}</p>
            ) : !projectsLoaded ? (
              <p className="small muted" role="status">Loading review…</p>
            ) : selectedReview ? (
              <>
                <div className="detail-heading">
                  <div>
                    <h2 className="section-title detail-title">{selectedReview.name}</h2>
                    <p className="small muted">{selectedReview.type}</p>
                  </div>
                  <div className="detail-status-stack">
                    <StatusBadge status={detailStatus} />
                    {detailNotVerifiedChecks.length > 0 && (
                      <span className="not-verified-status" role="note">
                        {formatNotVerifiedChecks(detailNotVerifiedChecks)}
                      </span>
                    )}
                  </div>
                </div>
                <section className="project-detail-summary" aria-label="Project overview">
                  <div className="section-heading">
                    <div>
                      <h3 className="section-title">Project overview</h3>
                      <p className="small muted">
                        Project context, people involved and the current version.
                      </p>
                    </div>
                    <StatusBadge status={detailStatus} />
                  </div>
                  {detailProjectState === "loading" ? (
                    <p className="small muted" role="status">Loading project details…</p>
                  ) : detailProjectState === "error" ? (
                    <div className="error-message" role="alert">
                      <p>{detailProjectError}</p>
                      <button
                        type="button"
                        className="btn ghost"
                        onClick={() => setLoadAttempt((attempt) => attempt + 1)}
                      >
                        Try again
                      </button>
                    </div>
                  ) : (
                    <div className="project-overview-grid">
                      <dl className="project-context-list">
                        <div>
                          <dt>Objective</dt>
                          <dd>{detailProject?.objective ?? "Unavailable"}</dd>
                        </div>
                        <div>
                          <dt>Audience</dt>
                          <dd>{detailProject?.audience ?? "Unavailable"}</dd>
                        </div>
                        <div>
                          <dt>Platform and placement</dt>
                          <dd>{detailProject?.platform_placement ?? "Unavailable"}</dd>
                        </div>
                        <div>
                          <dt>Territory</dt>
                          <dd>{detailProject?.territory ?? "Unavailable"}</dd>
                        </div>
                        <div>
                          <dt>Language</dt>
                          <dd>{detailProject?.language ?? "Unavailable"}</dd>
                        </div>
                        <div>
                          <dt>Production stage</dt>
                          <dd>{detailProject?.production_stage ?? "Unavailable"}</dd>
                        </div>
                      </dl>
                      <div className="project-people-card">
                        <span className="small muted">People involved</span>
                        <strong>
                          {currentUser
                            ? `${currentUser.display_name} · ${getUserRoleLabel(currentUser.role)}`
                            : "Workspace account unavailable"}
                        </strong>
                        <p>
                          A person makes the final decision. Automated checks do not approve
                          the video.
                        </p>
                      </div>
                      <div className="project-version-summary">
                        <span className="small muted">Versions</span>
                        {detailVersionsState === "loading" ? (
                          <p role="status">Loading version history…</p>
                        ) : detailVersionsState === "error" ? (
                          <p className="error-message" role="alert">{detailVersionsError}</p>
                        ) : (
                          <>
                            <strong>
                              {detailVersionHistory?.versions.length ?? 0}{" "}
                              {detailVersionHistory?.versions.length === 1 ? "version" : "versions"}
                            </strong>
                            <p>
                              {latestDetailVersion
                                ? `Latest: v${latestDetailVersion.asset.version} · ${latestDetailVersion.asset.original_filename}`
                                : "No video versions are available."}
                            </p>
                          </>
                        )}
                      </div>
                    </div>
                  )}
                </section>
                {detailError && <p className="error-message" role="alert">{detailError}</p>}

                <section className="video-section" aria-label="Review video">
                  <h3 className="section-title">Video</h3>
                  {videoUrl ? (
                    <video
                      ref={videoRef}
                      className="review-video"
                      src={videoUrl}
                      controls
                      playsInline
                      preload="metadata"
                      onLoadedMetadata={applyPendingSeek}
                      onDurationChange={() => {
                        const duration = videoRef.current?.duration;
                        if (duration && Number.isFinite(duration)) setVideoDuration(duration);
                      }}
                      onError={() => setVideoError("Could not play the video. Refresh the review and try again.")}
                    />
                  ) : videoError ? (
                    <p className="error-message" role="alert">{videoError}</p>
                  ) : (
                    <p className="small muted" role="status">
                      {detailJob || selectedReview.latestJobId
                        ? "Loading video…"
                        : "No video is available because this review has not been submitted."}
                    </p>
                  )}
                  {videoError && videoUrl && <p className="error-message" role="alert">{videoError}</p>}
                </section>

                <section
                  className="estimated-attention-timeline"
                  aria-label="Estimated attention timeline"
                >
                  <h3 className="section-title">Estimated attention timeline</h3>
                  <p className="small muted">
                    Estimated interest-risk markers from the existing attention-risk notes.
                    This is qualitative, not a virality score, probability or view prediction.
                  </p>
                  {estimatedAttentionNotes.length > 0 && videoDuration ? (
                    <>
                      <div className="attention-timeline-line" aria-label="Estimated attention markers">
                        {estimatedAttentionNotes.map((note, index) => {
                          const position = Math.max(
                            0,
                            Math.min(100, (note.start_seconds / videoDuration) * 100),
                          );
                          return (
                            <button
                              type="button"
                              className={`attention-timeline-marker ${note.assessment}`}
                              style={{ left: `${position}%` }}
                              key={`${note.dimension}-${note.start_seconds}-${index}`}
                              onClick={() => seekToFinding(note.start_seconds)}
                              aria-label={`${note.dimension.replaceAll("_", " ")} at ${note.start_seconds.toFixed(2)} seconds: ${note.observation}`}
                            >
                              <span>{note.dimension === "share_rewatch" ? "Share / rewatch" : note.dimension.replaceAll("_", " ")}</span>
                            </button>
                          );
                        })}
                      </div>
                      <ul className="attention-timeline-reasons">
                        {estimatedAttentionNotes.map((note, index) => (
                          <li key={`${note.dimension}-${note.start_seconds}-${index}`}>
                            <button
                              type="button"
                              className="finding-time-button"
                              onClick={() => seekToFinding(note.start_seconds)}
                            >
                              {note.start_seconds.toFixed(2)}–{note.end_seconds.toFixed(2)}s
                            </button>
                            <span>{note.observation}</span>
                          </li>
                        ))}
                      </ul>
                    </>
                  ) : (
                    <p className="small muted">
                      No estimated attention timeline is available yet.
                    </p>
                  )}
                </section>

                {findingsLoaded && selectedFinding && (
                  <section className="selected-finding-panel" aria-label="Selected finding">
                    <div className="selected-finding-frame">
                      <FindingThumbnail
                        src={videoUrl}
                        seconds={selectedFinding.evidence[0]?.start_seconds ?? null}
                        title={selectedFinding.title}
                      />
                    </div>
                    <div className="selected-finding-content">
                      <div className="selected-finding-meta">
                        <span className={`finding-severity ${selectedFinding.severity}`}>
                          {selectedFinding.severity.replaceAll("_", " ")}
                        </span>
                        <span className="small muted">
                          {selectedFinding.evidence[0]
                            ? `${selectedFinding.evidence[0].start_seconds.toFixed(2)}–${selectedFinding.evidence[0].end_seconds.toFixed(2)}s`
                            : "Timestamp unavailable"}
                        </span>
                        {Number.isFinite(selectedFinding.confidence) && (
                          <span className="small muted">
                            Confidence: {Math.round(selectedFinding.confidence * 100)}%
                          </span>
                        )}
                      </div>
                      <h2>{selectedFinding.title}</h2>
                      <p>{selectedFinding.description}</p>
                      <p><strong>Suggested fix:</strong> {selectedFinding.suggested_fix || "Unavailable."}</p>
                      {selectedFinding.evidence.length > 0 ? (
                        <ul className="finding-evidence">
                          {selectedFinding.evidence.map((evidence) => (
                            <li key={evidence.id ?? `${selectedFinding.id}-${evidence.start_seconds}`}>
                              {evidence.start_seconds.toFixed(2)}–{evidence.end_seconds.toFixed(2)}s · Class {evidence.evidence_class}:{" "}
                              {evidence.quote_or_observation}
                            </li>
                          ))}
                        </ul>
                      ) : (
                        <p className="small muted">Evidence is unavailable for this finding.</p>
                      )}
                    </div>
                  </section>
                )}

                <p className="result-message" role="status">{checkStateMessage}</p>

                <ReviewReport
                  projectId={selectedReview.id}
                  videoType={selectedReview.videoTypeId}
                  job={detailJob}
                  findings={detailFindings}
                  findingsLoaded={findingsLoaded}
                  findingsError={detailError}
                  videoUrl={videoUrl}
                  videoDuration={videoDuration}
                  onSeek={seekToFinding}
                  onFindingSelected={setSelectedFindingId}
                  onFindingDecisionSaved={onFindingDecisionSaved}
                  onFindingRegenerationSaved={onFindingRegenerationSaved}
                  onReviewJobStarted={onReviewJobStarted}
                  onCreativeAssessmentUpdated={(updatedJob) => setDetailJob(updatedJob)}
                  currentUserRole={currentUser?.role ?? null}
                  clientId={currentUser?.workspace_id ?? null}
                  onProjectAssetsDeleted={handleProjectAssetsDeleted}
                  onRightsChecklistState={handleRightsChecklistState}
                  onRetryFindings={() => setDetailRetry((attempt) => attempt + 1)}
                />
              </>
            ) : (
              <>
                <EmptyState
                  title="Review not found"
                  description="This review is not available in Projects. Choose a review from the project list."
                />
                <button className="btn ghost" onClick={() => navigateTo("Projects")}>Back to Projects</button>
              </>
            )}
            {selectedReview && (
              <div className="detail-actions">
                <button className="btn ghost" onClick={() => navigateTo("Projects")}>Back to Projects</button>
              </div>
            )}
          </section>
        )}

        {page === "Projects" && (
          <section className="projects-section" aria-label="Projects">
            <div className="projects-toolbar">
              <label className="projects-search">
                <span>Search projects</span>
                <input
                  className="input"
                  type="search"
                  value={projectSearch}
                  placeholder="Search by project name"
                  onChange={(event) => setProjectSearch(event.target.value)}
                />
              </label>
              <label>
                <span>Type</span>
                <select
                  className="select"
                  value={projectTypeFilter}
                  onChange={(event) => {
                    const value = event.target.value;
                    setProjectTypeFilter(
                      isVideoTypeLabel(value) ? value : "all",
                    );
                  }}
                >
                  <option value="all">All types</option>
                  {VIDEO_TYPES.map((type) => (
                    <option key={type.id} value={type.label}>{type.label}</option>
                  ))}
                </select>
              </label>
              <label>
                <span>Status</span>
                <select
                  className="select"
                  value={projectStatusFilter}
                  onChange={(event) =>
                    setProjectStatusFilter(event.target.value as ProjectStatusFilter)
                  }
                >
                  <option value="all">All statuses</option>
                  <option value="fix">Fix first</option>
                  <option value="hold">Hold</option>
                  <option value="ready">Ready for a person</option>
                  <option value="incomplete">Incomplete</option>
                  <option value="in_progress">In progress</option>
                </select>
              </label>
              {(projectSearch || projectTypeFilter !== "all" || projectStatusFilter !== "all") && (
                <button
                  type="button"
                  className="btn ghost"
                  onClick={() => {
                    setProjectSearch("");
                    setProjectTypeFilter("all");
                    setProjectStatusFilter("all");
                  }}
                >
                  Clear filters
                </button>
              )}
            </div>
            {projectsError ? (
              <div className="error-message" role="alert">
                <p>{projectsError}</p>
                <button
                  type="button"
                  className="btn ghost"
                  onClick={() => setLoadAttempt((attempt) => attempt + 1)}
                >
                  Try again
                </button>
              </div>
            ) : !projectsLoaded ? (
              <p className="small muted" role="status">Loading projects…</p>
            ) : reviews.length === 0 ? (
              <div className="empty-state project-empty-state">
                <FolderOpen size={18} aria-hidden="true" />
                <h3>No projects yet</h3>
                <p className="small muted">Start a review to create your first project.</p>
                <button type="button" className="btn ghost" onClick={() => startNewReview()}>
                  <Plus size={14} aria-hidden="true" /> New review
                </button>
              </div>
            ) : (
              <ProjectList
                reviews={filteredProjects}
                currentUser={currentUser}
                onOpen={openReview}
                onNewReview={() => startNewReview()}
              />
            )}
          </section>
        )}
        {page === "Rubrics" && (
          <RubricEditor currentUser={currentUser} demoMode={demoMode} />
        )}
        {page === "Delivery Profiles" && (
          <DeliveryProfileEditor currentUser={currentUser} demoMode={demoMode} />
        )}
      </main>
    </div>
  );
}
