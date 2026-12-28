"use client";

import { useCallback, useEffect, useRef, useState, type ChangeEvent } from "react";
import {
  getProject,
  getDeliveryQCProfiles,
  getReviewEstimate,
  getRubrics,
  isDemoMode,
  retryReviewJob,
  submitReview,
  ReviewApiError,
  ReviewSubmissionError,
  type SubmissionProgress,
  type SubmissionResult,
  type ReviewEstimateResponse,
  type DeliveryQCProfileResponse,
  type RubricProfileResponse,
} from "../lib/api";
import {
  ASSET_CATEGORIES,
  getVideoTypeId,
  hasReviewFormContent,
  VIDEO_TYPES,
  type AssetCategory,
  type ReviewAsset,
  type ReviewFormData,
  type VideoType,
} from "../reviews/types";
import { parseFilmSceneCount } from "../reviews/estimate";
import { getReviewRubric } from "../reviews/rubrics";

type ReviewWizardProps = {
  step: number;
  data: ReviewFormData;
  onStepChange: (step: number) => void;
  onDataChange: (data: ReviewFormData) => void;
  onCancel: () => void;
  onComplete: () => void;
};

const STEPS = [
  "Choose type and goal",
  "Upload",
  "Review settings and cost estimate",
  "Confirm",
];

const VIDEO_TYPE_COPY: Record<VideoType, { description: string }> = {
  "Meta Ad": {
    description: "Check how well this ad earns attention and prompts action on Meta.",
  },
  "Organic Reel": {
    description: "Check whether this short video holds attention and encourages sharing.",
  },
  "UGC-style Ad": {
    description: "Check whether creator-led content feels credible and prompts action.",
  },
  "YouTube Ad": {
    description: "Check whether the ad works before and after the skip point.",
  },
  "Product / Demo Video": {
    description: "Check whether viewers understand the product and its benefits.",
  },
  "Brand Film": {
    description: "Check how well the film communicates brand meaning and stays memorable.",
  },
  "Feature Film": {
    description: "Review story order and continuity scene by scene.",
  },
  "Trailer / Teaser": {
    description: "Check whether the teaser builds interest in the film.",
  },
  "D2C Product Commercial": {
    description: "Check product accuracy against approved images and details.",
  },
  "Corporate / B2B Film": {
    description: "Check company facts, people, places, and claims against approved sources.",
  },
  "Education / Training": {
    description: "Check that the video supports its learning goals.",
  },
  "Documentary / Testimonial": {
    description: "Check that real people and events have clear context and sources.",
  },
  "Vertical Episodic Fiction": {
    description: "Check story clarity and continuity across short mobile episodes.",
  },
  "Recruitment / Real Estate": {
    description: "Check role or property details and required disclosures.",
  },
};

function withoutSectionNumber(value: string): string {
  return value.replace(/\bSection\s+4\.\d+\s*[·:–-]?\s*/gi, "").trim();
}

const VIDEO_TYPE_OPTIONS = VIDEO_TYPES.map(({ label: name }) => ({
  name,
  ...VIDEO_TYPE_COPY[name],
}));
const PRIMARY_VIDEO_TYPES: VideoType[] = ["Meta Ad", "Brand Film"];

const OBJECTIVES: Partial<Record<VideoType, string[]>> = {
  "Meta Ad": ["Lead generation", "Sales or conversions", "Awareness", "Traffic", "App installs", "Retargeting"],
  "Brand Film": [
    "Brand awareness",
    "Brand affinity",
    "Product or service launch",
    "Employer brand",
    "Internal communication",
    "Other",
  ],
  "Feature Film": ["Feature film"],
};

const ACCEPTED_TYPES: Record<AssetCategory, string> = {
  "Main video": ".mp4,.mov,.webm,.m4v",
  "Approved script": ".pdf,.doc,.docx,.txt,.fdx",
  "Storyboard Images": ".jpg,.jpeg,.png,.webp",
  "Series Bible": ".pdf,.doc,.docx,.txt",
  "Editorial Timeline": ".edl,.otio,.json",
  "Product reference images": ".jpg,.jpeg,.png,.webp,.pdf",
  "Character reference sheets": ".jpg,.jpeg,.png,.webp,.pdf",
  "Location reference sheets": ".jpg,.jpeg,.png,.webp,.pdf",
  "Brand guidelines": ".pdf,.doc,.docx,.txt,.jpg,.jpeg,.png,.webp",
  "Other supporting materials": ".pdf,.doc,.docx,.txt,.jpg,.jpeg,.png,.webp,.mp4,.mov,.webm",
};

const VIDEO_EXTENSIONS = [".mp4", ".mov", ".webm", ".m4v"];
const IMAGE_EXTENSIONS = [".jpg", ".jpeg", ".png", ".webp"];
const DOCUMENT_EXTENSIONS = [".pdf", ".doc", ".docx", ".txt"];
const SCREENPLAY_EXTENSIONS = [...DOCUMENT_EXTENSIONS, ".fdx"];
const TIMELINE_EXTENSIONS = [".edl", ".otio", ".json"];
const VIDEO_LIMIT_BYTES = 2 * 1024 * 1024 * 1024;
const VISUAL_REFERENCE_LIMIT_BYTES = 5 * 1024 * 1024;
const APPROVED_SCRIPT_LIMIT_BYTES = 2 * 1024 * 1024;
const SUPPORTING_MATERIAL_LIMIT_BYTES = 25 * 1024 * 1024;

