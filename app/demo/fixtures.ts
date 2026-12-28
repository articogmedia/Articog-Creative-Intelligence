import type {
  AILabelGuidanceItem,
  AssetResponse,
  AuthUserResponse,
  FindingResponse,
  LabelRightsChecklistResponse,
  ProjectListItem,
  ProjectResponse,
  ProjectSummaryResponse,
  ReviewJobResponse,
  RubricProfileResponse,
  TechnicalCheckResponse,
  VersionHistoryResponse,
} from "../lib/api";

export const demoUser: AuthUserResponse = {
  id: "00000000-0000-4000-8000-000000000001",
  email: "reviewer@demo.invalid",
  display_name: "Demo Reviewer",
  workspace_id: "demo-workspace",
  role: "reviewer",
};

export const demoMetaProjectId = "00000000-0000-4000-8000-000000000010";
export const demoBrandProjectId = "00000000-0000-4000-8000-000000000020";
export const demoMetaJobId = "00000000-0000-4000-8000-000000000012";
export const demoPreviousMetaJobId = "00000000-0000-4000-8000-000000000011";
export const demoBrandJobId = "00000000-0000-4000-8000-000000000021";
export const demoMetaAssetId = "00000000-0000-4000-8000-000000000013";
export const demoPreviousMetaAssetId = "00000000-0000-4000-8000-000000000014";
export const demoBrandAssetId = "00000000-0000-4000-8000-000000000022";

const demoDate = "2026-12-14T09:30:00.000Z";
const demoDuration = 24;

const criteriaMeta = [
  {
    id: "hook",
    label: "Hook",
    question: "Does the first 3 seconds show the problem, product or result to the right person?",
    weight: 25,
    creative_director_marks: false,
  },
  {
    id: "offer_and_benefit",
    label: "Benefit and relevance",
    question: "Can a stranger say what is offered and why it helps after one viewing?",
    weight: 20,
    creative_director_marks: false,
  },
  {
    id: "proof",
    label: "Proof and objections",
    question: "Is there a demonstration, result, number or real reason to believe?",
    weight: 15,
    creative_director_marks: false,
  },
  {
    id: "call_to_action",
    label: "CTA and action clarity",
    question: "Is there one clear next step, seen and spoken?",
    weight: 15,
    creative_director_marks: false,
  },
  {
    id: "early_branding",
    label: "Brand and memorability",
    question: "Can viewers tell whose ad it is and remember the brand?",
    weight: 5,
    creative_director_marks: false,
  },
  {
    id: "pace",
    label: "Pace and creative fit",
    question: "Does the pacing fit the placement and leave no stretch where nothing new happens?",
    weight: 10,
    creative_director_marks: false,
  },
  {
    id: "sound_on_and_sound_off",
    label: "Sound-off and placement",
    question: "Does the message work on mute, and is essential text clear in the intended placement?",
    weight: 10,
    creative_director_marks: false,
  },
];

const demoSuggestedFixes: Record<string, string> = {
  hook: "Start with the repair problem or outcome in the first three seconds.",
  offer_and_benefit: "State the service offer and one concrete benefit in plain language.",
  proof: "Add one accurate, supportable repair result or diagnostic detail.",
  call_to_action: "Show one clear booking action with enough size and contrast to read.",
  early_branding: "Introduce a distinctive brand cue before the closing card.",
  pace: "Trim the opening pause and keep each shot moving the service story forward.",
  sound_on_and_sound_off: "Add clear on-screen captions so the message works without sound.",
  emotion: "Build to one clear emotional beat and let the performance support it.",
  story: "Give the film a clear beginning, change and resolution.",
  brand_fit: "Use brand-specific details and voice throughout the story.",
  craft: "Refine framing, transitions and sound so they support the film's central idea.",
  one_memorable_idea: "Shape the film around one visual or verbal idea viewers can recall.",
  ending: "Make the brand's arrival feel earned by the story.",
};

