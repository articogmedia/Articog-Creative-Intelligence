"use client";

import { useEffect, useRef, useState } from "react";
import Image from "next/image";
import { Menu, X } from "lucide-react";
import ReviewWizard from "./components/ReviewWizard";
import ReviewReport from "./components/ReviewReport";
import {
  getFindings,
  getProjects,
  getProjectSummary,
  getReviewJob,
  getSignedAssetUrl,
  type FindingResponse,
  type ProjectListItem,
  type ProjectSummaryResponse,
  type ReviewJobResponse,
} from "./lib/api";
import {
  createInitialReviewFormData,
  type ReviewFormData,
  type VideoType,
} from "./reviews/types";

type ReviewStatus =
  | "Fix First"
  | "Technical checks only"
  | "In Progress"
  | "Checks failed"
  | "Cancelled"
  | "Not started"
  | "Loading";
type Page = "Dashboard" | "New Review" | "Projects" | "Review Details";

type Review = {
  id: string;
  name: string;
  type: string;
  createdAt: string;
  latestJobId: string | null;
  status: ReviewStatus;
  mustFixCount: number | null;
  references: number;
};

type DashboardStatusFilter = "all" | "Fix First" | "In Progress" | "Checks failed";
type ReviewTypeFilter = "all" | "Meta Ad" | "Brand Film";

const navigation: Exclude<Page, "New Review" | "Review Details">[] = ["Dashboard", "Projects"];
const SELECTED_PROJECT_STORAGE_KEY = "articog.selectedProject";

function StatusBadge({ status }: { status: ReviewStatus }) {
  const statusClass = {
    "Fix First": "fix",
    "Technical checks only": "technical",
    "In Progress": "in-progress",
    "Checks failed": "failed",
    Cancelled: "cancelled",
    "Not started": "not-started",
    Loading: "loading",
  }[status];

  return <span className={`status ${statusClass}`}>{status}</span>;
}

function mapProjectStatus(project: ProjectListItem): ReviewStatus {
  if (project.latest_job_status === "queued" || project.latest_job_status === "running") return "In Progress";
  if (project.latest_job_status === "failed") return "Checks failed";
  if (project.latest_job_status === "cancelled") return "Cancelled";
  if (project.latest_job_status === "completed") {
    return project.latest_job_has_must_fix ? "Fix First" : "Technical checks only";
  }
  return "Not started";
}

