"use client";

import { useRef, useState, type ChangeEvent } from "react";
import {
  ArrowRight,
  Check,
  Clapperboard,
  FileText,
  Film,
  Image as ImageIcon,
  Trash2,
  Upload,
  X,
  type LucideIcon,
} from "lucide-react";
import {
  getProject,
  retryReviewJob,
  submitReview,
  ReviewSubmissionError,
  type SubmissionProgress,
  type SubmissionResult,
} from "../lib/api";
import {
  ASSET_CATEGORIES,
  hasReviewFormContent,
  type AssetCategory,
  type ReviewAsset,
  type ReviewFormData,
  type VideoType,
} from "../reviews/types";

type ReviewWizardProps = {
  step: number;
  data: ReviewFormData;
  onStepChange: (step: number) => void;
  onDataChange: (data: ReviewFormData) => void;
  onCancel: () => void;
  onComplete: () => void;
};

const STEPS = ["Video type", "Objective & context", "Video & references", "Review summary"];

const VIDEO_TYPE_OPTIONS: {
  name: VideoType;
  description: string;
  purpose: string;
  icon: LucideIcon;
  criteria: string[];
}[] = [
  {
    name: "Meta Ad",
    description: "Performance-led creative for paid social campaigns across Meta placements.",
    purpose: "Designed to earn attention and move a defined audience toward an action.",
    icon: Clapperboard,
    criteria: [
      "Opening hook and attention retention",
      "Product or offer clarity",
      "Audience relevance and message fit",
      "Call-to-action clarity and placement readiness",
    ],
  },
  {
    name: "Brand Film",
    description: "Story-led films that build brand meaning, trust and long-term recall.",
    purpose: "Designed to express a brand point of view and create a memorable emotional connection.",
    icon: Film,
    criteria: [
      "Narrative coherence and emotional progression",
      "Brand voice and identity alignment",
      "Authenticity and audience resonance",
      "Distinctiveness and memorability",
    ],
  },
];

const OBJECTIVES: Record<VideoType, string[]> = {
  "Meta Ad": ["Lead generation", "Sales or conversions", "Awareness", "Traffic", "App installs", "Retargeting"],
  "Brand Film": [
    "Brand awareness",
    "Brand affinity",
    "Product or service launch",
    "Employer brand",
    "Internal communication",
    "Other",
  ],
};

const ACCEPTED_TYPES: Record<AssetCategory, string> = {
  "Main video": ".mp4,.mov,.webm,.m4v",
  "Approved script": ".pdf,.doc,.docx,.txt",
  "Product reference images": ".jpg,.jpeg,.png,.webp,.pdf",
  "Character reference sheets": ".jpg,.jpeg,.png,.webp,.pdf",
  "Location reference sheets": ".jpg,.jpeg,.png,.webp,.pdf",
  "Brand guidelines": ".pdf,.doc,.docx,.txt,.jpg,.jpeg,.png,.webp",
  "Other supporting materials": ".pdf,.doc,.docx,.txt,.jpg,.jpeg,.png,.webp,.mp4,.mov,.webm",
};

const VIDEO_EXTENSIONS = [".mp4", ".mov", ".webm", ".m4v"];
const IMAGE_EXTENSIONS = [".jpg", ".jpeg", ".png", ".webp"];
const DOCUMENT_EXTENSIONS = [".pdf", ".doc", ".docx", ".txt"];
const VIDEO_LIMIT_BYTES = 2 * 1024 * 1024 * 1024;
const REFERENCE_LIMIT_BYTES = 25 * 1024 * 1024;

function extensionOf(file: File): string {
  return file.name.slice(file.name.lastIndexOf(".")).toLowerCase();
}

