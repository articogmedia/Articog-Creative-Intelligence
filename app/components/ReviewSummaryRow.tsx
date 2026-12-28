import { Card } from "./ui";

type ReviewSummaryRowProps = {
  mustFix: number;
  shouldFix: number;
  canAccept: number;
  score: string;
  coverage: string;
  warnings: string[];
};

const SUMMARY_ITEMS = [
  { key: "mustFix", label: "Must fix" },
  { key: "shouldFix", label: "Should fix" },
  { key: "canAccept", label: "Can accept" },
] as const;

export default function ReviewSummaryRow({
  mustFix,
  shouldFix,
  canAccept,
  score,
  coverage,
  warnings,
}: ReviewSummaryRowProps) {
  const counts = { mustFix, shouldFix, canAccept };

  return (
    <Card as="section" className="report-summary" aria-label="Review summary">
      {SUMMARY_ITEMS.map(({ key, label }) => (
        <div className={`report-summary-item ${key}`} key={key}>
          <span>{label}</span>
          <strong>{counts[key]}</strong>
        </div>
      ))}
      <div className="report-summary-item">
        <span>Score</span>
        <strong>{score}</strong>
        <span className="report-summary-help">A score is not approval.</span>
      </div>
      <div className="report-summary-item">
        <span>Coverage</span>
        <strong>{coverage}</strong>
        <span className="report-summary-help">How much was checked.</span>
      </div>
      {warnings.map((warning) => (
        <p className="report-summary-warning" role="note" key={warning}>{warning}</p>
      ))}
    </Card>
  );
}
