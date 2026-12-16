import type { ReviewMode } from "./types";

export type ReviewStatus =
  | "Fix first"
  | "Stop / hold"
  | "Review incomplete"
  | "Ready for human approval"
  | "In Progress"
  | "Checks failed"
  | "Cancelled"
  | "Not started"
  | "Loading";

export type ReviewStatusInput = {
  jobStatus: "queued" | "running" | "completed" | "incomplete" | "failed" | "cancelled" | null;
  reviewMode?: ReviewMode;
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

export function deriveReviewStatus(input: ReviewStatusInput): ReviewStatus {
  if (input.labelRightsFailed) return "Stop / hold";
  if (!input.jobStatus) return "Not started";
  if (input.jobStatus === "queued" || input.jobStatus === "running") return "In Progress";
  if (input.jobStatus === "failed") return "Checks failed";
  if (input.jobStatus === "incomplete") return "Review incomplete";
  if (input.jobStatus === "cancelled") return "Cancelled";
  if (
    input.reviewMode === "quick_scan" ||
    input.reviewMode === "delivery_qc" ||
    input.reviewMode === "film"
  ) {
    return "Review incomplete";
  }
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
