"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import {
  getFilmContinuityLedger,
  getFilmReviewGuidance,
  getFilmSceneExportPath,
  getFilmScenes,
  getFilmTakes,
  getSignedAssetUrl,
  parseFilmScreenplay,
  reviewFilmTakeVisualContinuity,
  verifyFilmMasterCheck,
  saveFilmScene,
  splitFilmScenes,
  uploadFilmSceneTimeline,
  uploadFilmTake,
  updateFilmSceneDecision,
  type FilmContinuityConflictResponse,
  type FilmDailyFootageResponse,
  type FilmSceneInput,
  type FilmSceneResponse,
  type FilmSceneSplitRequest,
  type FilmSceneSplitSegment,
  type FilmScreenplayParseResponse,
  type FilmReviewGuidanceResponse,
  type ReviewJobResponse,
  type UserRole,
} from "../lib/api";
import {
  deriveFilmFinalMasterStatus,
  summarizeFilmSceneDecisions,
} from "../reviews/status";

const EMPTY_SCENE: FilmSceneInput = {
  story_order: 0,
  story_time: null,
  screen_time_start_seconds: null,
  screen_time_end_seconds: null,
  source_pts_start_seconds: null,
  source_pts_end_seconds: null,
  source_timecode_start: null,
  source_timecode_end: null,
  frame_rate: null,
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

function optionalNumber(value: string, label: string, positive = false): number | null {
  if (!value.trim()) return null;
  const parsed = Number(value);
  if (!Number.isFinite(parsed) || parsed < 0 || (positive && parsed === 0)) {
    throw new Error(`${label} must be ${positive ? "greater than zero" : "zero or greater"}.`);
  }
  return parsed;
}

function sceneInput(scene: FilmSceneResponse): FilmSceneInput {
  return {
    story_order: scene.story_order,
    story_time: scene.story_time,
    screen_time_start_seconds: scene.screen_time_start_seconds,
    screen_time_end_seconds: scene.screen_time_end_seconds,
    source_pts_start_seconds: scene.source_pts_start_seconds,
    source_pts_end_seconds: scene.source_pts_end_seconds,
    source_timecode_start: scene.source_timecode_start,
    source_timecode_end: scene.source_timecode_end,
    frame_rate: scene.frame_rate,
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

const VISUAL_CONTINUITY_FIELDS = [
  "props",
  "hair",
  "costume",
  "eye_line",
  "screen_direction",
] as const;
type VisualContinuityField = (typeof VISUAL_CONTINUITY_FIELDS)[number];
type FilmMasterReviewCheckId =
  | "film_subtitle_audio_sync"
  | "film_caption_audio_sync"
  | "film_credits_presence"
  | "film_cut_continuity";
type VisualReviewChoice = {
  decision: "" | "consistent" | "difference";
  note: string;
};
type CutReviewChoice = {
  decision: "" | "no_issue" | "continuity_issue";
  note: string;
};

function isFilmMasterReviewCheckId(value: string): value is FilmMasterReviewCheckId {
  return (
    value === "film_subtitle_audio_sync" ||
    value === "film_caption_audio_sync" ||
    value === "film_credits_presence" ||
    value === "film_cut_continuity"
  );
}

function getManualFilmCheckVerification(
  check: ReviewJobResponse["check_results_json"][number],
): { verified: boolean; reviewer_name: string; note: string } | null {
  const value = check.measured_values.manual_verification;
  if (
    typeof value !== "object" ||
    value === null ||
    !("verified" in value) ||
    value.verified !== true ||
    !("reviewer_name" in value) ||
    typeof value.reviewer_name !== "string" ||
    !("note" in value) ||
    typeof value.note !== "string"
  ) {
    return null;
  }
  return {
    verified: true,
    reviewer_name: value.reviewer_name,
    note: value.note,
  };
}

function getFilmCutTimestamps(
  check: ReviewJobResponse["check_results_json"][number],
): number[] {
  const raw = check.measured_values.cut_timestamps;
  if (!Array.isArray(raw)) return [];
  return raw
    .filter(
      (timestamp): timestamp is number =>
        typeof timestamp === "number" &&
        Number.isFinite(timestamp) &&
        timestamp > 0,
    )
    .map((timestamp) => Math.round(timestamp * 100) / 100);
}

function getSavedCutReview(
  check: ReviewJobResponse["check_results_json"][number],
  timestampSeconds: number,
): CutReviewChoice {
  const verification = check.measured_values.manual_verification;
  if (
    typeof verification !== "object" ||
    verification === null ||
    !("cut_reviews" in verification) ||
    !Array.isArray(verification.cut_reviews)
  ) {
    return { decision: "", note: "" };
  }
  const saved = verification.cut_reviews.find(
    (review) =>
      typeof review === "object" &&
      review !== null &&
      "timestamp_seconds" in review &&
      typeof review.timestamp_seconds === "number" &&
      Math.round(review.timestamp_seconds * 100) / 100 === timestampSeconds,
  );
  if (
    typeof saved !== "object" ||
    saved === null ||
    !("decision" in saved) ||
    (saved.decision !== "no_issue" && saved.decision !== "continuity_issue")
  ) {
    return { decision: "", note: "" };
  }
  return {
    decision: saved.decision,
    note:
      "note" in saved && typeof saved.note === "string"
        ? saved.note
        : "",
  };
}

export default function FilmReviewPanel({
  projectId,
  jobId,
  mainAssetId,
  checkResults,
  currentUserRole,
  demoMode,
  reviewMode,
  technicalStatus,
  onSyncUpdated,
}: {
  projectId: string;
  jobId: string | null;
  mainAssetId: string | null;
  checkResults: ReviewJobResponse["check_results_json"];
  currentUserRole: UserRole | null;
  demoMode: boolean;
  reviewMode: ReviewJobResponse["review_mode"];
  technicalStatus: ReviewJobResponse["technical_status"];
  onSyncUpdated: (
    updatedJobId: string,
    checks: ReviewJobResponse["check_results_json"],
    status: ReviewJobResponse["technical_status"],
  ) => void;
}) {
  const [scenes, setScenes] = useState<FilmSceneResponse[]>([]);
  const [ledger, setLedger] = useState<FilmContinuityConflictResponse[]>([]);
  const [guidance, setGuidance] = useState<FilmReviewGuidanceResponse | null>(null);
  const [selectedId, setSelectedId] = useState("");
  const [sceneId, setSceneId] = useState("");
  const [storyOrder, setStoryOrder] = useState("0");
  const [screenStart, setScreenStart] = useState("");
  const [screenEnd, setScreenEnd] = useState("");
  const [sourcePtsStart, setSourcePtsStart] = useState("");
  const [sourcePtsEnd, setSourcePtsEnd] = useState("");
  const [sourceTimecodeStart, setSourceTimecodeStart] = useState("");
  const [sourceTimecodeEnd, setSourceTimecodeEnd] = useState("");
  const [frameRate, setFrameRate] = useState("");
  const [summary, setSummary] = useState("");
  const [location, setLocation] = useState("");
  const [characters, setCharacters] = useState("");
  const [continuityStart, setContinuityStart] = useState("{}");
  const [continuityEnd, setContinuityEnd] = useState("{}");
  const [timecodeMode, setTimecodeMode] = useState<"drop_frame" | "non_drop_frame">("non_drop_frame");
  const [splitFormat, setSplitFormat] = useState<FilmSceneSplitRequest["source_format"]>("edl");
  const [splitText, setSplitText] = useState("");
  const [timelineFile, setTimelineFile] = useState<File | null>(null);
  const [splitFrameRate, setSplitFrameRate] = useState("24");
  const [splitTimecodeMode, setSplitTimecodeMode] = useState<"drop_frame" | "non_drop_frame">("non_drop_frame");
  const [splitPreview, setSplitPreview] = useState<FilmSceneSplitSegment[]>([]);
  const [screenplayFile, setScreenplayFile] = useState<File | null>(null);
  const [screenplayPreview, setScreenplayPreview] = useState<FilmScreenplayParseResponse | null>(null);
  const [takeFile, setTakeFile] = useState<File | null>(null);
  const [takeNumber, setTakeNumber] = useState("1");
  const [takeObservations, setTakeObservations] = useState("{}");
  const [takeReview, setTakeReview] = useState<FilmDailyFootageResponse | null>(null);
  const [takePreviewUrls, setTakePreviewUrls] = useState<Record<string, string>>({});
  const [visualReviewEdits, setVisualReviewEdits] = useState<
    Record<string, VisualReviewChoice>
  >({});
  const [filmMasterPreviewUrl, setFilmMasterPreviewUrl] = useState("");
  const [masterReviewNotes, setMasterReviewNotes] = useState<Record<string, string>>({});
  const [cutReviewEdits, setCutReviewEdits] = useState<
    Record<string, CutReviewChoice>
  >({});
  const filmMasterVideoRef = useRef<HTMLVideoElement | null>(null);
  const [decisionReason, setDecisionReason] = useState("");
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [exportingPdf, setExportingPdf] = useState(false);
  const [error, setError] = useState("");

  const canManage = ["admin", "producer", "editor", "creative_director"].includes(currentUserRole ?? "");
  const canUploadTake = ["admin", "producer", "editor"].includes(currentUserRole ?? "");
  const canAdjudicate = ["admin", "creative_director"].includes(currentUserRole ?? "");

  const loadTakes = useCallback(async (targetSceneId: string) => {
    setTakeReview(null);
    setTakePreviewUrls({});
    if (!targetSceneId) return;
    try {
      const response = await getFilmTakes(projectId, targetSceneId);
      setTakeReview(response);
      const previewResults = await Promise.all(
        response.takes.map(async (take) => {
          try {
            const preview = await getSignedAssetUrl(take.asset_id, true);
            return [take.asset_id, preview.url] as const;
          } catch {
            return null;
          }
        }),
      );
      const previewUrls = Object.fromEntries(
        previewResults.filter(
          (result): result is readonly [string, string] => result !== null,
        ),
      );
      setTakePreviewUrls(previewUrls);
      if (Object.keys(previewUrls).length !== response.takes.length) {
        setError("Some take previews are unavailable; visual comparisons remain incomplete.");
      }
    } catch {
      setError("Daily-footage takes could not be loaded. Check access and written consent.");
    }
  }, [projectId]);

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

  useEffect(() => {
    let active = true;
    setFilmMasterPreviewUrl("");
    if (demoMode || reviewMode !== "film" || !mainAssetId) return;
    void getSignedAssetUrl(mainAssetId, true)
      .then((preview) => {
        if (active) setFilmMasterPreviewUrl(preview.url);
      })
      .catch(() => {
        if (active) {
          setError("The final-master preview is unavailable; manual checks remain incomplete.");
        }
      });
    return () => {
      active = false;
    };
  }, [demoMode, mainAssetId, reviewMode]);

  function chooseScene(scene: FilmSceneResponse) {
    setSelectedId(scene.scene_id);
    setSceneId(scene.scene_id);
    setStoryOrder(String(scene.story_order));
    setScreenStart(scene.screen_time_start_seconds === null ? "" : String(scene.screen_time_start_seconds));
    setScreenEnd(scene.screen_time_end_seconds === null ? "" : String(scene.screen_time_end_seconds));
    setSourcePtsStart(scene.source_pts_start_seconds === null ? "" : String(scene.source_pts_start_seconds));
    setSourcePtsEnd(scene.source_pts_end_seconds === null ? "" : String(scene.source_pts_end_seconds));
    setSourceTimecodeStart(scene.source_timecode_start ?? "");
    setSourceTimecodeEnd(scene.source_timecode_end ?? "");
    setFrameRate(scene.frame_rate === null ? "" : String(scene.frame_rate));
    setSummary(scene.summary);
    setLocation(scene.location ?? "");
    setCharacters(scene.characters.join(", "));
    setContinuityStart(JSON.stringify(scene.continuity_start, null, 2));
    setContinuityEnd(JSON.stringify(scene.continuity_end, null, 2));
    setTimecodeMode(scene.timecode_mode);
    setDecisionReason(scene.intentional_reason ?? "");
    setTakeFile(null);
    void loadTakes(scene.scene_id);
  }

  async function saveScene() {
    setError("");
    let startState: Record<string, string>;
    let endState: Record<string, string>;
    let screenStartValue: number | null;
    let screenEndValue: number | null;
    let sourcePtsStartValue: number | null;
    let sourcePtsEndValue: number | null;
    let frameRateValue: number | null;
    let storyOrderValue: number;
    try {
      if (!storyOrder.trim()) throw new Error("Assign a story-event order before saving this scene.");
      storyOrderValue = Number(storyOrder);
      if (!Number.isInteger(storyOrderValue) || storyOrderValue < 0) {
        throw new Error("Story-event order must be a non-negative whole number.");
      }
      startState = parseState(continuityStart, "Start state");
      endState = parseState(continuityEnd, "End state");
      screenStartValue = optionalNumber(screenStart, "Screen-time start");
      screenEndValue = optionalNumber(screenEnd, "Screen-time end");
      sourcePtsStartValue = optionalNumber(sourcePtsStart, "Source PTS start");
      sourcePtsEndValue = optionalNumber(sourcePtsEnd, "Source PTS end");
      frameRateValue = optionalNumber(frameRate, "Frame rate", true);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "Continuity states are invalid.");
      return;
    }
    setSaving(true);
    try {
      const existing = scenes.find((scene) => scene.scene_id === selectedId);
      await saveFilmScene(projectId, sceneId.trim(), {
        ...(existing ? sceneInput(existing) : EMPTY_SCENE),
        story_order: storyOrderValue,
        screen_time_start_seconds: screenStartValue,
        screen_time_end_seconds: screenEndValue,
        source_pts_start_seconds: sourcePtsStartValue,
        source_pts_end_seconds: sourcePtsEndValue,
        source_timecode_start: sourceTimecodeStart.trim() || null,
        source_timecode_end: sourceTimecodeEnd.trim() || null,
        frame_rate: frameRateValue,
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

  async function previewSceneSplit() {
    setError("");
    let requestedFrameRate: number | null;
    try {
      requestedFrameRate = splitFrameRate.trim()
        ? optionalNumber(splitFrameRate, "Frame rate", true)
        : null;
      if (requestedFrameRate === null && splitFormat !== "otio") {
        throw new Error("Frame rate is required for EDL and timecode mapping.");
      }
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "Frame rate is invalid.");
      return;
    }
    setSaving(true);
    try {
      const request = {
        source_format: splitFormat,
        frame_rate: requestedFrameRate,
        timecode_mode: splitTimecodeMode,
      };
      const preview = timelineFile
        ? await uploadFilmSceneTimeline(projectId, timelineFile, request)
        : await splitFilmScenes(projectId, { ...request, source_text: splitText });
      setSplitPreview(preview.segments);
    } catch {
      setError("The edit list could not be split. Check its format and timecode settings.");
    } finally {
      setSaving(false);
    }
  }

  async function previewScreenplay() {
    if (!screenplayFile) return;
    setError("");
    setSaving(true);
    try {
      const preview = await parseFilmScreenplay(projectId, screenplayFile);
      setScreenplayPreview(preview);
    } catch {
      setError("The screenplay could not be parsed. Check written consent, file type, and scene headings.");
    } finally {
      setSaving(false);
    }
  }

  async function uploadTake() {
    if (!takeFile || !selectedId) return;
    const parsedTakeNumber = Number(takeNumber);
    if (!Number.isInteger(parsedTakeNumber) || parsedTakeNumber < 1) {
      setError("Take number must be a positive whole number.");
      return;
    }
    setError("");
    setSaving(true);
    try {
      await uploadFilmTake(
        projectId,
        selectedId,
        parsedTakeNumber,
        takeFile,
        takeObservations,
      );
      setTakeFile(null);
      await loadTakes(selectedId);
    } catch {
      setError("The take could not be uploaded. Check written consent, scene, and observation fields.");
    } finally {
      setSaving(false);
    }
  }

  function visualReviewEditKey(
    targetSceneId: string,
    previousTakeNumber: number | null,
    targetTakeNumber: number,
    field: VisualContinuityField,
  ): string {
    return `${targetSceneId}:${previousTakeNumber ?? "ledger"}:${targetTakeNumber}:${field}`;
  }

  function getVisualReviewChoice(
    targetSceneId: string,
    previousTakeNumber: number | null,
    targetTakeNumber: number,
    field: VisualContinuityField,
  ): VisualReviewChoice {
    const key = visualReviewEditKey(
      targetSceneId,
      previousTakeNumber,
      targetTakeNumber,
      field,
    );
    const edit = visualReviewEdits[key];
    if (edit) return edit;
    const savedReview = takeReview?.visual_reviews.find(
      (review) =>
        review.take_number === targetTakeNumber &&
        review.previous_take_number === previousTakeNumber,
    );
    const assessment = savedReview?.assessments.find((item) => item.field === field);
    return assessment
      ? { decision: assessment.decision, note: assessment.note ?? "" }
      : { decision: "", note: "" };
  }

  function updateVisualReviewChoice(
    targetSceneId: string,
    previousTakeNumber: number | null,
    targetTakeNumber: number,
    field: VisualContinuityField,
    update: Partial<VisualReviewChoice>,
  ) {
    const key = visualReviewEditKey(
      targetSceneId,
      previousTakeNumber,
      targetTakeNumber,
      field,
    );
    const current = getVisualReviewChoice(
      targetSceneId,
      previousTakeNumber,
      targetTakeNumber,
      field,
    );
    setVisualReviewEdits((edits) => ({
      ...edits,
      [key]: { ...current, ...update },
    }));
  }

  async function saveVisualReview(
    targetSceneId: string,
    previousTakeNumber: number | null,
    targetTakeNumber: number,
  ) {
    if (!takeReview || !takePreviewUrls[takeReview.takes.find(
      (take) => take.take_number === targetTakeNumber,
    )?.asset_id ?? ""]) {
      setError("The take video is not available for inspection; no visual review was saved.");
      return;
    }
    const assessments = VISUAL_CONTINUITY_FIELDS.map((field) => ({
      field,
      ...getVisualReviewChoice(
        targetSceneId,
        previousTakeNumber,
        targetTakeNumber,
        field,
      ),
    }));
    if (
      assessments.some(
        ({ decision, note }) =>
          !decision || (decision === "difference" && !note.trim()),
      )
    ) {
      setError("Choose a visual result for each field and explain every difference.");
      return;
    }
    setError("");
    setSaving(true);
    try {
      setTakeReview(
        await reviewFilmTakeVisualContinuity(projectId, targetSceneId, targetTakeNumber, {
          previous_take_number: previousTakeNumber,
          assessments: assessments.map(({ field, decision, note }) => ({
            field,
            decision: decision as "consistent" | "difference",
            note: note.trim() || null,
          })),
        }),
      );
    } catch {
      setError("The take comparison could not be recorded. Check your role and refresh the takes.");
    } finally {
      setSaving(false);
    }
  }

  async function saveMasterCheckVerification(
    checkId: FilmMasterReviewCheckId,
    verified: boolean,
    cutReviews: {
      timestamp_seconds: number;
      decision: "no_issue" | "continuity_issue";
      note?: string | null;
    }[] = [],
  ) {
    if (!jobId || !filmMasterPreviewUrl) {
      setError("The final master is unavailable for inspection; no sync result was recorded.");
      return;
    }
    const note = masterReviewNotes[checkId]?.trim() ?? "";
    if (verified && !note) {
      setError("Record what you inspected before verifying synchronization.");
      return;
    }
    setError("");
    setSaving(true);
    try {
      const response = await verifyFilmMasterCheck(
        jobId,
        checkId,
        verified,
        note || null,
        cutReviews,
      );
      onSyncUpdated(response.job_id, response.check_results, response.technical_status);
    } catch {
      setError("The final-master review could not be saved. Check your role and try again.");
    } finally {
      setSaving(false);
    }
  }

  async function saveCutContinuityReview(
    check: ReviewJobResponse["check_results_json"][number],
  ) {
    if (
      check.measured_values.heuristic_only !== true ||
      !Array.isArray(check.measured_values.cut_timestamps)
    ) {
      setError("Cut timestamps are unavailable; visual cut review remains incomplete.");
      return;
    }
    const cutReviews = getFilmCutTimestamps(check).map((timestampSeconds) => {
      const key = `${check.check_id}:${timestampSeconds}`;
      const choice = cutReviewEdits[key] ?? getSavedCutReview(check, timestampSeconds);
      return {
        timestamp_seconds: timestampSeconds,
        decision: choice.decision,
        note: choice.note.trim() || null,
      };
    });
    if (
      cutReviews.some(
        ({ decision, note }) =>
          !decision || (decision === "continuity_issue" && !note),
      )
    ) {
      setError("Review every detected cut and describe each continuity issue.");
      return;
    }
    await saveMasterCheckVerification(
      "film_cut_continuity",
      true,
      cutReviews.map(({ timestamp_seconds, decision, note }) => ({
        timestamp_seconds,
        decision: decision as "no_issue" | "continuity_issue",
        note,
      })),
    );
  }

  function seekFilmMaster(timestampSeconds: number) {
    const player = filmMasterVideoRef.current;
    if (!player) return;
    player.currentTime = timestampSeconds;
    player.focus();
  }

  function selectSplitSegment(segment: FilmSceneSplitSegment) {
    setSelectedId("");
    setSceneId(segment.scene_id);
    setStoryOrder("");
    setScreenStart(String(segment.screen_time_start_seconds));
    setScreenEnd(String(segment.screen_time_end_seconds));
    setSourcePtsStart(String(segment.source_pts_start_seconds));
    setSourcePtsEnd(String(segment.source_pts_end_seconds));
    setSourceTimecodeStart(segment.source_timecode_start ?? "");
    setSourceTimecodeEnd(segment.source_timecode_end ?? "");
    setFrameRate(String(segment.frame_rate));
    setTimecodeMode(segment.timecode_mode);
    setSummary("");
    setError("");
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
      if (reviewMode === "film") {
        const decisionCounts = summarizeFilmSceneDecisions(
          scenes.map((scene) => scene.decision),
        );
        pdf.setFontSize(16);
        pdf.text("Film review summary", 44, 52);
        pdf.setFontSize(11);
        pdf.text(
          `Final master: ${deriveFilmFinalMasterStatus(technicalStatus)}`,
          44,
          76,
        );
        pdf.text(
          `Scenes — Keep: ${decisionCounts.keep}; Discuss: ${decisionCounts.discuss}; Fix: ${decisionCounts.fix}`,
          44,
          96,
        );
        pdf.addPage();
      }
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
            `Source timecode: ${scene.source_timecode_start ?? "Not supplied"}–${scene.source_timecode_end ?? "Not supplied"} at ${scene.frame_rate ?? "unknown"} fps`,
            `Summary: ${scene.summary || "Not supplied"}`,
            `Location: ${scene.location ?? "Not supplied"}`,
            `Characters: ${scene.characters.join(", ") || "Not supplied"}`,
            `Shot IDs: ${scene.shot_ids.join(", ") || "Not supplied"}`,
            `Costume: ${scene.costume.join(", ") || "Not supplied"}`,
            `Props: ${scene.props.join(", ") || "Not supplied"}`,
            `Injuries: ${scene.injuries.join(", ") || "Not supplied"}`,
            `Time of day: ${scene.time_of_day ?? "Not supplied"}`,
            `Weather: ${scene.weather ?? "Not supplied"}`,
            `Screen direction: ${scene.screen_direction ?? "Not supplied"}`,
            `Action state: ${JSON.stringify(scene.action_state)}`,
            `Narrative knowledge: ${scene.narrative_knowledge.join(", ") || "Not supplied"}`,
            `Reference IDs: ${scene.reference_ids.join(", ") || "Not supplied"}`,
            `Evidence frames: ${JSON.stringify(scene.evidence_frames)}`,
            `Approved exceptions: ${scene.approved_exceptions.join("; ") || "None recorded"}`,
            `Continuity start: ${JSON.stringify(scene.continuity_start)}`,
            `Continuity end: ${JSON.stringify(scene.continuity_end)}`,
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
  const masterReviewChecks = checkResults.filter(
    (
      check,
    ): check is (typeof check) & { check_id: FilmMasterReviewCheckId } =>
      isFilmMasterReviewCheckId(check.check_id),
  );
  const sceneDecisionCounts = summarizeFilmSceneDecisions(
    scenes.map((scene) => scene.decision),
  );
  return (
    <section className="card film-review-panel" aria-labelledby="film-review-title">
      <div className="projects-toolbar">
        <div>
          <h2 className="section-title" id="film-review-title">Film scenes and continuity</h2>
          <p className="small muted">
            Review scenes in story order and record Keep, Discuss, or Fix decisions.
          </p>
        </div>
        <div className="film-export-links" aria-label="Export scene review">
          <a className="btn ghost" href={getFilmSceneExportPath(projectId, "json")}>JSON</a>
          <a className="btn ghost" href={getFilmSceneExportPath(projectId, "csv")}>CSV</a>
          <a className="btn ghost" href={getFilmSceneExportPath(projectId, "markers")}>Markers JSON</a>
          <button type="button" className="btn ghost" disabled={exportingPdf || !scenes.length} onClick={() => void exportPdf()}>
            {exportingPdf ? "Creating PDF…" : "PDF"}
          </button>
        </div>
      </div>
      <div className="film-scene-decision-summary" aria-label="Scene decision summary">
        <div><strong>Keep</strong><span>{sceneDecisionCounts.keep}</span></div>
        <div><strong>Discuss</strong><span>{sceneDecisionCounts.discuss}</span></div>
        <div><strong>Fix</strong><span>{sceneDecisionCounts.fix}</span></div>
        {reviewMode === "film" && (
          <p>
            <strong>Final master:</strong> {deriveFilmFinalMasterStatus(technicalStatus)}
          </p>
        )}
      </div>
      {error && (
        <div className="error-message" role="alert">
          <p>{error}</p>
          <p>Check the file or settings above, then try the action again.</p>
        </div>
      )}
      {reviewMode === "film" && jobId && masterReviewChecks.length > 0 && (
        <section className="film-scene-form" aria-labelledby="film-sync-review-title">
          <h3 className="section-title" id="film-sync-review-title">
            Final-master human review
          </h3>
          <p className="small muted">
            Machine transcript, OCR, and timestamp measurements are screening evidence, not proof.
            Inspect the actual master before recording a result.
          </p>
          {filmMasterPreviewUrl ? (
            <video
              ref={filmMasterVideoRef}
              controls
              preload="metadata"
              src={filmMasterPreviewUrl}
              aria-label="Final master for synchronization review"
            />
          ) : (
            <p className="small muted">Final-master video preview is unavailable.</p>
          )}
          {masterReviewChecks.map((check) => {
            const checkId = check.check_id;
            const verification = getManualFilmCheckVerification(check);
            return (
              <article className="film-take-visual-review" key={checkId}>
                <h4 className="section-title">
                  {checkId === "film_caption_audio_sync"
                    ? "Closed-caption synchronization"
                    : checkId === "film_subtitle_audio_sync"
                      ? "Subtitle synchronization"
                      : checkId === "film_credits_presence"
                        ? "Ending credits presence"
                        : "Visual cut continuity"}
                </h4>
                <p className="small">{check.message}</p>
                {checkId === "film_credits_presence" && (
                  <details>
                    <summary>OCR sample text (screening only)</summary>
                    <pre>
                      {JSON.stringify(
                        check.measured_values.text_samples ??
                          "No OCR sample text is available.",
                        null,
                        2,
                      )}
                    </pre>
                  </details>
                )}
                {checkId === "film_cut_continuity" && (
                  <div className="film-cut-review-list">
                    <p className="small muted">
                      Detected cut times and motion flags are heuristic candidates. Review each
                      detected cut in the master; do not treat an unflagged cut as certified.
                    </p>
                    <details>
                      <summary>Possible heuristic flags</summary>
                      <pre>
                        {JSON.stringify(
                          check.measured_values.possible_flags ??
                            "No heuristic flag data is available.",
                          null,
                          2,
                        )}
                      </pre>
                    </details>
                    {check.measured_values.heuristic_only === true &&
                    Array.isArray(check.measured_values.cut_timestamps) ? (
                      getFilmCutTimestamps(check).length ? (
                        getFilmCutTimestamps(check).map((timestampSeconds) => {
                          const key = `${checkId}:${timestampSeconds}`;
                          const choice =
                            cutReviewEdits[key] ??
                            getSavedCutReview(check, timestampSeconds);
                          return (
                            <div className="film-cut-review-item" key={key}>
                              <button
                                type="button"
                                className="btn ghost"
                                disabled={!filmMasterPreviewUrl}
                                onClick={() => seekFilmMaster(timestampSeconds)}
                              >
                                Inspect cut at {timestampSeconds.toFixed(2)}s
                              </button>
                              <label className="field" htmlFor={`${key}-decision`}>
                                <span>Visual continuity result</span>
                                <select
                                  id={`${key}-decision`}
                                  className="input"
                                  value={choice.decision}
                                  onChange={(event) =>
                                    setCutReviewEdits((edits) => ({
                                      ...edits,
                                      [key]: {
                                        ...choice,
                                        decision: event.target.value as CutReviewChoice["decision"],
                                      },
                                    }))
                                  }
                                >
                                  <option value="">Select a result</option>
                                  <option value="no_issue">No issue observed</option>
                                  <option value="continuity_issue">Continuity issue</option>
                                </select>
                              </label>
                              {choice.decision === "continuity_issue" && (
                                <label className="field" htmlFor={`${key}-note`}>
                                  <span>Describe the continuity issue</span>
                                  <input
                                    id={`${key}-note`}
                                    className="input"
                                    maxLength={1000}
                                    value={choice.note}
                                    onChange={(event) =>
                                      setCutReviewEdits((edits) => ({
                                        ...edits,
                                        [key]: { ...choice, note: event.target.value },
                                      }))
                                    }
                                  />
                                </label>
                              )}
                            </div>
                          );
                        })
                      ) : (
                        <p className="small muted">
                          No positive cut timestamps were measured. Review the master and record
                          that no cuts were present.
                        </p>
                      )
                    ) : (
                      <p className="small muted">
                        Cut detection did not return a usable timeline; this check cannot be verified.
                      </p>
                    )}
                  </div>
                )}
                {verification && (
                  <p className="small">
                    Human-verified by {verification.reviewer_name}: {verification.note}
                  </p>
                )}
                {canAdjudicate ? (
                  <>
                    <label className="field" htmlFor={`${checkId}-review-note`}>
                      <span>What did you inspect?</span>
                      <textarea
                        id={`${checkId}-review-note`}
                        className="textarea"
                        maxLength={2000}
                        value={masterReviewNotes[checkId] ?? verification?.note ?? ""}
                        onChange={(event) =>
                          setMasterReviewNotes((notes) => ({
                            ...notes,
                            [checkId]: event.target.value,
                          }))
                        }
                      />
                    </label>
                    <button
                      type="button"
                      className="btn ghost"
                      disabled={saving || !filmMasterPreviewUrl}
                      onClick={() =>
                        checkId === "film_cut_continuity"
                          ? void saveCutContinuityReview(check)
                          : void saveMasterCheckVerification(checkId, !verification?.verified)
                      }
                    >
                      {saving
                        ? "Saving…"
                        : verification
                          ? "Revoke manual verification"
                          : "Record manual verification"}
                    </button>
                  </>
                ) : (
                  <p className="small muted">
                    A creative director or admin must complete this human review.
                  </p>
                )}
              </article>
            );
          })}
        </section>
      )}
      {canManage && (
        <section className="film-scene-form" aria-labelledby="film-screenplay-title">
          <h3 className="section-title" id="film-screenplay-title">Screenplay scene extraction</h3>
          <p className="small muted">
            Upload a TXT, DOCX, or PDF screenplay. Scene headings are parsed from text;
            props and costume are vocabulary matches only, not verified visual facts.
            No scenes are saved automatically.
          </p>
          <label className="field" htmlFor="film-screenplay-file">
            <span>Screenplay file</span>
            <input
              id="film-screenplay-file"
              className="input"
              type="file"
              accept=".txt,.docx,.pdf"
              onChange={(event) => {
                setScreenplayFile(event.target.files?.[0] ?? null);
                setScreenplayPreview(null);
              }}
            />
          </label>
          <button
            type="button"
            className="btn primary"
            disabled={saving || !screenplayFile}
            onClick={() => void previewScreenplay()}
          >
            {saving ? "Parsing…" : "Parse screenplay"}
          </button>
          {screenplayPreview && (
            <div aria-live="polite">
              <p className="small muted">
                Deterministic text extraction only. Costume, props, and locations are not visually verified.
              </p>
              <ol aria-label="Screenplay scene extraction preview">
                {screenplayPreview.scenes.map((scene) => (
                  <li key={scene.scene_id}>
                    <strong>{scene.scene_id}: {scene.heading}</strong>
                    <dl>
                      <dt>Location in heading</dt>
                      <dd>{scene.location || "Not identified"}</dd>
                      <dt>Prop text mentions</dt>
                      <dd>{scene.props.join(", ") || "No supported mentions found; not verified"}</dd>
                      <dt>Costume text mentions</dt>
                      <dd>{scene.costume.join(", ") || "No supported mentions found; not verified"}</dd>
                    </dl>
                  </li>
                ))}
              </ol>
            </div>
          )}
        </section>
      )}
      {canManage && (
        <section className="film-scene-form" aria-labelledby="film-split-title">
          <h3 className="section-title" id="film-split-title">Split from EDL, OTIO, or timecode mapping</h3>
          <p className="small muted">
            Preview follows edit timeline order only. It does not assign narrative order or save scenes;
            choose a segment, assign its story-event order, then save it.
          </p>
          <p className="small muted">
            Timecode mapping JSON uses a <code>segments</code> array with
            <code> scene_id</code>, <code>source_in</code>, <code>source_out</code>,
            <code> record_in</code>, and <code>record_out</code> fields. OTIO preview
            supports one explicitly identified video track; unsupported transitions are rejected.
          </p>
          <label className="field" htmlFor="film-split-format">
            <span>Source format</span>
            <select
              id="film-split-format"
              className="select"
              value={splitFormat}
              onChange={(event) => {
                const format = event.target.value as FilmSceneSplitRequest["source_format"];
                setSplitFormat(format);
                setTimelineFile(null);
                setSplitPreview([]);
                if (format === "otio") setSplitFrameRate("");
                else if (!splitFrameRate.trim()) setSplitFrameRate("24");
              }}
            >
              <option value="edl">CMX 3600 EDL</option>
              <option value="otio">OpenTimelineIO JSON</option>
              <option value="timecode_mapping">Timecode mapping JSON</option>
            </select>
          </label>
          <label className="field" htmlFor="film-split-frame-rate">
            <span>Frame rate {splitFormat === "otio" ? "(optional; defaults to OTIO source rate)" : ""}</span>
            <input id="film-split-frame-rate" className="input" type="number" min="0.001" max="240" step="any" value={splitFrameRate} onChange={(event) => setSplitFrameRate(event.target.value)} />
          </label>
          <label className="field" htmlFor="film-split-timecode-mode">
            <span>Timecode mode</span>
            <select id="film-split-timecode-mode" className="select" value={splitTimecodeMode} onChange={(event) => setSplitTimecodeMode(event.target.value as typeof splitTimecodeMode)}>
              <option value="non_drop_frame">Non-drop-frame</option>
              <option value="drop_frame">Drop-frame</option>
            </select>
          </label>
          <label className="field" htmlFor="film-split-file">
            <span>Upload EDL, OTIO or JSON file (1 MiB maximum)</span>
            <input
              key={splitFormat}
              id="film-split-file"
              className="input"
              type="file"
              accept={
                splitFormat === "edl"
                  ? ".edl"
                  : splitFormat === "otio"
                    ? ".otio,.json"
                    : ".json"
              }
              onChange={(event) => {
                const file = event.target.files?.[0] ?? null;
                if (file && file.size > 1_048_576) {
                  setTimelineFile(null);
                  setSplitPreview([]);
                  setError("Timeline files must be 1 MiB or smaller.");
                  return;
                }
                setTimelineFile(file);
                setSplitPreview([]);
                setError("");
              }}
            />
          </label>
          <label className="field" htmlFor="film-split-text">
            <span>Or paste EDL or JSON mapping text</span>
            <textarea id="film-split-text" className="textarea" value={splitText} onChange={(event) => setSplitText(event.target.value)} />
          </label>
          <button
            type="button"
            className="btn ghost"
            disabled={saving || (!timelineFile && !splitText.trim())}
            onClick={() => void previewSceneSplit()}
          >
            {saving ? "Validating…" : "Preview timeline"}
          </button>
          {splitPreview.length > 0 && (
            <ol aria-label="Edit-list segment preview">
              {splitPreview.map((segment) => (
                <li key={`${segment.scene_id}-${segment.timeline_order}`}>
                  <span>
                    {segment.scene_id}: source {segment.source_timecode_start ?? "unmapped"}–
                    {segment.source_timecode_end ?? "unmapped"} ({segment.timecode_mode}),
                    {segment.source_pts_start_seconds.toFixed(3)}–{segment.source_pts_end_seconds.toFixed(3)}s;
                    timeline {segment.screen_time_start_seconds.toFixed(3)}–{segment.screen_time_end_seconds.toFixed(3)}s.
                  </span>
                  <button type="button" className="btn ghost" onClick={() => selectSplitSegment(segment)}>
                    Use segment and assign story order
                  </button>
                </li>
              ))}
            </ol>
          )}
        </section>
      )}
      {loading ? (
        <p role="status">Loading scenes. Please wait.</p>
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
              <p className="small muted">
                No scenes yet. Parse a screenplay or add a scene from a timeline above.
              </p>
            )}
          </nav>
          <div className="film-scene-detail">
            <h3 className="section-title">{selected ? `Scene ${selected.scene_id}` : "Scene details"}</h3>
            {!selected && (
              <p className="small muted">Choose a scene from the map, or add one above.</p>
            )}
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
                <label className="field" htmlFor="film-screen-time-start">
                  <span>Screen-time start (seconds)</span>
                  <input id="film-screen-time-start" className="input" type="number" min="0" step="any" value={screenStart} onChange={(event) => setScreenStart(event.target.value)} />
                </label>
                <label className="field" htmlFor="film-screen-time-end">
                  <span>Screen-time end (seconds)</span>
                  <input id="film-screen-time-end" className="input" type="number" min="0" step="any" value={screenEnd} onChange={(event) => setScreenEnd(event.target.value)} />
                </label>
                <label className="field" htmlFor="film-source-pts-start">
                  <span>Source PTS start (seconds)</span>
                  <input id="film-source-pts-start" className="input" type="number" min="0" step="any" value={sourcePtsStart} onChange={(event) => setSourcePtsStart(event.target.value)} />
                </label>
                <label className="field" htmlFor="film-source-pts-end">
                  <span>Source PTS end (seconds)</span>
                  <input id="film-source-pts-end" className="input" type="number" min="0" step="any" value={sourcePtsEnd} onChange={(event) => setSourcePtsEnd(event.target.value)} />
                </label>
                <label className="field" htmlFor="film-source-timecode-start">
                  <span>Source timecode start</span>
                  <input id="film-source-timecode-start" className="input" value={sourceTimecodeStart} onChange={(event) => setSourceTimecodeStart(event.target.value)} />
                </label>
                <label className="field" htmlFor="film-source-timecode-end">
                  <span>Source timecode end</span>
                  <input id="film-source-timecode-end" className="input" value={sourceTimecodeEnd} onChange={(event) => setSourceTimecodeEnd(event.target.value)} />
                </label>
                <label className="field" htmlFor="film-frame-rate">
                  <span>Source frame rate</span>
                  <input id="film-frame-rate" className="input" type="number" min="0.001" max="240" step="any" value={frameRate} onChange={(event) => setFrameRate(event.target.value)} />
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
            {selected && canManage && (
              <section className="film-scene-form" aria-labelledby="film-takes-title">
                <h4 className="section-title" id="film-takes-title">Daily footage takes</h4>
                <p className="small muted">
                  Upload takes tagged to this scene. Notes are user-supplied; props, hair, costume,
                  eye line, and screen direction remain incomplete until visual review.
                </p>
                {canUploadTake ? (
                  <>
                    <label className="field" htmlFor="film-take-file">
                      <span>Take video</span>
                      <input
                        id="film-take-file"
                        className="input"
                        type="file"
                        accept=".mp4,.mov,.webm,video/mp4,video/quicktime,video/webm"
                        onChange={(event) => setTakeFile(event.target.files?.[0] ?? null)}
                      />
                    </label>
                    <label className="field" htmlFor="film-take-number">
                      <span>Take number</span>
                      <input
                        id="film-take-number"
                        className="input"
                        type="number"
                        min="1"
                        step="1"
                        value={takeNumber}
                        onChange={(event) => setTakeNumber(event.target.value)}
                      />
                    </label>
                    <label className="field" htmlFor="film-take-observations">
                      <span>Take notes (JSON)</span>
                      <textarea
                        id="film-take-observations"
                        className="textarea"
                        value={takeObservations}
                        onChange={(event) => setTakeObservations(event.target.value)}
                      />
                    </label>
                    <p className="small muted">
                      Optional keys: props and costume (arrays), hair, eye_line, screen_direction, dialogue (text).
                    </p>
                    <button
                      type="button"
                      className="btn ghost"
                      disabled={saving || !takeFile}
                      onClick={() => void uploadTake()}
                    >
                      {saving ? "Uploading…" : "Upload take"}
                    </button>
                  </>
                ) : (
                  <p className="small muted">Your role can view takes but cannot upload them.</p>
                )}
                {takeReview?.takes.length ? (
                  <>
                    <h5 className="section-title">Uploaded takes</h5>
                    <ul>
                      {takeReview.takes.map((take) => (
                        <li key={take.asset_id}>
                          Take {take.take_number}: {take.original_filename}
                        </li>
                      ))}
                    </ul>
                    <h5 className="section-title">Visual continuity review</h5>
                    {takeReview.takes.map((take, index) => {
                      const previousTake = index > 0 ? takeReview.takes[index - 1] : null;
                      const currentPreviewUrl = takePreviewUrls[take.asset_id];
                      const previousPreviewUrl = previousTake
                        ? takePreviewUrls[previousTake.asset_id]
                        : null;
                      return (
                        <article
                          className="film-take-visual-review"
                          key={`visual-review-${take.asset_id}`}
                        >
                          <h6>
                            {previousTake
                              ? `Take ${previousTake.take_number} vs take ${take.take_number}`
                              : `Scene ledger vs take ${take.take_number}`}
                          </h6>
                          <div className="film-take-video-pair">
                            {previousTake && (
                              <div>
                                <span className="small">Take {previousTake.take_number}</span>
                                {previousPreviewUrl ? (
                                  <video
                                    controls
                                    preload="metadata"
                                    src={previousPreviewUrl}
                                    aria-label={`Video for take ${previousTake.take_number}`}
                                  />
                                ) : (
                                  <p className="small muted">Take preview unavailable.</p>
                                )}
                              </div>
                            )}
                            <div>
                              <span className="small">Take {take.take_number}</span>
                              {currentPreviewUrl ? (
                                <video
                                  controls
                                  preload="metadata"
                                  src={currentPreviewUrl}
                                  aria-label={`Video for take ${take.take_number}`}
                                />
                              ) : (
                                <p className="small muted">Take preview unavailable.</p>
                              )}
                            </div>
                          </div>
                          {canAdjudicate ? (
                            <>
                              <p className="small muted">
                                Inspect the footage. The ledger contains notes, not a reference video.
                                Record a result only after comparing the available material.
                              </p>
                              {VISUAL_CONTINUITY_FIELDS.map((field) => {
                                const choice = getVisualReviewChoice(
                                  selectedId,
                                  previousTake?.take_number ?? null,
                                  take.take_number,
                                  field,
                                );
                                const fieldId = `film-take-${take.take_number}-${field}`;
                                return (
                                  <div className="film-take-visual-field" key={field}>
                                    <label className="field" htmlFor={fieldId}>
                                      <span>{field.replaceAll("_", " ")}</span>
                                      <select
                                        id={fieldId}
                                        className="input"
                                        value={choice.decision}
                                        onChange={(event) =>
                                          updateVisualReviewChoice(
                                            selectedId,
                                            previousTake?.take_number ?? null,
                                            take.take_number,
                                            field,
                                            {
                                              decision: event.target.value as VisualReviewChoice["decision"],
                                            },
                                          )
                                        }
                                      >
                                        <option value="">Select a visual result</option>
                                        <option value="consistent">Consistent</option>
                                        <option value="difference">Difference found</option>
                                      </select>
                                    </label>
                                    {choice.decision === "difference" && (
                                      <label className="field" htmlFor={`${fieldId}-note`}>
                                        <span>Describe the difference</span>
                                        <input
                                          id={`${fieldId}-note`}
                                          className="input"
                                          value={choice.note}
                                          maxLength={1000}
                                          onChange={(event) =>
                                            updateVisualReviewChoice(
                                              selectedId,
                                              previousTake?.take_number ?? null,
                                              take.take_number,
                                              field,
                                              { note: event.target.value },
                                            )
                                          }
                                        />
                                      </label>
                                    )}
                                  </div>
                                );
                              })}
                              <button
                                type="button"
                                className="btn ghost"
                                disabled={
                                  saving ||
                                  !currentPreviewUrl ||
                                  Boolean(previousTake && !previousPreviewUrl)
                                }
                                onClick={() =>
                                  void saveVisualReview(
                                    selectedId,
                                    previousTake?.take_number ?? null,
                                    take.take_number,
                                  )
                                }
                              >
                                {saving ? "Saving…" : "Save visual review"}
                              </button>
                            </>
                          ) : (
                            <p className="small muted">
                              A creative director or admin must record this visual review.
                            </p>
                          )}
                        </article>
                      );
                    })}
                    <h5 className="section-title">Take differences</h5>
                    {takeReview.differences.length ? (
                      <ul>
                        {takeReview.differences.map((difference, index) => (
                          <li key={`${difference.field}-${difference.take_number}-${index}`}>
                            <strong>Discuss / Fix:</strong>{" "}
                            {difference.field.replaceAll("_", " ")} differs from{" "}
                            {difference.previous_take_number === null
                              ? "the scene ledger"
                              : `take ${difference.previous_take_number}`}{" "}
                            ({difference.previous_value} → {difference.current_value}).
                            {difference.needs_visual_review && (
                              <span> Visual judgment is incomplete; do not treat this as verified.</span>
                            )}
                          </li>
                        ))}
                      </ul>
                    ) : (
                      <p className="small muted">
                        No text-note differences were found; visual continuity remains incomplete.
                      </p>
                    )}
                    <ul aria-label="Daily-footage comparison status">
                      {takeReview.checks.map((check, index) => (
                        <li key={`${check.field}-${index}`}>
                          {check.field.replaceAll("_", " ")}: {check.status} — {check.message}
                        </li>
                      ))}
                    </ul>
                  </>
                ) : (
                  <p className="small muted">No takes have been uploaded for this scene.</p>
                )}
              </section>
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
