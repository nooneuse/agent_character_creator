// SPDX-License-Identifier: Apache-2.0
import test from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";

const source = await readFile(new URL("../web/attachment_metrics.js", import.meta.url));
const { localOffset, measureTrack } = await import("data:text/javascript;base64," + source.toString("base64"));
const face = [[0, 0, 0], [1, 0, 0], [0, 1, 0]];
const near = (a, b) => assert.ok(Math.abs(a - b) < 1e-9, a + " vs " + b);

function sample(a, b, triangle = face) {
  return { a, b, offset: localOffset(a, b, ...triangle) };
}

test("a non-vertex anchor follows rigid motion without drift", () => {
  const a = [0.2, 0.35, 0.01], b = [0.2, 0.35, 0];
  const rotate = ([x, y, z]) => [z + 0.4, -x + 0.5, -y];
  const rest = sample(a, b);
  const moved = sample(rotate(a), rotate(b), face.map(rotate));
  const { frames } = measureTrack([rest, moved], rest.offset);
  near(frames[1].gapMm, 10);
  near(frames[1].driftMm, 0);
});

test("sliding at constant separation changes the relative vector", () => {
  const b = [0, 0, 0];
  const rest = sample([0.003, 0, 0], b), slipped = sample([0, 0.003, 0], b);
  const result = measureTrack([rest, slipped, rest], rest.offset);
  near(result.frames[0].gapMm, result.frames[1].gapMm);
  near(result.peakMm, Math.sqrt(18));
  near(result.maxGapMm, 3);
  assert.equal(result.gapFrame, 0);
  assert.equal(result.peakFrame, 1);
});

test("physics on uses the same neutral baseline and can peak at frame zero", () => {
  const b = [0, 0, 0];
  const rest = sample([0, 0, 0.003], b);
  const result = measureTrack([sample([0, 0, 0.008], b), rest], rest.offset);
  near(result.peakMm, 5);
  assert.equal(result.peakFrame, 0);
});

test("a collapsed reference face retains gap but has no displacement measurement", () => {
  const bad = sample([0, 0, 0.01], [0, 0, 0], [face[0], face[1], face[1]]);
  const good = sample([0, 0, 0.01], [0, 0, 0]);
  const result = measureTrack([bad, good], good.offset);
  assert.deepEqual(result.frames[0], { gapMm: 10, driftMm: null });
  assert.equal(result.peakFrame, 1);
  assert.equal(measureTrack([bad, good], bad.offset).peakFrame, null);
});
