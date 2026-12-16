"use client";

import { useCallback, useEffect, useState } from "react";
import {
  getFilmContinuityLedger,
  getFilmReviewGuidance,
  getFilmSceneExportPath,
  getFilmScenes,
  saveFilmScene,
  updateFilmSceneDecision,
  type FilmContinuityConflictResponse,
  type FilmSceneInput,
  type FilmSceneResponse,
  type FilmReviewGuidanceResponse,
  type UserRole,
} from "../lib/api";

const EMPTY_SCENE: FilmSceneInput = {
  story_order: 0,
  story_time: null,
  screen_time_start_seconds: null,
  screen_time_end_seconds: null,
  source_pts_start_seconds: null,
  source_pts_end_seconds: null,
  source_take: null,
  shot_ids: [],
  characters: [],
  costume: [],
  props: [],
  injuries: [],
  location: null,
  time_of_day: null,
  weather: null,
  screen_direction: null,
  action_state: {},
  narrative_knowledge: [],
  reference_ids: [],
  evidence_frames: [],
  approved_exceptions: [],
  continuity_start: {},
  continuity_end: {},
  summary: "",
  timecode_mode: "non_drop_frame",
  decision: "discuss",
};

function splitList(value: string): string[] {
  return value.split(",").map((item) => item.trim()).filter(Boolean);
}

function sceneInput(scene: FilmSceneResponse): FilmSceneInput {
  return {
    story_order: scene.story_order,
    story_time: scene.story_time,
    screen_time_start_seconds: scene.screen_time_start_seconds,
    screen_time_end_seconds: scene.screen_time_end_seconds,
    source_pts_start_seconds: scene.source_pts_start_seconds,
    source_pts_end_seconds: scene.source_pts_end_seconds,
    source_take: scene.source_take,
    shot_ids: scene.shot_ids,
    characters: scene.characters,
    costume: scene.costume,
    props: scene.props,
    injuries: scene.injuries,
    location: scene.location,
    time_of_day: scene.time_of_day,
    weather: scene.weather,
    screen_direction: scene.screen_direction,
    action_state: scene.action_state,
    narrative_knowledge: scene.narrative_knowledge,
    reference_ids: scene.reference_ids,
    evidence_frames: scene.evidence_frames,
    approved_exceptions: scene.approved_exceptions,
    continuity_start: scene.continuity_start,
    continuity_end: scene.continuity_end,
    summary: scene.summary,
    timecode_mode: scene.timecode_mode,
    decision: scene.decision,
  };
}

function parseState(value: string, label: string): Record<string, string> {
  const parsed: unknown = JSON.parse(value || "{}");
  if (
    typeof parsed !== "object" ||
    parsed === null ||
    Array.isArray(parsed) ||
    !Object.values(parsed).every((item) => typeof item === "string")
  ) {
    throw new Error(`${label} must be a JSON object with text values.`);
  }
  return Object.fromEntries(
    Object.entries(parsed).map(([key, item]) => {
      if (typeof item !== "string") {
        throw new Error(`${label} must be a JSON object with text values.`);
      }
      return [key, item];
    }),
  );
}