function isAllowedFile(category: AssetCategory, file: File): boolean {
  const extension = extensionOf(file);

  if (category === "Main video") {
    return VIDEO_EXTENSIONS.includes(extension) && (!file.type || file.type.startsWith("video/"));
  }
  if (category === "Approved script") return DOCUMENT_EXTENSIONS.includes(extension);
  if (
    category === "Product reference images" ||
    category === "Character reference sheets" ||
    category === "Location reference sheets"
  ) {
    return IMAGE_EXTENSIONS.includes(extension) || extension === ".pdf";
  }
  if (category === "Brand guidelines") {
    return DOCUMENT_EXTENSIONS.includes(extension) || IMAGE_EXTENSIONS.includes(extension);
  }
  return (
    DOCUMENT_EXTENSIONS.includes(extension) ||
    IMAGE_EXTENSIONS.includes(extension) ||
    VIDEO_EXTENSIONS.includes(extension)
  );
}

function formatFileSize(size: number): string {
  if (size < 1024 * 1024) return `${Math.max(1, Math.round(size / 1024))} KB`;
  return `${(size / (1024 * 1024)).toFixed(1)} MB`;
}

function getFileError(category: AssetCategory, file: File): string | null {
  if (!isAllowedFile(category, file)) {
    return `${file.name}: file type is not supported for ${category.toLowerCase()}.`;
  }
  const limit = category === "Main video" ? VIDEO_LIMIT_BYTES : REFERENCE_LIMIT_BYTES;
  if (file.size > limit) {
    const sizeLimit = category === "Main video" ? "2 GB" : "25 MB";
    return `${file.name}: file exceeds the ${sizeLimit} size limit.`;
  }
  if (file.size === 0) return `${file.name}: empty files cannot be added.`;
  return null;
}

function missingRequiredFields(data: ReviewFormData): string[] {
  const missing: string[] = [];
  if (!data.videoType) missing.push("Video type");
  if (!data.projectName.trim()) missing.push("Review/project name");
  if (!data.objective.trim()) missing.push("Campaign or video objective");
  if (!data.audience.trim()) missing.push("Intended audience");
  if (!data.platform.trim()) missing.push("Platform and placement");
  if (!data.country.trim()) missing.push("Country/territory");
  if (!data.language.trim()) missing.push("Language");
  if (!data.productionStage) missing.push("Production stage");
  if (!data.assets["Main video"].length) missing.push("Main video");
  return missing;
}

