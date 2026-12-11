"use client";

import { useEffect, useMemo, useState } from "react";
import FindingThumbnail from "./FindingThumbnail";
import {
  getProject,
  getLabelRightsChecklist,
  getProjectVersionHistory,
  getSignedAssetUrl,
  updateFindingDecision,
  saveLabelRightsChecklist,
  type AIGeneratedComponent,
  type AIGeneratedContentStatus,
  type FindingResponse,
  type LabelRightsChecklistData,
  type ProjectResponse,
  type ReviewJobResponse,
  type RightsCheckStatus,
  type VersionSummaryResponse,
} from "../lib/api";
import { REVIEW_RUBRICS } from "../reviews/rubrics";

type VideoType = "meta_ad" | "brand_film";
type ReviewFindingStatus = FindingResponse["review_status"];
type CheckDisplayState = "Checked" | "Failed" | "Incomplete" | "In progress" | "Not checked";
type AnalysisGroup = "technical" | "visual" | "creative";

const REQUIRED_CHECKS = ["metadata", "black_frames", "frozen_frames", "silence", "loudness"];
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
];

function displayError(error: unknown, fallback: string): string {
  return error instanceof Error && error.message !== "Failed to fetch" ? error.message : fallback;
}

function allRequiredChecksComplete(job: ReviewJobResponse | null): boolean {
  if (!job || job.status !== "completed") return false;
  return REQUIRED_CHECKS.every((checkId) =>
    job.check_results_json.some((check) => check.check_id === checkId && check.status === "complete"),
  );
}

