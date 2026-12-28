"use client";

import { useEffect, useMemo, useRef, useState } from "react";

export type TimelineMarker = {
  id: string;
  time: number;
  tone: string;
  label: string;
  detail: string;
  onSelect: () => void;
};

export default function TimelineMarkerTrack({
  markers,
  duration,
  label,
  selectedMarkerId = null,
}: {
  markers: TimelineMarker[];
  duration: number;
  label: string;
  selectedMarkerId?: string | null;
}) {
  const trackRef = useRef<HTMLDivElement>(null);
  const [trackWidth, setTrackWidth] = useState(360);
  const [expandedMarkerId, setExpandedMarkerId] = useState<string | null>(null);

  useEffect(() => {
    const track = trackRef.current;
    if (!track) return;

    const updateWidth = () => setTrackWidth(Math.max(track.clientWidth, 24));
    updateWidth();

    if (typeof ResizeObserver === "undefined") {
      window.addEventListener("resize", updateWidth);
      return () => window.removeEventListener("resize", updateWidth);
    }

    const observer = new ResizeObserver(updateWidth);
    observer.observe(track);
    return () => observer.disconnect();
  }, []);

  const positionedMarkers = useMemo(() => {
    const width = Math.max(trackWidth, 24);
    const lastPositionByLane: number[] = [];
    const sortedMarkers = markers
      .filter((marker) => Number.isFinite(marker.time))
      .map((marker, index) => ({ marker, index }))
      .sort((left, right) => left.marker.time - right.marker.time || left.index - right.index);

    const positioned = sortedMarkers.map(({ marker }) => {
      const progress = Math.max(0, Math.min(1, marker.time / duration));
      const left = 6 + progress * Math.max(width - 12, 0);
      let lane = lastPositionByLane.findIndex((lastPosition) => left - lastPosition >= 16);
      if (lane === -1) lane = lastPositionByLane.length;
      lastPositionByLane[lane] = left;
      return { marker, left, lane };
    });

    return positioned.map((item) => ({
      ...item,
      alignment: item.left < 96
        ? "left" as const
        : item.left > width - 96
          ? "right" as const
          : "center" as const,
    }));
  }, [duration, markers, trackWidth]);

  const trackHeight = Math.max(36, 20 + positionedMarkers.reduce(
    (highestLane, marker) => Math.max(highestLane, marker.lane + 1),
    0,
  ) * 18);

  return (
    <div
      className="timeline-dot-track"
      ref={trackRef}
      role="group"
      aria-label={label}
      style={{ height: `${trackHeight}px` }}
    >
      {positionedMarkers.map(({ marker, left, lane, alignment }) => (
        <button
          type="button"
          key={marker.id}
          className={`timeline-dot-marker ${marker.tone} tooltip-${alignment}`}
          style={{ left: `${left}px`, top: `${6 + lane * 18}px` }}
          aria-label={`${marker.label}: ${marker.detail}`}
          aria-pressed={selectedMarkerId === marker.id}
          aria-expanded={expandedMarkerId === marker.id}
          onClick={() => {
            setExpandedMarkerId((current) => current === marker.id ? null : marker.id);
            marker.onSelect();
          }}
        >
          <span className="timeline-dot-tooltip" aria-hidden="true">
            <strong>{marker.label}</strong>
            <span>{marker.detail}</span>
          </span>
        </button>
      ))}
    </div>
  );
}
