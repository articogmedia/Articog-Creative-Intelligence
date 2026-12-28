import type { FindingResponse } from "../lib/api";

type ReviewFindingCardsProps = {
  findings: FindingResponse[];
  selectedFindingId: string | null;
  onSeek: (seconds: number) => void;
  onFindingSelected: (findingId: string) => void;
  onManage: () => void;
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

function formatSeverityLabel(severity: FindingResponse["severity"]): string {
  const label = severity.replaceAll("_", " ");
  return label.charAt(0).toUpperCase() + label.slice(1);
}

export default function ReviewFindingCards({
  findings,
  selectedFindingId,
  onSeek,
  onFindingSelected,
  onManage,
}: ReviewFindingCardsProps) {
  return (
    <section className="report-finding-cards" aria-label="Findings by severity and time">
      <div className="section-heading">
        <h2 className="section-title">Findings</h2>
        <button type="button" className="btn ghost" onClick={onManage}>
          Manage findings
        </button>
      </div>
      {findings.length === 0 ? (
        <p className="small muted">
          No findings are available yet. Check the review status or try again when checks finish.
        </p>
      ) : (
        <ul className="report-finding-card-list">
          {findings.map((finding) => {
            const start = findingStart(finding);
            return (
              <li key={finding.id}>
                <button
                  type="button"
                  className="report-finding-card"
                  aria-pressed={selectedFindingId === finding.id}
                  onClick={() => {
                    if (start !== null) onSeek(start);
                    onFindingSelected(finding.id);
                  }}
                  aria-label={`Jump to ${findingTime(finding)}: ${finding.title}, ${formatSeverityLabel(finding.severity)}`}
                >
                  <span className={`finding-severity ${finding.severity}`}>
                    {formatSeverityLabel(finding.severity)}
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
