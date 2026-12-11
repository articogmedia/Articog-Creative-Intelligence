"use client";

import { useEffect, useState } from "react";
import Image from "next/image";
import {
  Activity,
  ArrowRight,
  BarChart3,
  ChevronRight,
  Clock3,
  FileVideo,
  FolderOpen,
  Layers,
  Menu,
  Plus,
  ScanEye,
  Settings,
  ShieldCheck,
  Workflow,
  X,
  type LucideIcon,
} from "lucide-react";
import ReviewWizard from "./components/ReviewWizard";
import { getProjects, type ProjectListItem } from "./lib/api";
import { createInitialReviewFormData, type ReviewFormData } from "./reviews/types";

type ReviewStatus = "Fix First" | "Ready for Review" | "In Progress" | "On Hold";
type Page = "Dashboard" | "New Review" | "Projects" | "Reports" | "Settings" | "Review Details";

type Review = {
  id: string;
  name: string;
  type: string;
  createdAt: string;
  status: ReviewStatus;
  references: number;
};

const navigation: { name: Exclude<Page, "Review Details">; icon: LucideIcon }[] = [
  { name: "Dashboard", icon: BarChart3 },
  { name: "New Review", icon: Plus },
  { name: "Projects", icon: FolderOpen },
  { name: "Reports", icon: Layers },
];

const pipeline = [
  {
    number: "01",
    title: "Technical quality",
    description: "File, picture and audio checks.",
    icon: Activity,
  },
  {
    number: "02",
    title: "Visual consistency",
    description: "Characters, products, objects and references.",
    icon: ScanEye,
  },
  {
    number: "03",
    title: "Creative effectiveness",
    description: "Purpose-specific story and performance rubric.",
    icon: Workflow,
  },
];

function StatusBadge({ status }: { status: ReviewStatus }) {
  const statusClass =
    status === "Ready for Review"
      ? "ready"
      : status === "Fix First"
        ? "fix"
        : status === "In Progress"
          ? "in-progress"
          : "on-hold";

  return <span className={`status ${statusClass}`}>{status}</span>;
}

function mapProjectStatus(status: ProjectListItem["latest_job_status"]): ReviewStatus {
  if (status === "queued" || status === "running") return "In Progress";
  if (status === "completed") return "Ready for Review";
  return "On Hold";
}

function MetricCard({
  label,
  value,
  note,
  icon: Icon,
}: {
  label: string;
  value: string;
  note: string;
  icon: LucideIcon;
}) {
  return (
    <article className="card metric-card">
      <div className="metric-heading">
        <span className="small">{label}</span>
        <span className="metric-icon" aria-hidden="true">
          <Icon size={16} />
        </span>
      </div>
      <div className="stat-value">{value}</div>
      <div className="small muted">{note}</div>
    </article>
  );
}

function EmptyState({
  title,
  description,
  action,
}: {
  title: string;
  description: string;
  action?: React.ReactNode;
}) {
  return (
    <div className="empty-state">
      <FolderOpen size={22} aria-hidden="true" />
      <h3>{title}</h3>
      <p className="small muted">{description}</p>
      {action}
    </div>
  );
}

