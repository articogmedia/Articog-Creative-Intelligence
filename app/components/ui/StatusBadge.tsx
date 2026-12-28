export type StatusTone = "must-fix" | "should-fix" | "can-accept" | "incomplete" | "neutral";

export type StatusBadgeProps = {
  label: string;
  tone: StatusTone;
  className?: string;
};

export function StatusBadge({ label, tone, className }: StatusBadgeProps) {
  const classes = ["ui-status-badge", `ui-status-badge--${tone}`, className]
    .filter(Boolean)
    .join(" ");
  return <span className={classes}>{label}</span>;
}