function getCheck(job: ReviewJobResponse | null, checkId: string) {
  return job?.check_results_json.find((check) => check.check_id === checkId);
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

function checkStateClass(state: CheckDisplayState): string {
  return state.toLowerCase().replaceAll(" ", "-");
}

function getAnalysisState(job: ReviewJobResponse | null, checkIds: string[]): CheckDisplayState {
  if (!job) return "Not checked";
  if (job.status === "queued" || job.status === "running") return "In progress";
  if (job.status === "failed") return "Failed";
  if (job.status !== "completed") return "Incomplete";
  const results = checkIds.map((checkId) => getCheck(job, checkId));
  if (results.every((result) => result?.status === "complete")) return "Checked";
  if (results.every((result) => !result)) return "Not checked";
  return "Incomplete";
}

function csvEscape(value: unknown): string {
  const text = value === null || value === undefined ? "" : String(value);
  return `"${text.replaceAll('"', '""')}"`;
}

function downloadText(filename: string, mimeType: string, content: string): void {
  const url = URL.createObjectURL(new Blob([content], { type: mimeType }));
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  URL.revokeObjectURL(url);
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
  onSeek,
  onFindingSelected,
  onFindingDecisionSaved,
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
  onSeek: (seconds: number) => void;
  onFindingSelected: (findingId: string) => void;
  onFindingDecisionSaved: (findingId: string, status: ReviewFindingStatus) => void;
  onRetryFindings: () => void;
}) {
  const [project, setProject] = useState<ProjectResponse | null>(null);
  const [projectState, setProjectState] = useState<"loading" | "loaded" | "error">("loading");
  const [projectError, setProjectError] = useState("");
  const [rights, setRights] = useState<LabelRightsChecklistData>(EMPTY_CHECKLIST);
  const [rightsLoadState, setRightsLoadState] = useState<"loading" | "loaded" | "error">("loading");
  const [rightsError, setRightsError] = useState("");
  const [rightsSaving, setRightsSaving] = useState(false);
  const [rightsDirty, setRightsDirty] = useState(false);
  const [rightsSaveMessage, setRightsSaveMessage] = useState("");
  const [versions, setVersions] = useState<VersionSummaryResponse[]>([]);
  const [versionsState, setVersionsState] = useState<"loading" | "loaded" | "error">("loading");
  const [versionsError, setVersionsError] = useState("");
  const [loadAttempt, setLoadAttempt] = useState(0);
  const [decisionSaving, setDecisionSaving] = useState<string | null>(null);
  const [decisionError, setDecisionError] = useState("");
  const [decisionStatuses, setDecisionStatuses] = useState<Record<string, ReviewFindingStatus>>({});
  const [decisionSaved, setDecisionSaved] = useState<Record<string, boolean>>({});
  const [severityFilters, setSeverityFilters] = useState<FindingResponse["severity"][]>(SEVERITIES);
  const [statusFilters, setStatusFilters] = useState<ReviewFindingStatus[]>(REVIEW_STATUSES);
  const [comparisonSelection, setComparisonSelection] = useState({ beforeId: "", afterId: "" });
  const [versionVideoUrls, setVersionVideoUrls] = useState<Record<string, string>>({});
  const [versionVideoErrors, setVersionVideoErrors] = useState<Record<string, string>>({});

  useEffect(() => {
    let active = true;
    setProject(null);
    setProjectState("loading");
    setProjectError("");
    setRights(EMPTY_CHECKLIST);
    setRightsLoadState("loading");
    setRightsError("");
    setRightsDirty(false);
    setRightsSaveMessage("");
    setVersions([]);
    setVersionsState("loading");
    setVersionsError("");

    getProject(projectId)
      .then((response) => {
        if (!active) return;
        setProject(response);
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
        setRightsLoadState("loaded");
      })
      .catch((error: unknown) => {
        if (!active) return;
        setRightsLoadState("error");
        setRightsError(displayError(error, "Could not load label and rights checks. Try again."));
      });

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
  }, [loadAttempt, projectId]);

  useEffect(() => {
    let active = true;
    const selectedVersions = [comparisonSelection.beforeId, comparisonSelection.afterId]
      .map((id) => versions.find((version) => version.asset.id === id))
      .filter((version): version is VersionSummaryResponse => Boolean(version));
    setVersionVideoUrls({});
    setVersionVideoErrors({});
    if (!selectedVersions.length) return;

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
  }, [comparisonSelection.afterId, comparisonSelection.beforeId, versions]);

  useEffect(() => {
    setDecisionStatuses(
      Object.fromEntries(findings.map((finding) => [finding.id, finding.review_status])),
    );
  }, [findings]);

  const sortedFindings = useMemo(
    () =>
      [...findings].sort((a, b) => {
        const order = { must_fix: 0, should_fix: 1, can_accept: 2 };
        return order[a.severity] - order[b.severity] || (findingStart(a) ?? 0) - (findingStart(b) ?? 0);
      }),
    [findings],
  );
  const counts = {
    must_fix: findings.filter((finding) => finding.severity === "must_fix").length,
    should_fix: findings.filter((finding) => finding.severity === "should_fix").length,
    can_accept: findings.filter((finding) => finding.severity === "can_accept").length,
  };
  const technicalState = getAnalysisState(job, REQUIRED_CHECKS);
  const visualState = getAnalysisState(job, ["visual_review"]);
  const creativeState: CheckDisplayState = "Not checked";
  const technicalChecksComplete = allRequiredChecksComplete(job);
  const visualCheck = job ? getCheck(job, "visual_review") : null;
  const rightsComplete =
    rightsLoadState === "loaded" &&
    rights.ai_generated_content !== "not_checked" &&
    RIGHTS_ITEMS.every(({ key }) => rights[key] !== "not_checked");
  const rightsValid =
    rights.ai_generated_content !== "present" || rights.ai_generated_components.length > 0;
  const hasMustFix = counts.must_fix > 0;
  const reviewState = job?.status === "failed" || job?.status === "cancelled"
    ? "Stop / hold"
    : hasMustFix
      ? "Fix first"
      : technicalChecksComplete && visualCheck?.status === "complete" && rightsComplete
        ? "Human review required"
        : "Review incomplete";
  const verdictExplanation = hasMustFix
    ? "Review the must-fix findings. Human approval remains required."
    : job?.status === "failed"
      ? "Checks failed. Resolve the error and run them again."
      : job?.status === "cancelled"
        ? "Checks were cancelled and have not completed."
        : !technicalChecksComplete
          ? "One or more technical checks are incomplete."
          : visualCheck?.status !== "complete"
            ? visualCheck?.message || "Visual review is incomplete; creative effectiveness has not been assessed."
            : !rightsComplete
              ? "Confirm the label and rights checklist before a human reviewer decides."
              : "All available checks are recorded. A human reviewer must make the final decision.";
  const filteredFindings = sortedFindings.filter(
    (finding) =>
      severityFilters.includes(finding.severity) &&
      statusFilters.includes(decisionStatuses[finding.id] ?? finding.review_status),
  );
  const groupedFindings: { id: AnalysisGroup; title: string; state: CheckDisplayState; findings: FindingResponse[] }[] = [
    {
      id: "technical",
      title: "Technical Quality",
      state: technicalState,
      findings: filteredFindings.filter((finding) => finding.category === "technical"),
    },
    {
      id: "visual",
      title: "Visual Consistency",
      state: visualState,
      findings: filteredFindings.filter((finding) => finding.category === "visual"),
    },
    { id: "creative", title: "Creative Effectiveness", state: creativeState, findings: [] },
  ];
  const comparisonBefore = versions.find(
    (version) => version.asset.id === comparisonSelection.beforeId,
  );
  const comparisonAfter = versions.find(
    (version) => version.asset.id === comparisonSelection.afterId,
  );
  const currentVersion =
    versions.find((version) => version.asset.id === job?.main_asset_id) ?? null;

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
      setRightsDirty(false);
      setRightsSaveMessage("Label and rights checks saved.");
    } catch (error) {
      setRightsError(displayError(error, "Could not save label and rights checks. Try again."));
    } finally {
      setRightsSaving(false);
    }
  }

  async function saveFindingDecision(findingId: string, status: ReviewFindingStatus) {
    setDecisionSaving(findingId);
    setDecisionError("");
    try {
      await updateFindingDecision(findingId, status);
      setDecisionStatuses((current) => ({ ...current, [findingId]: status }));
      setDecisionSaved((current) => ({ ...current, [findingId]: true }));
      onFindingDecisionSaved(findingId, status);
    } catch (error) {
      setDecisionError(displayError(error, "Could not save this finding status. Try again."));
    } finally {
      setDecisionSaving(null);
    }
  }

  function exportReviewJson() {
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
          checks: job?.check_results_json ?? [],
          findings: findings.map((finding) => ({
            ...finding,
            review_status: decisionStatuses[finding.id] ?? finding.review_status,
          })),
          label_rights_checklist: rights,
        },
        null,
        2,
      ),
    );
  }

  function exportReviewCsv() {
    const header = [
      "project",
      "video_type",
      "version",
      "timestamp_start_seconds",
      "timestamp_end_seconds",
      "severity",
      "problem",
      "evidence",
      "suggested_fix",
      "review_status",
    ];
    const rows = findings.map((finding) => [
      project?.name,
      project?.video_type,
      currentVersion?.asset.version,
      finding.evidence[0]?.start_seconds,
      finding.evidence[0]?.end_seconds,
      finding.severity,
      finding.title,
      finding.evidence.map((item) => item.quote_or_observation).join(" | "),
      finding.suggested_fix,
      decisionStatuses[finding.id] ?? finding.review_status,
    ]);
    const content = [header, ...rows].map((row) => row.map(csvEscape).join(",")).join("\r\n");
    downloadText(`${fileSafeName(project?.name ?? "review")}-findings.csv`, "text/csv;charset=utf-8", content);
  }

  return (
    <div className="review-report">
      <section className="report-export-toolbar" aria-label="Report export">
        <div>
          <strong>{project?.name ?? "Review report"}</strong>
          <p className="small muted">
            {projectState === "loading"
              ? "Loading review context…"
              : projectState === "error"
                ? projectError
                : `${project?.video_type === "meta_ad" ? "Meta ad" : "Brand film"} · ${currentVersion ? `v${currentVersion.asset.version}` : "Video version unavailable"}`}
          </p>
          {projectState === "error" && (
            <button type="button" className="btn ghost" onClick={() => setLoadAttempt((value) => value + 1)}>
              Try again
            </button>
          )}
        </div>
        <div className="report-export-actions">
          <button type="button" className="btn ghost" onClick={() => window.print()}>
            Print / save PDF
          </button>
          <button
            type="button"
            className="btn ghost"
            disabled={projectState !== "loaded"}
            onClick={exportReviewJson}
          >
            Export JSON
          </button>
          <button
            type="button"
            className="btn ghost"
            disabled={projectState !== "loaded"}
            onClick={exportReviewCsv}
          >
            Export CSV
          </button>
        </div>
      </section>

      <section className="report-verdict" aria-label="Review status">
        <div>
          <span className="small muted">Review status</span>
          <h3>{reviewState}</h3>
          <p>{verdictExplanation}</p>
        </div>
        <dl className="finding-counts" aria-label="Finding counts">
          <div className="must-fix">
            <dt>Must fix</dt>
            <dd>{counts.must_fix}</dd>
          </div>
          <div className="should-fix">
            <dt>Should fix</dt>
            <dd>{counts.should_fix}</dd>
          </div>
          <div className="can-accept">
            <dt>Can accept</dt>
            <dd>{counts.can_accept}</dd>
          </div>
        </dl>
      </section>

      <section className="report-timeline" aria-label="Video timeline">
        <div className="section-heading">
          <h3 className="section-title">Video timeline</h3>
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
          <div className="timeline-track" aria-label="Finding positions in the video">
            {sortedFindings.map((finding) => {
              const start = findingStart(finding);
              if (start === null) return null;
              const position = Math.min(100, Math.max(0, (start / timelineDuration) * 100));
              return (
                <button
                  type="button"
                  key={finding.id}
                  className={`timeline-marker ${finding.severity}`}
                  style={{ left: `${position}%` }}
                  aria-label={`${finding.severity.replaceAll("_", " ")} finding at ${start.toFixed(2)} seconds: ${finding.title}`}
                  title={`${finding.severity.replaceAll("_", " ")} · ${start.toFixed(2)}s`}
                  onClick={() => {
                    onSeek(start);
                    onFindingSelected(finding.id);
                  }}
                >
                  <span>{finding.severity.replaceAll("_", " ")} · {start.toFixed(2)}s</span>
                </button>
              );
            })}
          </div>
        ) : (
          <p className="small muted">The video duration is not available, so timeline positions cannot be shown.</p>
        )}
      </section>

      <section className="report-findings" aria-label="Findings">
        <div className="section-heading">
          <h3 className="section-title">Findings</h3>
        </div>
        {decisionError && <p className="error-message" role="alert">{decisionError}</p>}
        {!findingsLoaded ? (
          <div className="small muted" role={findingsError ? "alert" : "status"}>
            <p>
              {findingsError
                ? findingsError
                : job?.status === "queued" || job?.status === "running"
                  ? "Checks are still running. Findings may appear when they finish."
                  : job?.status === "failed"
                    ? "Checks failed. No complete finding set is available."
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
                    {severity.replaceAll("_", " ")}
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
                        ? "No technical or visual findings were recorded by the completed checks. Creative effectiveness was not assessed."
                        : "No findings were recorded, but checks are incomplete. This is not a pass."}
              </p>
            ) : filteredFindings.length === 0 ? (
              <p className="small muted">No findings match the selected filters.</p>
            ) : null}
            {groupedFindings.map((group) => (
              <section className="finding-group" key={group.id} aria-label={group.title}>
                <div className="section-heading">
                  <h4>{group.title}</h4>
                  <span className={`check-state ${checkStateClass(group.state)}`}>{group.state}</span>
                </div>
                {group.id === "creative" ? (
                  <p className="small muted">
                    Creative effectiveness has not been evaluated by the available checks.
                  </p>
                ) : group.findings.length === 0 ? (
                  findings.length > 0 && filteredFindings.length > 0 ? null : (
                    <p className="small muted">
                      {group.state === "Incomplete" || group.state === "In progress"
                        ? "No complete finding set is available for this group."
                        : "No findings recorded for this group."}
                    </p>
                  )
                ) : (
                  <div className="table-scroll" role="region" aria-label={`${group.title} findings`} tabIndex={0}>
                    <table className="table findings-table">
                      <thead>
                        <tr>
                          <th>Time</th>
                          <th>Frame</th>
                          <th>Severity</th>
                          <th>Problem</th>
                          <th>Suggested fix</th>
                          <th>Status</th>
                        </tr>
                      </thead>
                      <tbody>
                        {group.findings.map((finding) => {
                          const start = findingStart(finding);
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
                                      onFindingSelected(finding.id);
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
                                  {finding.severity.replaceAll("_", " ")}
                                </span>
                              </td>
                              <td className="finding-problem">
                                <button
                                  type="button"
                                  className="finding-select-button"
                                  onClick={() => {
                                    if (start !== null) onSeek(start);
                                    onFindingSelected(finding.id);
                                  }}
                                >
                                  {finding.title}
                                </button>
                                <p>{finding.description}</p>
                                {finding.confidence !== null && finding.confidence !== undefined && (
                                  <p className="small muted">Confidence: {Math.round(finding.confidence * 100)}%</p>
                                )}
                                <ul className="finding-evidence">
                                  {finding.evidence.length ? finding.evidence.map((evidence) => (
                                    <li key={evidence.id ?? `${finding.id}-${evidence.start_seconds}`}>
                                      {evidence.start_seconds.toFixed(2)}–{evidence.end_seconds.toFixed(2)}s:{" "}
                                      {evidence.quote_or_observation}
                                    </li>
                                  )) : <li>Evidence is unavailable.</li>}
                                </ul>
                              </td>
                              <td>{finding.suggested_fix || "Suggested fix unavailable."}</td>
                              <td>
                                <label className="visually-hidden" htmlFor={`finding-status-${finding.id}`}>
                                  Status for {finding.title}
                                </label>
                                <select
                                  id={`finding-status-${finding.id}`}
                                  className="select finding-status-select"
                                  value={decisionStatuses[finding.id] ?? finding.review_status}
                                  disabled={decisionSaving === finding.id}
                                  onChange={(event) => {
                                    setDecisionSaved((current) => ({ ...current, [finding.id]: false }));
                                    void saveFindingDecision(finding.id, event.target.value as ReviewFindingStatus);
                                  }}
                                >
                                  <option value="open">Open</option>
                                  <option value="accepted">Accepted</option>
                                  <option value="rejected">Rejected</option>
                                  <option value="intentional">Intentional</option>
                                </select>
                                <span className="finding-status-print">
                                  {decisionStatuses[finding.id] ?? finding.review_status}
                                </span>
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
      </section>

      <section className="report-checks" aria-label="Review checks">
        <h3 className="section-title">Analysis coverage</h3>
        <div className="check-card-grid">
          {[
            {
              title: "Technical Quality",
              state: technicalState,
              detail: `${job?.check_results_json.filter((check) => REQUIRED_CHECKS.includes(check.check_id) && check.status === "complete").length ?? 0} of ${REQUIRED_CHECKS.length} technical checks complete.`,
            },
            {
              title: "Visual Consistency",
              state: visualState,
              detail: visualCheck?.message ?? "Visual frame review is not available.",
            },
            {
              title: "Creative Effectiveness",
              state: creativeState,
              detail: "No applicable effectiveness checks are available yet.",
            },
          ].map(({ title, state, detail }) => (
            <article className="report-check-card" key={title}>
              <h4>{title}</h4>
              <span className={`check-state ${checkStateClass(state)}`}>{state}</span>
              <p>{detail}</p>
            </article>
          ))}
        </div>
        {job?.check_results_json.length ? (
          <ul className="check-detail-list">
            {job.check_results_json.map((check) => (
              <li key={check.check_id}>
                <strong>{check.check_id.replaceAll("_", " ")}</strong>
                <span className={`check-state ${check.status === "complete" ? "checked" : "incomplete"}`}>
                  {check.status === "complete" ? "Checked" : "Incomplete"}
                </span>
                <p>{check.message}</p>
              </li>
            ))}
          </ul>
        ) : (
          <p className="small muted">
            {job?.status === "queued" || job?.status === "running"
              ? "Technical checks are still running."
              : job?.status === "failed"
                ? "Technical checks failed. See the job error for details."
                : "Technical checks have not run."}
          </p>
        )}
      </section>

      <section className="report-rubric" aria-label="Review criteria">
        <div className="section-heading">
          <h3 className="section-title">Review criteria</h3>
          <span className="rubric-score-status">Not scored yet</span>
        </div>
        <p className="small muted">
          {videoType === "meta_ad" ? "Meta ad · Section 4.1" : "Brand film · Section 4.6"}
        </p>
        <p className="small muted">
          These criteria are not scored. Frame observations are limited and do not assess audio or overall effectiveness.
        </p>
        <ul className="rubric-list">
          {REVIEW_RUBRICS[videoType].map((criterion) => (
            <li key={criterion.label}>
              <span>{criterion.label}</span>
              <span>{criterion.weight}%</span>
            </li>
          ))}
        </ul>
      </section>

      <section className="report-rights" aria-label="Label and rights checks">
        <div className="section-heading">
          <h3 className="section-title">Label and rights · Section 7</h3>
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
          For human and legal review. This checklist is not legal advice.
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
            <div className="rights-ai-row">
              <label htmlFor="ai-generated-content">AI-made people, voices, places, products or events</label>
              <select
                id="ai-generated-content"
                className="select"
                value={rights.ai_generated_content}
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
              disabled={!rightsDirty || rightsSaving || !rightsValid}
              onClick={() => void saveRights()}
            >
              {rightsSaving ? "Saving…" : "Save checklist"}
            </button>
          </>
        )}
      </section>

      <section className="report-versions" aria-label="Version history">
        <div className="section-heading">
          <h3 className="section-title">Version history</h3>
        </div>
        {versionsState === "loading" ? (
          <p className="small muted" role="status">Loading versions…</p>
        ) : versionsState === "error" ? (
          <div className="error-message" role="alert">
            <p>{versionsError}</p>
            <button type="button" className="btn ghost" onClick={() => setLoadAttempt((value) => value + 1)}>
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
                  <span className="small muted">
                    {version.job?.status === "completed"
                      ? "Checks complete"
                      : version.job?.status === "failed"
                        ? "Checks failed"
                        : version.job?.status === "running" || version.job?.status === "queued"
                          ? "Checks in progress"
                          : "Not checked"}
                  </span>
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
                    <option key={version.asset.id} value={version.asset.id} disabled={version.asset.id === comparisonSelection.afterId}>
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
                    <option key={version.asset.id} value={version.asset.id} disabled={version.asset.id === comparisonSelection.beforeId}>
                      v{version.asset.version}
                    </option>
                  ))}
                </select>
              </label>
            </div>
            {comparisonBefore && comparisonAfter ? (
              <>
                <p className="small muted">
                  Findings are not classified as fixed, remaining or new because historical review-context snapshots are unavailable.
                </p>
                <div className="version-preview-grid">
                  {[comparisonBefore, comparisonAfter].map((version) => (
                    <article className="version-preview" key={version.asset.id}>
                      <div className="version-heading">
                        <strong>v{version.asset.version}</strong>
                        <span>{version.asset.original_filename}</span>
                        <span className="small muted">
                          {version.job?.status === "completed"
                            ? "Checks complete"
                            : version.job?.status === "failed"
                              ? "Checks failed"
                              : version.job?.status === "running" || version.job?.status === "queued"
                                ? "Checks in progress"
                                : "Not checked"}
                        </span>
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
                          {version.findings.map((finding) => (
                            <li key={finding.id}>
                              <span className={`finding-severity ${finding.severity}`}>
                                {finding.severity.replaceAll("_", " ")}
                              </span>
                              <span>{finding.title}</span>
                              <span className="small muted">{finding.review_status}</span>
                            </li>
                          ))}
                        </ul>
                      ) : (
                        <p className="small muted">
                          {version.job?.status === "completed"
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
    </div>
  );
}
