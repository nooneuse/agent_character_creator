// SPDX-License-Identifier: Apache-2.0
// Optional replay of local evidence only. No historical model is a runtime
// dependency, and no original paths, screenshots or models belong in git.
import test from "node:test";
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { readFile } from "node:fs/promises";
import { join } from "node:path";
import { assessJoint, reviewGroups } from "../web/joint_checks.js";

const root=process.env.ACC_JOINT_HISTORY;
const hash=b=>createHash("sha256").update(b).digest("hex");
const cases=[
  ["bottom","crouch","left","hip",181,135,"drop","loss"],
  ["half","crouch","right","hip",236,-135,"fold","loss"],
  ["step","crouch","right","hip",248,-135,"fold","twoViews"],
  ["raised","raise","left","shoulder",96,0,"fold","shoulder"],
  ["raised","raise","right","shoulder",96,0,"fold","shoulder"]
];

async function readRun(id) {
  const read=file=>readFile(join(root,id,file));
  const {sha,banks,modes,sheets}=JSON.parse(await read("manifest.json"));
  assert.match(sha,/^[a-f0-9]{64}$/);
  for(const name of ["accad","100style"]) assert.match(banks["motions/"+name+".bin"],/^[a-f0-9]{64}$/);
  assert.deepEqual(sheets.map(s=>s.file),modes.map(m=>m+".json"));
  const clips={};
  for(const sheet of sheets) {
    assert.match(sheet.file,/^[A-Za-z]+\.json$/);
    const b=await read(sheet.file);
    assert.equal(hash(b),sheet.sha256);
    const r=JSON.parse(b);
    assert.equal(r.sha,sha);
    assert.equal(r.mode+".json",sheet.file);
    assert.equal(r.physics,false);
    if(id.startsWith("auto-") && r.mode==="crouch") {
      for(const side of ["left","right"]) {
        const strip=r.cases.filter(c=>c.side===side && c.zone==="hip" && c.sources.includes("strip"));
        const {late,up}=r.phases;
        for(const center of [late,up[2],up[4]]) for(let frame=center-3;frame<=center+3;frame++)
          assert.equal(strip.filter(c=>c.frame===frame).length,1,id+" "+side+" F"+frame);
      }
    }
    assert.deepEqual(r.groups,reviewGroups(r.cases));
    assert.equal(r.groups.flatMap(g=>g.frames).length,r.cases.length);
    assert.equal(r.cases.length,sheet.cases.length);
    for(const [i,c] of sheet.cases.entries()) {
      const {side,zone,frame,views,outcome,flags}=r.cases[i];
      assert.deepEqual([c.side,c.zone,c.frame,c.outcome,c.flags],[side,zone,frame,outcome,flags]);
      assert.equal(views.length,2);
      // Replay the current rules too. A stale stored outcome must not pass
      // after changing the decision logic.
      const again=assessJoint({...r.cases[i],reference:r.references[side+":"+zone]});
      assert.deepEqual([again.outcome,again.flags,again.issues],[outcome,flags,r.cases[i].issues]);
      if(!c.image && id.startsWith("auto-")) continue;
      assert.equal(c.image,[r.mode,side,zone,frame].join("-")+".png");
      assert.match(c.image,/^[A-Za-z0-9-]+\.png$/);
      assert.equal(hash(await read(c.image)),c.imageSha256);
    }
    // Retain only the small lookup data needed by the historical fixtures.
    if(["raise","crouch"].includes(r.mode)) clips[r.mode]=r.cases.map(c=>({
      ...c,cuts:null,views:c.views.map(({shot,readings})=>({shot,readings}))
    }));
  }
  return {sha,banks,clips};
}

test("historical peaks independently locate four regressions and distinguish natural folds",
  {skip:!root && "set ACC_JOINT_HISTORY to the local evidence directory"},async()=>{
    const byRole={}, hashes=new Set();
    for(const role of ["revised","bottom","half","step","raised"]) {
      const auto=await readRun("auto-"+role), probe=await readRun("probe-"+role);
      assert.equal(auto.sha,probe.sha);
      assert.deepEqual(auto.banks,probe.banks);
      if(byRole.revised) assert.deepEqual(auto.banks,byRole.revised.auto.banks);
      hashes.add(auto.sha);
      byRole[role]={auto,probe};
    }
    assert.equal(hashes.size,5);
    for(const [role,mode,side,zone,f,angle,metric,reason] of cases) {
      const matches=c=>c.side===side && c.zone===zone;
      const at=key=>byRole[key].probe.clips[mode].find(c=>matches(c) && c.frame===f);
      const measured=c=>c.views.find(v=>v.shot.angle===angle).readings[metric].value*c.scaleMm;
      const before=at(role), after=at("revised");
      const peak=byRole[role].auto.clips[mode].find(c=>matches(c) && c.events.some(e=>
        e.angle===angle && e.metric===metric && e.start<=f && e.end>=f));
      assert.ok(peak,role+" "+side+" did not surface without specifying the historical frame");
      assert.ok(peak.flags.includes(reason));
      assert.ok(before.flags.includes(reason));
      assert.deepEqual(before.views.map(v=>v.shot),after.views.map(v=>v.shot));
      assert.ok(measured(before)>measured(after));
      if(role!=="raised") {
        assert.equal(before.outcome,"urgent");
        assert.ok(!after.flags.includes(reason));
      }
      if(reason==="loss") {
        const {lossPoint}=before.issues.find(i=>i.angle===angle && i.metric===metric);
        const points=before.views.find(v=>v.shot.angle===angle).readings[metric].points;
        const sample=points[lossPoint];
        if(metric==="fold") {
          assert.notEqual(lossPoint,1);
          assert.equal(sample.part,points[1].part);
        }
        assert.equal(sample.visibility.status,"visible");
        assert.equal(sample.trace.length,3);
        assert.ok(sample.trace.every(p=>p.radiusMm<sample.reference.radiusMm));
      }
    }
    const {crouch,raise}=byRole.revised.probe.clips;
    const knee=crouch.find(c=>c.side==="left" && c.zone==="knee" && c.frame===75);
    assert.ok(knee.contact.opposed>0 && knee.ratios.every(r=>r>.9));
    assert.equal(knee.outcome,"fold");
    assert.equal(raise.find(c=>c.side==="left" && c.frame===7).outcome,"fold");
    assert.ok(crouch.find(c=>c.side==="right" && c.frame===181).flags.includes("loss"));
  });
