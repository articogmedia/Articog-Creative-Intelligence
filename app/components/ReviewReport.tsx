"use client";

import { useEffect, useMemo, useState } from "react";
import FindingThumbnail from "./FindingThumbnail";
import {
  getLabelRightsChecklist,
  getProjectVersionHistory,
  updateFindingDecision,
  saveLabelRightsChecklist,
  type AIGeneratedComponent,
  type AIGeneratedContentStatus,
  type FindingResponse,
  type LabelRightsChecklistData,
  type ReviewJobResponse,
  type RightsCheckStatus,
  type VersionSummaryResponse,
} from "../lib/api";
import { REVIEW_RUBRICS } from "../reviews/rubrics";

type VideoType = "meta_ad" | "brand_film";
type ReviewFindingStatus = FindingResponse["review_status"];
type CheckDisplayState = "Checked" | "Failed" | "Incomplete" | "Not checked";

const REQUIRED_CHECKS = ["metadata", "black_frames", "frozen_frames", "silence", "loudness"];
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

function getCheckDisplayState(
  job: ReviewJobResponse | null,
  checks: string[],
  findings: FindingResponse[],
): CheckDisplayState {
  if (!job || job.status === "queued" || job.status === "running") return "Not checked";
  if (job.status !== "completed") return "Incomplete";

  const results = checks.map((checkId) =>
    job.check_results_json.find((check) => check.check_id === checkId),
  );
  if (results.some((result) => !result || result.status === "incomplete")) return "Incomplete";
  if (findings.length > 0) return "Failed";
  return "Checked";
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

function versionFindings(version: VersionSummaryResponse): Map<string, FindingResponse> {
  return new Map(version.findings.map((finding) => [finding.comparison_key, finding]));
}

function versionChanges(before: VersionSummaryResponse, after: VersionSummaryResponse) {
  const previous = versionFindings(before);
  const current = versionFindings(after);
  const changes: { label: string; finding: FindingResponse }[] = [];

  for (const [key, finding] of previous) {
    const currentFinding = current.get(key);
    if (!currentFinding) {
      changes.push({ label: "Fixed · not detected in newer check", finding });
    } else {
      const state =
        currentFinding.review_status === "open"
          ? "Still open"
          : `Still present · ${currentFinding.review_status}`;
      changes.push({ label: state, finding: currentFinding });
    }
  }
  for (const [key, finding] of current) {
    if (!previous.has(key)) changes.push({ label: "New", finding });
  }
  return changes;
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
  onFindingDecisionSaved,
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
  onFindingDecisionSaved: (findingId: string, status: ReviewFindingStatus) => void;
}) {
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

  useEffect(() => {
    let active = true;
    setRights(EMPTY_CHECKLIST);
    setRightsLoadState("loading");
    setRightsError("");
    setRightsDirty(false);
    setRightsSaveMessage("");
    setVersions([]);
    setVersionsState("loading");
    setVersionsError("");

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
        setVersions([...response.versions].sort((a, b) => a.asset.version - b.asset.version));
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
  const metadataFindings = findings.filter((finding) =>
    [
      "VIDEO_DURATION_",
      "VIDEO_RESOLUTION_",
      "VIDEO_ASPECT_RATIO_",
      "VIDEO_FRAME_RATE_",
    ].some((prefix) => finding.code.startsWith(prefix)),
  );
  const brokenFindings = findings.filter(
    (finding) => finding.category === "technical" && !metadataFindings.includes(finding),
  );
  const fileState = getCheckDisplayState(job, ["metadata"], metadataFindings);
  const brokenState = getCheckDisplayState(
    job,
    ["black_frames", "frozen_frames", "silence", "loudness"],
    brokenFindings,
  );
  const allChecksComplete = allRequiredChecksComplete(job);
  const rightsComplete =
    rightsLoadState === "loaded" &&
    rights.ai_generated_content !== "not_checked" &&
    RIGHTS_ITEMS.every(({ key }) => rights[key] !== "not_checked");
  const rightsValid =
    rights.ai_generated_content !== "present" || rights.ai_generated_components.length > 0;
  const checksIncomplete =
    !allChecksComplete || rightsLoadState !== "loaded" || !rightsComplete;
  const hasMustFix = counts.must_fix > 0;
  const hasShouldFix = counts.should_fix > 0;
  const verdict = hasMustFix
    ? "Stop / hold"
    : checksIncomplete
      ? "Stop / hold"
      : hasShouldFix
        ? "Fix first"
        : "Stop / hold";
  const verdictExplanation = hasMustFix
    ? "A must-fix finding needs review before this can proceed."
    : !allChecksComplete
      ? "One or more technical checks are incomplete. This is not a pass."
      : rightsLoadState !== "loaded"
        ? "Label and rights checks could not be confirmed. This is not a pass."
        : !rightsComplete
          ? "Label and rights checks still need human confirmation. This is not a pass."
          : hasShouldFix
            ? "Findings need review before this can proceed."
            : "Frame observations do not assess overall creative effectiveness. No approval verdict is available.";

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
      onFindingDecisionSaved(findingId, status);
    } catch (error) {
      setDecisionError(displayError(error, "Could not save this finding status. Try again."));
    } finally {
      setDecisionSaving(null);
    }
  }

  return (
    <div className="review-report">
      <section className="report-verdict" aria-label="Review verdict">
        <div>
          <span className="small muted">Verdict</span>
          <h3>{verdict}</h3>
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
                  onClick={() => onSeek(start)}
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
          <p className="small muted" role="status">
            {findingsError
              ? "Findings could not be loaded. Try again."
              : job?.status === "queued" || job?.status === "running"
              ? "Findings will appear when technical checks finish."
              : job?.status === "failed"
                ? "No findings are available because technical checks failed."
                : job?.status === "cancelled"
                  ? "No findings are available because technical checks were cancelled."
                  : "Loading findings…"}
          </p>
        ) : sortedFindings.length === 0 ? (
          <p className="small muted">
            {allRequiredChecksComplete(job)
              ? "No findings were recorded by the completed technical checks. Creative effectiveness was not assessed."
              : "No findings were recorded, but one or more checks are incomplete. This is not a pass."}
          </p>
        ) : (
          <div className="table-scroll" role="region" aria-label="Finding details" tabIndex={0}>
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
                {sortedFindings.map((finding) => {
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
                            onClick={() => onSeek(start)}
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
                        <strong>{finding.title}</strong>
                        <p>{finding.description}</p>
                        <ul className="finding-evidence">
                          {finding.evidence.map((evidence) => (
                            <li key={evidence.id ?? `${finding.id}-${evidence.start_seconds}`}>
                              {evidence.start_seconds.toFixed(2)}–{evidence.end_seconds.toFixed(2)}s:{" "}
                              {evidence.quote_or_observation}
                            </li>
                          ))}
                        </ul>
                      </td>
                      <td>{finding.suggested_fix}</td>
                      <td>
                        <label className="visually-hidden" htmlFor={`finding-status-${finding.id}`}>
                          Status for {finding.title}
                        </label>
                        <select
                          id={`finding-status-${finding.id}`}
                          className="select finding-status-select"
                          value={decisionStatuses[finding.id] ?? finding.review_status}
                          disabled={decisionSaving === finding.id}
                          onChange={(event) =>
                            void saveFindingDecision(finding.id, event.target.value as ReviewFindingStatus)
                          }
                        >
                          <option value="open">Open</option>
                          <option value="accepted">Accepted</option>
                          <option value="rejected">Rejected</option>
                          <option value="intentional">Intentional</option>
                        </select>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <section className="report-checks" aria-label="Review checks">
        <h3 className="section-title">Checks</h3>
        <div className="check-card-grid">
          {[
            { title: "Is the file correct?", state: fileState },
            { title: "Is anything broken?", state: brokenState },
            { title: "Does it do its job?", state: "Not checked" as CheckDisplayState },
          ].map(({ title, state }) => (
            <article className="report-check-card" key={title}>
              <h4>{title}</h4>
              <span className={`check-state ${checkStateClass(state)}`}>{state}</span>
              {title === "Does it do its job?" && (
                <p>Frame observations do not score criteria or determine overall effectiveness.</p>
              )}
            </article>
          ))}
        </div>
        {job?.check_results_json.length ? (
          <ul className="check-detail-list">
            {job.check_results_json.map((check) => (
              <li key={check.check_id}>
                <strong>{check.check_id.replaceAll("_", " ")}</strong>
                <span className={`check-state ${check.status}`}>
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
            {versions.slice(1).map((after, index) => {
              const before = versions[index];
              const canCompare =
                allRequiredChecksComplete(before.job) && allRequiredChecksComplete(after.job);
              return (
                <article className="version-comparison" key={`${before.asset.id}-${after.asset.id}`}>
                  <h4>v{before.asset.version} to v{after.asset.version}</h4>
                  {!canCompare ? (
                    <p className="small muted">
                      Comparison unavailable because both versions need completed technical checks.
                    </p>
                  ) : (
                    <>
                      <p className="small muted">
                        “Not detected” means the newer completed check did not find the same measured issue.
                      </p>
                      {versionChanges(before, after).length === 0 ? (
                        <p className="small muted">No measured finding changes were recorded.</p>
                      ) : (
                        <ul>
                          {versionChanges(before, after).map(({ label, finding }, changeIndex) => (
                            <li key={`${finding.comparison_key}-${changeIndex}`}>
                              <span>{label}</span>
                              <span className={`finding-severity ${finding.severity}`}>
                                {finding.severity.replaceAll("_", " ")}
                              </span>
                              <span>{finding.title}</span>
                            </li>
                          ))}
                        </ul>
                      )}
                    </>
                  )}
                </article>
              );
            })}
          </div>
        )}
      </section>
    </div>
  );
}
