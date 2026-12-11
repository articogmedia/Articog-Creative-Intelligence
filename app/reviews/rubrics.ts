export type RubricCriterion = {
  label: string;
  weight: number;
};

export const REVIEW_RUBRICS: Record<"meta_ad" | "brand_film", RubricCriterion[]> = {
  meta_ad: [
    { label: "Hook", weight: 25 },
    { label: "Offer and benefit", weight: 20 },
    { label: "Proof", weight: 15 },
    { label: "Call to action", weight: 15 },
    { label: "Sound on and sound off", weight: 10 },
    { label: "Pace", weight: 10 },
    { label: "Early branding", weight: 5 },
  ],
  brand_film: [
    { label: "Emotion", weight: 25 },
    { label: "Story", weight: 20 },
    { label: "Brand fit", weight: 20 },
    { label: "Craft", weight: 20 },
    { label: "One memorable idea", weight: 10 },
    { label: "Ending", weight: 5 },
  ],
};