function UploadSection({
  category,
  assets,
  error,
  onFilesChange,
  onRemove,
}: {
  category: AssetCategory;
  assets: ReviewAsset[];
  error: string | null;
  onFilesChange: (event: ChangeEvent<HTMLInputElement>) => void;
  onRemove: (id: string) => void;
}) {
  const required = category === "Main video";
  const helper =
    category === "Main video"
      ? "MP4, MOV, WebM or M4V · up to 2 GB · one video"
      : `${ACCEPTED_TYPES[category].replaceAll(",", ", ")} · up to 25 MB per file`;
  const Icon = required ? Film : category.includes("image") || category.includes("sheets") ? ImageIcon : FileText;

  return (
    <section className={`upload-section ${required ? "required-upload" : ""}`}>
      <div className="upload-section-heading">
        <span className="upload-category-icon" aria-hidden="true">
          <Icon size={16} />
        </span>
        <div>
          <h3>{category}{required && <span className="required-mark"> *</span>}</h3>
          <p>{helper}</p>
        </div>
      </div>
      <label className="upload-select">
        <Upload size={15} aria-hidden="true" />
        <span>{required && assets.length ? "Replace video" : "Choose file"}{!required && "s"}</span>
        <input
          aria-label={`Add ${category.toLowerCase()}`}
          type="file"
          accept={ACCEPTED_TYPES[category]}
          multiple={!required}
          onChange={onFilesChange}
        />
      </label>
      {error && <p className="upload-error" role="alert">{error}</p>}
      {assets.length > 0 && (
        <ul className="asset-list">
          {assets.map(({ id, file }) => (
            <li className="asset-item" key={id}>
              <span className="asset-name">{file.name}</span>
              <span className="asset-size">{formatFileSize(file.size)}</span>
              <div className="asset-upload-progress">
                <div className="asset-progress-label">
                  <span>Upload progress</span>
                  <strong>Not started</strong>
                </div>
                <div
                  className="asset-progress-track"
                  role="progressbar"
                  aria-label={`Upload progress for ${file.name}`}
                  aria-valuemin={0}
                  aria-valuemax={100}
                  aria-valuenow={0}
                  aria-valuetext="Not started; upload begins after setup confirmation"
                >
                  <span />
                </div>
                <span className="asset-local-status">Waiting for confirmation · not uploaded</span>
              </div>
              <button
                type="button"
                className="asset-remove"
                aria-label={`Remove ${file.name}`}
                onClick={() => onRemove(id)}
              >
                <Trash2 size={14} aria-hidden="true" />
              </button>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

export default function ReviewWizard({
  step,
  data,
  onStepChange,
  onDataChange,
  onCancel,
  onComplete,
}: ReviewWizardProps) {
  const [validationMessage, setValidationMessage] = useState("");
  const [assetErrors, setAssetErrors] = useState<Partial<Record<AssetCategory, string>>>({});
  const [confirmed, setConfirmed] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [submissionError, setSubmissionError] = useState("");
  const [submissionProgress, setSubmissionProgress] = useState<SubmissionProgress | null>(null);
  const [submissionResult, setSubmissionResult] = useState<SubmissionResult | null>(null);
  const [partialSubmission, setPartialSubmission] = useState<ReviewSubmissionError | null>(null);
  const idempotencyKeys = useRef({
    project: "",
    job: "",
    assets: new Map<string, string>(),
  });

  function updateField<K extends keyof ReviewFormData>(field: K, value: ReviewFormData[K]) {
    onDataChange({ ...data, [field]: value });
  }

  function handleFiles(category: AssetCategory, event: ChangeEvent<HTMLInputElement>) {
    const selected = Array.from(event.target.files ?? []);
    event.target.value = "";
    if (!selected.length) return;

    const errors = selected.map((file) => getFileError(category, file)).filter(Boolean) as string[];
    const valid = selected.filter((file) => !getFileError(category, file));
    const existing = data.assets[category];
    const nextAssets =
      category === "Main video"
        ? valid.slice(-1).map((file) => ({ id: crypto.randomUUID(), file }))
        : [...existing, ...valid.map((file) => ({ id: crypto.randomUUID(), file }))];

    onDataChange({
      ...data,
      assets: {
        ...data.assets,
        [category]: nextAssets,
      },
    });
    setAssetErrors({
      ...assetErrors,
      [category]: errors.length ? errors.join(" ") : undefined,
    });
  }

  function removeAsset(category: AssetCategory, id: string) {
    onDataChange({
      ...data,
      assets: {
        ...data.assets,
        [category]: data.assets[category].filter((asset) => asset.id !== id),
      },
    });
  }

  function continueStep() {
    const missing = missingRequiredFields(data);
    if (step === 1 && !data.videoType) {
      setValidationMessage("Choose a video type to continue.");
      return;
    }
    if (step === 2) {
      const missingContext = missing.filter((field) => field !== "Video type" && field !== "Main video");
      if (missingContext.length) {
        setValidationMessage(`Complete the required fields: ${missingContext.join(", ")}.`);
        return;
      }
    }
    if (step === 3 && !data.assets["Main video"].length) {
      setValidationMessage("Add a main video to continue.");
      return;
    }
    setValidationMessage("");
    onStepChange(Math.min(4, step + 1));
  }

  function cancelFlow() {
    if (
      (!hasReviewFormContent(data) && !submissionError) ||
      window.confirm(
        submissionError
          ? "Cancel this setup? Form data will be cleared. Any project or files already accepted by the API will remain in the workspace."
          : "Cancel this review setup? Your entered information and selected files will be cleared.",
      )
    ) {
      onCancel();
    }
  }

  async function confirmSetup() {
    if (!idempotencyKeys.current.project) idempotencyKeys.current.project = crypto.randomUUID();
    if (!idempotencyKeys.current.job) idempotencyKeys.current.job = crypto.randomUUID();
    setSubmitting(true);
    setSubmissionError("");
    try {
      const result = await submitReview(
        data,
        {
          project: idempotencyKeys.current.project,
          job: idempotencyKeys.current.job,
          asset: (assetId) => {
            const existingKey = idempotencyKeys.current.assets.get(assetId);
            if (existingKey) return existingKey;
            const newKey = crypto.randomUUID();
            idempotencyKeys.current.assets.set(assetId, newKey);
            return newKey;
          },
        },
        setSubmissionProgress,
      );
      setSubmissionResult(result);
      setPartialSubmission(null);
      setConfirmed(true);
    } catch (error) {
      setSubmissionError(error instanceof Error ? error.message : "Review submission failed.");
      if (error instanceof ReviewSubmissionError) setPartialSubmission(error);
    } finally {
      setSubmitting(false);
    }
  }

  async function retryJob() {
    if (!partialSubmission?.jobId) return;
    setSubmitting(true);
    setSubmissionError("");
    try {
      const [project, job] = await Promise.all([
        getProject(partialSubmission.projectId),
        retryReviewJob(partialSubmission.jobId),
      ]);
      setSubmissionResult({ project, job });
      setPartialSubmission(null);
      setConfirmed(true);
    } catch (error) {
      setSubmissionError(error instanceof Error ? error.message : "Review job retry failed.");
    } finally {
      setSubmitting(false);
    }
  }

  const missingFields = missingRequiredFields(data);

  return (
    <>
      <div className="stepper" aria-label={`Review setup step ${step} of 4`}>
        {STEPS.map((label, index) => (
          <span
            key={label}
            className={`step ${step === index + 1 ? "current" : step > index + 1 ? "done" : ""}`}
            aria-current={step === index + 1 ? "step" : undefined}
          >
            {String(index + 1).padStart(2, "0")} · {label}
          </span>
        ))}
      </div>
      <section className="card wizard-card" aria-labelledby="wizard-title">
        {step === 1 && (
          <>
            <h2 className="section-title" id="wizard-title">Select a video type</h2>
            <p className="small muted">
              Choose the creative format. Each format has its own purpose and review criteria.
            </p>
            <div className="grid type-grid wizard-options">
              {VIDEO_TYPE_OPTIONS.map(({ name, description, purpose, icon: Icon, criteria }) => (
                <button
                  type="button"
                  key={name}
                  className={`type-card ${data.videoType === name ? "selected" : ""}`}
                  aria-pressed={data.videoType === name}
                  onClick={() => {
                    onDataChange({
                      ...data,
                      videoType: name,
                      objective: OBJECTIVES[name].includes(data.objective) ? data.objective : "",
                    });
                    setValidationMessage("");
                  }}
                >
                  <Icon size={22} aria-hidden="true" />
                  <h3>{name}</h3>
                  <p>{description}</p>
                  <p className="type-purpose">{purpose}</p>
                  <ul className="criteria-list">
                    {criteria.map((criterion) => <li key={criterion}>{criterion}</li>)}
                  </ul>
                  {data.videoType === name && (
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
            <h2 className="section-title" id="wizard-title">Configure objective and context</h2>
            <p className="small muted">Required details shape the review brief. The creative brief is optional.</p>
            <div className="form-grid wizard-options">
              <div className="field">
                <label htmlFor="project-name">Review/project name <span className="required-mark">*</span></label>
                <input id="project-name" className="input" value={data.projectName} maxLength={120}
                  placeholder="e.g. Summer launch — 15s cut"
                  onChange={(event) => updateField("projectName", event.target.value)} />
              </div>
              <div className="field">
                <label htmlFor="objective">Campaign or video objective <span className="required-mark">*</span></label>
                <select id="objective" className="select" value={data.objective}
                  onChange={(event) => updateField("objective", event.target.value)}>
                  <option value="">Select an objective</option>
                  {(data.videoType ? OBJECTIVES[data.videoType] : []).map((objective) => (
                    <option key={objective} value={objective}>{objective}</option>
                  ))}
                </select>
              </div>
              <div className="field">
                <label htmlFor="audience">Intended audience <span className="required-mark">*</span></label>
                <input id="audience" className="input" value={data.audience} maxLength={240}
                  placeholder="Who is this video intended to reach?"
                  onChange={(event) => updateField("audience", event.target.value)} />
              </div>
              <div className="field">
                <label htmlFor="platform">Platform and placement <span className="required-mark">*</span></label>
                <input id="platform" className="input" value={data.platform} maxLength={120}
                  placeholder="e.g. Instagram Reels, 9:16"
                  onChange={(event) => updateField("platform", event.target.value)} />
              </div>
              <div className="field">
                <label htmlFor="country">Country / territory <span className="required-mark">*</span></label>
                <input id="country" className="input" value={data.country} maxLength={100}
                  placeholder="e.g. India"
                  onChange={(event) => updateField("country", event.target.value)} />
              </div>
              <div className="field">
                <label htmlFor="language">Language <span className="required-mark">*</span></label>
                <input id="language" className="input" value={data.language} maxLength={100}
                  placeholder="e.g. English"
                  onChange={(event) => updateField("language", event.target.value)} />
              </div>
              <div className="field">
                <label htmlFor="production-stage">Production stage <span className="required-mark">*</span></label>
                <select id="production-stage" className="select" value={data.productionStage}
                  onChange={(event) => updateField("productionStage", event.target.value)}>
                  <option value="">Select a production stage</option>
                  <option value="Concept">Concept</option>
                  <option value="In production">In production</option>
                  <option value="Rough cut">Rough cut</option>
                  <option value="Fine cut">Fine cut</option>
                  <option value="Final cut">Final cut</option>
                </select>
              </div>
              <div className="field field-full">
                <label htmlFor="creative-brief">Creative brief <span className="muted">(optional)</span></label>
                <textarea id="creative-brief" className="input textarea" value={data.creativeBrief}
                  maxLength={3000} rows={4} placeholder="Add any context, constraints or success measures for reviewers."
                  onChange={(event) => updateField("creativeBrief", event.target.value)} />
                <span className="small muted character-count">{data.creativeBrief.length}/3000</span>
              </div>
            </div>
          </>
        )}

        {step === 3 && (
          <>
            <h2 className="section-title" id="wizard-title">Add video and references</h2>
            <p className="small muted">
              Select the main video and any approved references. Files upload to private storage only after confirmation.
            </p>
            <div className="upload-grid wizard-options">
              {ASSET_CATEGORIES.map((category) => (
                <UploadSection
                  key={category}
                  category={category}
                  assets={data.assets[category]}
                  error={assetErrors[category] ?? null}
                  onFilesChange={(event) => handleFiles(category, event)}
                  onRemove={(id) => removeAsset(category, id)}
                />
              ))}
            </div>
            <p className="local-processing-note upload-disclaimer">
              Files are validated locally and uploaded only after confirmation. Video analysis and findings are not available until a processing worker is connected.
            </p>
          </>
        )}

        {step === 4 && (
          <>
            <h2 className="section-title" id="wizard-title">Review your setup</h2>
            <p className="small muted">Check the details and assets before confirming this setup.</p>
            {missingFields.length > 0 && (
              <div className="missing-fields" role="status">
                <strong>Missing required information</strong>
                <ul>{missingFields.map((field) => <li key={field}>{field}</li>)}</ul>
              </div>
            )}
            <dl className="review-summary wizard-options">
              {[
                ["Video type", data.videoType || "Not selected"],
                ["Review/project name", data.projectName || "Not provided"],
                ["Objective", data.objective || "Not provided"],
                ["Intended audience", data.audience || "Not provided"],
                ["Platform and placement", data.platform || "Not provided"],
                ["Country / territory", data.country || "Not provided"],
                ["Language", data.language || "Not provided"],
                ["Production stage", data.productionStage || "Not provided"],
                ["Creative brief", data.creativeBrief || "Not provided"],
              ].map(([label, value]) => (
                <div className="summary-row" key={label}>
                  <dt className="small muted">{label}</dt>
                  <dd className="small">{value}</dd>
                </div>
              ))}
            </dl>
            <div className="summary-assets">
              <h3>Selected assets</h3>
              {ASSET_CATEGORIES.map((category) => {
                const assets = data.assets[category];
                return (
                  <div className="summary-row" key={category}>
                    <dt className="small muted">{category}</dt>
                    <dd className="small">
                      {assets.length ? assets.map(({ file }) => file.name).join(", ") : "None"}
                    </dd>
                  </div>
                );
              })}
            </div>
            <div className="cost-estimate">
              <span>Processing-cost estimate</span>
              <strong>Unavailable</strong>
              <p>Cost estimates will be available when processing is connected.</p>
            </div>
            <p className="local-processing-note">
              Confirmation creates the project, uploads its assets and requests a review job. Results are not available unless the processing queue and review worker are configured.
            </p>
            {submitting && submissionProgress && (
              <div className="submission-progress" role="status" aria-live="polite">
                <div className="asset-progress-label">
                  <span>Uploading {submissionProgress.filename}</span>
                  <strong>{submissionProgress.percent}%</strong>
                </div>
                <progress
                  className="submission-progress-bar"
                  max={100}
                  value={submissionProgress.percent}
                  aria-label={`Uploading ${submissionProgress.filename}`}
                />
                <span className="small muted">
                  {submissionProgress.uploadedCount} of {submissionProgress.totalCount} files completed
                </span>
              </div>
            )}
            {submissionError && <p className="wizard-validation" role="alert">{submissionError}</p>}
            {partialSubmission && (
              <div className="detail-notice">
                Project {partialSubmission.projectId} and uploaded assets may already be stored. No review result exists.
                {partialSubmission.jobId && ` Job ${partialSubmission.jobId} can be retried after the queue is available.`}
              </div>
            )}
            {confirmed && (
              <div className="confirmation-notice" role="status">
                <Check size={16} aria-hidden="true" />
                <span>
                  Project {submissionResult?.project.id} created. Review job {submissionResult?.job.id} was accepted
                  with status {submissionResult?.job.status}. No analysis result is implied.
                </span>
              </div>
            )}
          </>
        )}

        {validationMessage && <p className="wizard-validation" role="alert">{validationMessage}</p>}

        <div className="wizard-actions">
          <button type="button" className="btn ghost" disabled={step === 1 || confirmed || submitting || Boolean(submissionError)}
            onClick={() => { setValidationMessage(""); onStepChange(Math.max(1, step - 1)); }}>
            Back
          </button>
          <div className="wizard-action-right">
            <button type="button" className="btn ghost" disabled={confirmed || submitting} onClick={cancelFlow}>
              <X size={14} aria-hidden="true" /> Cancel
            </button>
            {step < 4 ? (
              <button type="button" className="btn" disabled={submitting} onClick={continueStep}>
                Continue <ArrowRight size={14} aria-hidden="true" />
              </button>
            ) : confirmed ? (
              <button type="button" className="btn" onClick={onComplete}>
                Return to dashboard <ArrowRight size={14} aria-hidden="true" />
              </button>
            ) : partialSubmission?.jobId ? (
              <button type="button" className="btn" disabled={submitting} onClick={retryJob}>
                {submitting ? "Retrying…" : "Retry review job"} <ArrowRight size={14} aria-hidden="true" />
              </button>
            ) : (
              <button type="button" className="btn" disabled={missingFields.length > 0 || submitting} onClick={confirmSetup}>
                {submitting ? "Submitting…" : submissionError ? "Retry submission" : "Submit & start review"} <Check size={14} aria-hidden="true" />
              </button>
            )}
          </div>
        </div>
      </section>
    </>
  );
}
