// SPDX-License-Identifier: Apache-2.0
import assert from "node:assert/strict";
import test from "node:test";
import { comparisonName, createVisibility, panelPoint } from "../web/regression_view.js";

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
