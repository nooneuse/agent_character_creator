// SPDX-License-Identifier: Apache-2.0
// Local-only evidence. Use the same five inputs and requests as the structure tests.
import test from "node:test";
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { readFile } from "node:fs/promises";
import { join } from "node:path";

const root=process.env.ACC_WEIGHT_HISTORY;
const prior=process.env.ACC_JOINT_HISTORY;

test("four controls reproduce the historical rig, keep blocked evidence and follow the old point after a switch",
  {skip:!root},async()=>{
    const cases=new Map();
    for(const name of ["bottom","half","step","raised","revised"]) {
      const dir=join(root,name), m=JSON.parse(await readFile(join(dir,"manifest.json")));
      if(prior) {
        const old=JSON.parse(await readFile(join(prior,"auto-"+name,"manifest.json")));
        assert.equal(m.sha,old.sha);
        assert.deepEqual(m.banks,old.banks);
      }
      for(const item of m.sheets) {
        assert.match(item.file,/^[a-zA-Z]+\.json$/);
        const bytes=await readFile(join(dir,item.file));
        assert.equal(createHash("sha256").update(bytes).digest("hex"),item.sha256);
        for(const [i,c] of JSON.parse(bytes).cases.entries()) {
          const t=c.weightTrial,s=c.structure;
          assert.equal(t.source.sha,m.sha);
          assert.deepEqual(t.source,s.source);
          cases.set([name,c.side,c.zone,c.frame].join("/"),c);
          assert.equal(item.cases[i].structure.trials,t.blocked?0:1);
          if(t.blocked) {
            assert.deepEqual(t.controls,[]);
            assert.ok(!t.patch && !t.restored);
            continue;
          }
          assert.ok(t.restored);
          const p=s.points[t.point];
          assert.ok(p.focus && !p.limits.length);
          assert.deepEqual(t.controls.map(r=>r.name),s.protocol.controls);
          assert.deepEqual(t.controls[0].frames,t.controls[3].frames);
          for(const row of t.controls) {
            const frames=row.frames.map(f=>f.frame);
            assert.ok(s.poses.slice(1).every(q=>frames.includes(q.frame)));
            assert.deepEqual(row.frames.map(f=>f.views.map(v=>v.shot)),
              t.controls[0].frames.map(f=>f.views.map(v=>v.shot)));
          }
          for(const {id,fraction} of t.patch.edits) {
            assert.ok(fraction>0 && fraction<=.02);
            assert.ok(!p.experiment.boundary.includes(id));
          }
        }
      }
    }
    assert.equal(cases.size,24);
    const target=key=>{
      const {structure:s,weightTrial:t}=cases.get(key);
      const p=s.points[t.point];
      return t.controls.map(row=>row.frames.find(f=>f.frame===t.source.frame).views[p.view]);
    };
    const bottom=target("bottom/left/hip/181");
    assert.deepEqual(bottom.map(v=>v.fixed[0].fromBaselineMm),[10.119,13.067,7.162,10.119]);
    assert.notDeepEqual(bottom[0].envelope[0].edge,bottom[1].envelope[0].edge);
    const half=target("half/right/hip/236");
    assert.equal(half[1].fixed[0].visibility,"blocked");
    assert.ok(half[1].metrics.fold<half[0].metrics.fold && half[1].separate);
    assert.ok(half[2].fixed[0].fromBaselineMm<half[0].fixed[0].fromBaselineMm);
    for(const key of ["raised/right/shoulder/96","raised/left/elbow/122","half/left/knee/75",
      "step/right/hip/236","revised/left/hip/181","revised/right/shoulder/96"])
      assert.ok(cases.get(key).weightTrial.blocked.length);
  });
