import type { VersionFindingMatchResponse } from "./api";

type VersionFinding = { id: string };
type ComparisonVersion<TFinding extends VersionFinding> = {
  asset: { id: string; version: number };
  findings: TFinding[];
};

export type VersionFindingChoice<TFinding extends VersionFinding> = {
  key: string;
  side: "before" | "after";
  version: number;
  finding: TFinding;
};

export function buildVersionFindingChoices<TFinding extends VersionFinding>(
  before: ComparisonVersion<TFinding> | undefined,
  after: ComparisonVersion<TFinding> | undefined,
): VersionFindingChoice<TFinding>[] {
  return ([["before", before], ["after", after]] as const).flatMap(([side, version]) =>
    version
      ? version.findings.map((finding) => ({
          key: `${version.asset.id}:${finding.id}`,
          side,
          version: version.asset.version,
          finding,
        }))
      : [],
  );
}

export function findConfirmedVersionFindingCounterpart<TFinding extends VersionFinding>(
  choice: VersionFindingChoice<TFinding>,
  matches: readonly Pick<
    VersionFindingMatchResponse,
    "before_finding_id" | "after_finding_id"
  >[],
  before: ComparisonVersion<TFinding> | undefined,
  after: ComparisonVersion<TFinding> | undefined,
): TFinding | null {
  const match = matches.find((item) =>
    choice.side === "before"
      ? item.before_finding_id === choice.finding.id
      : item.after_finding_id === choice.finding.id,
  );
  if (!match) return null;

  const counterpartId =
    choice.side === "before" ? match.after_finding_id : match.before_finding_id;
  const counterpartVersion = choice.side === "before" ? after : before;
  return counterpartVersion?.findings.find((finding) => finding.id === counterpartId) ?? null;
}

export function getStoredEvidenceFrameUrl(
  evidence: object | null | undefined,
): string | null {
  if (!evidence || !("stored_frame_url" in evidence)) return null;
  const storedFrameUrl = evidence.stored_frame_url;
  if (typeof storedFrameUrl !== "string") return null;
  const url = storedFrameUrl.trim();
  if (!url) return null;
  if (url.startsWith("/") && !url.startsWith("//")) return url;
  return /^https?:\/\//i.test(url) ? url : null;
}

export function formatEvidenceTimecode(seconds: number): string {
  if (!Number.isFinite(seconds) || seconds < 0) return "time unavailable";

  const milliseconds = Math.floor(seconds * 1000);
  const hours = Math.floor(milliseconds / 3_600_000);
  const minutes = Math.floor((milliseconds % 3_600_000) / 60_000);
  const wholeSeconds = Math.floor((milliseconds % 60_000) / 1000);
  const remainder = milliseconds % 1000;
  const twoDigits = (value: number) => String(value).padStart(2, "0");

  return `${twoDigits(hours)}:${twoDigits(minutes)}:${twoDigits(wholeSeconds)}.${String(
    remainder,
  ).padStart(3, "0")}`;
}
