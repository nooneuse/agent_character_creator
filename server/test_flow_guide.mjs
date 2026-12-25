// SPDX-License-Identifier: Apache-2.0
import test from "node:test";
import assert from "node:assert/strict";
import {
  approvableSlots, referenceProgress, candidateProgress, groupProgress, releaseProgress, unfinishedJob,
} from "../web/flow_guide.js";

const head = { slot: "head_02", role: "head" };
const body = { slot: "body_04", role: "body" };

test("reference readiness checks directions and distinguishes review from presence", () => {
  const views = ["front", "left", "back", "right"].map(side => ({ slot: "body_" + side, url: side }));
  const slots = Object.fromEntries(views.map(i => [i.slot, { status: "approved" }]));
  assert.equal(referenceProgress(views, { slots }).step, "next");
  slots.body_right.status = "needs_fix";
  const check = referenceProgress(views, { slots });
  assert.equal(check.step, "review");
  assert.deepEqual(check.ready, ["body"]);
  assert.deepEqual(check.fixes, [views[3]]);
  views[0].url = null;
  const partial = referenceProgress(views, { slots });
  assert.equal(partial.count, 3);
  assert.deepEqual(partial.ready, []);
  assert.equal(partial.step, "make");
});

test("resume at an available unselected candidate before generating more", () => {
  const picks = { head: head.slot, body: body.slot };
  assert.equal(candidateProgress([head, body], picks).step, "next");
  assert.deepEqual(candidateProgress([head, body], { head: head.slot }),
    { step: "compare", role: "body", chosen: ["head"] });
  assert.deepEqual(candidateProgress([body]), { step: "compare", role: "body", chosen: [] });
  assert.deepEqual(candidateProgress([head], picks), { step: "make", role: "body", chosen: ["head"] });
});

test("sync suggestions respect role, stage and terminal job state", () => {
  const job = { stage: "segment", params: { role: "head" }, status: "unknown" };
  const pending = role => unfinishedJob({ job }, ["segment"], role);
  assert.equal(pending("head"), job);
  assert.equal(pending("body"), undefined);
  assert.equal(unfinishedJob({ job }, ["candidates"], "head"), undefined);
  for (const status of ["cancelled", "canceled", "error", "failed", "success"]) {
    job.status = status;
    assert.equal(pending("head"), undefined);
  }
});

test("existing files do not skip a missing split or an empty grouping", () => {
  const files = { parts_head_glb: "head.glb" };
  const groups = { texture_groups: { head: { parts: ["head__skin"] } } };
  assert.equal(groupProgress({}, {}, [], { body: body.slot }).role, "body");
  assert.equal(groupProgress(files, groups, [{}]).step, "split");
  assert.equal(groupProgress(files, groups, [{}]).role, "body");
  files.parts_body_glb = "body.glb";
  assert.equal(groupProgress(files, {}, [{}]).step, "group");
  assert.equal(groupProgress(files, groups, []).step, "group");
  assert.equal(groupProgress(files, groups, [{}]).step, "export");
});

test("a previous release remains downloadable when preview points elsewhere", () => {
  const files = { release_vrm: "avatar.vrm", release_bundle: "bundle.zip", vrm_preview: "preview.vrm" };
  const old = releaseProgress(files);
  assert.equal(old.current, false);
  assert.equal(old.step, "check");
  assert.deepEqual(old.downloads, ["release_vrm", "release_bundle"]);
  files.vrm_preview = files.release_vrm;
  assert.equal(releaseProgress(files).step, "download");
  assert.equal(releaseProgress({ release_blend: "work.blend" }).step, "download");
  assert.equal(releaseProgress({ release_thumbnail: "thumb.png" }).step, "check");
});

test("batch approval uses only visible pending files and excludes unresolved defects", () => {
  const views = ["front", "left", "back", "right"].map(side => ({ slot: "head_" + side, url: side }));
  const review = { slots: { head_back: { status: "needs_fix" }, head_left: { status: "approved" },
    head_right: { status: "pending", note: "keep" } },
    defects: [{ slot: "head_front", resolved: false }, { slot: "head_right", resolved: true }] };
  assert.deepEqual(approvableSlots([...views, { slot: "body_back", url: null }], review), ["head_right"]);
  assert.deepEqual(approvableSlots(views.slice(0, 3), review), []);
  assert.equal(review.slots.head_right.note, "keep");
});
