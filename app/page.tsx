"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import Image from "next/image";
import {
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
  X,
  type LucideIcon,
} from "lucide-react";
import ReviewWizard from "./components/ReviewWizard";
import ReviewReport from "./components/ReviewReport";
import AdminAuditLog from "./components/AdminAuditLog";
import RubricEditor from "./components/RubricEditor";
import DeliveryProfileEditor from "./components/DeliveryProfileEditor";
import TimelineMarkerTrack from "./components/TimelineMarkerTrack";
import { formatEvidenceClass } from "./reviews/evidence";
import {
  Button,
  Card,
  EmptyState as SharedEmptyState,
  FormField,
  StatusBadge as UiStatusBadge,
} from "./components/ui";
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
  evidence_class: "E";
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
      evidence_class: "E",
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

function StatusBadge({ status }: { status: ReviewStatus }) {
  const tone = ["Fix first", "Stop / hold", "Delivery checks failed", "Final master: hold", "Checks failed"]
    .includes(status)
    ? "must-fix"
    : status.toLowerCase().includes("incomplete") ||
        ["In Progress", "Not started", "Loading", "Cancelled", "Triage only (not a release certificate)"].includes(status)
      ? "incomplete"
      : "neutral";

  return (
    <UiStatusBadge
      label={status}
      tone={tone}
      className={`status${status === "Review incomplete" ? " review-incomplete" : ""}`}
    />
  );
}

function getFindingStartSeconds(finding: FindingResponse): number | null {
  const startSeconds = finding.evidence
    .map((evidence) => evidence.start_seconds)
    .filter((seconds) => Number.isFinite(seconds))
    .sort((a, b) => a - b)[0];
  return startSeconds ?? null;
}

function formatSentenceCaseLabel(value: string): string {
  const label = value.replaceAll("_", " ");
  return label.charAt(0).toUpperCase() + label.slice(1);
}

const DEMO_SAMPLE_VIDEO_URL = "/demo/sample.mp4";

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
  return <SharedEmptyState title={title} description={description} />;
}

