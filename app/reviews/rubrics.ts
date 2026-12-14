export type RubricCriterion = {
  id: string;
  label: string;
  description: string;
  weight: number;
  creativeDirectorMarks?: boolean;
};

export const REVIEW_RUBRICS: Record<"meta_ad" | "brand_film", RubricCriterion[]> = {
  meta_ad: [
    {
      id: "hook",
      label: "Hook",
      description: "Does the first 3 seconds show the problem, product or result to the right person?",
      weight: 25,
    },
    {
      id: "offer_and_benefit",
      label: "Benefit and relevance",
      description: "Can a stranger say what is offered and why it helps after one viewing?",
      weight: 20,
    },
    {
      id: "proof",
      label: "Proof and objections",
      description: "Is there a demonstration, result, number or real reason to believe, and are likely objections addressed?",
      weight: 15,
    },
    {
      id: "call_to_action",
      label: "CTA and action clarity",
      description: "Is there one clear next step, seen and spoken?",
      weight: 15,
    },
    {
      id: "early_branding",
      label: "Brand and memorability",
      description: "Can viewers tell whose ad it is and remember the brand without a forced logo?",
      weight: 5,
    },
    {
      id: "pace",
      label: "Pace and creative fit",
      description: "Does the pacing fit the placement and leave no stretch where nothing new happens?",
      weight: 10,
    },
    {
      id: "sound_on_and_sound_off",
      label: "Sound-off and placement",
      description: "Does the message work on mute, and is essential text clear in the intended placement?",
      weight: 10,
    },
  ],
  brand_film: [
    {
      id: "emotion",
      label: "Emotion",
      description: "What should the viewer feel, and does it build to a clear moment?",
      weight: 25,
      creativeDirectorMarks: true,
    },
    {
      id: "story",
      label: "Story",
      description: "Is there a person, a change and a reason to care?",
      weight: 20,
    },
    {
      id: "brand_fit",
      label: "Brand fit",
      description: "Could this film belong to any other company? Are the brand's own colours, sounds, characters or style present?",
      weight: 20,
    },
    {
      id: "craft",
      label: "Craft",
      description: "Light, framing, performance, design, music and sound.",
      weight: 20,
      creativeDirectorMarks: true,
    },
    {
      id: "one_memorable_idea",
      label: "One memorable idea",
      description: "Can the film be described in one sentence a day later?",
      weight: 10,
    },
    {
      id: "ending",
      label: "Ending",
      description: "Does the brand's arrival feel earned?",
      weight: 5,
    },
  ],
};

const META_OBJECTIVE_WEIGHTS: Record<string, Record<string, number>> = {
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

export function getReviewRubric(
  videoType: "meta_ad" | "brand_film",
  objective = "",
): RubricCriterion[] {
  const criteria = REVIEW_RUBRICS[videoType];
  if (videoType !== "meta_ad") return criteria;

  const normalizedObjective = objective.trim().toLowerCase();
  const objectiveKey =
    normalizedObjective === "sales or conversions"
      ? "sales"
      : normalizedObjective === "app installs" || normalizedObjective === "app install"
        ? "app_install"
        : normalizedObjective;
  const weights = META_OBJECTIVE_WEIGHTS[objectiveKey];
  return weights
    ? criteria.map((criterion) => ({
        ...criterion,
        weight: weights[criterion.id] ?? criterion.weight,
      }))
    : criteria;
}

export const CREATIVE_DIRECTOR_RATING_OPTIONS = [
  { value: 0, label: "0 · Unacceptable / absent" },
  { value: 1, label: "1 · Major weakness" },
  { value: 2, label: "2 · Partly meets brief" },
  { value: 3, label: "3 · Meets brief" },
  { value: 4, label: "4 · Excellent" },
] as const;
