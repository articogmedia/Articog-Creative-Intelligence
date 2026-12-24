import type { ReviewMode } from "./types";

export type ReviewStatus =
  | "Fix first"
  | "Stop / hold"
  | "Review incomplete"
  | "Ready for human approval"
  | "Triage only (not a release certificate)"
  | "Delivery checks passed"
  | "Delivery checks failed"
  | "Delivery checks incomplete"
  | "Final master: pass"
  | "Final master: hold"
  | "Final master: incomplete"
  | "In Progress"
  | "Checks failed"
  | "Cancelled"
  | "Not started"
  | "Loading";

export type ReviewStatusInput = {
  jobStatus: "queued" | "running" | "completed" | "incomplete" | "failed" | "cancelled" | null;
  reviewMode?: ReviewMode | null;
  deliveryQcState?: "pass" | "fail" | "incomplete" | null;
  requiresSafeZone?: boolean;
  technicalStatus?: "pass" | "conditional" | "fail" | "incomplete";
  mustFixCount: number | null;
  checkStatuses: Record<string, string>;
  creativeCoverage: number | null;
  creativeScoreAvailable: boolean;
  creativeStopHold: boolean;
  notVerifiedChecks: string[];
  labelRightsComplete: boolean;
  labelRightsFailed: boolean;
};

const REQUIRED_TECHNICAL_CHECKS = [
  "metadata",
  "black_frames",
  "frozen_frames",
  "silence",
  "loudness",
];
const REQUIRED_AI_REVIEW_CHECKS = [
  "visual_country_details",
  "order_of_events",
  "speech_lip_sync",
  "attention_risk",
];

export function deriveFilmFinalMasterStatus(
  technicalStatus: "pass" | "conditional" | "fail" | "incomplete" | undefined,
): "pass" | "hold" | "incomplete" {
  if (technicalStatus === "pass") return "pass";
  if (technicalStatus === "fail" || technicalStatus === "conditional") return "hold";
  return "incomplete";
}

export function summarizeFilmSceneDecisions(
  decisions: readonly ("keep" | "discuss" | "fix")[],
): { keep: number; discuss: number; fix: number } {
  return decisions.reduce(
    (counts, decision) => {
      counts[decision] += 1;
      return counts;
    },
    { keep: 0, discuss: 0, fix: 0 },
  );
}

export function deriveModeSpecificReviewStatus(
  reviewMode: ReviewMode | null | undefined,
  technicalStatus: "pass" | "conditional" | "fail" | "incomplete" | undefined,
  deliveryQcState: "pass" | "fail" | "incomplete" | null | undefined,
): ReviewStatus | null {
  if (reviewMode === "quick_scan") {
    return "Triage only (not a release certificate)";
  }
  if (reviewMode === "delivery_qc") {
    if (deliveryQcState === "pass") return "Delivery checks passed";
    if (deliveryQcState === "fail") return "Delivery checks failed";
    return "Delivery checks incomplete";
  }
  if (reviewMode === "film") {
    const finalMasterStatus = deriveFilmFinalMasterStatus(technicalStatus);
    if (finalMasterStatus === "pass") return "Final master: pass";
    if (finalMasterStatus === "hold") return "Final master: hold";
    return "Final master: incomplete";
  }
  return null;
}

export function deriveReviewStatus(input: ReviewStatusInput): ReviewStatus {
  if (!input.jobStatus) return "Not started";
  if (input.jobStatus === "queued" || input.jobStatus === "running") return "In Progress";
  const modeSpecificStatus = deriveModeSpecificReviewStatus(
    input.reviewMode,
    input.technicalStatus,
    input.deliveryQcState,
  );
  if (modeSpecificStatus) return modeSpecificStatus;
  if (input.labelRightsFailed) return "Stop / hold";
  if (input.jobStatus === "failed") return "Checks failed";
  if (input.jobStatus === "incomplete") return "Review incomplete";
  if (input.jobStatus === "cancelled") return "Cancelled";
  if (input.technicalStatus === "fail") return "Fix first";
  if ((input.mustFixCount ?? 0) > 0) return "Fix first";
  if (input.creativeStopHold) return "Stop / hold";
  if (input.technicalStatus === "incomplete") return "Review incomplete";
  if (input.notVerifiedChecks.length > 0) return "Review incomplete";
  if (!REQUIRED_TECHNICAL_CHECKS.every((checkId) => input.checkStatuses[checkId] === "complete")) {
    return "Review incomplete";
  }
  if (input.requiresSafeZone && input.checkStatuses.visual_safe_zone !== "complete") {
    return "Review incomplete";
  }
  if (input.checkStatuses.visual_review !== "complete") return "Review incomplete";
  if (!REQUIRED_AI_REVIEW_CHECKS.every((checkId) => input.checkStatuses[checkId] === "complete")) {
    return "Review incomplete";
  }
  if (
    input.checkStatuses.creative_effectiveness !== "complete" ||
    input.creativeCoverage !== 100 ||
    !input.creativeScoreAvailable
  ) {
    return "Review incomplete";
  }
  if (!input.labelRightsComplete) return "Review incomplete";
  return "Ready for human approval";
}

export function formatNotVerifiedChecks(checkIds: string[]): string {
  if (!checkIds.length) return "";
  const labels = checkIds.map((checkId) =>
    checkId
      .replace(/^visual_/, "")
      .replaceAll("_", " ")
      .replace(/\b\w/g, (letter) => letter.toUpperCase()),
  );
  return `Not verified: ${labels.join(", ")}`;
}
