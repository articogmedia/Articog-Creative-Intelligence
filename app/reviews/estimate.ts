import type { ReviewMode, VideoTypeId } from "./types";

export function parseFilmSceneCount(value: string): number | null {
  const trimmed = value.trim();
  if (!trimmed) return null;
  const count = Number(trimmed);
  return Number.isSafeInteger(count) && count > 0 ? count : null;
}

export function buildReviewEstimateQuery(
  videoType: VideoTypeId,
  durationSeconds: number,
  reviewMode: ReviewMode,
  filmSceneCount?: number,
): URLSearchParams {
  const query = new URLSearchParams({
    video_type: videoType,
    duration_seconds: String(durationSeconds),
    review_mode: reviewMode,
  });
  if (reviewMode === "film" && filmSceneCount !== undefined) {
    query.set("film_scene_count", String(filmSceneCount));
  }
  return query;
}
