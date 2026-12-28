"use client";

import { useRef, type MouseEvent } from "react";
import { StatusBadge, type StatusTone } from "./ui";

type ReviewReportHeaderProps = {
  title: string;
  version: string;
  status: string;
  instruction: string;
  loading: boolean;
  error: string;
  demoMode: boolean;
  pdfExporting: boolean;
  onRetry: () => void;
  onPrint: () => void;
  onExportPdf: () => void;
  onExportJson: () => void;
  onExportCsv: () => void;
};

function statusTone(status: string): StatusTone {
  if (["Fix first", "Stop / hold", "Checks failed", "Delivery checks failed", "Final master: hold"].includes(status)) {
    return "must-fix";
  }
  if (
    status.toLowerCase().includes("incomplete") ||
    ["In Progress", "Loading", "Not started", "Triage only (not a release certificate)"].includes(status)
  ) {
    return "incomplete";
  }
  return "neutral";
}

export default function ReviewReportHeader({
  title,
  version,
  status,
  instruction,
  loading,
  error,
  demoMode,
  pdfExporting,
  onRetry,
  onPrint,
  onExportPdf,
  onExportJson,
  onExportCsv,
}: ReviewReportHeaderProps) {
  const exportMenu = useRef<HTMLDetailsElement>(null);
  const tone = statusTone(status);

  function runExport(event: MouseEvent<HTMLButtonElement>, action: () => void) {
    event.preventDefault();
    exportMenu.current?.removeAttribute("open");
    action();
  }

  return (
    <header className="report-header">
      <div className="report-header-copy">
        <h1 className="h1">{title}</h1>
        <p className={`report-instruction report-instruction--${tone}`}>{instruction}</p>
        <p className="small muted">{version}</p>
        {demoMode && (
          <p className="small demo-sample-note" role="note">
            Invented sample report. No real video was uploaded or reviewed.
          </p>
        )}
        {error && <p className="error-message" role="alert">{error}</p>}
        {error && (
          <button type="button" className="btn ghost" onClick={onRetry}>
            Try again
          </button>
        )}
      </div>
      <div className="report-header-actions">
        <StatusBadge
          label={status}
          tone={tone}
          className="report-status-badge"
        />
        <details className="export-menu" ref={exportMenu}>
          <summary className="btn ghost">Export</summary>
          <div className="export-menu-panel" aria-label="Export report">
            <button type="button" disabled={loading} onClick={(event) => runExport(event, onPrint)}>
              Print
            </button>
            <button
              type="button"
              disabled={loading || pdfExporting}
              onClick={(event) => runExport(event, onExportPdf)}
            >
              {pdfExporting ? "Creating PDF…" : "PDF"}
            </button>
            <button type="button" disabled={loading} onClick={(event) => runExport(event, onExportJson)}>
              JSON
            </button>
            <button type="button" disabled={loading} onClick={(event) => runExport(event, onExportCsv)}>
              CSV
            </button>
          </div>
        </details>
      </div>
    </header>
  );
}
