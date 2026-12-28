import assert from "node:assert/strict";
import test from "node:test";
import {
  buildReviewEstimateQuery,
  parseFilmSceneCount,
} from "./estimate.ts";

test("film scene counts are only available for positive whole-number inputs", () => {
  assert.equal(parseFilmSceneCount("12"), 12);
  assert.equal(parseFilmSceneCount(" 8 "), 8);
  assert.equal(parseFilmSceneCount(""), null);
  assert.equal(parseFilmSceneCount("0"), null);
  assert.equal(parseFilmSceneCount("2.5"), null);
  assert.equal(parseFilmSceneCount("9007199254740992"), null);
});

test("film estimate requests include the known scene count and omit it when unknown", () => {
  const known = buildReviewEstimateQuery("feature_film", 3600, "film", 12);
  assert.equal(known.get("film_scene_count"), "12");

  const unknown = buildReviewEstimateQuery("feature_film", 3600, "film");
  assert.equal(unknown.has("film_scene_count"), false);

  const standard = buildReviewEstimateQuery("meta_ad", 30, "standard", 12);
  assert.equal(standard.has("film_scene_count"), false);
});