const metaObjectiveWeights: Record<string, Record<string, number>> = {
  leads: {
    hook: 25,
    offer_and_benefit: 20,
    proof: 15,
    call_to_action: 15,
    early_branding: 5,
    pace: 10,
    sound_on_and_sound_off: 10,
  },
  awareness: {
    hook: 20,
    offer_and_benefit: 15,
    proof: 10,
    call_to_action: 5,
    early_branding: 25,
    pace: 15,
    sound_on_and_sound_off: 10,
  },
  sales: {
    hook: 15,
    offer_and_benefit: 20,
    proof: 20,
    call_to_action: 20,
    early_branding: 10,
    pace: 5,
    sound_on_and_sound_off: 10,
  },
  retargeting: {
    hook: 10,
    offer_and_benefit: 15,
    proof: 25,
    call_to_action: 25,
    early_branding: 10,
    pace: 5,
    sound_on_and_sound_off: 10,
  },
  app_install: {
    hook: 20,
    offer_and_benefit: 20,
    proof: 15,
    call_to_action: 20,
    early_branding: 10,
    pace: 5,
    sound_on_and_sound_off: 10,
  },
};

export const demoRubrics: RubricProfileResponse[] = [
  {
    rubric_id: "meta_ad",
    version: 1,
    criteria: criteriaMeta,
    stop_hold_rules: [
      { id: "unsupported_material_claim", label: "Unsupported material claim" },
      { id: "wrong_product", label: "Wrong product" },
      { id: "unresolved_required_disclosure", label: "Unresolved required disclosure" },
      {
        id: "essential_text_hidden_by_placement_ui",
        label: "Essential text hidden by placement UI",
      },
    ],
    objective_weights: metaObjectiveWeights,
  },
  {
    rubric_id: "brand_film",
    version: 1,
    criteria: [
      {
        id: "emotion",
        label: "Emotion",
        question: "What should the viewer feel, and does it build to a clear moment?",
        weight: 25,
        creative_director_marks: true,
      },
      {
        id: "story",
        label: "Story",
        question: "Is there a person, a change and a reason to care?",
        weight: 20,
        creative_director_marks: false,
      },
      {
        id: "brand_fit",
        label: "Brand fit",
        question: "Could this film belong to any other company?",
        weight: 20,
        creative_director_marks: false,
      },
      {
        id: "craft",
        label: "Craft",
        question: "Do light, framing, performance, design, music and sound support the idea?",
        weight: 20,
        creative_director_marks: true,
      },
      {
        id: "one_memorable_idea",
        label: "One memorable idea",
        question: "Can the film be described in one sentence a day later?",
        weight: 10,
        creative_director_marks: false,
      },
      {
        id: "ending",
        label: "Ending",
        question: "Does the brand's arrival feel earned?",
        weight: 5,
        creative_director_marks: false,
      },
    ],
    stop_hold_rules: [],
    objective_weights: {},
  },
];

function technicalCheck(
  checkId: string,
  message: string,
  measuredValues: Record<string, unknown> = {},
): TechnicalCheckResponse {
  return {
    check_id: checkId,
    status: "complete",
    message,
    measured_values: measuredValues,
    error_code: null,
  };
}

