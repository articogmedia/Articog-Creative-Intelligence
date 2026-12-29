import assert from "node:assert/strict";
import test from "node:test";
import {
  EVIDENCE_CLASSES,
  evidenceClassDescription,
  formatEvidenceClass,
  isEvidenceClass,
} from "./evidence.ts";

test("evidence classes retain the specification's separate meanings", () => {
  assert.deepEqual(EVIDENCE_CLASSES, ["A", "B", "C", "D", "E"]);
  assert.deepEqual(
    EVIDENCE_CLASSES.map(evidenceClassDescription),
    [
      "Measured",
      "Verified visual or transcript observation",
      "Subjective rubric judgment",
      "Validated statistical prediction",
      "Hypothesis",
    ],
  );
  assert.equal(formatEvidenceClass("D"), "Class D — Validated statistical prediction");
  assert.equal(isEvidenceClass("E"), true);
  assert.equal(isEvidenceClass("F"), false);
});
