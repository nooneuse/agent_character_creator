// SPDX-License-Identifier: Apache-2.0
import assert from "node:assert/strict";
import test from "node:test";
import { reverseFace } from "../web/uv_lookup.js";
import { coverage, coverFace, scanRegion, summarize } from "../web/uv_region.js";

const clamp = ["clamp","clamp"];
const first = [[0,0],[1,0],[0,1]];
const second = [[0,1],[1,1],[1,0]];

test("a shared diagonal does not turn adjacent faces into stacked UVs", () => {
  const grid = coverage([32,32]);
  coverFace(grid,first,clamp,true);
  coverFace(grid,second,clamp,true);
  assert.deepEqual(summarize(grid),{ used:1024, shared:0, bounds:[0,0,1,1] });
  coverFace(grid,second,clamp,true);
  assert.ok(summarize(grid).shared > 450);
});

test("mark overlapping parts in either order and keep other areas outside selection", () => {
  for (const order of [[true,false],[false,true]]) {
    const grid = coverage([40,20]);
    for (const selected of order) {
      for (const face of [first,second]) {
        const shifted = face.map(([x,y]) => [x*.5+(selected ? .25 : 0),y]);
        coverFace(grid,shifted,clamp,selected);
      }
    }
    assert.deepEqual(summarize(grid),{used:400, shared:200, bounds:[.25,0,.75,1]});
    assert.deepEqual([0,10,20,30].map(i => grid.mask[i]),[2,3,1,0]);
  }
});

test("raster agrees with point lookup across repeat, mirror and clipped boundaries", () => {
  const face = [[-.61,.37],[1.19,-.217],[.426,1.462]];
  for (const modes of [clamp,["repeat","repeat"],["mirror","repeat"],["clamp","mirror"]]) {
    const grid = coverage([31,23]);
    coverFace(grid,face,modes,true);
    for (let y=0;y<23;y++) for (let x=0;x<31;x++) {
      const n = reverseFace([(x+.5)/31,(y+.5)/23],face,modes).length;
      assert.equal(grid.mask[31*y+x],n>1 ? 3 : n);
    }
  }
});

test("cap sampling size, skip degenerate and extreme tiles, stop excessive raster work", () => {
  const grid = coverage([4096,1024]);
  assert.equal(grid.width,2048);
  assert.equal(grid.height,512);
  assert.equal(coverFace(grid,[[1,1],[1,1],[1,1]],clamp,true),false);
  assert.equal(coverFace(grid,[[0,0],[301,0],[0,1]],["repeat","repeat"],true),false);
  assert.equal(coverFace(grid,[[0,0],[1,NaN],[0,1]],clamp,true),false);
  assert.equal(summarize(grid).bounds,null);
  grid.remaining = 4;
  assert.throws(()=>coverFace(grid,first,clamp,true),RangeError);
});

function sample(paint) {
  const grid = coverage([128,96]);
  const rgba = new Uint8ClampedArray(128*96*4);
  for (let p=0;p<grid.mask.length;p++) {
    const [red,mask=1,alpha=255] = paint(p%128,Math.floor(p/128));
    rgba.set([red,100,120,alpha],4*p);
    grid.mask[p] = mask;
  }
  return scanRegion(grid,rgba);
}

test("detect a step or a narrow stripe, report the pair and suppress nearby duplicates", () => {
  for (const axis of [0,1]) for (const end of [51,140]) {
    const results = sample((...p)=>[p[axis]>=48 && p[axis]<end ? 110 : 180]);
    assert.ok(results.length>0 && results.length<=3);
    for (const r of results) {
      assert.ok(Math.abs([r.x,r.y][axis]-48)<=10);
      assert.equal(Math.abs(r.rgb[0]-r.nearby[0]),70);
      assert.deepEqual(r.point,[(r.x+.5)/128,(r.y+.5)/96]);
    }
  }
});

test("ignore gradients, unused margins, other parts, shared samples and transparent strips", () => {
  assert.deepEqual(sample(x=>[x*2]),[]);
  for (const skip of [[0,0],[0,2],[0,3],[0,1,70]]) {
    assert.deepEqual(sample(x=>x<62 ? [180] : x<66 ? skip : [80]),[]);
  }
});
