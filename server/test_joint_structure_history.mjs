// SPDX-License-Identifier: Apache-2.0
// Optional local fixtures from docs/joint-structure.md. No model downloads.
import test from "node:test";
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { readFile } from "node:fs/promises";
import { join } from "node:path";

const root=process.env.ACC_JOINT_STRUCTURE_HISTORY, prior=process.env.ACC_JOINT_HISTORY;
const read=async file=>JSON.parse(await readFile(file));
const hash=b=>createHash("sha256").update(b).digest("hex");
function check(c,sheet,m) {
  const s=c.structure, f=s.poses.findIndex(q=>q.frame===c.frame);
  assert.equal(s.schema,1);
  assert.equal(s.trial,"notRun");
  assert.deepEqual(s.protocol.controls,["baseline","negative","positive","restore"]);
  assert.equal(s.source.sha,m.sha);
  assert.equal(s.source.mode,sheet.mode);
  assert.equal(s.source.fps,m.fps);
  assert.equal(s.source.frame,c.frame);
  assert.equal(s.source.physics,false);
  assert.deepEqual(s.source.shots,c.views.map(v=>v.shot));
  assert.ok(f>0 && s.poses[0].frame===null);
  assert.equal(s.points.length,c.views.reduce((n,v)=>n+Object.values(v.readings)
    .reduce((sum,r)=>sum+r.points.length,0),0));
  for(const p of s.points) {
    const measured=c.views[p.view].readings[p.metric].points[p.index];
    assert.deepEqual(p.ids.map(i=>s.vertices[i].vertex),measured.edge);
    assert.equal(p.t,measured.t);
    assert.equal(p.trace.length,s.poses.length);
    for(const [i,xyz] of [[0,measured.restM],[f,measured.worldM]])
      assert.ok(p.trace[i].worldM.every((v,j)=>Math.abs(v-xyz[j])<1e-5));
    if(measured.reference && measured.trace[1])
      assert.ok(Math.abs(p.trace[f].inwardMm-measured.reference.radiusMm+measured.trace[1].radiusMm)<.001);
    for(const k of p.links) assert.equal(s.links[k].lengthMm.length,s.poses.length);
    if(p.experiment) {
      assert.equal(p.limits.length,0);
      if(!p.warnings) assert.ok(p.issue && p.primary); // archived schema
      const {seeds,context,boundary,transfers}=p.experiment;
      assert.deepEqual([seeds,context,boundary],p.rings);
      assert.ok(transfers.length);
      for(const {roles,maxSymmetricFraction:cap} of transfers) {
        assert.ok(cap>0);
        for(const role of roles) for(const i of seeds)
          assert.ok(s.vertices[i].weights.find(w=>w.role===role).value>=cap);
      }
    }
  }
  const p=s.points.find(p=>p.focus);
  return {...p,inward:p.trace[f].inwardMm,flags:c.flags,points:s.points};
}
test("five historical rigs preserve original readings, flank identity and protected folds",
  {skip:!root},async()=>{
    const examples={};
    let count=0,points=0;
    for(const name of ["bottom","half","step","raised","revised"]) {
      const dir=join(root,name), m=await read(join(dir,"manifest.json"));
      if(prior) {
        const old=await read(join(prior,"auto-"+name,"manifest.json"));
        assert.equal(m.sha,old.sha);
        assert.deepEqual(m.banks,old.banks);
      }
      for(const item of m.sheets) {
        assert.match(item.file,/^[a-zA-Z]+\.json$/);
        const bytes=await readFile(join(dir,item.file));
        assert.equal(hash(bytes),item.sha256);
        const sheet=JSON.parse(bytes);
        for(const [i,c] of sheet.cases.entries()) {
          examples[[name,c.side,c.zone,c.frame].join("/")]=check(c,sheet,m);
          assert.equal(item.cases[i].structure.trials,0);
          count++; points+=c.structure.points.length;
        }
      }
    }
    assert.deepEqual([count,points],[24,495]);
    const hip=examples["bottom/right/hip/181"];
    const hollow=hip.points.find(p=>p.primary && p.metric==="hollow" && p.issue);
    assert.ok(hip.metric==="drop" && hip.experiment);
    const current=Array.isArray(hip.warnings);
    assert.ok((hollow.warnings??hollow.limits).includes("separate"));
    assert.equal(!!hollow.experiment,current);
    assert.ok(hollow.supportGaps.some(g=>g.index===2 && g.otherPart && g.restMm>180));
    const intersecting=examples["revised/right/shoulder/96"];
    assert.ok(intersecting.points.every(p=>(p.warnings??p.limits).includes("selfIntersection")));
    assert.equal(!!intersecting.experiment,current);
    const a=examples["bottom/left/hip/181"], b=examples["revised/left/hip/181"];
    assert.equal(a.inward,10.119);
    assert.equal(a.influences[0].role,"leftUpperLeg");
    assert.ok(Math.abs(a.influences[0].value-.9329)<.0001);
    assert.ok(a.experiment.transfers[0].maxSymmetricFraction>.02);
    assert.ok(b.flags.includes("calm"));
    assert.equal(!!b.experiment,current);
    if(current) {
      const flank=examples["step/right/hip/236"].points[7];
      assert.ok(!flank.focus && !flank.primary && !flank.issue && flank.experiment);
    }
    const flank=examples["half/right/hip/236"];
    assert.ok(flank.loss && flank.index===0 && flank.experiment);
    assert.ok(examples["step/right/hip/248"].flags.includes("twoViews"));
    const shoulder=examples["raised/right/shoulder/96"];
    assert.ok(shoulder.limits.includes("external") && shoulder.seams.length && !shoulder.experiment);
    for(const k of ["half/left/knee/75","raised/left/elbow/122","raised/left/shoulder/7"]) {
      const p=examples[k];
      assert.ok((p.warnings??p.limits).includes("inner"));
      assert.equal(!!p.experiment,current && k!=="raised/left/shoulder/7");
    }
  });
