import assert from "node:assert/strict";
import test from "node:test";
import {
  deriveModeSpecificReviewStatus,
  deriveReviewStatus,
  summarizeFilmSceneDecisions,
} from "./status.ts";

const baseInput = {
  jobStatus: "completed",
  mustFixCount: 0,
  checkStatuses: {},
  creativeCoverage: null,
  creativeScoreAvailable: false,
  creativeStopHold: false,
  notVerifiedChecks: [],
  labelRightsComplete: false,
  labelRightsFailed: true,
};

test("quick scans always remain labelled as triage, even with other blockers", () => {
  assert.equal(
    deriveReviewStatus({ ...baseInput, reviewMode: "quick_scan" }),
    "Triage only (not a release certificate)",
  );
  assert.equal(
    deriveModeSpecificReviewStatus("quick_scan", "pass", null),
    "Triage only (not a release certificate)",
  );
});

test("delivery status follows the pinned-profile result and defaults to incomplete", () => {
  assert.equal(
    deriveReviewStatus({
      ...baseInput,
      reviewMode: "delivery_qc",
      deliveryQcState: "pass",
      technicalStatus: "fail",
    }),
    "Delivery checks passed",
  );
  assert.equal(
    deriveReviewStatus({
      ...baseInput,
      reviewMode: "delivery_qc",
      deliveryQcState: "fail",
    }),
    "Delivery checks failed",
  );
  assert.equal(
    deriveReviewStatus({
      ...baseInput,
      reviewMode: "delivery_qc",
      deliveryQcState: null,
      technicalStatus: "pass",
    }),
    "Delivery checks incomplete",
  );
});

test("film status reports deterministic final-master state without a score", () => {
  assert.equal(
    deriveReviewStatus({ ...baseInput, reviewMode: "film", technicalStatus: "pass" }),
    "Final master: pass",
  );
  assert.equal(
    deriveReviewStatus({ ...baseInput, reviewMode: "film", technicalStatus: "conditional" }),
    "Final master: hold",
  );
  assert.equal(
    deriveReviewStatus({ ...baseInput, reviewMode: "film", technicalStatus: "incomplete" }),
    "Final master: incomplete",
  );
});

test("film scene summary counts only Keep, Discuss, and Fix decisions", () => {
  assert.deepEqual(
    summarizeFilmSceneDecisions(["keep", "discuss", "keep", "fix"]),
    { keep: 2, discuss: 1, fix: 1 },
  );
  assert.deepEqual(
    summarizeFilmSceneDecisions([]),
    { keep: 0, discuss: 0, fix: 0 },
  );
});
