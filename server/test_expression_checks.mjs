// SPDX-License-Identifier: Apache-2.0
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { casesFor, bindingInfo, difference, rowStatus, cellAt, isolatedPatches } from "../web/expression_checks.js";

test("all 13 presets are sampled independently, including both winks", () => {
  const rows = ["eyes", "moods", "mouth"].flatMap(group => casesFor(group));
  assert.deepEqual(rows.map(r => r.name).sort(), [
    "blink", "blinkLeft", "blinkRight", "happy", "angry", "sad", "relaxed", "surprised", "aa", "ih", "ou", "ee", "oh",
  ].sort());
  for (const row of rows) assert.deepEqual(row.weights, [0, .5, 1].map(w => ({ [row.name]: w })));
});

test("Studio groups all inspected expressions and gives each slider a label and readout", () => {
  const html = readFileSync(new URL("../web/index.html", import.meta.url), "utf8");
  const groups = html.match(/<section class="expr-group"[^>]*>[\s\S]*?<\/section>/g);
  assert.equal(groups.length, 2);
  const [general, vowels] = groups;
  assert.match(general, /id="vrmAutoBlinkToggle"/);
  assert.match(vowels, /id="vrmAutoTalkToggle"/);
  const keys = group => Array.from(group.matchAll(/<input\b[^>]*data-expr="([^"]+)"/g), m => m[1]);
  const mouth = casesFor("mouth");
  assert.deepEqual(keys(general).sort(), [...casesFor("moods"), ...casesFor("eyes")].map(r => r.name).sort());
  assert.deepEqual(keys(vowels), mouth.map(r => r.name));
  const readouts = Array.from(html.matchAll(/data-expr-val="([^"]+)"/g), m => m[1]);
  assert.deepEqual(readouts, keys(html));

  const rows = html.match(/<div class="expr-row">[\s\S]*?<\/div>/g);
  assert.equal(rows.length, 13);
  const ids = new Set();
  for (const row of rows) {
    const [name] = keys(row);
    const input = row.match(/<input\b[^>]*>/)[0];
    const id = input.match(/\bid="([^"]+)"/)[1];
    ids.add(id);
    assert.match(input, /type="range"/);
    assert.match(input, /class="expr-slider"/);
    const label = row.match(/<label for="([^"]+)">([^<]+)/);
    assert.equal(label?.[1], id, name);
    assert.ok(row.includes(`data-expr-val="${name}"`), name);
    const vowel = mouth.find(r => r.name === name);
    if (vowel) {
      assert.equal(label[2].trim(), vowel.label);
      assert.match(input, /step="0\.01"/);
    }
  }
  assert.equal(ids.size, rows.length);
});

test("the baseline keeps the fixed emotion, only manual blink or speech changes", () => {
  for (const [group, overlay] of [["mix", "blink"], ["talk", "oh"]]) {
    const rows = casesFor(group, .7, "oh");
    assert.equal(rows.length, 5);
    for (const row of rows) assert.deepEqual(row.weights, [0, .5, 1].map(w => ({ [row.name]: .7, [overlay]: w })));
  }
});

test("missing bindings, overrides and an unchanged crop remain separate evidence", () => {
  const row = casesFor("mix", .7)[0];
  assert.match(rowStatus(row, bindingInfo(null), 0), /缺绑定.*angry.*blink/);
  const manager = { getExpression: name => ({ binds: [{}], overrideBlink: name === "angry" ? "block" : "none" }) };
  const info = bindingInfo(manager);
  assert.match(rowStatus(row, info, 0), /block/);
  info.angry.blink = "none";
  assert.match(rowStatus(row, info, 0), /未见变化/);
  assert.equal(rowStatus(row, info, 1), "");
  info.blink.binds = 0;
  assert.match(rowStatus(row, info, 0), /缺绑定.*blink/);
});

test("pixel changes ignore alpha and tiny noise, including on dark materials", () => {
  const start = Uint8ClampedArray.of(1,2,3,255, 55,0,0,255, 0,0,0,255);
  const end = Uint8ClampedArray.of(5,2,3,0, 50,0,0,255, 0,0,6,255);
  const out = new Uint8ClampedArray(start.length);
  assert.equal(difference(start, end, out), 2);
  assert.notEqual(out[0], 255);
  assert.equal(out[4], 255);
  assert.equal(out[8], 255);
  assert.equal(difference(start, start, out), 0);
});

test("mouth patch cues ignore frame edges, isolated noise and a connected corner", () => {
  const w = 64, h = 24, data = new Uint8ClampedArray(4*w*h);
  const rect = (x, y, width, height, color) => {
    for (let j = y; j < y+height; j++) for (let i = x; i < x+width; i++) data[(j*w+i)*4] = color;
  };
  const patches = () => isolatedPatches(data, w, h);
  rect(7, 10, 2, 2, 210);
  assert.deepEqual(patches(), []);
  rect(20, 9, 24, 6, 42);
  rect(50, 11, 2, 3, 210);
  rect(60, 11, 4, 2, 180);
  rect(47, 13, 1, 1, 99);
  assert.deepEqual(patches().map(p => p.area), [4, 6]);
  rect(44, 12, 6, 1, 210);
  assert.deepEqual(patches().map(p => p.left), [7]);
  rect(7, 10, 2, 2, 0);
  assert.deepEqual(patches(), []);
});

test("mesh picking excludes labels, gutters, difference column and empty rows", () => {
  const hit = (x,y) => cellAt(x,y,{left: 100, top: 50, w: 200, h: 100, gap: 10},3);
  assert.deepEqual(hit(620,210), {row: 1, col: 2, x: 0, y: 0});
  for (const [x,y] of [[99,50],[100,49],[300,60],[108,151],[740,50],[110,381]]) assert.equal(hit(x,y), null);
});
