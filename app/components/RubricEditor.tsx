"use client";

import { useEffect, useMemo, useState } from "react";
import {
  getRubrics,
  saveRubricVersion,
  type AuthUserResponse,
  type RubricProfileResponse,
} from "../lib/api";
import { getVideoTypeLabel, VIDEO_TYPES } from "../reviews/types";

type RubricId = RubricProfileResponse["rubric_id"];

function latestRubric(
  profiles: RubricProfileResponse[],
  rubricId: RubricId,
): RubricProfileResponse | null {
  return profiles
    .filter((profile) => profile.rubric_id === rubricId)
    .sort((first, second) => second.version - first.version)[0] ?? null;
}

function totalsValid(profile: RubricProfileResponse): boolean {
  return (
    profile.criteria.reduce((total, criterion) => total + criterion.weight, 0) === 100 &&
    Object.values(profile.objective_weights).every(
      (weights) => Object.keys(weights).length === profile.criteria.length &&
        Object.values(weights).reduce((total, weight) => total + weight, 0) === 100,
    )
  );
}

export default function RubricEditor({
  currentUser,
  demoMode,
}: {
  currentUser: AuthUserResponse | null;
  demoMode: boolean;
}) {
  const [profiles, setProfiles] = useState<RubricProfileResponse[]>([]);
  const [rubricId, setRubricId] = useState<RubricId>("meta_ad");
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");

  const profile = useMemo(
    () => latestRubric(profiles, rubricId),
    [profiles, rubricId],
  );

  async function loadProfiles() {
    setError("");
    setLoading(true);
    try {
      setProfiles(await getRubrics());
    } catch {
      setError("Rubric versions could not be loaded. Select Reload rubrics to try again.");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    if (!demoMode && ["admin", "creative_director"].includes(currentUser?.role ?? "")) {
      void loadProfiles();
    } else {
      setLoading(false);
    }
  }, [currentUser?.role, demoMode]);

  function updateCriterionWeight(criterionId: string, value: string) {
    if (!profile) return;
    const weight = value === "" ? 0 : Number(value);
    setProfiles((current) =>
      current.map((item) =>
        item.rubric_id !== rubricId || item.version !== profile.version
          ? item
          : {
              ...item,
              criteria: item.criteria.map((criterion) =>
                criterion.id === criterionId ? { ...criterion, weight } : criterion,
              ),
            },
      ),
    );
    setMessage("");
  }

  function updateObjectiveWeight(
    objective: string,
    criterionId: string,
    value: string,
  ) {
    if (!profile) return;
    const weight = value === "" ? 0 : Number(value);
    setProfiles((current) =>
      current.map((item) =>
        item.rubric_id !== rubricId || item.version !== profile.version
          ? item
          : {
              ...item,
              objective_weights: {
                ...item.objective_weights,
                [objective]: {
                  ...item.objective_weights[objective],
                  [criterionId]: weight,
                },
              },
            },
      ),
    );
    setMessage("");
  }

  async function createVersion() {
    if (!profile || !totalsValid(profile)) {
      setError("Each criterion weight set must total 100 before saving.");
      return;
    }
    setSaving(true);
    setError("");
    setMessage("");
    try {
      const saved = await saveRubricVersion(profile);
      setProfiles((current) => [...current, saved]);
      setMessage(`Saved as rubric version ${saved.version}. Existing versions were not changed.`);
    } catch {
      setError("The new rubric version could not be saved.");
    } finally {
      setSaving(false);
    }
  }

  if (demoMode || !["admin", "creative_director"].includes(currentUser?.role ?? "")) {
    return (
      <section className="card" aria-label="Rubric editor access">
        <h2 className="section-title">Rubric editor unavailable</h2>
        <p className="small muted">
          Ask a workspace admin or creative director to manage rubric versions.
        </p>
      </section>
    );
  }

  return (
    <section className="projects-section" aria-label="Rubric editor">
      <div className="projects-toolbar">
        <label>
          <span>Rubric</span>
          <select
            className="select"
            value={rubricId}
            onChange={(event) => {
              setRubricId(event.target.value as RubricId);
              setError("");
              setMessage("");
            }}
          >
            {VIDEO_TYPES.filter((videoType) => videoType.id !== "feature_film").map((videoType) => (
              <option key={videoType.id} value={videoType.id}>
                {getVideoTypeLabel(videoType.id)}
              </option>
            ))}
          </select>
        </label>
        <div>
          <span className="small muted">Active version</span>
          <p className="section-title">{profile ? `v${profile.version}` : "Unavailable"}</p>
        </div>
        <div>
          <span className="small muted">Criterion total</span>
          <p className="section-title">
            {profile?.criteria.reduce((total, criterion) => total + criterion.weight, 0) ?? 0} / 100
          </p>
        </div>
        <button
          type="button"
          className="btn ghost"
          onClick={() => void loadProfiles()}
          disabled={loading || saving}
        >
          Reload rubrics
        </button>
      </div>

      {error && <p className="error-message" role="alert">{error}</p>}
      {message && <p className="small muted" role="status">{message}</p>}
      {loading ? (
        <p className="small muted" role="status">Loading rubric versions. Please wait.</p>
      ) : !profile ? (
        !error && (
          <p className="small muted" role="status">
            No rubric version is available. Select Reload rubrics to try again.
          </p>
        )
      ) : (
        <>
          <section className="card" aria-labelledby="default-weights-title">
            <div className="section-heading">
              <h2 className="section-title" id="default-weights-title">Default criterion weights</h2>
              <span className="rubric-score-status">
                {profile.criteria.reduce((total, criterion) => total + criterion.weight, 0)} / 100
              </span>
            </div>
            <ul className="rubric-list">
              {profile.criteria.map((criterion) => (
                <li key={criterion.id}>
                  <span>
                    <strong>{criterion.label}</strong>
                    <br />
                    <span className="small muted">{criterion.id}</span>
                  </span>
                  <label>
                    <span className="sr-only">{criterion.label} default weight</span>
                    <input
                      className="input"
                      type="number"
                      min="0"
                      max="100"
                      step="1"
                      value={criterion.weight}
                      onChange={(event) => updateCriterionWeight(criterion.id, event.target.value)}
                    />
                  </label>
                </li>
              ))}
            </ul>
          </section>

          {((profile.evidence_requirements ?? []).length > 0 ||
            (profile.profile_guidance ?? []).length > 0 ||
            profile.stop_hold_rules.length > 0) && (
            <section className="card" aria-label="Rubric evidence and rules">
              {(profile.evidence_requirements ?? []).length > 0 && (
                <>
                  <h2 className="section-title">Evidence to provide</h2>
                  <ul>
                    {(profile.evidence_requirements ?? []).map((requirement) => (
                      <li key={requirement}>{requirement}</li>
                    ))}
                  </ul>
                </>
              )}
              {profile.stop_hold_rules.length > 0 && (
                <>
                  <h2 className="section-title">Stop / hold rules</h2>
                  <ul>
                    {profile.stop_hold_rules.map((rule) => (
                      <li key={rule.id}>{rule.label}</li>
                    ))}
                  </ul>
                </>
              )}
              {(profile.profile_guidance ?? []).length > 0 && (
                <>
                  <h2 className="section-title">Profile guidance</h2>
                  <ul>
                    {(profile.profile_guidance ?? []).map((guidance) => (
                      <li key={guidance}>{guidance}</li>
                    ))}
                  </ul>
                </>
              )}
            </section>
          )}

          {rubricId === "meta_ad" && (
            <section className="card" aria-labelledby="objective-weights-title">
              <div className="section-heading">
                <h2 className="section-title" id="objective-weights-title">Meta Ad objective weights</h2>
              </div>
              {Object.entries(profile.objective_weights).map(([objective, weights]) => (
                <section key={objective} aria-label={`${objective} objective weights`}>
                  <div className="section-heading">
                    <h3 className="section-title">{objective.replaceAll("_", " ")}</h3>
                    <span className="rubric-score-status">
                      {Object.values(weights).reduce((total, weight) => total + weight, 0)} / 100
                    </span>
                  </div>
                  <ul className="rubric-list">
                    {profile.criteria.map((criterion) => (
                      <li key={criterion.id}>
                        <span>{criterion.label}</span>
                        <label>
                          <span className="sr-only">{objective} {criterion.label} weight</span>
                          <input
                            className="input"
                            type="number"
                            min="0"
                            max="100"
                            step="1"
                            value={weights[criterion.id] ?? 0}
                            onChange={(event) =>
                              updateObjectiveWeight(objective, criterion.id, event.target.value)
                            }
                          />
                        </label>
                      </li>
                    ))}
                  </ul>
                </section>
              ))}
            </section>
          )}

          <div className="section-heading">
            <p className="small muted">
              Saving creates a new immutable version; reviews already using older versions stay unchanged.
            </p>
            <button
              type="button"
              className="btn primary"
              onClick={() => void createVersion()}
              disabled={saving || !totalsValid(profile)}
            >
              {saving ? "Saving…" : `Save as v${profile.version + 1}`}
            </button>
          </div>
        </>
      )}
    </section>
  );
}