function MetricCard({
  label,
  value,
  note,
  icon: Icon,
  active,
  loading,
  onClick,
}: {
  label: string;
  value: string;
  note: string;
  icon: LucideIcon;
  active: boolean;
  loading: boolean;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      className={`card metric-card ${active ? "active" : ""}`}
      aria-pressed={active}
      aria-busy={loading}
      onClick={onClick}
    >
      <span className="metric-heading">
        <span className="small">{label}</span>
        <span className="metric-icon" aria-hidden="true">
          <Icon size={16} />
        </span>
      </span>
      <span className="stat-value">
        {loading ? (
          <>
            <span className="skeleton-block metric-value-skeleton" aria-hidden="true" />
            <span className="sr-only">Loading</span>
          </>
        ) : value}
      </span>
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
    <div className="table-scroll recent-review-table-scroll" role="region" aria-label="Reviews" tabIndex={0}>
      <table className="table recent-review-table">
        <thead>
          <tr>
            <th>Name</th>
            <th>Type</th>
            <th>Status</th>
            <th>Serious problems</th>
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
}: {
  reviews: Review[];
  currentUser: AuthUserResponse | null;
  onOpen: (reviewId: string) => void;
}) {
  if (reviews.length === 0) {
    return (
      <SharedEmptyState
        title="No projects match these filters"
        description="Clear the filters above to see more projects."
      />
    );
  }

  return (
    <div className="project-card-grid" aria-label="Projects">
      {reviews.map((review) => (
        <Card as="article" className="project-card" key={review.id}>
          <button
            type="button"
            className="project-card-trigger"
            aria-label={`Open project: ${review.name}`}
            onClick={() => onOpen(review.id)}
          />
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
          <span className="btn ghost project-open-button" aria-hidden="true">
            Open project <ChevronRight size={14} aria-hidden="true" />
          </span>
        </Card>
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
  const [nextStepFindings, setNextStepFindings] = useState<FindingResponse[]>([]);
  const [nextStepFindingsState, setNextStepFindingsState] = useState<
    "idle" | "loading" | "loaded" | "error"
  >("idle");
  const [nextStepFindingsError, setNextStepFindingsError] = useState("");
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
  const [findingsLoaded, setFindingsLoaded] = useState(false);
  const [detailError, setDetailError] = useState("");
  const [detailRetry, setDetailRetry] = useState(0);
  const [videoUrl, setVideoUrl] = useState<string | null>(null);
  const [videoError, setVideoError] = useState("");
  const [demoVideoMissing, setDemoVideoMissing] = useState(false);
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
      setFindingsLoaded(false);
      setDetailError("");
      return;
    }

    const jobId = selectedJobId;
    let active = true;
    let timer: ReturnType<typeof setTimeout> | undefined;
    setDetailJob(null);
    setDetailFindings([]);
    setFindingsLoaded(false);
    setDetailError("");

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

  useEffect(() => {
    const isReviewPage = page === "Review Details";
    const assetId = isReviewPage ? detailJob?.main_asset_id : undefined;
    if (!isReviewPage || (!demoMode && !assetId)) {
      setVideoUrl(null);
      setVideoError("");
      setDemoVideoMissing(false);
      setVideoDuration(null);
      pendingSeekRef.current = null;
      return;
    }

    let active = true;
    setVideoUrl(null);
    setVideoError("");
    setDemoVideoMissing(false);
    setVideoDuration(null);
    pendingSeekRef.current = null;
    if (demoMode) {
      setVideoUrl(DEMO_SAMPLE_VIDEO_URL);
      return () => {
        active = false;
      };
    }
    if (!assetId) return;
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

  const attentionRiskCheck = detailJob?.check_results_json.find(
    (check) => check.check_id === "attention_risk",
  );
  const estimatedAttentionNotes = parseEstimatedAttentionNotes(
    attentionRiskCheck?.measured_values,
  );
  const measuredDuration = detailJob?.check_results_json.find(
    (check) => check.check_id === "metadata",
  )?.measured_values.duration_seconds;
  const reviewTimelineDuration =
    videoDuration ??
    (typeof measuredDuration === "number" && Number.isFinite(measuredDuration) && measuredDuration > 0
      ? measuredDuration
      : null);
  const pageTitle: Record<Page, string> = {
    Dashboard: "Dashboard",
    "New Review": "New review",
    Projects: "Projects",
    "Review Details": "Review details",
    Rubrics: "Rubric editor",
    "Delivery Profiles": "Delivery profiles",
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
  const nextStepReview =
    reviews
      .filter((review) => review.latestJobId && (review.mustFixCount ?? 0) > 0)
      .sort(
        (a, b) =>
          (b.mustFixCount ?? 0) - (a.mustFixCount ?? 0) ||
          b.createdAt.localeCompare(a.createdAt),
      )[0] ?? null;

  useEffect(() => {
    if (page !== "Dashboard" || !projectsLoaded || projectsError) return;
    if (!nextStepReview?.latestJobId) {
      setNextStepFindings([]);
      setNextStepFindingsError("");
      setNextStepFindingsState("loaded");
      return;
    }

    let active = true;
    setNextStepFindings([]);
    setNextStepFindingsError("");
    setNextStepFindingsState("loading");
    getFindings(nextStepReview.latestJobId)
      .then(({ findings }) => {
        if (!active) return;
        const openMustFixFindings = findings
          .filter(
            (finding) =>
              finding.severity === "must_fix" &&
              !["rejected", "intentional"].includes(finding.review_status),
          )
          .sort((a, b) => {
            const aStart = getFindingStartSeconds(a) ?? Number.POSITIVE_INFINITY;
            const bStart = getFindingStartSeconds(b) ?? Number.POSITIVE_INFINITY;
            return aStart - bStart || a.title.localeCompare(b.title);
          });
        setNextStepFindings(openMustFixFindings);
        setNextStepFindingsState("loaded");
      })
      .catch((error: unknown) => {
        if (!active) return;
        setNextStepFindingsError(
          error instanceof Error
            ? error.message
            : "Could not load must-fix findings. Open the report to review them.",
        );
        setNextStepFindingsState("error");
      });

    return () => {
      active = false;
    };
  }, [
    page,
    projectsLoaded,
    projectsError,
    nextStepReview?.id,
    nextStepReview?.latestJobId,
  ]);

  const dashboardSummaryItems: {
    label: string;
    value: number | undefined;
    filter: DashboardStatusFilter;
    note: string;
    icon: LucideIcon;
  }[] = [
    {
      label: "Videos reviewed",
      value: projectSummary?.total_reviews,
      filter: "all",
      note: "In this workspace",
      icon: FileVideo,
    },
    {
      label: "Serious problems",
      value: projectSummary?.must_fix_findings,
      filter: "must-fix",
      note: "Fix these before publishing",
      icon: ScanEye,
    },
    {
      label: "Waiting for approval",
      value: projectSummary?.ready_for_review,
      filter: "ready",
      note: "A person makes the final decision",
      icon: ShieldCheck,
    },
    {
      label: "Unfinished checks",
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
      note: "These videos are not ready yet",
      icon: CircleAlert,
    },
  ];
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
              {name === "New Review" ? "New review" : name}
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
              Rubric editor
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
              Delivery profiles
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
          Articog creative intelligence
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
            Articog <span className="crumb-divider">/</span> {pageTitle[page]}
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

        {page !== "Review Details" && (page === "Dashboard" ? (
          <div className="heading-row dashboard-heading-row">
            <div className="heading-copy">
              <h1 className="h1">{pageTitle[page]}</h1>
              <p className="sub">
                Check your videos for problems before you publish them.
              </p>
            </div>
            <Button className="btn heading-action" onClick={() => startNewReview()}>
              <Plus size={15} aria-hidden="true" /> New review
            </Button>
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
              {page === "New Review" && (
                <p className="page-purpose">
                  Choose a video type, add the required details, and start a review.
                </p>
              )}
              {page === "Rubrics" && (
                <p className="page-purpose">
                  Set how video types are scored, then save a new rubric version.
                </p>
              )}
              {page === "Delivery Profiles" && (
                <p className="page-purpose">
                  Manage buyer requirements used to check delivery files.
                </p>
              )}
            </div>
            {page === "Projects" && (
              <Button className="btn heading-action" onClick={() => startNewReview()}>
                New review
              </Button>
            )}
          </div>
        ))}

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
            <Card
              as="section"
              className={`do-next-card${
                projectsLoaded &&
                !projectsError &&
                nextStepFindingsState === "loaded" &&
                nextStepFindings.length > 0
                  ? " has-fixes"
                  : ""
              }`}
              aria-labelledby="do-next-title"
            >
              <div className="do-next-header">
                <div>
                  <h2 className="section-title" id="do-next-title">Do this next</h2>
                  {projectsLoaded && !projectsError && nextStepReview && (
                    <h3 className="do-next-project">{nextStepReview.name}</h3>
                  )}
                </div>
                {projectsLoaded && nextStepReview && !projectsError && (
                  <div className="do-next-actions">
                    <StatusBadge status={nextStepReview.status} />
                    <Button
                      variant="secondary"
                      type="button"
                      className="btn ghost"
                      onClick={() => openReview(nextStepReview.id)}
                    >
                      Open report
                    </Button>
                  </div>
                )}
              </div>
              {projectsError ? (
                <p className="do-next-message" role="status">
                  Could not find what to do next because reviews could not be loaded. Retry above to try again.
                </p>
              ) : !projectsLoaded ? (
                <div className="dashboard-next-skeleton" role="status">
                  <span className="sr-only">Loading reviews to find what needs attention.</span>
                  <span className="skeleton-block dashboard-skeleton-line dashboard-skeleton-line-short" />
                  <span className="skeleton-block dashboard-skeleton-line" />
                  <span className="skeleton-block dashboard-skeleton-line dashboard-skeleton-line-medium" />
                </div>
              ) : !nextStepReview ? (
                projectSummary === null ? (
                  <p className="do-next-message" role="status">
                    The must-fix summary is unavailable. Retry loading reviews to check what needs attention.
                  </p>
                ) : projectSummary.must_fix_findings > 0 ? (
                  <p className="do-next-message" role="status">
                    The workspace reports must-fix findings, but no project has enough data to identify the video. Retry loading reviews.
                  </p>
                ) : (
                  <p className="do-next-message" role="status">Nothing needs fixing right now.</p>
                )
              ) : nextStepFindingsState === "loading" || nextStepFindingsState === "idle" ? (
                <p className="do-next-message" role="status">
                  Loading must-fix findings for this video.
                </p>
              ) : nextStepFindingsState === "error" ? (
                <p className="do-next-message error-message" role="alert">
                  {nextStepFindingsError} Open the report to review the current findings.
                </p>
              ) : nextStepFindings.length === 0 ? (
                <p className="do-next-message" role="status">
                  The project summary lists must-fix findings, but no open must-fix details were returned. Open the report to confirm what needs fixing.
                </p>
              ) : (
                <>
                  <p className="do-next-message">
                    {nextStepFindings.length} serious problem
                    {nextStepFindings.length === 1 ? "" : "s"} to fix.
                  </p>
                  <ol className="do-next-findings">
                    {nextStepFindings.slice(0, 2).map((finding) => {
                      const startSeconds = getFindingStartSeconds(finding);
                      return (
                        <li key={finding.id}>
                          <span className="do-next-time">
                            {startSeconds === null
                              ? "Time unavailable"
                              : `${startSeconds.toFixed(2)}s`}
                          </span>
                          <strong>{finding.title}</strong>
                        </li>
                      );
                    })}
                  </ol>
                </>
              )}
            </Card>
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
                  loading={!projectsLoaded && !projectsError}
                  onClick={() => setDashboardStatusFilter(item.filter)}
                />
              ))}
            </section>

            <Card as="section" className="recent-reviews-card" aria-label="Recent reviews">
                <div className="section-heading">
                  <div>
                    <h2 className="section-title">Recent reviews</h2>
                    <p className="small muted section-caption">Latest activity in your workspace</p>
                  </div>
                  <Button variant="secondary" className="btn ghost view-all-button" onClick={() => navigateTo("Projects")}>
                    View all <ChevronRight size={14} aria-hidden="true" />
                  </Button>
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
                  <div className="dashboard-review-skeleton" role="status">
                    <span className="sr-only">Loading recent reviews. Please wait.</span>
                    <div className="dashboard-review-skeleton-row">
                      {Array.from({ length: 5 }, (_, index) => (
                        <span className="skeleton-block" key={index} />
                      ))}
                    </div>
                    {Array.from({ length: 3 }, (_, row) => (
                      <div className="dashboard-review-skeleton-row" key={row}>
                        {Array.from({ length: 5 }, (_, column) => (
                          <span className="skeleton-block" key={column} />
                        ))}
                      </div>
                    ))}
                  </div>
                )                 : reviews.length === 0 ? (
                  <SharedEmptyState
                    title="No reviews yet"
                    description="Select New review above to add your first video."
                  />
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
            </Card>
            {projectsLoaded && !projectsError && reviews.length === 0 && (
              <Card as="section" className="how-it-works-card" aria-label="How it works">
                <h2 className="section-title">How it works</h2>
                <ol className="how-it-works-steps">
                  {["Upload a video", "We check it", "Fix problems", "A person approves"].map(
                    (step, index) => (
                      <li key={step}>
                        <span className="how-it-works-number">{index + 1}</span>
                        <span className="how-it-works-copy">
                          <strong>{step}</strong>
                          {index === 1 && (
                            <span className="how-it-works-description">
                              File, mistakes and purpose.
                            </span>
                          )}
                        </span>
                      </li>
                    ),
                  )}
                </ol>
              </Card>
            )}
            {currentUser?.role === "admin" && <AdminAuditLog />}
            <p className="footer-note">
              Articog creative intelligence · Internal preview · A person makes the final decision.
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
              <div className="report-page-skeleton" role="status">
                <span className="sr-only">Loading review. Please wait.</span>
                <span className="skeleton-block report-page-skeleton-title" />
                <span className="skeleton-block report-page-skeleton-subtitle" />
                <div className="report-page-skeleton-summary">
                  {Array.from({ length: 5 }, (_, index) => (
                    <span className="skeleton-block" key={index} />
                  ))}
                </div>
                <div className="report-page-skeleton-columns">
                  <span className="skeleton-block report-page-skeleton-video" />
                  <span className="skeleton-block report-page-skeleton-findings" />
                </div>
              </div>
            ) : selectedReview ? (
              <ReviewReport
                  projectId={selectedReview.id}
                  videoType={selectedReview.videoTypeId}
                  job={detailJob}
                  findings={detailFindings}
                  findingsLoaded={findingsLoaded}
                  findingsError={detailError}
                  videoUrl={videoUrl}
                  videoDuration={reviewTimelineDuration}
                  projectDetails={
                    <section className="project-detail-summary" aria-label="Project details">
                      <div className="section-heading">
                        <div>
                          <h2 className="section-title">Project details</h2>
                          <p className="small muted">Project context, people involved and the current version.</p>
                        </div>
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
                            <div><dt>Objective</dt><dd>{detailProject?.objective ?? "Unavailable"}</dd></div>
                            <div><dt>Audience</dt><dd>{detailProject?.audience ?? "Unavailable"}</dd></div>
                            <div><dt>Platform and placement</dt><dd>{detailProject?.platform_placement ?? "Unavailable"}</dd></div>
                            <div><dt>Territory</dt><dd>{detailProject?.territory ?? "Unavailable"}</dd></div>
                            <div><dt>Language</dt><dd>{detailProject?.language ?? "Unavailable"}</dd></div>
                            <div><dt>Production stage</dt><dd>{detailProject?.production_stage ?? "Unavailable"}</dd></div>
                          </dl>
                          <div className="project-people-card">
                            <span className="small muted">People involved</span>
                            <strong>
                              {currentUser
                                ? `${currentUser.display_name} · ${getUserRoleLabel(currentUser.role)}`
                                : "Workspace account unavailable"}
                            </strong>
                            <p>A person makes the final decision. Automated checks do not approve the video.</p>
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
                  }
                  playerPanel={
                    <>
                      <section className="video-section" aria-label="Review video">
                        <h2 className="section-title">Video</h2>
                        {demoMode && !demoVideoMissing && videoUrl && (
                          <p className="small demo-sample-note" role="note">Sample footage</p>
                        )}
                        {demoMode && demoVideoMissing ? (
                          <div className="sample-footage-placeholder" role="status">
                            <strong>Sample video not available</strong>
                            <p>You can still review the findings and timeline.</p>
                          </div>
                        ) : videoUrl ? (
                          <video
                            ref={videoRef}
                            className="review-video"
                            src={videoUrl}
                            aria-label={demoMode ? "Sample footage" : "Review video"}
                            controls
                            playsInline
                            preload="metadata"
                            onLoadedMetadata={applyPendingSeek}
                            onDurationChange={() => {
                              const duration = videoRef.current?.duration;
                              if (duration && Number.isFinite(duration)) setVideoDuration(duration);
                            }}
                            onError={() => {
                              if (demoMode) {
                                setDemoVideoMissing(true);
                                setVideoUrl(null);
                                setVideoDuration(null);
                                pendingSeekRef.current = null;
                              } else {
                                setVideoError("Could not play the video. Refresh the review and try again.");
                              }
                            }}
                          />
                        ) : videoError ? (
                          <p className="error-message" role="alert">{videoError}</p>
                        ) : (
                          <p className="small muted" role="status">
                            {demoMode
                              ? "Loading sample footage…"
                              : detailJob || selectedReview.latestJobId
                              ? "Loading video…"
                              : "No video is available because this review has not been submitted."}
                          </p>
                        )}
                        {videoError && videoUrl && !demoMode && <p className="error-message" role="alert">{videoError}</p>}
                      </section>
                      {estimatedAttentionNotes.length > 0 && <section
                        className="estimated-attention-timeline"
                        aria-label="Estimated attention timeline"
                      >
                        <h2 className="section-title">Estimated attention timeline</h2>
                        <p className="small muted">
                          Estimated interest-risk markers from the existing attention-risk notes.
                          This is qualitative, not a virality score, probability or view prediction.
                        </p>
                        {reviewTimelineDuration ? (
                          <>
                            <TimelineMarkerTrack
                              duration={reviewTimelineDuration}
                              label="Estimated attention markers"
                              markers={estimatedAttentionNotes.map((note, index) => ({
                                id: `${note.dimension}-${note.start_seconds}-${index}`,
                                time: note.start_seconds,
                                tone: note.assessment,
                                label: `${note.dimension === "share_rewatch" ? "Share / rewatch" : formatSentenceCaseLabel(note.dimension)} · ${note.start_seconds.toFixed(2)}s`,
                                detail: note.observation,
                                onSelect: () => seekToFinding(note.start_seconds),
                              }))}
                            />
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
                                  <span>{formatEvidenceClass(note.evidence_class)}: {note.observation}</span>
                                </li>
                              ))}
                            </ul>
                          </>
                        ) : (
                          <p className="small muted" role="status">
                            The video duration is not available yet. Refresh the review to try again.
                          </p>
                        )}
                      </section>}
                    </>
                  }
                  onSeek={seekToFinding}
                  onFindingDecisionSaved={onFindingDecisionSaved}
                  onFindingRegenerationSaved={onFindingRegenerationSaved}
                  onReviewJobStarted={onReviewJobStarted}
                  onCreativeAssessmentUpdated={(updatedJob) => setDetailJob(updatedJob)}
                  currentUserRole={currentUser?.role ?? null}
                  clientId={currentUser?.workspace_id ?? null}
                  onProjectAssetsDeleted={handleProjectAssetsDeleted}
                  onRetryFindings={() => setDetailRetry((attempt) => attempt + 1)}
                />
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
              <FormField id="projects-search" label="Search projects" className="projects-search">
                {(fieldProps) => (
                  <input
                    {...fieldProps}
                    className="input"
                    type="search"
                    value={projectSearch}
                    placeholder="Search by project name"
                    onChange={(event) => setProjectSearch(event.target.value)}
                  />
                )}
              </FormField>
              <FormField id="projects-type" label="Type">
                {(fieldProps) => (
                  <select
                    {...fieldProps}
                    className="select"
                    value={projectTypeFilter}
                    onChange={(event) => {
                      const value = event.target.value;
                      setProjectTypeFilter(isVideoTypeLabel(value) ? value : "all");
                    }}
                  >
                    <option value="all">All types</option>
                    {VIDEO_TYPES.map((type) => (
                      <option key={type.id} value={type.label}>{type.label}</option>
                    ))}
                  </select>
                )}
              </FormField>
              <FormField id="projects-status" label="Status">
                {(fieldProps) => (
                  <select
                    {...fieldProps}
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
                )}
              </FormField>
              {(projectSearch || projectTypeFilter !== "all" || projectStatusFilter !== "all") && (
                <Button
                  variant="secondary"
                  type="button"
                  className="btn ghost"
                  onClick={() => {
                    setProjectSearch("");
                    setProjectTypeFilter("all");
                    setProjectStatusFilter("all");
                  }}
                >
                  Clear filters
                </Button>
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
            <p className="small muted" role="status">Loading projects. Please wait.</p>
            ) : reviews.length === 0 ? (
              <SharedEmptyState
                title="No projects yet"
                description="Start a review to create your first project."
              />
            ) : (
              <ProjectList
                reviews={filteredProjects}
                currentUser={currentUser}
                onOpen={openReview}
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
