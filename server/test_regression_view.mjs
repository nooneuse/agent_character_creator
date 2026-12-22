// SPDX-License-Identifier: Apache-2.0
import assert from "node:assert/strict";
import test from "node:test";
import { comparisonName, createVisibility, panelPoint, cropAt, focusAt, applyCrop, drawSilhouette } from "../web/regression_view.js";

test("a scaled sheet excludes captions and maps both halves into the shared camera", () => {
  const hit = (clientX, clientY) => panelPoint({ clientX, clientY },
    { left: 10, top: 20, width: 680, height: 370 }, 680, 60);
  assert.equal(hit(50, 49), null);
  assert.equal(hit(690, 60), null);
  assert.deepEqual(hit(180, 220), { side: 0, pointer: { x: 0, y: 0 } });
  assert.deepEqual(hit(350, 50), { side: 1, pointer: { x: -1, y: 1 } });
});

const part = (node, name, visible = true) => ({ node, name, nodeName: name, mesh: { visible } });
const tracker = (...parts) => ({
  parts, pick: (camera, pointer, targets) => targets.length ? { part: targets[0] } : null,
});

test("match unique nodes with multiple primitives, skip hidden parts, preserve original visibility", () => {
  const left = tracker(part(1, "hem"), part(1, "hem"), part(3, "belt"));
  const right = tracker(part(1, "belt", false), part(8, "hem"), part(8, "hem", false));
  const view = createVisibility([left, right]);
  view.hide(1);
  assert.deepEqual(view.snapshot(0), [{ node: 1, name: "hem" }]);
  assert.deepEqual(view.snapshot(1), [{ node: 8, name: "hem" }]);
  assert.deepEqual(left.parts.map(p => p.mesh.visible), [false, false, true]);
  view.hide(0);
  assert.equal(view.snapshot(0)[1].name, "belt");
  view.hide(0);
  assert.equal(view.snapshot(0).length, 2);
  view.restore();
  assert.deepEqual(right.parts.map(p => p.mesh.visible), [false, true, false]);
  assert.deepEqual(view.snapshot(0), []);
});

test("ambiguous or absent counterparts only change the picked side", () => {
  for (const names of [["hem", "hem"], ["belt"]]) {
    const left = tracker(part(0, "hem"));
    const right = tracker(...names.map((name, i) => part(i, name)));
    const view = createVisibility([left, right]);
    assert.match(view.hide(0), /仅隐藏/);
    assert.deepEqual(view.snapshot(1), []);
    assert.equal(left.parts[0].mesh.visible, false);
    view.restore();
    if (names.length === 2) {
      view.hide(1);
      assert.equal(left.parts[0].mesh.visible, true);
      assert.equal(right.parts[1].mesh.visible, true);
    }
  }
});

test("loader labels cannot pair an unnamed skirt with a leg, even with one explicitly named side", () => {
  for (const [a, b] of [[undefined, undefined], [null, "mesh_0"], ["mesh_0", null], [" ", " "]]) {
    const left = tracker({ ...part(0, "mesh_0"), nodeName: a });
    const right = tracker({ ...part(0, "mesh_0"), nodeName: b });
    const view = createVisibility([left, right]);
    assert.match(view.hide(0), /仅隐藏/);
    assert.deepEqual(view.snapshot(0), [{ node: 0, name: "mesh_0" }]);
    assert.equal(right.parts[0].mesh.visible, true);
    assert.deepEqual(view.snapshot(1), []);
  }
  // An actual node name can look like a generated label.
  const explicit = createVisibility([tracker(part(1, "mesh_0")), tracker(part(2, "mesh_0"))]);
  explicit.hide(0);
  assert.deepEqual(explicit.snapshot(1), [{ node: 2, name: "mesh_0" }]);
});

test("export names distinguish motion views and preserve still names", () => {
  const frame = { project: "demo", mode: "crouch", frame: 112, angle: 45, region: "hips",
    physics: false, sources: [{ hidden: [{ node: 1 }] }, { hidden: [] }] };
  assert.equal(comparisonName(frame), "demo-crouch-F112-45-hips-physics-off-hidden-L1-R0");
  assert.match(comparisonName({ ...frame, region: "", physics: true }), /-full-physics-on-hidden-L1-R0$/);
  assert.match(comparisonName({ ...frame, region: "shoulders", sources: [...frame.sources].reverse() }),
    /-shoulders-physics-off-hidden-L0-R1$/);
  assert.equal(comparisonName({ project: "demo", mode: "face", shot: { label: "blink" }, angle: 0 }),
    "demo-face-blink-0");
});

