import type { RubricProfileResponse } from "../lib/api";

export type RubricCriterion = {
  id: string;
  label: string;
  description: string;
  weight: number;
  creativeDirectorMarks: boolean;
};

export function getReviewRubric(
  rubric: RubricProfileResponse,
  objective = "",
): RubricCriterion[] {
  const normalizedObjective = objective.trim().toLowerCase();
  const objectiveKey = {
    "sales or conversions": "sales",
    "app installs": "app_install",
    "app install": "app_install",
  }[normalizedObjective] ?? normalizedObjective;
  const objectiveWeights = rubric.objective_weights[objectiveKey];

  return rubric.criteria.map((criterion) => ({
    id: criterion.id,
    label: criterion.label,
    description: criterion.question,
    weight: objectiveWeights?.[criterion.id] ?? criterion.weight,
    creativeDirectorMarks: criterion.creative_director_marks,
  }));
}

export const CREATIVE_DIRECTOR_RATING_OPTIONS = [
  { value: 0, label: "0 · Unacceptable / absent" },
  { value: 1, label: "1 · Major weakness" },
  { value: 2, label: "2 · Partly meets brief" },
  { value: 3, label: "3 · Meets brief" },
  { value: 4, label: "4 · Excellent" },
] as const;