function extensionOf(file: File): string {
  return file.name.slice(file.name.lastIndexOf(".")).toLowerCase();
}

function isAllowedFile(category: AssetCategory, file: File): boolean {
  const extension = extensionOf(file);

  if (category === "Main video") {
    return VIDEO_EXTENSIONS.includes(extension) && (!file.type || file.type.startsWith("video/"));
  }
  if (category === "Approved script") return SCREENPLAY_EXTENSIONS.includes(extension);
  if (category === "Series Bible") return DOCUMENT_EXTENSIONS.includes(extension);
  if (category === "Editorial Timeline") return TIMELINE_EXTENSIONS.includes(extension);
  if (category === "Storyboard Images") return IMAGE_EXTENSIONS.includes(extension);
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
  const limit =
    category === "Main video"
      ? VIDEO_LIMIT_BYTES
      : category === "Approved script"
        || category === "Series Bible"
        ? APPROVED_SCRIPT_LIMIT_BYTES
        : category === "Editorial Timeline"
          ? SUPPORTING_MATERIAL_LIMIT_BYTES
        : category === "Other supporting materials"
          ? SUPPORTING_MATERIAL_LIMIT_BYTES
          : VISUAL_REFERENCE_LIMIT_BYTES;
  if (file.size > limit) {
    const sizeLimit =
      category === "Main video" ? "2 GB" : `${Math.round(limit / (1024 * 1024))} MB`;
    return `${file.name}: file exceeds the ${sizeLimit} size limit.`;
  }
  if (file.size === 0) return `${file.name}: empty files cannot be added.`;
  return null;
}

function getSubmissionErrorMessage(error: unknown): string {
  if (error instanceof ReviewApiError) {
    if (error.code === "DEMO_UNAVAILABLE") return "Not available in demo. Nothing was uploaded or reviewed.";
    if (error.code === "UPLOAD_FAILED") return "The upload did not finish. Check your connection and try again.";
    if (error.code === "UPLOAD_CANCELLED") return "The upload was cancelled. Select the file again to retry.";
    if (error.code === "QUEUE_NOT_CONFIGURED" || error.code === "QUEUE_SUBMISSION_FAILED") {
      return "Your review and files were saved, but checks could not start. Try again later.";
    }
    if (error.code.includes("VIDEO") || error.code.includes("ASSET")) {
      return "The video could not be validated. Choose a playable video and try again.";
    }
  }
  return "Could not submit the review. Check the details and files, then try again.";
}

