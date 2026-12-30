// SPDX-License-Identifier: Apache-2.0
// Local-only evidence. Use the same five inputs and requests as the structure tests.
import test from "node:test";
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { readFile } from "node:fs/promises";
import { join } from "node:path";
import { weightPlan } from "../web/weight_plan.js";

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
          const observed=weightPlan(c);
          // Archives can contain the former shared warnings. Reuse their
          // controls and verify directional findings against those probes.
          if(t.site && !t.blocked) {
            assert.deepEqual(observed.responses.map(q=>q.checks), t.plan.responses.map(q=>q.checks));
            const {probes}=observed.near.find(q=>q.frame===c.frame);
            for(const r of observed.responses) {
              const pair=[probes[0],probes[r.sign>0?2:1]];
              for(const [code,expected] of [["support",pair.some(p=>p.shifted || p.separate)],
                ["visibility",pair.some(p=>!p.visible)]])
                assert.equal(r.reasons.includes(code),expected || !!t.warnings?.includes(code));
            }
          }
          if(t.blocked) assert.deepEqual(observed.reasons,t.blocked);
          else {
            assert.equal(observed.status,"review");
            assert.ok(!observed.proposal && !observed.direction);
            assert.deepEqual(observed.near,t.plan.near);
            assert.deepEqual(observed.responses.map(q=>q.sign),[-1,1]);
            if(t.plan.proposal) assert.deepEqual(weightPlan(c,t.plan.direction.sign).proposal,t.plan.proposal);
          }
          assert.equal(t.plan.status,item.cases[i].structure.plan);
          assert.equal(!!t.plan.proposal,t.plan.status==="candidate");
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
    const plan=key=>cases.get(key).weightTrial.plan;
    // Fixed signs from the old reports only for comparison with that archive.
    const response=(p,sign)=>p.responses?.find(r=>r.sign===sign)??p;
    for(const frame of [180,181,182]) {
      const c=cases.get("bottom/left/hip/"+frame);
      const {plan,patch,controls}=c.weightTrial;
      assert.equal(plan.status,"review");
      const current=weightPlan(c);
      assert.ok(response(current,-1).reasons.includes("support") && !current.proposal);
      assert.ok(!response(current,1).reasons.includes("support"));
      const probes=plan.near.find(q=>q.frame===frame).probes;
      assert.deepEqual(probes.map(q=>q.shifted),[false,true,false]);
      const [a,b]=controls.map(r=>r.frames.find(f=>f.frame===frame).views[0].envelope[0]);
      assert.ok(a.edge.some(i=>b.edge.includes(i)));
      assert.ok(Math.hypot(...a.bindM.map((x,i)=>x-b.bindM[i]))*1000>c.scaleMm*.02);
      if(frame===181) assert.equal(patch.edits.length,9);
    }
    const right=plan("bottom/right/hip/181");
    if(right.responses) {
      assert.deepEqual(response(right,1).reasons,[]);
      assert.ok(!right.proposal && !right.direction);
    } else assert.ok(right.proposal);
    assert.ok(response(plan("bottom/left/hip/181"),1).checks.some(q=>q.priority==="P0" && q.frame===237));
    assert.ok(response(plan("half/right/hip/236"),1).reasons.includes("projection"));
    assert.ok(response(plan("step/right/hip/248"),-1).reasons.includes("weak"));
    assert.ok(response(plan("revised/right/hip/248"),1).checks.some(q=>q.reason==="contact" && (q.risk??q.stop)));
    const peer=process.env.ACC_JOINT_DIFF_HISTORY;
    // Include every completed trial with a later reference, including
    // repeated frames, an unchanged location and a contradictory hypothesis.
    if(peer) for(const [name,side,frame,expected] of [
      ["bottom","left",180,1],["bottom","left",181,1],["bottom","left",182,1],
      ["bottom","right",181,0],["half","left",64,1],["half","right",236,1],
      ["half","right",248,-1],["step","right",248,1]
    ]) {
      const c=cases.get([name,side,"hip",frame].join("/")),t=c.weightTrial,p=c.structure.points[t.point];
      const later=cases.get("revised/left/hip/181").structure.source.sha;
      const d=join(peer,name),m=JSON.parse(await readFile(join(d,"manifest.json")));
      assert.deepEqual(m.sha,[t.source.sha,later]);
      assert.deepEqual(m.banks,JSON.parse(await readFile(join(root,name,"manifest.json"))).banks);
      const bytes=await readFile(join(d,"crouch.json"));
      assert.equal(createHash("sha256").update(bytes).digest("hex"),m.sheets.find(q=>q.file==="crouch.json").sha256);
      const pair=JSON.parse(bytes).cases.find(q=>q.frame===frame && q.side===side && q.zone==="hip");
      const v=pair.views[p.view],moved=v.metrics.find(q=>q.metric===p.metric).anchors[0][p.index];
      assert.deepEqual(v.shot,t.source.shots[p.view]);
      assert.deepEqual([moved.part,moved.edge,moved.t],[p.part,p.edge,p.t]);
      // The later draft is not an input to the trial or a claim of causality.
      const [a,b]=moved.weights.map(row=>Object.fromEntries(row));
      const match=response(t.plan,t.plan.near.find(q=>q.frame===frame).sign);
      const {from,to}=t.plan.direction??match;
      assert.equal(Math.sign(b[to]-a[to]),expected);
      assert.equal(Math.sign(a[from]-b[from]),expected);
      if(expected<0) {
        assert.equal(t.plan.status,"review");
        assert.ok(match.reasons.includes("projection"));
      }
    }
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
    if(right.responses) {
      assert.deepEqual([...cases].filter(([,c])=>c.weightTrial.blocked).map(([k])=>k).sort(),
        ["raised/left/shoulder/7","raised/right/shoulder/96","revised/left/shoulder/7","revised/left/shoulder/96"]);
    } else {
      for(const key of ["raised/right/shoulder/96","raised/left/elbow/122","half/left/knee/75",
        "step/right/hip/236","revised/left/hip/181","revised/right/shoulder/96"])
        assert.ok(cases.get(key).weightTrial.blocked.length);
    }
  });
