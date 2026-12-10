"use client";

import { useMemo, useState } from "react";
import Image from "next/image";
import {
  Activity,
  ArrowRight,
  BarChart3,
  Check,
  ChevronRight,
  Clapperboard,
  Clock3,
  FileVideo,
  Film,
  FolderOpen,
  Layers,
  Menu,
  Plus,
  ScanEye,
  Settings,
  ShieldCheck,
  Upload,
  Workflow,
  X,
  type LucideIcon,
} from "lucide-react";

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
        description="Create a review to see its status and activity here."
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
  const [kind, setKind] = useState("Meta Ad");
  const [objective, setObjective] = useState("Leads");
  const [audience, setAudience] = useState("");
  const [country, setCountry] = useState("India");
  const [language, setLanguage] = useState("English");
  const [platform, setPlatform] = useState("Instagram Reels");
  const [file, setFile] = useState<File | null>(null);
  const [refs, setRefs] = useState<File[]>([]);
  const [reviews, setReviews] = useState<Review[]>([]);
  const [selectedReviewId, setSelectedReviewId] = useState<string | null>(null);
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);

  const readyCount = useMemo(
    () => reviews.filter((review) => review.status === "Ready for Review").length,
    [reviews],
  );
  const selectedReview = reviews.find((review) => review.id === selectedReviewId);
  const pageTitle: Record<Page, string> = {
    Dashboard: "Your creative quality, at a glance",
    "New Review": "Create a video review",
    Projects: "Your projects",
    Reports: "Review reports",
    Settings: "Workspace settings",
    "Review Details": "Review details",
  };
  const canContinue =
    step === 1 ? Boolean(kind) : step === 2 ? Boolean(objective && country && language && platform) : Boolean(file);

  function navigateTo(nextPage: Page) {
    setPage(nextPage);
    setMobileMenuOpen(false);
    if (nextPage === "New Review") setStep(1);
  }

  function openReview(reviewId: string) {
    setSelectedReviewId(reviewId);
    navigateTo("Review Details");
  }

  function createReview() {
    if (!file) return;

    const review: Review = {
      id: crypto.randomUUID(),
      name: file.name,
      type: kind,
      createdAt: new Date().toISOString(),
      status: "On Hold",
      references: refs.length,
    };

    setReviews((currentReviews) => [review, ...currentReviews]);
    setSelectedReviewId(review.id);
    navigateTo("Review Details");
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
          <div className="small muted">Reviews are stored in this session only.</div>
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
                note="Created in this session"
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

            <section className="action-card">
              <div>
                <div className="eyebrow">Start a new quality review</div>
                <h2>Make every frame accountable.</h2>
                <p className="small muted">
                  Upload a video, add approved references and review evidence-led findings.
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
          <>
            <div className="stepper" aria-label={`Review setup step ${step} of 4`}>
              {["Video type", "Objective & context", "Video & references", "Review setup"].map((label, index) => (
                <span
                  key={label}
                  className={`step ${step === index + 1 ? "current" : step > index + 1 ? "done" : ""}`}
                  aria-current={step === index + 1 ? "step" : undefined}
                >
                  {String(index + 1).padStart(2, "0")} · {label}
                </span>
              ))}
            </div>
            <section className="card wizard-card">
              {step === 1 && (
                <>
                  <h2 className="section-title">What are you reviewing?</h2>
                  <p className="small muted">
                    Choose the creative format. The review criteria will adapt to this purpose.
                  </p>
                  <div className="grid type-grid wizard-options">
                    {[
                      {
                        name: "Meta Ad",
                        description: "Performance-led creative for leads, sales, bookings or installs.",
                        icon: Clapperboard,
                      },
                      {
                        name: "Brand Film",
                        description: "Emotion, storytelling, brand fit and long-term memorability.",
                        icon: Film,
                      },
                    ].map(({ name, description, icon: Icon }) => (
                      <button
                        key={name}
                        className={`type-card ${kind === name ? "selected" : ""}`}
                        aria-pressed={kind === name}
                        onClick={() => setKind(name)}
                      >
                        <Icon size={22} aria-hidden="true" />
                        <h3>{name}</h3>
                        <p>{description}</p>
                        {kind === name && (
                          <div className="small selected-label">
                            <Check size={13} aria-hidden="true" /> Selected
                          </div>
                        )}
                      </button>
                    ))}
                  </div>
                </>
              )}

              {step === 2 && (
                <>
                  <h2 className="section-title">Define the review context</h2>
                  <p className="small muted">These details determine which rubric and delivery checks apply.</p>
                  <div className="form-grid wizard-options">
                    <div className="field">
                      <label htmlFor="objective">Campaign objective</label>
                      <select id="objective" className="select" value={objective} onChange={(event) => setObjective(event.target.value)}>
                        {["Leads", "Sales", "Awareness", "Retargeting", "App install", "Brand building"].map((value) => (
                          <option key={value}>{value}</option>
                        ))}
                      </select>
                    </div>
                    <div className="field">
                      <label htmlFor="audience">Target audience</label>
                      <input
                        id="audience"
                        className="input"
                        placeholder="e.g. First-time home buyers"
                        value={audience}
                        onChange={(event) => setAudience(event.target.value)}
                      />
                    </div>
                    <div className="field">
                      <label htmlFor="country">Country / territory</label>
                      <select id="country" className="select" value={country} onChange={(event) => setCountry(event.target.value)}>
                        {["India", "United States", "United Kingdom", "Other"].map((value) => (
                          <option key={value}>{value}</option>
                        ))}
                      </select>
                    </div>
                    <div className="field">
                      <label htmlFor="language">Language</label>
                      <select id="language" className="select" value={language} onChange={(event) => setLanguage(event.target.value)}>
                        {["English", "Hindi", "Telugu", "Hinglish", "Other"].map((value) => (
                          <option key={value}>{value}</option>
                        ))}
                      </select>
                    </div>
                    <div className="field">
                      <label htmlFor="platform">Platform / placement</label>
                      <select id="platform" className="select" value={platform} onChange={(event) => setPlatform(event.target.value)}>
                        {["Instagram Reels", "Instagram Feed", "Facebook Feed", "YouTube", "Website", "Other"].map((value) => (
                          <option key={value}>{value}</option>
                        ))}
                      </select>
                    </div>
                    <div className="field">
                      <label htmlFor="production-stage">Production stage</label>
                      <select id="production-stage" className="select" defaultValue="Final cut">
                        <option>Final cut</option>
                        <option>Rough cut</option>
                        <option>In production</option>
                      </select>
                    </div>
                  </div>
                </>
              )}

              {step === 3 && (
                <>
                  <h2 className="section-title">Upload your video and approved references</h2>
                  <p className="small muted">
                    Use assets you have permission to process. References help reviewers verify what was approved.
                  </p>
                  <div className="dropzone wizard-options">
                    <Upload size={25} aria-hidden="true" />
                    <div className="dropzone-title">Choose your primary video</div>
                    <p className="small muted">MP4, MOV or WebM · local preview only in this starter</p>
                    <label className="file-picker">
                      <span className="sr-only">Choose a video file</span>
                      <input
                        type="file"
                        accept="video/mp4,video/quicktime,video/webm"
                        onChange={(event) => setFile(event.target.files?.[0] ?? null)}
                      />
                    </label>
                    {file && <div className="small selected-file">{file.name} · {(file.size / 1024 / 1024).toFixed(1)} MB</div>}
                  </div>
                  <div className="field reference-field">
                    <label htmlFor="references">Approved script, character, product and location references (optional)</label>
                    <input
                      id="references"
                      className="input"
                      type="file"
                      multiple
                      accept="image/*,.pdf,.doc,.docx,.txt"
                      onChange={(event) => setRefs(Array.from(event.target.files ?? []))}
                    />
                    <div className="small muted">
                      {refs.length ? `${refs.length} reference file(s) selected` : "No reference files selected"}
                    </div>
                  </div>
                </>
              )}

              {step === 4 && (
                <>
                  <h2 className="section-title">Review setup</h2>
                  <p className="small muted">Confirm the review brief before creating a local review entry.</p>
                  <dl className="review-summary wizard-options">
                    {[
                      ["Video type", kind],
                      ["Objective", objective],
                      ["Audience", audience || "Not specified"],
                      ["Territory / language", `${country} · ${language}`],
                      ["Platform", platform],
                      ["Primary video", file?.name || "No video selected"],
                      ["References", `${refs.length} file(s)`],
                    ].map(([label, value]) => (
                      <div className="summary-row" key={label}>
                        <dt className="small muted">{label}</dt>
                        <dd className="small">{value}</dd>
                      </div>
                    ))}
                  </dl>
                  <p className="local-processing-note">
                    Video processing and persistence are not connected. Creating this entry stores review metadata in
                    this browser session only; the video is not uploaded or analyzed.
                  </p>
                </>
              )}

              <div className="wizard-actions">
                <button className="btn ghost" disabled={step === 1} onClick={() => setStep((current) => current - 1)}>
                  Back
                </button>
                {step < 4 ? (
                  <button className="btn" disabled={!canContinue} onClick={() => setStep((current) => current + 1)}>
                    Continue <ArrowRight size={14} aria-hidden="true" />
                  </button>
                ) : (
                  <button className="btn" disabled={!file} onClick={createReview}>
                    Create local review <ArrowRight size={14} aria-hidden="true" />
                  </button>
                )}
              </div>
            </section>
          </>
        )}

        {page === "Reports" && (
          <section className="card reports-card">
            <div className="section-heading">
              <div>
                <h2 className="section-title">All reviews</h2>
                <p className="small muted section-caption">
                  Reviews created in this browser session. Scores are only available after processing is connected.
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
                    <div className="eyebrow">Session-only review</div>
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
                    <span className="eyebrow">Video file</span>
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
                  This review is on hold. The video was not uploaded or processed, and no findings have been generated.
                  Connect the processing service to continue.
                </div>
              </>
            ) : (
              <EmptyState
                title="This review is no longer available"
                description="Review entries are kept only for the current browser session."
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
            <EmptyState
              title="Your project workspace is ready"
              description="Project organization will be available when persistent storage is connected."
              action={
                <button className="btn ghost" onClick={() => navigateTo("New Review")}>
                  Create a review <ArrowRight size={14} aria-hidden="true" />
                </button>
              }
            />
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