function creativeValues(score: number, brandFilm = false): Record<string, unknown> {
  const criteria = brandFilm
    ? [
        ["emotion", "Emotion", 25, true],
        ["story", "Story", 20, false],
        ["brand_fit", "Brand fit", 20, false],
        ["craft", "Craft", 20, true],
        ["one_memorable_idea", "One memorable idea", 10, false],
        ["ending", "Ending", 5, false],
      ]
    : criteriaMeta.map(({ id, label, weight }) => [id, label, weight, false]);

  return {
    rubric_id: brandFilm ? "brand_film" : "meta_ad",
    rubric_version: 1,
    video_type: brandFilm ? "brand_film" : "meta_ad",
    score,
    coverage: { scored_weight: brandFilm ? 55 : 100, applicable_weight: 100, percent: brandFilm ? 55 : 100 },
    rating_scale: [
      { rating: 0, label: "Unacceptable / absent" },
      { rating: 1, label: "Major weakness" },
      { rating: 2, label: "Partly meets brief" },
      { rating: 3, label: "Meets brief" },
      { rating: 4, label: "Excellent" },
    ],
    criteria: criteria.map(([id, label, weight, directorMarks], index) => {
      const criterionId = String(id);
      const markedByDirector = directorMarks === true;
      const moment = {
        start_seconds: markedByDirector ? 7.2 : 2.4 + index * 2.1,
        end_seconds: markedByDirector ? 9.1 : 3.2 + index * 2.1,
        observation: markedByDirector
          ? "Discuss whether this emotional beat lands and supports the film's intent."
          : `Invented sample evidence for ${String(label).toLowerCase()}.`,
      };
      return {
        criterion_id: criterionId,
        label: String(label),
        description:
          (brandFilm
            ? demoRubrics[1].criteria
            : demoRubrics[0].criteria
          ).find((item) => item.id === criterionId)?.question ?? "",
        weight: Number(weight),
        creative_director_marks: markedByDirector,
        applicable: true,
        not_applicable_reason: null,
        rating: markedByDirector ? null : [2, 3, 2, 3, 2, 3, 3][index] ?? 3,
        assessment_status: markedByDirector ? "awaiting_creative_director" : "scored",
        assessed_by: markedByDirector ? null : "ai",
        evidence: markedByDirector ? [] : [moment],
        suggested_fix: demoSuggestedFixes[criterionId],
        question: markedByDirector ? "Discuss this criterion with the creative director." : null,
        moments: markedByDirector ? [moment] : [],
        assessment_error: null,
      };
    }),
    stop_hold_flags: [],
    assessment_issues: [],
  };
}

function createChecks(score: number, brandFilm = false): TechnicalCheckResponse[] {
  const metadata = technicalCheck("metadata", "Video metadata verified.", {
    duration_seconds: brandFilm ? 60 : demoDuration,
    width: brandFilm ? 1920 : 1080,
    height: brandFilm ? 1080 : 1920,
    frame_rate: 30,
    aspect_ratio: brandFilm ? 16 / 9 : 9 / 16,
    has_audio: true,
  });
  const checks = [
    metadata,
    technicalCheck("black_frames", "No material black-frame issue found."),
    technicalCheck("frozen_frames", "No material frozen-frame issue found."),
    technicalCheck("silence", "Audio levels are present throughout."),
    technicalCheck("loudness", "Loudness is within the pilot range."),
    technicalCheck("scene_detection", "Scene boundaries detected."),
    technicalCheck("ocr", "On-screen text extracted from representative frames."),
    technicalCheck("speech_transcription", "Sample transcript compared with the project script."),
    technicalCheck("visual_safe_zone", "Essential text is inside the selected placement safe zone."),
    technicalCheck("visual_review", "Visual checks completed.", { finding_count: 0 }),
    technicalCheck("visual_country_details", "Territory details checked against the project context."),
    technicalCheck("order_of_events", "Order-of-events review completed against the approved script."),
    technicalCheck("speech_lip_sync", "Speech and lip-sync review completed against the project language."),
    technicalCheck("attention_risk", "Qualitative attention notes are available.", {
      notes: [
        {
          dimension: "hook_timing",
          assessment: "attention_risk",
          start_seconds: 0,
          end_seconds: 3,
          observation: "The service problem appears after the opening brand card.",
        },
        {
          dimension: "payoff",
          assessment: "potential_strength",
          start_seconds: 18,
          end_seconds: 22,
          observation: "The booking outcome is clear near the close.",
        },
      ],
    }),
    technicalCheck(
      "creative_effectiveness",
      "Invented sample score and rubric findings; no model review was run.",
      creativeValues(score, brandFilm),
    ),
  ];
  if (brandFilm) {
    const creativeCheck = checks.find((check) => check.check_id === "creative_effectiveness");
    if (creativeCheck) {
      creativeCheck.status = "incomplete";
      creativeCheck.message = "Discuss the Emotion and Craft items with a creative director.";
      creativeCheck.error_code = "CREATIVE_ASSESSMENT_INCOMPLETE";
    }
  }
  return checks;
}

