// SPDX-License-Identifier: Apache-2.0
import test from "node:test";
import assert from "node:assert/strict";
import {setupReleaseTextures} from "../web/release_textures.js";

test("trial is explicit, transient and invalidates pending texture comparisons", async t => {
  const fields = {};
  class Field {
    options = [];
    add(option) { this.options.push(option); }
    append() {}
    addEventListener() {}
    replaceChildren() {}
    setAttribute(key, value) { this[key] = value; }
    removeAttribute(key) { delete this[key]; }
  }
  const field = name => fields["relTexture" + name];
  const old = {document:globalThis.document, Option:globalThis.Option, fetch:globalThis.fetch};
  t.after(() => Object.assign(globalThis, old));
  globalThis.document = {
    getElementById: id => fields[id] ??= new Field(),
    createElement: () => new Field(),
  };
  globalThis.Option = class { constructor(label, value) { this.value = String(value); } };
  const panel = setupReleaseTextures(() => ({id:"demo", revision:3}));
  panel.sync({release_meta:{texture_compression:{mode:"compact"}}});
  assert.deepEqual(panel.selection(), {});
  const requests = [];
  let finish;
  globalThis.fetch = async (_, {body}) => {
    requests.push(JSON.parse(body));
    return new Promise(resolve => {
      finish = () => resolve({ok:true, json:async () => ({static_comparison:{url:"/comparison"}})});
    });
  };
  panel.choose("aaaaaaaa", 80000, "/a");
  const pending = field("Preview").onclick();
  panel.choose("bbbbbbbb", 80000, "/b");
  finish();
  await pending;
  assert.equal(field("Compare").hidden, true);
  assert.equal(field("Viewer").href, "/b");
  const current = field("Preview").onclick();
  finish();
  await current;
  assert.equal(field("Compare").hidden, false);
  assert.deepEqual(requests.map(r => r.geometry), ["aaaaaaaa","bbbbbbbb"]);
  assert.ok(requests.every(r => r.texture_compression.mode === "compact"));
  field("Master").onclick();
  assert.equal(field("Compare").hidden, true);
  assert.deepEqual(panel.selection(), {});
  panel.choose("aaaaaaaa", 80000, "/a");
  panel.sync({release_check:{geometry:{workspace:"aaaaaaaa"},triangles:80000}});
  assert.deepEqual(panel.selection(), {});
  assert.match(field("Source").textContent, /母版/);
  assert.match(field("Delivered").textContent, /aaaaaaaa · 80,000/);
});
