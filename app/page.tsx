"use client";

import { useEffect, useRef, useState } from "react";
import Image from "next/image";
import { Menu, X } from "lucide-react";
import ReviewWizard from "./components/ReviewWizard";
import {
  getFindings,
  getProjects,
  getReviewJob,
  getSignedAssetUrl,
  type FindingResponse,
  type ProjectListItem,
  type ReviewJobResponse,
} from "./lib/api";
import { createInitialReviewFormData, type ReviewFormData } from "./reviews/types";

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
  references: number;
};

const navigation: Exclude<Page, "New Review" | "Review Details">[] = ["Dashboard", "Projects"];
const SELECTED_PROJECT_STORAGE_KEY = "articog.selectedProject";

const severityOrder: Record<FindingResponse["severity"], number> = {
  must_fix: 0,
  should_fix: 1,
  can_accept: 2,
};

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

function formatMeasuredValue(value: unknown): string {
  if (typeof value === "number") return value.toLocaleString(undefined, { maximumFractionDigits: 3 });
  if (typeof value === "boolean") return value ? "Yes" : "No";
  if (value === null || value === undefined) return "Not available";
  if (typeof value === "string") return value;
  return JSON.stringify(value) ?? String(value);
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
            <th>Project</th>
            <th>Type</th>
            <th>Created</th>
            <th>Status</th>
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
                {new Date(review.createdAt).toLocaleString(undefined, {
                  dateStyle: "medium",
                  timeStyle: "short",
                })}
              </td>
              <td>
                <StatusBadge status={review.status} />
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
  const [selectedReviewId, setSelectedReviewId] = useState<string | null>(null);
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const [detailJob, setDetailJob] = useState<ReviewJobResponse | null>(null);
  const [detailFindings, setDetailFindings] = useState<FindingResponse[]>([]);
  const [findingsLoaded, setFindingsLoaded] = useState(false);
  const [detailError, setDetailError] = useState("");
  const [videoUrl, setVideoUrl] = useState<string | null>(null);
  const [videoError, setVideoError] = useState("");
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
    getProjects()
      .then((projects) => {
        if (!active) return;
        setReviews(
          projects.map((project) => ({
            id: project.id,
            name: project.name,
            type: project.video_type === "meta_ad" ? "Meta Ad" : "Brand Film",
            createdAt: project.created_at,
            latestJobId: project.latest_job_id,
            status: mapProjectStatus(project),
            references: project.reference_count,
          })),
        );
        setProjectsError("");
      })
      .catch(() => {
        if (active) setProjectsError("Could not load projects. Check your connection and try again.");
      })
      .finally(() => {
        if (active) setProjectsLoaded(true);
      });
    return () => {
      active = false;
    };
  }, [page]);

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
      pendingSeekRef.current = null;
      return;
    }

    let active = true;
    setVideoUrl(null);
    setVideoError("");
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

  const orderedFindings = [...detailFindings].sort(
    (left, right) => severityOrder[left.severity] - severityOrder[right.severity],
  );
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
    const seconds = pendingSeekRef.current;
    if (seconds === null || !videoRef.current) return;
    videoRef.current.currentTime = seconds;
    pendingSeekRef.current = null;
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
          {page !== "New Review" && (
            <button className="btn heading-action" onClick={() => navigateTo("New Review")}>
              New review
            </button>
          )}
        </div>

        {page === "Dashboard" && (
          <section className="reviews-section" aria-label="Recent reviews">
            {projectsError && <p className="error-message" role="alert">{projectsError}</p>}
            <div className="section-heading">
              <h2 className="section-title">Recent reviews</h2>
              <button className="btn ghost view-all-button" onClick={() => navigateTo("Projects")}>
                View all
              </button>
            </div>
            {projectsLoaded ? (
              <ReviewTable reviews={reviews.slice(0, 5)} onOpen={openReview} />
            ) : (
              <p className="small muted" role="status">Loading reviews…</p>
            )}
          </section>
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

                <section className="finding-results" aria-label="Findings">
                  <h3 className="section-title">Findings</h3>
                  {detailJob?.status === "completed" && findingsLoaded ? (
                    orderedFindings.length === 0 ? (
                      <p className="small muted">
                        {incompleteChecks.length > 0
                          ? "No findings were recorded by the checks that completed."
                          : "No findings were recorded by the completed checks."}
                      </p>
                    ) : (
                      <ul className="finding-list">
                        {orderedFindings.map((finding) => {
                          const startSeconds = finding.evidence[0]?.start_seconds ?? 0;
                          return (
                            <li className="finding-item" key={finding.id}>
                              <button
                                type="button"
                                className="finding-jump"
                                aria-label={`Jump to ${startSeconds.toFixed(2)} seconds: ${finding.title}`}
                                onClick={() => seekToFinding(startSeconds)}
                              >
                                <span>{finding.title}</span>
                                <span className={`finding-severity ${finding.severity}`}>
                                  {finding.severity.replaceAll("_", " ")}
                                </span>
                              </button>
                              <p>{finding.description}</p>
                              <p className="suggested-fix">Suggested fix: {finding.suggested_fix}</p>
                              <ul className="evidence-list">
                                {finding.evidence.map((evidence) => (
                                  <li key={evidence.id ?? `${finding.id}-${evidence.start_seconds}`}>
                                    <span className="evidence-time">
                                      {evidence.start_seconds.toFixed(2)}–{evidence.end_seconds.toFixed(2)}s
                                    </span>
                                    <span>{evidence.quote_or_observation}</span>
                                  </li>
                                ))}
                              </ul>
                            </li>
                          );
                        })}
                      </ul>
                    )
                  ) : detailJob?.status === "failed" ? (
                    <p className="small muted">No findings are available because the checks could not finish.</p>
                  ) : detailJob?.status === "cancelled" ? (
                    <p className="small muted">No findings are available because the checks were cancelled.</p>
                  ) : detailError ? (
                    <p className="small muted">Findings could not be loaded. Return to Projects and try again.</p>
                  ) : detailJob?.status === "queued" || detailJob?.status === "running" ? (
                    <p className="small muted">Findings will appear when the checks finish.</p>
                  ) : !selectedReview.latestJobId ? (
                    <p className="small muted">No findings are available because checks have not run.</p>
                  ) : (
                    <p className="small muted">Loading findings…</p>
                  )}
                </section>

                {detailJob?.check_results_json.length ? (
                  <section className="technical-checks" aria-label="Technical check details">
                    <h3 className="section-title">Check details</h3>
                    <ul>
                      {detailJob.check_results_json.map((check) => (
                        <li key={check.check_id} className="technical-check">
                          <div className="check-heading">
                            <strong>{check.check_id.replaceAll("_", " ")}</strong>
                            <span className={`check-state ${check.status}`}>
                              {check.status === "complete" ? "Complete" : "Could not run"}
                            </span>
                          </div>
                          <p>{check.message}</p>
                          {Object.keys(check.measured_values).length > 0 && (
                            <dl className="measured-values">
                              {Object.entries(check.measured_values).map(([name, value]) => (
                                <div key={name}>
                                  <dt>{name.replaceAll("_", " ")}</dt>
                                  <dd>{formatMeasuredValue(value)}</dd>
                                </div>
                              ))}
                            </dl>
                          )}
                        </li>
                      ))}
                    </ul>
                  </section>
                ) : null}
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