export const demoMetaFindings: FindingResponse[] = [
  {
    id: "00000000-0000-4000-8000-000000000101",
    job_id: demoMetaJobId,
    comparison_key: "lead-claim-proof",
    review_status: "open",
    review_comment: null,
    reviewer_id: null,
    reviewer_name: null,
    reviewer_email: null,
    code: "CLAIM_NEEDS_EVIDENCE",
    category: "review",
    severity: "must_fix",
    title: "Add support for the same-day repair claim",
    description: "The opening promise says the repair is completed the same day, but no support or qualification appears in the supplied sample.",
    suggested_fix: "Add substantiation and any applicable qualification, or change the promise to a verifiable service window.",
    confidence: 0.94,
    evidence_coverage_count: 1,
    rubric_version: 1,
    human_verification_required: false,
    evidence: [
      {
        id: "00000000-0000-4000-8000-000000000201",
        asset_id: demoMetaAssetId,
        start_seconds: 2.2,
        end_seconds: 4.8,
        evidence_type: "demo_sample_observation",
        evidence_class: "B",
        quote_or_observation: "Invented sample: voice-over says 'same-day repair' without a qualifying detail.",
      },
    ],
  },
  {
    id: "00000000-0000-4000-8000-000000000102",
    job_id: demoMetaJobId,
    comparison_key: "cta-availability",
    review_status: "open",
    review_comment: null,
    reviewer_id: null,
    reviewer_name: null,
    reviewer_email: null,
    code: "CTA_AVAILABILITY_UNCLEAR",
    category: "visual",
    severity: "must_fix",
    title: "The booking action is difficult to read",
    description: "The final call to action is small and competes with the phone number at the end of the sample.",
    suggested_fix: "Use one prominent booking action and keep the phone number secondary.",
    confidence: 0.89,
    evidence_coverage_count: 1,
    rubric_version: 1,
    human_verification_required: false,
    evidence: [
      {
        id: "00000000-0000-4000-8000-000000000202",
        asset_id: demoMetaAssetId,
        start_seconds: 20.1,
        end_seconds: 23.2,
        evidence_type: "demo_sample_observation",
        evidence_class: "B",
        quote_or_observation: "Invented sample: booking text and phone number compete in the closing frame.",
      },
    ],
  },
  {
    id: "00000000-0000-4000-8000-000000000103",
    job_id: demoMetaJobId,
    comparison_key: "hook-context",
    review_status: "open",
    review_comment: null,
    reviewer_id: null,
    reviewer_name: null,
    reviewer_email: null,
    code: "HOOK_CONTEXT_LATE",
    category: "review",
    severity: "should_fix",
    title: "Introduce the service problem sooner",
    description: "The opening brand card delays the homeowner problem that makes the offer relevant.",
    suggested_fix: "Open with the repair problem, then introduce the service brand.",
    confidence: 0.82,
    evidence_coverage_count: 1,
    rubric_version: 1,
    human_verification_required: false,
    evidence: [
      {
        id: "00000000-0000-4000-8000-000000000203",
        asset_id: demoMetaAssetId,
        start_seconds: 0,
        end_seconds: 3.1,
        evidence_type: "demo_sample_observation",
        evidence_class: "C",
        quote_or_observation: "Invented sample judgement: the brand card occupies most of the opening beat.",
      },
    ],
  },
  {
    id: "00000000-0000-4000-8000-000000000104",
    job_id: demoMetaJobId,
    comparison_key: "proof-visual",
    review_status: "open",
    review_comment: null,
    reviewer_id: null,
    reviewer_name: null,
    reviewer_email: null,
    code: "SERVICE_PROOF_LIGHT",
    category: "visual",
    severity: "should_fix",
    title: "Show one more concrete service proof point",
    description: "The sample communicates the service but shows limited evidence of the technician's process.",
    suggested_fix: "Add a brief diagnostic or completed-repair shot that is accurate to the service offered.",
    confidence: 0.76,
    evidence_coverage_count: 1,
    rubric_version: 1,
    human_verification_required: false,
    evidence: [
      {
        id: "00000000-0000-4000-8000-000000000204",
        asset_id: demoMetaAssetId,
        start_seconds: 9.4,
        end_seconds: 12.6,
        evidence_type: "demo_sample_observation",
        evidence_class: "C",
        quote_or_observation: "Invented sample judgement: technician arrives, but the diagnostic result is not shown.",
      },
    ],
  },
  {
    id: "00000000-0000-4000-8000-000000000105",
    job_id: demoMetaJobId,
    comparison_key: "brand-recall",
    review_status: "open",
    review_comment: null,
    reviewer_id: null,
    reviewer_name: null,
    reviewer_email: null,
    code: "BRAND_RECALL_OPTIONAL",
    category: "visual",
    severity: "can_accept",
    title: "Consider a more distinctive brand sign-off",
    description: "The closing card is legible but uses a generic service icon.",
    suggested_fix: "If brand recall is a priority, use a recognizable brand asset in the sign-off.",
    confidence: 0.68,
    evidence_coverage_count: 1,
    rubric_version: 1,
    human_verification_required: false,
    evidence: [
      {
        id: "00000000-0000-4000-8000-000000000205",
        asset_id: demoMetaAssetId,
        start_seconds: 22.7,
        end_seconds: 24,
        evidence_type: "demo_sample_observation",
        evidence_class: "C",
        quote_or_observation: "Invented sample judgement: closing card uses a generic service symbol.",
      },
    ],
  },
];