export default function FilmReviewPanel({
  projectId,
  currentUserRole,
  demoMode,
}: {
  projectId: string;
  currentUserRole: UserRole | null;
  demoMode: boolean;
}) {
  const [scenes, setScenes] = useState<FilmSceneResponse[]>([]);
  const [ledger, setLedger] = useState<FilmContinuityConflictResponse[]>([]);
  const [guidance, setGuidance] = useState<FilmReviewGuidanceResponse | null>(null);
  const [selectedId, setSelectedId] = useState("");
  const [sceneId, setSceneId] = useState("");
  const [storyOrder, setStoryOrder] = useState("0");
  const [summary, setSummary] = useState("");
  const [location, setLocation] = useState("");
  const [characters, setCharacters] = useState("");
  const [continuityStart, setContinuityStart] = useState("{}");
  const [continuityEnd, setContinuityEnd] = useState("{}");
  const [timecodeMode, setTimecodeMode] = useState<"drop_frame" | "non_drop_frame">("non_drop_frame");
  const [decisionReason, setDecisionReason] = useState("");
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [exportingPdf, setExportingPdf] = useState(false);
  const [error, setError] = useState("");

  const canManage = ["admin", "producer", "editor", "creative_director"].includes(currentUserRole ?? "");
  const canAdjudicate = ["admin", "creative_director"].includes(currentUserRole ?? "");

  const load = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const [nextScenes, nextLedger, nextGuidance] = await Promise.all([
        getFilmScenes(projectId),
        getFilmContinuityLedger(projectId),
        getFilmReviewGuidance(),
      ]);
      setScenes(nextScenes);
      setLedger(nextLedger);
      setGuidance(nextGuidance);
      setSelectedId((current) =>
        current && !nextScenes.some((scene) => scene.scene_id === current) ? "" : current,
      );
    } catch {
      setError("Film scenes could not be loaded. Check access and try again.");
    } finally {
      setLoading(false);
    }
  }, [projectId]);

  useEffect(() => {
    if (demoMode || currentUserRole === "client") {
      setLoading(false);
      return;
    }
    void load();
  }, [currentUserRole, demoMode, load]);

  function chooseScene(scene: FilmSceneResponse) {
    setSelectedId(scene.scene_id);
    setSceneId(scene.scene_id);
    setStoryOrder(String(scene.story_order));
    setSummary(scene.summary);
    setLocation(scene.location ?? "");
    setCharacters(scene.characters.join(", "));
    setContinuityStart(JSON.stringify(scene.continuity_start, null, 2));
    setContinuityEnd(JSON.stringify(scene.continuity_end, null, 2));
    setTimecodeMode(scene.timecode_mode);
    setDecisionReason(scene.intentional_reason ?? "");
  }

  async function saveScene() {
    setError("");
    let startState: Record<string, string>;
    let endState: Record<string, string>;
    try {
      startState = parseState(continuityStart, "Start state");
      endState = parseState(continuityEnd, "End state");
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "Continuity states are invalid.");
      return;
    }
    setSaving(true);
    try {
      const existing = scenes.find((scene) => scene.scene_id === selectedId);
      await saveFilmScene(projectId, sceneId.trim(), {
        ...(existing ? sceneInput(existing) : EMPTY_SCENE),
        story_order: Number(storyOrder),
        summary,
        location: location || null,
        characters: splitList(characters),
        continuity_start: startState,
        continuity_end: endState,
        timecode_mode: timecodeMode,
      });
      setSelectedId(sceneId.trim());
      await load();
    } catch {
      setError("The scene could not be saved. Check the scene ID and your project role.");
    } finally {
      setSaving(false);
    }
  }

  async function saveDecision(
    targetSceneId: string,
    decision: "keep" | "discuss" | "fix",
    reason?: string,
  ) {
    if (!targetSceneId) return;
    setError("");
    setSaving(true);
    try {
      await updateFilmSceneDecision(
        projectId,
        targetSceneId,
        decision,
        decision === "keep" ? reason : undefined,
      );
      await load();
    } catch {
      setError(
        decision === "keep"
          ? "Keep requires a creative director and a written reason."
          : "The scene decision could not be saved.",
      );
    } finally {
      setSaving(false);
    }
  }

  async function setDecision(decision: "keep" | "discuss" | "fix") {
    await saveDecision(
      selectedId,
      decision,
      decision === "keep" ? decisionReason : undefined,
    );
  }

  async function exportPdf() {
    setError("");
    setExportingPdf(true);
    try {
      const { jsPDF } = await import("jspdf");
      const pdf = new jsPDF({ unit: "pt", format: "a4" });
      scenes.forEach((scene, index) => {
        if (index > 0) pdf.addPage();
        pdf.setFontSize(16);
        pdf.text(`Scene ${scene.story_order + 1}: ${scene.scene_id}`, 44, 52);
        pdf.setFontSize(11);
        const lines = pdf.splitTextToSize(
          [
            `Decision: ${scene.decision}`,
            `Story time: ${scene.story_time ?? "Not supplied"}`,
            `Source PTS: ${scene.source_pts_start_seconds ?? "?"}–${scene.source_pts_end_seconds ?? "?"} seconds (${scene.timecode_mode})`,
            `Summary: ${scene.summary || "Not supplied"}`,
            `Location: ${scene.location ?? "Not supplied"}`,
            `Characters: ${scene.characters.join(", ") || "Not supplied"}`,
            scene.intentional_reason ? `Director's reason: ${scene.intentional_reason}` : "",
          ].filter(Boolean).join("\n"),
          520,
        );
        for (let offset = 0; offset < lines.length; offset += 40) {
          if (offset > 0) pdf.addPage();
          pdf.text(lines.slice(offset, offset + 40), 44, offset > 0 ? 52 : 78);
        }
      });
      pdf.save(`${projectId}-film-scenes.pdf`);
    } catch {
      setError("The scene-indexed PDF could not be created.");
    } finally {
      setExportingPdf(false);
    }
  }

  if (demoMode || currentUserRole === "client") return null;

  const selected = scenes.find((scene) => scene.scene_id === selectedId) ?? null;
  return (
    <section className="card film-review-panel" aria-labelledby="film-review-title">
      <div className="projects-toolbar">
        <div>
          <h2 className="section-title" id="film-review-title">Film scenes and continuity</h2>
          <p className="small muted">
            Scenes are ordered by story event, not file order. These tools organize evidence;
            they do not approve the film or calculate a score.
          </p>
        </div>
        <div className="film-export-links" aria-label="Export scene review">
          <a className="btn ghost" href={getFilmSceneExportPath(projectId, "json")}>JSON</a>
          <a className="btn ghost" href={getFilmSceneExportPath(projectId, "csv")}>CSV</a>
          <button type="button" className="btn ghost" disabled={exportingPdf || !scenes.length} onClick={() => void exportPdf()}>
            {exportingPdf ? "Creating PDF…" : "PDF"}
          </button>
        </div>
      </div>
      {error && <p className="error-message" role="alert">{error}</p>}
      {loading ? (
        <p role="status">Loading scene list…</p>
      ) : (
        <div className="film-review-layout">
          <nav aria-label="Film scene map">
            <h3 className="section-title">Scene map</h3>
            {scenes.length ? (
              <ol className="film-scene-list">
                {scenes.map((scene) => (
                  <li key={scene.scene_id}>
                    <button
                      type="button"
                      className="btn ghost"
                      aria-current={scene.scene_id === selectedId ? "true" : undefined}
                      onClick={() => chooseScene(scene)}
                    >
                      {scene.story_order + 1}. {scene.scene_id} · {scene.decision}
                    </button>
                  </li>
                ))}
              </ol>
            ) : (
              <p className="small muted">No scenes have been added.</p>
            )}
          </nav>
          <div className="film-scene-detail">
            <h3 className="section-title">{selected ? `Scene ${selected.scene_id}` : "Scene details"}</h3>
            {canManage ? (
              <div className="film-scene-form">
                <label className="field" htmlFor="film-scene-id">
                  <span>Scene ID</span>
                  <input id="film-scene-id" className="input" value={sceneId} onChange={(event) => setSceneId(event.target.value)} />
                </label>
                <label className="field" htmlFor="film-story-order">
                  <span>Story-event order</span>
                  <input id="film-story-order" className="input" type="number" min="0" value={storyOrder} onChange={(event) => setStoryOrder(event.target.value)} />
                </label>
                <label className="field" htmlFor="film-scene-summary">
                  <span>Scene summary</span>
                  <textarea id="film-scene-summary" className="textarea" value={summary} onChange={(event) => setSummary(event.target.value)} />
                </label>
                <label className="field" htmlFor="film-scene-location">
                  <span>Location</span>
                  <input id="film-scene-location" className="input" value={location} onChange={(event) => setLocation(event.target.value)} />
                </label>
                <label className="field" htmlFor="film-scene-characters">
                  <span>Characters (comma separated)</span>
                  <input id="film-scene-characters" className="input" value={characters} onChange={(event) => setCharacters(event.target.value)} />
                </label>
                <label className="field" htmlFor="film-continuity-start">
                  <span>Continuity start state (JSON)</span>
                  <textarea id="film-continuity-start" className="textarea" value={continuityStart} onChange={(event) => setContinuityStart(event.target.value)} />
                </label>
                <label className="field" htmlFor="film-continuity-end">
                  <span>Continuity end state (JSON)</span>
                  <textarea id="film-continuity-end" className="textarea" value={continuityEnd} onChange={(event) => setContinuityEnd(event.target.value)} />
                </label>
                <label className="field" htmlFor="film-timecode-mode">
                  <span>Source timecode</span>
                  <select id="film-timecode-mode" className="select" value={timecodeMode} onChange={(event) => setTimecodeMode(event.target.value as typeof timecodeMode)}>
                    <option value="non_drop_frame">Non-drop-frame</option>
                    <option value="drop_frame">Drop-frame</option>
                  </select>
                </label>
                <button type="button" className="btn primary" disabled={saving || !sceneId.trim()} onClick={() => void saveScene()}>
                  {saving ? "Saving…" : "Save scene"}
                </button>
              </div>
            ) : (
              <p className="small muted">Your role can view scenes but cannot edit them.</p>
            )}
            {selected && (
              <div className="film-scene-adjudication">
                <dl className="film-scene-metadata">
                  <dt>Story time</dt><dd>{selected.story_time ?? "Not supplied"}</dd>
                  <dt>Screen time</dt>
                  <dd>{selected.screen_time_start_seconds ?? "?"}–{selected.screen_time_end_seconds ?? "?"}s</dd>
                  <dt>Source PTS and timecode</dt>
                  <dd>{selected.source_pts_start_seconds ?? "?"}–{selected.source_pts_end_seconds ?? "?"}s · {selected.timecode_mode}</dd>
                  <dt>Shot IDs</dt><dd>{selected.shot_ids.join(", ") || "Not supplied"}</dd>
                  <dt>Source take</dt><dd>{selected.source_take ?? "Not supplied"}</dd>
                  <dt>Costume and props</dt>
                  <dd>{[...selected.costume, ...selected.props].join(", ") || "Not supplied"}</dd>
                  <dt>Injuries</dt><dd>{selected.injuries.join(", ") || "Not supplied"}</dd>
                  <dt>Time of day and weather</dt>
                  <dd>{[selected.time_of_day, selected.weather].filter(Boolean).join(" · ") || "Not supplied"}</dd>
                  <dt>Screen direction</dt><dd>{selected.screen_direction ?? "Not supplied"}</dd>
                  <dt>Narrative knowledge</dt><dd>{selected.narrative_knowledge.join(", ") || "Not supplied"}</dd>
                  <dt>References</dt><dd>{selected.reference_ids.join(", ") || "Not supplied"}</dd>
                  <dt>Approved exceptions</dt><dd>{selected.approved_exceptions.join("; ") || "None recorded"}</dd>
                </dl>
                <p>Scene decision: <strong>{selected.decision}</strong></p>
                {selected.intentional_reason && <p className="small">Director&apos;s note: {selected.intentional_reason}</p>}
                {canAdjudicate && (
                  <>
                    <label className="field" htmlFor="film-decision-reason">
                      <span>Reason for keeping this scene</span>
                      <textarea id="film-decision-reason" className="textarea" value={decisionReason} onChange={(event) => setDecisionReason(event.target.value)} />
                    </label>
                  </>
                )}
                {canManage && (
                  <div className="button-row" aria-label="Scene decision">
                    {canAdjudicate && (
                      <button type="button" className="btn ghost" disabled={saving} onClick={() => void setDecision("keep")}>Keep</button>
                    )}
                    <button type="button" className="btn ghost" disabled={saving} onClick={() => void setDecision("discuss")}>Discuss</button>
                    <button type="button" className="btn ghost" disabled={saving} onClick={() => void setDecision("fix")}>Fix</button>
                  </div>
                )}
              </div>
            )}
          </div>
        </div>
      )}
      <section className="film-continuity-ledger" aria-labelledby="film-ledger-title">
        <h3 className="section-title" id="film-ledger-title">Continuity ledger</h3>
        {ledger.length ? (
          <ul>
            {ledger.map((item, index) => (
              <li key={`${item.previous_scene_id}-${item.current_scene_id}-${item.continuity_key}-${index}`}>
                <strong>{item.continuity_key}</strong>: {item.previous_scene_id} ends as “{item.previous_end_state}”;
                {` ${item.current_scene_id} starts as “${item.current_start_state}”. `}
                <span>
                  Continuity conflict — discuss with the director or writer, then mark the affected scene Discuss or Fix.
                </span>
                {item.evidence_frames.map((frame, frameIndex) => (
                  <span key={`${frame.reference}-${frameIndex}`}>
                    {" "}Evidence at {frame.source_time_seconds}s: {frame.reference}.
                  </span>
                ))}
                {canManage && (
                  <div
                    className="button-row"
                    role="group"
                    aria-label={`Resolve ${item.current_scene_id} continuity conflict`}
                  >
                    <button
                      type="button"
                      className="btn ghost"
                      disabled={saving}
                      onClick={() => void saveDecision(item.current_scene_id, "discuss")}
                    >
                      Discuss
                    </button>
                    <button
                      type="button"
                      className="btn ghost"
                      disabled={saving}
                      onClick={() => void saveDecision(item.current_scene_id, "fix")}
                    >
                      Fix
                    </button>
                  </div>
                )}
              </li>
            ))}
          </ul>
        ) : (
          <p className="small muted">No declared adjacent story-state contradictions. Narrative review is still required.</p>
        )}
      </section>
      {guidance && (
        <section className="film-review-guidance" aria-labelledby="film-guidance-title">
          <h3 className="section-title" id="film-guidance-title">Genre emphasis and rough-cut review</h3>
          <div className="film-genre-guidance">
            {Object.entries(guidance.genres).map(([genre, definition]) => (
              <article className="card" key={genre}>
                <h4>{genre.replaceAll("_", " ")}</h4>
                <p><strong>Emphasis:</strong> {definition.emphasis.join(", ")}</p>
                <p><strong>Do not penalize automatically:</strong> {definition.do_not_penalize_automatically.join(", ")}</p>
              </article>
            ))}
          </div>
          <h4>Rough-cut areas: who decides</h4>
          <ul>
            {guidance.rough_cut_areas.map((item) => (
              <li key={item.area}><strong>{item.area}</strong> — {item.who_decides}</li>
            ))}
          </ul>
        </section>
      )}
    </section>
  );
}