test("a solo panel picks the candidate, including when no reference exists", () => {
  const rect = { left: 50, top: 10, width: 340, height: 370 };
  for (const side of [0, 1]) {
    const hit = y => panelPoint({ clientX: 220, clientY: y }, rect, 680, 60, [side]);
    assert.equal(hit(39), null);
    assert.deepEqual(hit(210), { side, pointer: { x: 0, y: 0 } });
  }
  const view = createVisibility([tracker(part(1, "hem"))]);
  assert.equal(view.hide(0), "已隐藏 hem");
  view.restore();
  assert.deepEqual(view.snapshot(0), []);
});

test("repeated focus uses the current crop and projection remains inside the full frame", () => {
  const full = cropAt(1);
  const first = focusAt(full, { x: -0.25, y: 0.5 });
  assert.deepEqual(first, { zoom: 2, x: -0.25, y: 0.5 });
  const next = focusAt(first, { x: 0.5, y: -0.25 });
  assert.deepEqual(next, { zoom: 2, x: 0, y: 0.375 });
  assert.deepEqual(cropAt(1, 1, -1), full);
  const edge = cropAt(8, -3, 2);
  const camera = { left: -4, right: 4, updateProjectionMatrix() { this.updated = true; } };
  applyCrop(camera, edge);
  assert.equal(camera.updated, true);
  assert.deepEqual([camera.left, camera.right, camera.bottom, camera.top], [-4, -3, 3, 4]);
});

test("silhouette confines compositing to one panel and restores shared state even on failure", () => {
  const stage = { background: "studio" };
  const renderer = { alpha: 1, getClearAlpha() { return this.alpha; }, setClearAlpha(a) { this.alpha = a; } };
  const ops = [];
  const ctx = { save() {}, beginPath() {}, rect(...bounds) { ops.push(bounds); }, clip() {}, clearRect() {},
    drawImage() {}, fillRect() { ops.push(this.globalCompositeOperation); }, restore() { ops.push("restore"); } };
  const draw = fail => drawSilhouette(ctx, stage, renderer, () => {
    assert.equal(stage.background, null);
    assert.equal(renderer.alpha, 0);
    if (fail) throw Error("render failed");
  }, 680, 60, 680);
  draw(false);
  assert.deepEqual(ops, [[680, 60, 680, 680], "source-in", "destination-over", "restore"]);
  assert.equal(stage.background, "studio");
  assert.equal(renderer.alpha, 1);
  assert.throws(() => draw(true), /render failed/);
  assert.equal(ops.at(-1), "restore");
  assert.equal(stage.background, "studio");
  assert.equal(renderer.alpha, 1);
});

test("distinguish single, paired and candidate-only contour exports", () => {
  const source = { hidden: [] };
  const frame = { project: "demo", mode: "squat", frame: 112, angle: 90, physics: true,
    sources: [source, source], crop: cropAt(4, -0.25, 0.375), silhouette: true };
  assert.match(comparisonName({ ...frame, display: "copy" }), /-copy-silhouette-4x--0.250-0.375$/);
  assert.match(comparisonName({ ...frame, display: "single", sources: [source] }), /-hidden-0-single-/);
  assert.notEqual(comparisonName(frame), comparisonName({ ...frame, silhouette: false }));
  assert.notEqual(comparisonName(frame), comparisonName({ ...frame, crop: cropAt(4) }));
});

test("weight review isolates exactly one shared node and restores original visibility", () => {
  const a = tracker(part(1, "腿"), part(1, "腿"), part(4, "裙"), part(5, "饰", false));
  const b = tracker(part(7, "腿"), part(1, "裙"));
  const view = createVisibility([a, b]);
  assert.equal(view.isolate("腿"), true);
  assert.deepEqual(a.parts.map(p => p.mesh.visible), [true, true, false, false]);
  assert.deepEqual(view.snapshot(1), [{ node: 1, name: "裙" }]);
  view.restore();
  assert.deepEqual(a.parts.map(p => p.mesh.visible), [true, true, true, false]);
  b.parts.push(part(8, "腿"));
  for (const invalid of ["腿", "饰", "", "missing"]) assert.equal(view.isolate(invalid), false);
  assert.deepEqual(view.snapshot(0), []);
  assert.deepEqual(view.snapshot(1), []);
});