export const demoBrandFindings: FindingResponse[] = [];

export const demoPreviousMetaFindings: FindingResponse[] = [
  {
    ...demoMetaFindings[0],
    id: "00000000-0000-4000-8000-000000000111",
    job_id: demoPreviousMetaJobId,
    title: "The same-day repair claim needs support",
    description: "The promise is present but no support appears in the sample.",
  },
  {
    ...demoMetaFindings[2],
    id: "00000000-0000-4000-8000-000000000112",
    job_id: demoPreviousMetaJobId,
    title: "The opening takes time to establish the problem",
  },
];

export const demoMetaJob: ReviewJobResponse = {
  id: demoMetaJobId,
  project_id: demoMetaProjectId,
  main_asset_id: demoMetaAssetId,
  rubric_version: 1,
  status: "completed",
  review_mode: "standard",
  technical_status: "pass",
  delivery_qc_state: null,
  audience_risk: "high",
  progress: 100,
  stage: "completed",
  error_code: null,
  cost_micros: 0,
  cost_currency: "USD",
  estimated_cost_micros: 0,
  estimated_duration_seconds: 90,
  cost_limit_micros: 2_000_000,
  check_results_json: createChecks(64),
};

export const demoPreviousMetaJob: ReviewJobResponse = {
  ...demoMetaJob,
  id: demoPreviousMetaJobId,
  main_asset_id: demoPreviousMetaAssetId,
  check_results_json: createChecks(51),
};

export const demoBrandJob: ReviewJobResponse = {
  id: demoBrandJobId,
  project_id: demoBrandProjectId,
  main_asset_id: demoBrandAssetId,
  rubric_version: 1,
  status: "completed",
  review_mode: "standard",
  technical_status: "pass",
  delivery_qc_state: null,
  audience_risk: "not_assessed",
  progress: 100,
  stage: "completed",
  error_code: null,
  cost_micros: 0,
  cost_currency: "USD",
  estimated_cost_micros: 0,
  estimated_duration_seconds: 90,
  cost_limit_micros: 2_000_000,
  check_results_json: createChecks(78, true),
};

