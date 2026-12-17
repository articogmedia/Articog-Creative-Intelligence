import assert from "node:assert/strict";
import test from "node:test";
import {
  buildVersionFindingChoices,
  findConfirmedVersionFindingCounterpart,
  formatEvidenceTimecode,
  getStoredEvidenceFrameUrl,
} from "./version-evidence-comparison.ts";

const before = {
  asset: { id: "asset-v1", version: 1 },
  findings: [
    { id: "finding-1", comparison_key: "same-note", title: "Earlier note" },
    { id: "finding-2", comparison_key: "unmatched", title: "Unmatched note" },
  ],
};
const after = {
  asset: { id: "asset-v2", version: 2 },
  findings: [
    { id: "finding-3", comparison_key: "same-note", title: "Later note" },
  ],
};

test("builds finding choices for both selected versions", () => {
  const choices = buildVersionFindingChoices(before, after);

  assert.deepEqual(
    choices.map(({ key, side, finding }) => [key, side, finding.title]),
    [
      ["asset-v1:finding-1", "before", "Earlier note"],
      ["asset-v1:finding-2", "before", "Unmatched note"],
      ["asset-v2:finding-3", "after", "Later note"],
    ],
  );
});

test("returns only reviewer-confirmed counterparts", () => {
  const choices = buildVersionFindingChoices(before, after);
  const confirmed = findConfirmedVersionFindingCounterpart(
    choices[0],
    [{ before_finding_id: "finding-1", after_finding_id: "finding-3" }],
    before,
    after,
  );
  const unconfirmed = findConfirmedVersionFindingCounterpart(
    choices[0],
    [],
    before,
    after,
  );
  const unmatched = findConfirmedVersionFindingCounterpart(
    choices[1],
    [{ before_finding_id: "finding-1", after_finding_id: "finding-3" }],
    before,
    after,
  );

  assert.equal(confirmed?.id, "finding-3");
  assert.equal(unconfirmed, null);
  assert.equal(unmatched, null);
});

test("uses only explicit stored frame URLs", () => {
  assert.equal(getStoredEvidenceFrameUrl(undefined), null);
  assert.equal(getStoredEvidenceFrameUrl({ stored_frame_url: null }), null);
  assert.equal(getStoredEvidenceFrameUrl({ stored_frame_url: "/assets/frame.jpg" }), "/assets/frame.jpg");
  assert.equal(getStoredEvidenceFrameUrl({ stored_frame_url: "https://assets.invalid/frame.jpg" }), "https://assets.invalid/frame.jpg");
  assert.equal(getStoredEvidenceFrameUrl({ stored_frame_url: "data:image/svg+xml,frame" }), null);
});

test("formats timestamp offsets without assuming a frame rate", () => {
  assert.equal(formatEvidenceTimecode(65.25), "00:01:05.250");
  assert.equal(formatEvidenceTimecode(3600), "01:00:00.000");
  assert.equal(formatEvidenceTimecode(-1), "time unavailable");
});
