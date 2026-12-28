import type { FindingResponse } from "../lib/api";

type ReviewFindingCardsProps = {
  findings: FindingResponse[];
  onSeek: (seconds: number) => void;
  onFindingSelected: (findingId: string) => void;
};

function findingStart(finding: FindingResponse): number | null {
  return finding.evidence[0]?.start_seconds ?? null;
}

function findingTime(finding: FindingResponse): string {
  const evidence = finding.evidence[0];
  return evidence
    ? `${evidence.start_seconds.toFixed(2)}–${evidence.end_seconds.toFixed(2)}s`
    : "Time unavailable";
}

export default function ReviewFindingCards({
  findings,
  onSeek,
  onFindingSelected,
}: ReviewFindingCardsProps) {
  return (
    <section className="report-finding-cards" aria-label="Findings by severity and time">
      <h2 className="section-title">Findings</h2>
      {findings.length === 0 ? (
        <p className="small muted">No findings are available for this review.</p>
      ) : (
        <ul className="report-finding-card-list">
          {findings.map((finding) => {
            const start = findingStart(finding);
            return (
              <li key={finding.id}>
                <button
                  type="button"
                  className="report-finding-card"
                  onClick={() => {
                    if (start !== null) onSeek(start);
                    onFindingSelected(finding.id);
                  }}
                  aria-label={`Jump to ${findingTime(finding)}: ${finding.title}, ${finding.severity.replaceAll("_", " ")}`}
                >
                  <span className={`finding-severity ${finding.severity}`}>
                    {finding.severity.replaceAll("_", " ")}
                  </span>
                  <span className="report-finding-time">{findingTime(finding)}</span>
                  <strong>{finding.title}</strong>
                  <span className="report-finding-description">
                    {finding.description || "Finding details are unavailable."}
                  </span>
                  <span className="report-finding-fix">
                    Suggested fix: {finding.suggested_fix || "Unavailable."}
                  </span>
                </button>
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}