export const demoProjectResponses: Record<string, ProjectResponse> = {
  [demoMetaProjectId]: {
    id: demoMetaProjectId,
    name: "Home-service ad — lead generation",
    video_type: "meta_ad",
    objective: "Lead generation",
    audience: "Homeowners looking for a reliable local repair service",
    platform_placement: "Instagram Reels, 9:16",
    territory: "India",
    language: "English",
    production_stage: "rough_cut",
    creative_brief: "Invented sample brief for a 24-second home-service lead-generation ad.",
    retention_days: 30,
    created_at: demoDate,
  },
  [demoBrandProjectId]: {
    id: demoBrandProjectId,
    name: "Everyday care — brand film",
    video_type: "brand_film",
    objective: "Brand awareness",
    audience: "People who value dependable home services",
    platform_placement: "YouTube, 16:9",
    territory: "India",
    language: "English",
    production_stage: "rough_cut",
    creative_brief: "Invented sample brand-film brief for a warm, human story.",
    retention_days: 30,
    created_at: "2026-12-12T08:15:00.000Z",
  },
};

const completeStatuses = Object.fromEntries(
  createChecks(64).map((check) => [check.check_id, check.status]),
);
const brandFilmStatuses = Object.fromEntries(
  createChecks(78, true).map((check) => [check.check_id, check.status]),
);

export const demoProjects: ProjectListItem[] = [
  {
    id: demoMetaProjectId,
    name: demoProjectResponses[demoMetaProjectId].name,
    video_type: "meta_ad",
    created_at: demoDate,
    latest_job_id: demoMetaJobId,
    latest_job_status: "completed",
    latest_job_review_mode: "standard",
    latest_job_technical_status: "pass",
    latest_job_delivery_qc_state: null,
    latest_job_has_must_fix: true,
    latest_job_must_fix_count: 2,
    latest_job_ready_for_review: false,
    latest_job_check_statuses: completeStatuses,
    latest_job_creative_coverage: 100,
    latest_job_creative_score_available: true,
    latest_job_creative_has_stop_hold: false,
    latest_job_not_verified_checks: [],
    latest_job_label_rights_complete: false,
    latest_job_label_rights_failed: false,
    reference_count: 2,
  },
  {
    id: demoBrandProjectId,
    name: demoProjectResponses[demoBrandProjectId].name,
    video_type: "brand_film",
    created_at: "2026-12-12T08:15:00.000Z",
    latest_job_id: demoBrandJobId,
    latest_job_status: "completed",
    latest_job_review_mode: "standard",
    latest_job_technical_status: "pass",
    latest_job_delivery_qc_state: null,
    latest_job_has_must_fix: false,
    latest_job_must_fix_count: 0,
    latest_job_ready_for_review: false,
    latest_job_check_statuses: brandFilmStatuses,
    latest_job_creative_coverage: 55,
    latest_job_creative_score_available: true,
    latest_job_creative_has_stop_hold: false,
    latest_job_not_verified_checks: [],
    latest_job_label_rights_complete: true,
    latest_job_label_rights_failed: false,
    reference_count: 1,
  },
];

export const demoProjectSummary: ProjectSummaryResponse = {
  total_reviews: 2,
  fix_first: 1,
  in_progress: 0,
  failed: 0,
  ready_for_review: 0,
  must_fix_findings: 2,
};

const guidance: AILabelGuidanceItem[] = [
  {
    rule_id: "india_asci",
    label: "India ASCI (from 29 Dec 2026)",
    status: "check_needed",
    reason: "The invented sample includes AI-generated voice content; confirm whether it could influence a buyer and mislead without a label.",
    note: "Product guidance only; counsel must confirm applicability.",
  },
  {
    rule_id: "india_it_rules",
    label: "India IT Rules",
    status: "check_needed",
    reason: "Remind the poster to declare realistic AI-generated media where applicable.",
    note: null,
  },
  {
    rule_id: "new_york_ai_person",
    label: "New York AI person in an ad",
    status: "not_indicated",
    reason: "The project territory is India and no AI-made person is marked in the sample checklist.",
    note: null,
  },
  {
    rule_id: "california_ai_performer",
    label: "California AI performer",
    status: "not_indicated",
    reason: "The project territory is India, outside California.",
    note: "California SB 1050 takes effect 1 Jan 2027; counsel must confirm applicability.",
  },
  {
    rule_id: "us_ftc_testimonial",
    label: "US FTC AI testimonial",
    status: "not_indicated",
    reason: "No AI-person 'I used this' testimonial is marked in the sample.",
    note: "This is not legal advice; counsel must confirm.",
  },
];