function ReviewTable({
  reviews,
  onOpen,
  onCreate,
}: {
  reviews: Review[];
  onOpen: (reviewId: string) => void;
  onCreate: () => void;
}) {
  if (reviews.length === 0) {
    return (
      <EmptyState
        title="No reviews yet"
        description="Submitted reviews will appear here."
        action={
          <button className="btn ghost" onClick={onCreate}>
            <Plus size={14} /> New review
          </button>
        }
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
            <th>Last activity</th>
            <th>Status</th>
            <th>Score</th>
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
              <td className="muted">—</td>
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
  const [backendError, setBackendError] = useState("");
  const [selectedReviewId, setSelectedReviewId] = useState<string | null>(null);
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);

  useEffect(() => {
    if (!["Dashboard", "Projects", "Reports"].includes(page)) return;
    let active = true;
    getProjects()
      .then((projects) => {
        if (!active) return;
        setReviews(
          projects.map((project) => ({
            id: project.id,
            name: project.name,
            type: project.video_type === "meta_ad" ? "Meta Ad" : "Brand Film",
            createdAt: project.created_at,
            status: mapProjectStatus(project.latest_job_status),
            references: project.reference_count,
          })),
        );
        setBackendError("");
      })
      .catch((error: unknown) => {
        if (active) setBackendError(error instanceof Error ? error.message : "Could not load workspace projects.");
      });
    return () => {
      active = false;
    };
  }, [page]);

  const readyCount = reviews.filter((review) => review.status === "Ready for Review").length;
  const selectedReview = reviews.find((review) => review.id === selectedReviewId);
  const pageTitle: Record<Page, string> = {
    Dashboard: "Your creative quality, at a glance",
    "New Review": "Create a video review",
    Projects: "Your projects",
    Reports: "Review reports",
    Settings: "Workspace settings",
    "Review Details": "Review details",
  };
  function navigateTo(nextPage: Page) {
    setPage(nextPage);
    setMobileMenuOpen(false);
    if (nextPage === "New Review") setStep(1);
  }

  function openReview(reviewId: string) {
    setSelectedReviewId(reviewId);
    navigateTo("Review Details");
  }

  function cancelReviewSetup() {
    setReviewForm(createInitialReviewFormData());
    setStep(1);
    setPage("Dashboard");
    setMobileMenuOpen(false);
  }

  function completeReviewSetup() {
    setReviewForm(createInitialReviewFormData());
    setStep(1);
    setPage("Dashboard");
  }

  const isReportsPage = page === "Reports" || page === "Review Details";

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
        <div className="nav-group">
          <div className="nav-label">Workspace</div>
          {navigation.map(({ name, icon: Icon }) => (
            <button
              key={name}
              className={`nav-item ${page === name || (name === "Reports" && isReportsPage) ? "active" : ""}`}
              aria-current={page === name ? "page" : undefined}
              onClick={() => navigateTo(name)}
            >
              <Icon size={16} aria-hidden="true" />
              {name}
            </button>
          ))}
        </div>
        <div className="nav-group">
          <div className="nav-label">Manage</div>
          <button
            className={`nav-item ${page === "Settings" ? "active" : ""}`}
            aria-current={page === "Settings" ? "page" : undefined}
            onClick={() => navigateTo("Settings")}
          >
            <Settings size={16} aria-hidden="true" />
            Settings
          </button>
        </div>
        <div className="sidebar-bottom">
          <div className="eyebrow">Workspace status</div>
          <div className="sidebar-status">Internal preview</div>
          <div className="small muted">Projects are loaded from the configured private backend.</div>
        </div>
        <div className="small muted sidebar-footnote">
          ARTICOG CREATIVE INTELLIGENCE
          <br />
          Purpose-aware video review
        </div>
      </aside>

      <main className="main">
        <div className="topbar">
          <button
            className="mobile-menu-button"
            aria-label={mobileMenuOpen ? "Close navigation" : "Open navigation"}
            aria-expanded={mobileMenuOpen}
            onClick={() => setMobileMenuOpen((isOpen) => !isOpen)}
          >
            {mobileMenuOpen ? <X size={18} /> : <Menu size={18} />}
          </button>
          <div className="crumb">
            ARTICOG <span className="crumb-divider">/</span> {page}
          </div>
          <div className="topbar-profile">
            <span className="status preview-status">Internal preview</span>
            <div className="avatar" aria-label="Articog workspace profile">
              AC
            </div>
          </div>
        </div>

        <div className="heading-row">
          <div className="heading-copy">
            <div className="eyebrow">Creative intelligence workspace</div>
            <h1 className="h1">{pageTitle[page]}</h1>
            <p className="sub">
              Purpose-aware video evaluation, creative feedback and production quality assurance.
            </p>
          </div>
          {page !== "New Review" && (
            <button className="btn heading-action" onClick={() => navigateTo("New Review")}>
              <Plus size={15} aria-hidden="true" /> New video review
            </button>
          )}
        </div>

        {page === "Dashboard" && (
          <>
            <div className="grid stats">
              <MetricCard
                label="Total reviews"
                value={String(reviews.length)}
                note="Projects in this workspace"
                icon={FileVideo}
              />
              <MetricCard
                label="Ready for review"
                value={String(readyCount)}
                note="Awaiting human sign-off"
                icon={ShieldCheck}
              />
              <MetricCard
                label="Issues identified"
                value="—"
                note="Available after processing is connected"
                icon={ScanEye}
              />
              <MetricCard
                label="Average review time"
                value="—"
                note="Available after processing is connected"
                icon={Clock3}
              />
            </div>

            {backendError && <p className="local-processing-note" role="alert">{backendError}</p>}
            <section className="action-card">
              <div>
                <div className="eyebrow">Start a new quality review</div>
                <h2>Make every frame accountable.</h2>
                <p className="small muted">
                  Configure a review and upload approved assets privately. Analysis is not connected yet.
                </p>
              </div>
              <button className="btn" onClick={() => navigateTo("New Review")}>
                Start a review <ArrowRight size={15} aria-hidden="true" />
              </button>
            </section>

            <div className="grid split">
              <section className="card">
                <div className="section-heading">
                  <div>
                    <h2 className="section-title">Recent reviews</h2>
                    <p className="small muted section-caption">Latest activity in your workspace</p>
                  </div>
                  <button className="btn ghost view-all-button" onClick={() => navigateTo("Reports")}>
                    View all <ChevronRight size={14} aria-hidden="true" />
                  </button>
                </div>
                <ReviewTable
                  reviews={reviews.slice(0, 5)}
                  onOpen={openReview}
                  onCreate={() => navigateTo("New Review")}
                />
              </section>

              <section className="card pipeline-card">
                <h2 className="section-title">Review pipeline</h2>
                <p className="small muted pipeline-intro">One workflow. Three coordinated review groups.</p>
                <ol className="pipeline-list">
                  {pipeline.map(({ number, title, description, icon: Icon }) => (
                    <li className="pipeline-stage" key={number}>
                      <span className="pipeline-number">{number}</span>
                      <div className="pipeline-copy">
                        <div className="pipeline-title">
                          <Icon size={14} aria-hidden="true" />
                          {title}
                        </div>
                        <p className="small muted">{description}</p>
                      </div>
                    </li>
                  ))}
                </ol>
              </section>
            </div>
          </>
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

        {page === "Reports" && (
          <section className="card reports-card">
            {backendError && <p className="local-processing-note" role="alert">{backendError}</p>}
            <div className="section-heading">
              <div>
                <h2 className="section-title">All reviews</h2>
                <p className="small muted section-caption">
                  Workspace reviews. Scores are only available after processing is connected.
                </p>
              </div>
            </div>
            <ReviewTable reviews={reviews} onOpen={openReview} onCreate={() => navigateTo("New Review")} />
          </section>
        )}

        {page === "Review Details" && (
          <section className="card detail-card">
            {selectedReview ? (
              <>
                <div className="detail-heading">
                  <div>
                    <div className="eyebrow">Workspace project</div>
                    <h2 className="section-title detail-title">{selectedReview.name}</h2>
                    <p className="small muted">
                      {selectedReview.type} · Created{" "}
                      {new Date(selectedReview.createdAt).toLocaleString(undefined, {
                        dateStyle: "medium",
                        timeStyle: "short",
                      })}
                    </p>
                  </div>
                  <StatusBadge status={selectedReview.status} />
                </div>
                <div className="detail-grid">
                  <div className="detail-item">
                    <span className="eyebrow">Project</span>
                    <span className="small">{selectedReview.name}</span>
                  </div>
                  <div className="detail-item">
                    <span className="eyebrow">References</span>
                    <span className="small">{selectedReview.references}</span>
                  </div>
                  <div className="detail-item">
                    <span className="eyebrow">Score</span>
                    <span className="small muted">Not available</span>
                  </div>
                </div>
                <div className="detail-notice">
                  {selectedReview.status === "In Progress"
                    ? "The review job is queued or running. Findings are not available until processing completes."
                    : selectedReview.status === "Ready for Review"
                      ? "The job is complete. Human reviewers remain responsible for every decision."
                      : "No active review job is available. Check the API job status before expecting findings."}
                </div>
              </>
            ) : (
              <EmptyState
                title="This review is no longer available"
                description="This project is not available in the loaded workspace list."
                action={
                  <button className="btn ghost" onClick={() => navigateTo("Reports")}>
                    View all reviews <ArrowRight size={14} aria-hidden="true" />
                  </button>
                }
              />
            )}
            <div className="detail-actions">
              <button className="btn ghost" onClick={() => navigateTo("Reports")}>
                Back to all reviews
              </button>
              <button className="btn" onClick={() => navigateTo("New Review")}>
                New review <Plus size={14} aria-hidden="true" />
              </button>
            </div>
          </section>
        )}

        {page === "Projects" && (
          <section className="card projects-card">
            {backendError && <p className="local-processing-note" role="alert">{backendError}</p>}
            <h2 className="section-title">Workspace projects</h2>
            <p className="small muted section-caption">Projects and submission status from the connected API.</p>
            <ReviewTable reviews={reviews} onOpen={openReview} onCreate={() => navigateTo("New Review")} />
          </section>
        )}

        {page === "Settings" && (
          <section className="card settings-card">
            <h2 className="section-title">Workspace settings</h2>
            <p className="small muted">Interface and workspace details for this preview.</p>
            <div className="grid settings-grid">
              {[
                ["Typography", "Sora"],
                ["Base palette", "Black / White / Neutral"],
                ["Corner system", "8–28 px"],
                ["Layout", "Responsive workspace"],
              ].map(([label, value]) => (
                <div className="setting-item" key={label}>
                  <div className="eyebrow">{label}</div>
                  <div className="setting-value">{value}</div>
                </div>
              ))}
            </div>
          </section>
        )}

        <footer className="footer-note">
          ARTICOG CREATIVE INTELLIGENCE · INTERNAL PRODUCT STARTER · HUMAN REVIEW REMAINS THE FINAL AUTHORITY
        </footer>
      </main>
    </div>
  );
}