function EmptyState({ title, description }: { title: string; description: string }) {
  return (
    <div className="empty-state">
      <h3>{title}</h3>
      <p className="small muted">{description}</p>
    </div>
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

export default function Home() {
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
  const [selectedReviewId, setSelectedReviewId] = useState<string | null>(null);
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const [detailJob, setDetailJob] = useState<ReviewJobResponse | null>(null);
  const [detailFindings, setDetailFindings] = useState<FindingResponse[]>([]);
  const [findingsLoaded, setFindingsLoaded] = useState(false);
  const [detailError, setDetailError] = useState("");
  const [videoUrl, setVideoUrl] = useState<string | null>(null);
  const [videoError, setVideoError] = useState("");
  const [videoDuration, setVideoDuration] = useState<number | null>(null);
  const videoRef = useRef<HTMLVideoElement>(null);
  const pendingSeekRef = useRef<number | null>(null);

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
            type: project.video_type === "meta_ad" ? "Meta Ad" : "Brand Film",
            createdAt: project.created_at,
            latestJobId: project.latest_job_id,
            status: mapProjectStatus(project),
            mustFixCount: project.latest_job_must_fix_count,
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

  const selectedReview = reviews.find((review) => review.id === selectedReviewId);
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
        if (job.status === "completed") {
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
  }, [page, selectedJobId]);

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
  }, [page, detailJob?.main_asset_id]);

  const detailStatus: ReviewStatus =
    detailJob?.status === "completed"
      ? findingsLoaded
        ? detailFindings.some((finding) => finding.severity === "must_fix")
          ? "Fix First"
          : "Technical checks only"
        : "Loading"
      : detailJob?.status === "queued" || detailJob?.status === "running"
        ? "In Progress"
        : selectedReview?.status ?? "Not started";

  const pageTitle: Record<Page, string> = {
    Dashboard: "Dashboard",
    "New Review": "New review",
    Projects: "Projects",
    "Review Details": "Review details",
  };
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
      dashboardStatusFilter === "all" || review.status === dashboardStatusFilter;
    const matchesType = reviewTypeFilter === "all" || review.type === reviewTypeFilter;
    const matchesSearch = review.name.toLocaleLowerCase().includes(reviewSearch.trim().toLocaleLowerCase());
    return matchesStatus && matchesType && matchesSearch;
  });
  const dashboardSummaryItems: {
    label: string;
    value: number | undefined;
    filter: DashboardStatusFilter;
  }[] = [
    { label: "Total reviews", value: projectSummary?.total_reviews, filter: "all" },
    { label: "Fix first", value: projectSummary?.fix_first, filter: "Fix First" },
    { label: "In progress", value: projectSummary?.in_progress, filter: "In Progress" },
    { label: "Failed", value: projectSummary?.failed, filter: "Checks failed" },
  ];
  const incompleteChecks =
    detailJob?.check_results_json.filter((check) => check.status === "incomplete") ?? [];
  const checkStateMessage = !selectedReview?.latestJobId
    ? "No technical checks have run. Submit this review to start them."
    : detailJob?.status === "queued" || detailJob?.status === "running"
      ? `Technical checks are still running (${detailJob.progress}% complete).`
      : detailJob?.status === "failed"
        ? "Technical checks could not finish. Check that the video is playable, then start a new review."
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

  function onFindingDecisionSaved(findingId: string, status: FindingResponse["review_status"]) {
    setDetailFindings((current) =>
      current.map((finding) =>
        finding.id === findingId ? { ...finding, review_status: status } : finding,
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
          <Image src="/articog-logo-white.png" alt="Articog" width={142} height={32} priority />
        </div>
        <nav className="nav-group" aria-label="Primary">
          {navigation.map((name) => (
            <button
              key={name}
              className={`nav-item ${page === name || (name === "Projects" && page === "Review Details") ? "active" : ""}`}
              aria-current={page === name ? "page" : undefined}
              onClick={() => navigateTo(name)}
            >
              {name}
            </button>
          ))}
        </nav>
      </aside>

      <main className="main">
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
        </div>

        <div className="heading-row">
          <h1 className="h1">{pageTitle[page]}</h1>
          {page !== "New Review" && page !== "Dashboard" && (
            <button className="btn heading-action" onClick={() => startNewReview()}>
              New review
            </button>
          )}
        </div>

        {page === "Dashboard" && (
          <div className="dashboard-page">
            <section className="dashboard-summary" aria-label="Review summary">
              {dashboardSummaryItems.map((item) => (
                <button
                  type="button"
                  key={item.label}
                  className={`summary-item ${dashboardStatusFilter === item.filter ? "active" : ""}`}
                  aria-pressed={dashboardStatusFilter === item.filter}
                  onClick={() => setDashboardStatusFilter(item.filter)}
                >
                  <span>{item.label}</span>
                  <strong>{projectsLoaded && !projectsError ? item.value ?? "—" : "—"}</strong>
                </button>
              ))}
            </section>

            <section className="dashboard-start" aria-labelledby="start-review-heading">
              <h2 className="section-title" id="start-review-heading">Start a review</h2>
              <div className="review-start-options">
                <button
                  type="button"
                  className="review-start-option"
                  onClick={() => startNewReview("Meta Ad")}
                >
                  <span>Meta ad</span>
                  <small>File format, picture and audio checks only.</small>
                </button>
                <button
                  type="button"
                  className="review-start-option"
                  onClick={() => startNewReview("Brand Film")}
                >
                  <span>Brand film</span>
                  <small>File format, picture and audio checks only.</small>
                </button>
              </div>
            </section>

            <section className="reviews-section" aria-label="Recent reviews">
              <div className="section-heading">
                <h2 className="section-title">Recent reviews</h2>
                <button className="btn ghost view-all-button" onClick={() => navigateTo("Projects")}>
                  View all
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
                          value === "Meta Ad" || value === "Brand Film" ? value : "all",
                        );
                      }}
                    >
                      <option value="all">All types</option>
                      <option value="Meta Ad">Meta ad</option>
                      <option value="Brand Film">Brand film</option>
                    </select>
                  </label>
                </div>
              )}
              {projectsError ? (
                <div className="dashboard-load-error" role="alert">
                  <p>{projectsError}</p>
                  <button
                    className="btn ghost"
                    type="button"
                    onClick={() => setLoadAttempt((attempt) => attempt + 1)}
                  >
                    Try again
                  </button>
                </div>
              ) : !projectsLoaded ? (
                <p className="small muted" role="status">Loading reviews…</p>
              ) : reviews.length === 0 ? (
                <div className="empty-state review-empty-state">
                  <h3>No reviews yet</h3>
                  <p className="small muted">Start with these three steps:</p>
                  <ol>
                    <li>Upload a video.</li>
                    <li>Run the technical checks.</li>
                    <li>Fix any measured issues.</li>
                  </ol>
                  <button className="btn" type="button" onClick={() => startNewReview()}>
                    Start a review
                  </button>
                </div>
              ) : filteredDashboardReviews.length === 0 ? (
                <EmptyState
                  title="No reviews match these filters"
                  description="Try a different name, type or status."
                />
              ) : (
                <ReviewTable reviews={filteredDashboardReviews} onOpen={openReview} />
              )}
            </section>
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
                  <StatusBadge status={detailStatus} />
                </div>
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

                <p className="result-message" role="status">{checkStateMessage}</p>

                <ReviewReport
                  projectId={selectedReview.id}
                  videoType={selectedReview.type === "Meta Ad" ? "meta_ad" : "brand_film"}
                  job={detailJob}
                  findings={detailFindings}
                  findingsLoaded={findingsLoaded}
                  findingsError={detailError}
                  videoUrl={videoUrl}
                  videoDuration={videoDuration}
                  onSeek={seekToFinding}
                  onFindingDecisionSaved={onFindingDecisionSaved}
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
            {projectsError && <p className="error-message" role="alert">{projectsError}</p>}
            {projectsLoaded ? (
              <ReviewTable reviews={reviews} onOpen={openReview} />
            ) : (
              <p className="small muted" role="status">Loading projects…</p>
            )}
          </section>
        )}
      </main>
    </div>
  );
}