function checklist(projectId: string): LabelRightsChecklistResponse {
  return {
    project_id: projectId,
    checklist: {
      ai_generated_content: "present",
      ai_generated_components: ["voice"],
      india_asci_label: "not_checked",
      india_it_rules_declaration: "not_checked",
      new_york_ai_people_disclosure: "not_applicable",
      california_ai_performer_disclosure: "not_applicable",
      us_ftc_ai_testimonial: "not_applicable",
      music_license: "confirmed",
      footage_license: "confirmed",
      trademark_permission: "confirmed",
      voice_consent: "confirmed",
      likeness_consent: "not_applicable",
      stock_license: "not_applicable",
      model_generated_asset_rights: "confirmed",
      approved_claim_evidence: "not_checked",
      platform_territory_limits: "confirmed",
      client_sign_off: "confirmed",
    },
    complete: false,
    guidance,
  };
}

export const demoRightsByProject: Record<string, LabelRightsChecklistResponse> = {
  [demoMetaProjectId]: checklist(demoMetaProjectId),
  [demoBrandProjectId]: {
    ...checklist(demoBrandProjectId),
    checklist: {
      ...checklist(demoBrandProjectId).checklist,
      ai_generated_content: "none",
      ai_generated_components: [],
      india_asci_label: "not_applicable",
      india_it_rules_declaration: "not_applicable",
      approved_claim_evidence: "confirmed",
    },
    complete: true,
    guidance: guidance.map((item) => ({
      ...item,
      status: item.rule_id === "india_asci" ? "not_indicated" : item.status,
    })),
  },
};

function createAsset(
  projectId: string,
  assetId: string,
  filename: string,
  version: number,
  createdAt: string,
): AssetResponse {
  return {
    id: assetId,
    project_id: projectId,
    category: "main_video",
    original_filename: filename,
    size_bytes: 32_000_000,
    version,
    validated: true,
    created_at: createdAt,
    deleted_at: null,
  };
}

export const demoVersionHistories: Record<string, VersionHistoryResponse> = {
  [demoMetaProjectId]: {
    project_id: demoMetaProjectId,
    versions: [
      {
        asset: createAsset(demoMetaProjectId, demoPreviousMetaAssetId, "home-service-v1.mp4", 1, "2026-12-10T09:00:00.000Z"),
        job: demoPreviousMetaJob,
        findings: demoPreviousMetaFindings,
      },
      {
        asset: createAsset(demoMetaProjectId, demoMetaAssetId, "home-service-v2.mp4", 2, demoDate),
        job: demoMetaJob,
        findings: demoMetaFindings,
      },
    ],
  },
  [demoBrandProjectId]: {
    project_id: demoBrandProjectId,
    versions: [
      {
        asset: createAsset(demoBrandProjectId, demoBrandAssetId, "everyday-care-film.mp4", 1, "2026-12-12T08:15:00.000Z"),
        job: demoBrandJob,
        findings: demoBrandFindings,
      },
    ],
  },
};

export const demoJobs: Record<string, ReviewJobResponse> = {
  [demoMetaJobId]: demoMetaJob,
  [demoPreviousMetaJobId]: demoPreviousMetaJob,
  [demoBrandJobId]: demoBrandJob,
};

export const demoFindingsByJob: Record<string, FindingResponse[]> = {
  [demoMetaJobId]: demoMetaFindings,
  [demoPreviousMetaJobId]: demoPreviousMetaFindings,
  [demoBrandJobId]: demoBrandFindings,
};

export function getDemoProject(projectId: string): ProjectResponse | undefined {
  return demoProjectResponses[projectId];
}

export function getDemoRights(projectId: string): LabelRightsChecklistResponse | undefined {
  return demoRightsByProject[projectId];
}

export function getDemoVersions(projectId: string): VersionHistoryResponse | undefined {
  return demoVersionHistories[projectId];
}

export const DEMO_DURATION_SECONDS = demoDuration;