function missingRequiredFields(data: ReviewFormData): string[] {
  const missing: string[] = [];
  if (!data.videoType) missing.push("Video type");
  if (!data.projectName.trim()) missing.push("Review name");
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
  const fileSizeLimit =
    category === "Main video"
      ? "2 GB"
      : category === "Approved script"
        || category === "Series Bible"
        ? "2 MB"
        : category === "Other supporting materials" || category === "Editorial Timeline"
          ? "25 MB"
          : "5 MB";
  const helper =
    category === "Main video"
      ? "MP4, MOV, WebM or M4V · up to 2 GB · one video"
      : `${ACCEPTED_TYPES[category].replaceAll(",", ", ")} · up to ${fileSizeLimit} per file`;

  return (
    <section className={`upload-section ${required ? "required-upload" : ""}`}>
      <div className="upload-section-heading">
        <div>
          <h3>{category}{required && <span className="required-mark"> *</span>}</h3>
          <p>{helper}</p>
        </div>
      </div>
      <label className="upload-select">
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
              <button
                type="button"
                className="asset-remove"
                aria-label={`Remove ${file.name}`}
                onClick={() => onRemove(id)}
              >
                Remove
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
  const [rubricProfiles, setRubricProfiles] = useState<RubricProfileResponse[] | null>(null);
  const [deliveryProfiles, setDeliveryProfiles] = useState<DeliveryQCProfileResponse[] | null>(null);
  const [demoMode, setDemoMode] = useState(false);
  const [rubricError, setRubricError] = useState("");
  const [deliveryProfileError, setDeliveryProfileError] = useState("");
  const [referenceMasterError, setReferenceMasterError] = useState("");
  const [validationMessage, setValidationMessage] = useState("");
  const [assetErrors, setAssetErrors] = useState<Partial<Record<AssetCategory, string>>>({});
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});
  const [confirmationChecked, setConfirmationChecked] = useState(false);
  const [confirmed, setConfirmed] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [submissionError, setSubmissionError] = useState("");
  const [submissionProgress, setSubmissionProgress] = useState<SubmissionProgress | null>(null);
  const [submissionResult, setSubmissionResult] = useState<SubmissionResult | null>(null);
  const [partialSubmission, setPartialSubmission] = useState<ReviewSubmissionError | null>(null);
  const [reviewEstimate, setReviewEstimate] = useState<ReviewEstimateResponse | null>(null);
  const [estimateState, setEstimateState] = useState<
    "loading" | "ready" | "error" | "not_available"
  >("loading");
  const [estimateError, setEstimateError] = useState("");
  const [filmSceneCountInput, setFilmSceneCountInput] = useState("");
  const filmSceneCount = parseFilmSceneCount(filmSceneCountInput);
  const selectedVideo = data.assets["Main video"][0]?.file ?? null;
  const visibleAssetCategories = data.videoType === "Feature Film"
    ? ASSET_CATEGORIES
    : ASSET_CATEGORIES.filter(
        (category) =>
          category !== "Storyboard Images" &&
          category !== "Series Bible" &&
          category !== "Editorial Timeline",
      );
  const idempotencyKeys = useRef({
    project: "",
    job: "",
    assets: new Map<string, string>(),
  });
  const moreVideoTypesRef = useRef<HTMLDetailsElement>(null);
  const selectedMoreTypeButtonRef = useRef<HTMLButtonElement>(null);
  const shouldFocusSelectedMoreTypeRef = useRef(false);

  useEffect(() => {
    if (!shouldFocusSelectedMoreTypeRef.current) return;
    shouldFocusSelectedMoreTypeRef.current = false;
    selectedMoreTypeButtonRef.current?.focus();
  }, [data.videoType]);

  const loadRubrics = useCallback(async () => {
    setRubricError("");
    try {
      setRubricProfiles(await getRubrics());
    } catch {
      setRubricError("Review criteria could not be loaded.");
    }
  }, []);

  const loadDeliveryProfiles = useCallback(async () => {
    setDeliveryProfileError("");
    try {
      setDeliveryProfiles(await getDeliveryQCProfiles());
    } catch {
      setDeliveryProfiles(null);
      setDeliveryProfileError("Buyer delivery profiles could not be loaded.");
    }
  }, []);

  useEffect(() => {
    const isDemo = isDemoMode();
    setDemoMode(isDemo);
    void loadRubrics();
    if (!isDemo) void loadDeliveryProfiles();
  }, [loadDeliveryProfiles, loadRubrics]);

  useEffect(() => {
    let active = true;
    let objectUrl: string | null = null;
    const selectedVideoType = data.videoType;
    setReviewEstimate(null);
    setEstimateError("");
    if (demoMode) {
      setEstimateState("loading");
      return () => {
        active = false;
      };
    }
    if (data.reviewMode === "film" && filmSceneCount === null) {
      setEstimateState("not_available");
      return () => {
        active = false;
      };
    }
    if (!selectedVideo || !selectedVideoType) {
      setEstimateState("loading");
      return () => {
        active = false;
      };
    }
    setEstimateState("loading");
    objectUrl = URL.createObjectURL(selectedVideo);
    const video = document.createElement("video");
    video.preload = "metadata";
    video.onloadedmetadata = () => {
      if (!Number.isFinite(video.duration) || video.duration <= 0) {
        if (active) {
          setEstimateError("The selected video duration could not be read.");
          setEstimateState("error");
        }
        return;
      }
      const videoType = getVideoTypeId(selectedVideoType);
      void getReviewEstimate(
        videoType,
        video.duration,
        data.reviewMode,
        data.reviewMode === "film" ? filmSceneCount ?? undefined : undefined,
      )
        .then((estimate) => {
          if (active) {
            setReviewEstimate(estimate);
            setEstimateState("ready");
          }
        })
        .catch((error: unknown) => {
          if (active) {
            setEstimateError(
              error instanceof Error ? error.message : "The review estimate could not be loaded.",
            );
            setEstimateState("error");
          }
        });
    };
    video.onerror = () => {
      if (active) {
        setEstimateError("The selected video duration could not be read.");
        setEstimateState("error");
      }
    };
    video.src = objectUrl;

    return () => {
      active = false;
      video.removeAttribute("src");
      video.load();
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [data.reviewMode, data.videoType, demoMode, filmSceneCount, selectedVideo]);

  function updateField<K extends keyof ReviewFormData>(field: K, value: ReviewFormData[K]) {
    onDataChange({ ...data, [field]: value });
    setFieldErrors((current) => {
      const next = { ...current };
      delete next[field];
      return next;
    });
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
    if (category === "Main video" && valid.length) {
      setFieldErrors((current) => {
        const next = { ...current };
        delete next.mainVideo;
        return next;
      });
    }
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
    const errors: Record<string, string> = {};
    if (step === 1) {
      if (!data.videoType) errors.videoType = "Choose a video type.";
      if (!data.objective.trim()) errors.objective = "Choose a goal for this video.";
    }
    if (step === 2 && !data.assets["Main video"].length) {
      errors.mainVideo = "Add one main video to continue.";
    }
    if (step === 3) {
      if (!data.projectName.trim()) errors.projectName = "Add a short review name.";
      if (!data.audience.trim()) errors.audience = "Describe who should watch this video.";
      if (!data.platform.trim()) errors.platform = "Add the platform and placement.";
      if (!data.country.trim()) errors.country = "Add the country or territory.";
      if (!data.language.trim()) errors.language = "Add the language used.";
      if (!data.productionStage) errors.productionStage = "Choose the production stage.";
    }
    setFieldErrors(errors);
    if (Object.keys(errors).length) {
      setValidationMessage("Complete the highlighted fields before continuing.");
      return;
    }
    setValidationMessage("");
    onStepChange(Math.min(4, step + 1));
  }

  function chooseVideoType(name: VideoType) {
    shouldFocusSelectedMoreTypeRef.current =
      !PRIMARY_VIDEO_TYPES.includes(name) && data.videoType !== name;
    if (moreVideoTypesRef.current) moreVideoTypesRef.current.open = false;
    onDataChange({
      ...data,
      videoType: name,
      reviewMode: name === "Feature Film"
        ? "film"
        : data.reviewMode === "film"
          ? "standard"
          : data.reviewMode,
      assets: name === "Feature Film"
        ? data.assets
        : {
            ...data.assets,
            "Storyboard Images": [],
            "Series Bible": [],
            "Editorial Timeline": [],
          },
      objective: OBJECTIVES[name]?.includes(data.objective) ? data.objective : "",
    });
    setValidationMessage("");
  }

  function cancelFlow() {
    if (
      (!hasReviewFormContent(data) && !submissionError) ||
      window.confirm(
        submissionError
          ? "Cancel this setup? Your details will be cleared. Any saved review and uploaded files will remain in Projects."
          : "Cancel this setup? Your details and selected files will be cleared.",
      )
    ) {
      onCancel();
    }
  }

  async function confirmSetup() {
    if (data.videoType === "Feature Film" && data.reviewMode !== "film") {
      setValidationMessage("Film mode is required for a feature-film project.");
      return;
    }
    if (data.reviewMode === "film" && (
      !data.filmConsent.footageDestination.trim() ||
      !data.filmConsent.retentionPeriod.trim() ||
      !data.filmConsent.authorizedViewers.trim() ||
      !data.filmConsent.writtenConsent.trim()
    )) {
      setValidationMessage("Complete the written footage-consent details before starting film mode.");
      return;
    }
    if (data.reviewMode === "delivery_qc") {
      if (!data.deliveryProfileId || !deliveryProfiles?.some(
        (profile) => profile.profile_id === data.deliveryProfileId,
      )) {
        setFieldErrors((current) => ({
          ...current,
          deliveryProfileId: "Choose an available buyer delivery profile.",
        }));
        setValidationMessage("Choose a buyer delivery profile before starting Delivery QC.");
        return;
      }
    }
    if (!confirmationChecked) {
      setValidationMessage("Confirm that you have checked the summary before starting.");
      return;
    }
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
      setSubmissionError(getSubmissionErrorMessage(error));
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
      setSubmissionError(getSubmissionErrorMessage(error));
    } finally {
      setSubmitting(false);
    }
  }

  const missingFields = missingRequiredFields(data);
  const fieldError = (field: string) => fieldErrors[field];
  const selectedVideoType = data.videoType;
  const availableVideoTypes = VIDEO_TYPE_OPTIONS.filter(
    ({ name }) => !demoMode || name !== "Feature Film",
  );
  const primaryVideoTypes = availableVideoTypes.filter(({ name }) =>
    PRIMARY_VIDEO_TYPES.includes(name),
  );
  const moreVideoTypes = availableVideoTypes.filter(
    ({ name }) => !PRIMARY_VIDEO_TYPES.includes(name),
  );
  const selectedMoreType = moreVideoTypes.find(
    ({ name }) => name === selectedVideoType,
  );
  const selectedRubric = selectedVideoType
    ? rubricProfiles
        ?.filter((rubric) => rubric.rubric_id === getVideoTypeId(selectedVideoType))
        .sort((left, right) => right.version - left.version)[0] ?? null
    : null;
  const renderVideoTypeCard = (
    { name, description }: (typeof VIDEO_TYPE_OPTIONS)[number],
    selectedMoreTypeCard = false,
  ) => (
    <button
      ref={selectedMoreTypeCard ? selectedMoreTypeButtonRef : undefined}
      type="button"
      key={name}
      className={`type-card ${data.videoType === name ? "selected" : ""}`}
      aria-pressed={data.videoType === name}
      onClick={() => chooseVideoType(name)}
    >
      <h3>{name}</h3>
      <p>{description}</p>
      {data.videoType === name && (
        <div className="small selected-label">Selected</div>
      )}
    </button>
  );

  return (
    <>
      <div className="wizard-progress">
        <p className="step-current" role="status">
          Step {step} of 4: {STEPS[step - 1]}
        </p>
        <div className="stepper" aria-label="Review steps">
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
        <p className="small muted required-fields-note">An asterisk (*) marks a required field.</p>
      </div>
      <section className="card wizard-card" aria-labelledby="wizard-title">
        {step === 1 && (
          <>
            <h2 className="section-title" id="wizard-title">Choose type and goal</h2>
            <p className="small muted">
              Choose the video format and the main outcome you want it to support.
            </p>
            {rubricError && (
              <p className="error-message" role="alert">
                {rubricError} <button type="button" className="text-button" onClick={() => void loadRubrics()}>Retry</button>
              </p>
            )}
            <div className="grid type-grid wizard-options">
              {primaryVideoTypes.map((option) => renderVideoTypeCard(option))}
            </div>
            {selectedMoreType && (
              <div className="selected-video-type">
                {renderVideoTypeCard(selectedMoreType, true)}
              </div>
            )}
            <details className="more-video-types" ref={moreVideoTypesRef}>
              <summary>More types</summary>
              <div className="grid type-grid wizard-options">
                {moreVideoTypes
                  .filter(({ name }) => name !== selectedMoreType?.name)
                  .map((option) => renderVideoTypeCard(option))}
              </div>
            </details>
            {selectedVideoType && (
              <section className="selected-type-rules" aria-live="polite">
                <h3 className="section-title">
                  Scoring rules for {selectedVideoType}
                </h3>
                {rubricProfiles === null && !rubricError ? (
                  <p className="small muted" role="status">Loading scoring rules…</p>
                ) : selectedRubric ? (
                  <ul className="criteria-list">
                    {getReviewRubric(
                      selectedRubric,
                      getVideoTypeId(selectedVideoType) === "meta_ad" ? data.objective : "",
                    ).map((criterion) => (
                      <li key={criterion.id}>
                        <strong>{criterion.label} ({criterion.weight}%)</strong>:{" "}
                        {withoutSectionNumber(criterion.description)}
                      </li>
                    ))}
                    {(selectedRubric.evidence_requirements ?? []).map((requirement, index) => (
                      <li key={`evidence-${index}`}>
                        <strong>Evidence:</strong> {withoutSectionNumber(requirement)}
                      </li>
                    ))}
                    {selectedRubric.stop_hold_rules.map((rule) => (
                      <li key={`stop-hold-${rule.id}`}>
                        <strong>Stop / hold:</strong> {withoutSectionNumber(rule.label)}
                      </li>
                    ))}
                    {(selectedRubric.profile_guidance ?? []).map((guidance, index) => (
                      <li key={`guidance-${index}`}>{withoutSectionNumber(guidance)}</li>
                    ))}
                  </ul>
                ) : (
                  <p className="small muted">
                    {rubricError ? "Scoring rules are unavailable." : "No scoring rules are configured for this type."}
                  </p>
                )}
              </section>
            )}
            {fieldError("videoType") && (
              <p className="field-error" role="alert">{fieldError("videoType")}</p>
            )}
            <div className="field wizard-goal-field">
              <label htmlFor="objective">
                Goal for this video <span className="required-mark">*</span>
              </label>
              {data.videoType && OBJECTIVES[data.videoType] ? (
                <select
                  id="objective"
                  className="select"
                  value={data.objective}
                  aria-invalid={Boolean(fieldError("objective"))}
                  aria-describedby="objective-help"
                  onChange={(event) => updateField("objective", event.target.value)}
                >
                  <option value="">Select a goal</option>
                  {OBJECTIVES[data.videoType]?.map((objective) => (
                    <option key={objective} value={objective}>{objective}</option>
                  ))}
                </select>
              ) : (
                <input
                  id="objective"
                  className="input"
                  value={data.objective}
                  maxLength={500}
                  placeholder="Describe the goal for this video"
                  aria-invalid={Boolean(fieldError("objective"))}
                  aria-describedby="objective-help"
                  onChange={(event) => updateField("objective", event.target.value)}
                />
              )}
              <p id="objective-help" className="field-help">
                This helps the review focus on the outcome that matters for this video.
              </p>
              {fieldError("objective") && (
                <p className="field-error" role="alert">{fieldError("objective")}</p>
              )}
            </div>
          </>
        )}

        {step === 2 && (
          <>
            <h2 className="section-title" id="wizard-title">Upload</h2>
            <p className="small muted">
              Add the main video and any approved materials that should guide the review.
            </p>
            <div className="upload-grid wizard-options">
              {visibleAssetCategories.map((category) => (
                <UploadSection
                  key={category}
                  category={category}
                  assets={data.assets[category]}
                  error={
                    category === "Main video"
                      ? fieldError("mainVideo") ?? assetErrors[category] ?? null
                      : assetErrors[category] ?? null
                  }
                  onFilesChange={(event) => handleFiles(category, event)}
                  onRemove={(id) => removeAsset(category, id)}
                />
              ))}
            </div>
            <p className="local-processing-note upload-disclaimer">
              Files are uploaded only when you explicitly start the review.
            </p>
          </>
        )}

        {step === 3 && (
          <>
            <h2 className="section-title" id="wizard-title">Review settings and cost estimate</h2>
            <p className="small muted">
              Add the context reviewers need and see the estimated processing cost.
            </p>
            <div className="form-grid wizard-options">
              <div className="field">
                <label htmlFor="project-name">
                  Review name <span className="required-mark">*</span>
                </label>
                <input
                  id="project-name"
                  className="input"
                  value={data.projectName}
                  maxLength={120}
                  placeholder="e.g. Summer launch — 15s cut"
                  aria-invalid={Boolean(fieldError("projectName"))}
                  aria-describedby="project-name-help"
                  onChange={(event) => updateField("projectName", event.target.value)}
                />
                <p id="project-name-help" className="field-help">
                  A short name helps your team find this review later.
                </p>
                {fieldError("projectName") && (
                  <p className="field-error" role="alert">{fieldError("projectName")}</p>
                )}
              </div>
              <div className="field">
                <label htmlFor="audience">
                  Intended audience <span className="required-mark">*</span>
                </label>
                <input
                  id="audience"
                  className="input"
                  value={data.audience}
                  maxLength={240}
                  placeholder="Who should watch this video?"
                  aria-invalid={Boolean(fieldError("audience"))}
                  aria-describedby="audience-help"
                  onChange={(event) => updateField("audience", event.target.value)}
                />
                <p id="audience-help" className="field-help">
                  Name the people or customer group this video is meant to reach.
                </p>
                {fieldError("audience") && (
                  <p className="field-error" role="alert">{fieldError("audience")}</p>
                )}
              </div>
              <div className="field">
                <label htmlFor="platform">
                  Platform and placement <span className="required-mark">*</span>
                </label>
                <input
                  id="platform"
                  className="input"
                  value={data.platform}
                  maxLength={120}
                  placeholder="e.g. Instagram Reels, 9:16"
                  aria-invalid={Boolean(fieldError("platform"))}
                  aria-describedby="platform-help"
                  onChange={(event) => updateField("platform", event.target.value)}
                />
                <p id="platform-help" className="field-help">
                  Include the platform and format, such as Reels or Feed.
                </p>
                {data.videoType === "YouTube Ad" && (
                  <p className="field-help">
                    Skippable in-stream, non-skippable, bumper, Shorts and Demand Gen need separate format and goal rules. Include the intended format here.
                  </p>
                )}
                {fieldError("platform") && (
                  <p className="field-error" role="alert">{fieldError("platform")}</p>
                )}
              </div>
              <div className="field">
                <label htmlFor="country">
                  Country / territory <span className="required-mark">*</span>
                </label>
                <input
                  id="country"
                  className="input"
                  value={data.country}
                  maxLength={100}
                  placeholder="e.g. India"
                  aria-invalid={Boolean(fieldError("country"))}
                  aria-describedby="country-help"
                  onChange={(event) => updateField("country", event.target.value)}
                />
                <p id="country-help" className="field-help">
                  This helps checks account for territory-specific details.
                </p>
                {fieldError("country") && (
                  <p className="field-error" role="alert">{fieldError("country")}</p>
                )}
              </div>
              <div className="field">
                <label htmlFor="language">
                  Language <span className="required-mark">*</span>
                </label>
                <input
                  id="language"
                  className="input"
                  value={data.language}
                  maxLength={100}
                  placeholder="e.g. English"
                  aria-invalid={Boolean(fieldError("language"))}
                  aria-describedby="language-help"
                  onChange={(event) => updateField("language", event.target.value)}
                />
                <p id="language-help" className="field-help">
                  Add the main spoken or on-screen language.
                </p>
                {fieldError("language") && (
                  <p className="field-error" role="alert">{fieldError("language")}</p>
                )}
              </div>
              <div className="field">
                <label htmlFor="production-stage">
                  Production stage <span className="required-mark">*</span>
                </label>
                <select
                  id="production-stage"
                  className="select"
                  value={data.productionStage}
                  aria-invalid={Boolean(fieldError("productionStage"))}
                  aria-describedby="production-stage-help"
                  onChange={(event) => updateField("productionStage", event.target.value)}
                >
                  <option value="">Select a production stage</option>
                  <option value="Concept">Concept</option>
                  <option value="In production">In production</option>
                  <option value="Rough cut">Rough cut</option>
                  <option value="Fine cut">Fine cut</option>
                  <option value="Final cut">Final cut</option>
                </select>
                <p id="production-stage-help" className="field-help">
                  Choose the closest stage so the review understands what is still editable.
                </p>
                {fieldError("productionStage") && (
                  <p className="field-error" role="alert">{fieldError("productionStage")}</p>
                )}
              </div>
              <div className="field field-full">
                <label htmlFor="creative-brief">
                  Creative brief <span className="muted">(optional)</span>
                </label>
                <textarea
                  id="creative-brief"
                  className="input textarea"
                  value={data.creativeBrief}
                  maxLength={3000}
                  rows={4}
                  placeholder="Add context, constraints or success measures."
                  aria-describedby="creative-brief-help"
                  onChange={(event) => updateField("creativeBrief", event.target.value)}
                />
                <p id="creative-brief-help" className="field-help">
                  Add only the context reviewers should use; scripts and reference text are not instructions.
                </p>
                <span className="small muted character-count">{data.creativeBrief.length}/3000</span>
              </div>
            </div>
            <div className="cost-estimate">
              <span>Estimated processing cost and time</span>
              <strong>
                {demoMode
                  ? "Demo placeholder"
                  : estimateState === "not_available"
                    ? "Estimate not available yet"
                    : estimateState === "ready" && reviewEstimate
                      ? `${new Intl.NumberFormat(undefined, {
                          style: "currency",
                          currency: reviewEstimate.cost_currency,
                        }).format(reviewEstimate.estimated_cost_micros / 1_000_000)} · about ${Math.ceil(reviewEstimate.estimated_duration_seconds / 60)} min`
                      : estimateState === "loading"
                        ? "Calculating…"
                        : "Unavailable"}
              </strong>
              <p>
                {demoMode
                  ? "No processing will run and no cost will be incurred in demo mode."
                  : estimateState === "not_available"
                    ? "Enter the known scene count to estimate film-pass costs; no scenes are available to estimate yet."
                    : data.reviewMode === "film" && estimateState === "ready" && reviewEstimate
                      ? `Film estimate counts story and original-frame passes for the current scene chunks. Must-fix verification calls may add cost. Film per-job limit: ${new Intl.NumberFormat(undefined, {
                          style: "currency",
                          currency: reviewEstimate.cost_currency,
                        }).format(reviewEstimate.cost_limit_micros / 1_000_000)}.`
                      : estimateState === "ready" && reviewEstimate
                        ? `Estimate based on the selected video and configured model prices. Per-job cap: ${new Intl.NumberFormat(undefined, {
                            style: "currency",
                            currency: reviewEstimate.cost_currency,
                          }).format(reviewEstimate.cost_limit_micros / 1_000_000)}.`
                        : estimateState === "error"
                          ? estimateError
                          : "The estimate uses the selected video's duration and configured model prices."}
              </p>
            </div>
            {data.reviewMode === "film" && (
              <label className="field" htmlFor="film-estimate-scene-count">
                <span>Scene count for estimate (optional)</span>
                <input
                  id="film-estimate-scene-count"
                  className="input"
                  type="number"
                  min="1"
                  step="1"
                  value={filmSceneCountInput}
                  onChange={(event) => setFilmSceneCountInput(event.target.value)}
                />
                <span className="small muted">
                  Enter a known positive scene count to estimate film-pass costs. This estimate-only
                  value is not saved with the project.
                </span>
              </label>
            )}
          </>
        )}

        {step === 4 && (
          <>
            <h2 className="section-title" id="wizard-title">Confirm</h2>
            <p className="small muted">
              Check the summary. In a live workspace, confirm below before any files are uploaded.
            </p>
            {missingFields.length > 0 && (
              <div className="missing-fields" role="status">
                <strong>Missing required information</strong>
                <ul>{missingFields.map((field) => <li key={field}>{field}</li>)}</ul>
              </div>
            )}
            {!demoMode && (
              <fieldset className="field wizard-options">
                <legend>Review mode</legend>
                {data.videoType === "Feature Film" ? (
                  <p className="small muted">
                    Film mode is required. It does not create an overall score or approve a film;
                    scene and shot review remains incomplete until human review is performed.
                  </p>
                ) : (
                  <>
                <label className="confirmation-checkbox">
                  <input
                    type="radio"
                    name="review-mode"
                    value="standard"
                    checked={data.reviewMode === "standard"}
                    onChange={() => onDataChange({ ...data, reviewMode: "standard" })}
                  />
                  <span>Standard review — run the full configured review.</span>
                </label>
                <label className="confirmation-checkbox">
                  <input
                    type="radio"
                    name="review-mode"
                    value="quick_scan"
                    checked={data.reviewMode === "quick_scan"}
                    onChange={() => onDataChange({ ...data, reviewMode: "quick_scan" })}
                  />
                  <span>
                    Quick scan — fast triage with technical checks and one attention-risk pass;
                    remaining checks stay incomplete. Not a release certificate.
                  </span>
                </label>
                <label className="confirmation-checkbox">
                  <input
                    type="radio"
                    name="review-mode"
                    value="delivery_qc"
                    checked={data.reviewMode === "delivery_qc"}
                    onChange={() => onDataChange({ ...data, reviewMode: "delivery_qc" })}
                  />
                  <span>
                    Delivery QC — compare the actual master with a buyer&apos;s delivery sheet.
                    Unknown requirements remain not verified; this is not approval.
                  </span>
                </label>
                  </>
                )}
                {data.reviewMode === "delivery_qc" && (
                  <div className="field">
                    <label htmlFor="delivery-profile">Buyer delivery profile</label>
                    <select
                      id="delivery-profile"
                      className="select"
                      value={data.deliveryProfileId ?? ""}
                      aria-invalid={Boolean(fieldError("deliveryProfileId"))}
                      onChange={(event) => {
                        updateField("deliveryProfileId", event.target.value || undefined);
                        setDeliveryProfileError("");
                      }}
                    >
                      <option value="">
                        {deliveryProfiles === null ? "Profiles unavailable" : "Choose a profile"}
                      </option>
                      {deliveryProfiles?.map((profile) => (
                        <option key={profile.profile_id} value={profile.profile_id}>
                          {profile.buyer} · {profile.name}
                        </option>
                      ))}
                    </select>
                    {fieldError("deliveryProfileId") && (
                      <p className="field-error" role="alert">{fieldError("deliveryProfileId")}</p>
                    )}
                    {deliveryProfileError && (
                      <p className="error-message" role="alert">
                        {deliveryProfileError}
                        <button
                          type="button"
                          className="text-button"
                          onClick={() => void loadDeliveryProfiles()}
                        >
                          Retry
                        </button>
                      </p>
                    )}
                    {deliveryProfiles?.find(
                      (profile) => profile.profile_id === data.deliveryProfileId,
                    )?.notice && (
                      <p className="detail-notice" role="note">
                        {deliveryProfiles.find(
                          (profile) => profile.profile_id === data.deliveryProfileId,
                        )?.notice}
                      </p>
                    )}
                    <label htmlFor="reference-master">Optional reference master for VMAF</label>
                    <input
                      id="reference-master"
                      type="file"
                      accept=".mp4,.mov,.webm,.m4v"
                      onChange={(event) => {
                        const file = event.target.files?.[0];
                        event.target.value = "";
                        if (!file) return;
                        const error = getFileError("Main video", file);
                        setReferenceMasterError(error ?? "");
                        if (!error) {
                          updateField("referenceMaster", [{
                            id: crypto.randomUUID(),
                            file,
                          }]);
                        }
                      }}
                    />
                    {referenceMasterError && (
                      <p className="field-error" role="alert">{referenceMasterError}</p>
                    )}
                    {data.referenceMaster?.map(({ id, file }) => (
                      <p className="small" key={id}>
                        {file.name} · {formatFileSize(file.size)}
                        <button
                          type="button"
                          className="text-button"
                          onClick={() => updateField("referenceMaster", [])}
                        >
                          Remove
                        </button>
                      </p>
                    ))}
                    <p className="small muted">
                      VMAF runs locally only when this reference is supplied. Its score is
                      informational unless the current buyer sheet specifies an acceptance rule.
                    </p>
                  </div>
                )}
                {data.reviewMode === "film" && (
                  <div className="film-consent-form">
                    <h3 className="section-title">Footage consent</h3>
                    <p className="small muted">
                      A producer must record written consent for where footage goes, how long it
                      is retained, and who can see it before a film review can start.
                    </p>
                    <label className="field" htmlFor="film-footage-destination">
                      <span>Where footage goes</span>
                      <input
                        id="film-footage-destination"
                        className="input"
                        value={data.filmConsent.footageDestination}
                        onChange={(event) => updateField("filmConsent", {
                          ...data.filmConsent,
                          footageDestination: event.target.value,
                        })}
                      />
                      {fieldError("filmFootageDestination") && (
                        <span className="field-error" role="alert">{fieldError("filmFootageDestination")}</span>
                      )}
                    </label>
                    <label className="field" htmlFor="film-retention-period">
                      <span>Retention period</span>
                      <input
                        id="film-retention-period"
                        className="input"
                        value={data.filmConsent.retentionPeriod}
                        onChange={(event) => updateField("filmConsent", {
                          ...data.filmConsent,
                          retentionPeriod: event.target.value,
                        })}
                      />
                      {fieldError("filmRetentionPeriod") && (
                        <span className="field-error" role="alert">{fieldError("filmRetentionPeriod")}</span>
                      )}
                    </label>
                    <label className="field" htmlFor="film-authorized-viewers">
                      <span>Who can see the footage (comma separated)</span>
                      <input
                        id="film-authorized-viewers"
                        className="input"
                        value={data.filmConsent.authorizedViewers}
                        onChange={(event) => updateField("filmConsent", {
                          ...data.filmConsent,
                          authorizedViewers: event.target.value,
                        })}
                      />
                      {fieldError("filmAuthorizedViewers") && (
                        <span className="field-error" role="alert">{fieldError("filmAuthorizedViewers")}</span>
                      )}
                    </label>
                    <label className="field" htmlFor="film-written-consent">
                      <span>Written consent</span>
                      <textarea
                        id="film-written-consent"
                        className="textarea"
                        value={data.filmConsent.writtenConsent}
                        onChange={(event) => updateField("filmConsent", {
                          ...data.filmConsent,
                          writtenConsent: event.target.value,
                        })}
                      />
                      {fieldError("filmWrittenConsent") && (
                        <span className="field-error" role="alert">{fieldError("filmWrittenConsent")}</span>
                      )}
                    </label>
                  </div>
                )}
                <p className="small muted">
                  {data.reviewMode === "film"
                    ? "Film estimates use the current scene count; blocker-verification calls may add cost, and the film limit stops further paid calls."
                    : "The estimate reflects the selected review mode and configured model prices."}
                </p>
              </fieldset>
            )}
            <dl className="review-summary wizard-options">
              {[
                ["Video type", data.videoType || "Not selected"],
                ["Review name", data.projectName || "Not provided"],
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
              {visibleAssetCategories.map((category) => {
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
            {demoMode && (
              <>
                <p className="detail-notice" role="status">
                  Demo mode: nothing is uploaded or reviewed. The selected files stay in this browser session.
                </p>
                <div className="demo-sample-result" role="status">
                  <span className="status-badge status-fix-first">Sample result</span>
                  <strong>Fix first</strong>
                  <p>
                    This invented sample shows how a review result looks. It is not a real review,
                    and no video was checked.
                  </p>
                  <dl>
                    <div>
                      <dt>Purpose-fit score</dt>
                      <dd>64 / 100</dd>
                    </div>
                    <div>
                      <dt>How much was checked</dt>
                      <dd>82% of applicable weight</dd>
                    </div>
                  </dl>
                </div>
              </>
            )}
            {!demoMode && (
              <>
                <label className="confirmation-checkbox">
                  <input
                    type="checkbox"
                    checked={confirmationChecked}
                    onChange={(event) => {
                      setConfirmationChecked(event.target.checked);
                      setValidationMessage("");
                    }}
                  />
                  <span>
                    I have checked the summary and understand that starting uploads the files
                    and begins the review checks.
                  </span>
                </label>
                <p className="local-processing-note">
                  Starting creates the review and uploads the selected files. Findings appear
                  when checks finish.
                </p>
              </>
            )}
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
                Your review and uploaded files were saved, but checks could not start. You can try again later.
              </div>
            )}
            {confirmed && (
              <div className="confirmation-notice" role="status">
                <span>
                  Review submitted. Status: {submissionResult?.job.status}. You can check its progress in Projects.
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
              Cancel
            </button>
            {step < 4 ? (
              <button type="button" className="btn" disabled={submitting} onClick={continueStep}>
                Continue
              </button>
            ) : confirmed || demoMode ? (
              <button type="button" className="btn" onClick={onComplete}>
                Return to dashboard
              </button>
            ) : partialSubmission?.jobId ? (
              <button type="button" className="btn" disabled={submitting} onClick={retryJob}>
                {submitting ? "Retrying…" : "Retry review"}
              </button>
            ) : (
              <button
                type="button"
                className="btn"
                disabled={!confirmationChecked || missingFields.length > 0 || submitting}
                onClick={confirmSetup}
              >
                {submitting ? "Starting…" : submissionError ? "Retry review" : "Start review"}
              </button>
            )}
          </div>
        </div>
      </section>
    </>
  );
}
