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
      label: "Offer and benefit",
      description: "Can a stranger say what is offered and why it helps after one viewing?",
      weight: 20,
    },
    {
      id: "proof",
      label: "Proof",
      description: "Is there a demonstration, result, number or real reason to believe?",
      weight: 15,
    },
    {
      id: "call_to_action",
      label: "Call to action",
      description: "Is there one clear next step, seen and spoken?",
      weight: 15,
    },
    {
      id: "sound_on_and_sound_off",
      label: "Sound on and sound off",
      description: "Does the message work on mute, and does the sound add something?",
      weight: 10,
    },
    {
      id: "pace",
      label: "Pace",
      description: "Is there any stretch where nothing new happens?",
      weight: 10,
    },
    {
      id: "early_branding",
      label: "Early branding",
      description: "Can viewers tell whose ad it is without a forced logo?",
      weight: 5,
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

export const CREATIVE_DIRECTOR_RATING_OPTIONS = [
  { value: 0, label: "0 · Unacceptable / absent" },
  { value: 1, label: "1 · Major weakness" },
  { value: 2, label: "2 · Partly meets brief" },
  { value: 3, label: "3 · Meets brief" },
  { value: 4, label: "4 · Excellent" },
] as const;
