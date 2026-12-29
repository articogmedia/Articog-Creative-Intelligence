export const EVIDENCE_CLASSES = ["A", "B", "C", "D", "E"] as const;

export type EvidenceClass = (typeof EVIDENCE_CLASSES)[number];

const EVIDENCE_CLASS_DESCRIPTIONS: Record<EvidenceClass, string> = {
  A: "Measured",
  B: "Verified visual or transcript observation",
  C: "Subjective rubric judgment",
  D: "Validated statistical prediction",
  E: "Hypothesis",
};

export function isEvidenceClass(value: unknown): value is EvidenceClass {
  return typeof value === "string" && EVIDENCE_CLASSES.some((evidenceClass) => evidenceClass === value);
}

export function evidenceClassDescription(evidenceClass: EvidenceClass): string {
  return EVIDENCE_CLASS_DESCRIPTIONS[evidenceClass];
}

export function formatEvidenceClass(evidenceClass: EvidenceClass): string {
  return `Class ${evidenceClass} — ${evidenceClassDescription(evidenceClass)}`;
}
