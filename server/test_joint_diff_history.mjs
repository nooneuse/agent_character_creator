// SPDX-License-Identifier: Apache-2.0
// Optional local replays. Read only recorded test outputs, never fetch models.
import test from "node:test";
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { readFile } from "node:fs/promises";
import { join } from "node:path";
import { diffSummary, imagePicks } from "./joint_diff.mjs";
import { changeTags } from "../web/joint_changes.js";

const history=process.env.ACC_JOINT_HISTORY, root=process.env.ACC_JOINT_DIFF_HISTORY;
const digest=b=>createHash("sha256").update(b).digest("hex");
const key=c=>[c.side,c.zone,c.frame].join("/");
const pairs={half:["half","revised"],trade:["half","step"],step:["step","revised"],
  bottom:["bottom","revised"],raised:["raised","revised"]};
const manifest=async dir=>JSON.parse(await readFile(join(dir,"manifest.json")));
async function report(dir,sheet) {
  assert.match(sheet.file,/^[a-zA-Z]+\.json$/);
  const bytes=await readFile(join(dir,sheet.file));
  assert.equal(digest(bytes),sheet.sha256);
  return JSON.parse(bytes);
}

test("historical pairs reproduce the complete independent selections and both directions of each trade-off",
  {skip:!root || !history},async()=>{
    const examples={};
    let priorOK=0, priorMissing=0;
    for(const [id,names] of Object.entries(pairs)) {
      const folder=join(root,id), m=await manifest(folder);
      const dirs=names.map(n=>join(history,"auto-"+n));
      const single=await Promise.all(dirs.map(manifest));
      assert.deepEqual(m.sha,single.map(s=>s.sha));
      assert.deepEqual(m.sheets.map(s=>s.file),m.modes.map(mode=>mode+".json"));
      for(const prior of single) {
        assert.deepEqual(m.banks,prior.banks);
        assert.deepEqual(m.modes,prior.modes);
      }
      examples[id]=new Map();
      for(const [i,sheet] of m.sheets.entries()) {
        const r=await report(folder,sheet), byKey=new Map(r.cases.map(c=>[key(c),c]));
        const summary=diffSummary(r,m.sha,m.modes[i]);
        assert.deepEqual(summary.coverage,sheet.coverage);
        assert.deepEqual(summary.order,sheet.order);
        assert.equal(byKey.size,r.cases.length);
        assert.deepEqual([...r.order].sort((a,b)=>a-b),r.cases.map((_,j)=>j));
        const union=new Set();
        for(const [k,prior] of single.entries()) {
          const src=await report(dirs[k],prior.sheets[i]);
          assert.equal(src.sha,r.coverage[k].sha);
          assert.equal(src.mode,r.mode);
          const selected=r.cases.filter(c=>c.selected[k]);
          assert.deepEqual(new Set(selected.map(key)),new Set(src.cases.map(key)));
          for(const item of src.cases) {
            union.add(key(item));
            const measured=byKey.get(key(item)).rigs[k];
            for(const field of ["priority","sources","events","outcome","flags","ratios","issues","seam"])
              assert.deepEqual(measured[field],item[field],id+" "+r.mode+" "+key(item)+" "+field);
          }
        }
        assert.deepEqual(new Set(byKey.keys()),union);
        // Recompute filters from measurements so older local evidence
        // can exercise the current rules without re-rendering every pair.
        for(const c of r.cases) {
          const tags=changeTags(c);
          for(const m of c.views.flatMap(v=>v.metrics)) {
            if(m.change==="switched" || m.reference?.reasons.includes("location"))
              assert.ok(tags.includes("switched"));
            if(m.reasons.some(reason=>reason!=="location")) assert.ok(tags.includes("unknown"));
          }
        }
        for(const c of r.cases) for(const v of c.views) for(const m of v.metrics) {
          if(m.reasons.length) assert.equal(m.deltaMm,undefined);
          if(!["narrow","jump"].includes(m.metric) || m.mm.includes(null)) continue;
          const {shot,reasons}=m.reference;
          if(shot) {
            assert.equal(shot.frame,m.metric==="jump"?c.frame-1:0);
            assert.equal(shot.angle,v.shot.angle);
            assert.equal(shot.mode,r.mode);
          }
          if(reasons.length) {
            assert.ok(m.reasons.includes("reference"));
            priorMissing++;
          } else if(m.deltaMm!=null) {
            assert.ok(shot);
            priorOK++;
          }
        }
        for(const j of imagePicks(r)) {
          const item=sheet.cases[j];
          assert.equal(key(item),key(r.cases[j]));
          assert.match(item.image,/^[a-zA-Z]+-(left|right)-[a-z]+-\d+\.png$/);
          assert.equal(digest(await readFile(join(folder,item.image))),item.imageSha256);
        }
        if(["crouch","raise"].includes(r.mode))
          for(const [k,c] of byKey) examples[id].set(k,c);
      }
    }
    assert.ok(priorOK>0 && priorMissing>0);
    const {half,trade,step,bottom,raised}=examples;
    const cue=(c,k)=>c.signals.find(s=>s.key===k)?.change;
    const metric=(c,k)=>c.views[0].metrics.find(m=>m.metric===k);
    const moved=half.get("left/hip/64"), turn=metric(moved,"fold");
    assert.deepEqual(moved.selected,[true,false]);
    assert.ok(turn.locations[1].bindMm>60);
    assert.equal(turn.anchors[0][1].states[1].visibility.status,"blocked");
    assert.equal(turn.anchors[0][1].deltaInwardMm,undefined);
    assert.equal(turn.deltaMm,undefined);
    assert.ok(moved.tags.includes("switched") && moved.tags.includes("unknown"));
    for(const f of [83,217]) {
      const newPeak=half.get("right/hip/"+f);
      assert.deepEqual(newPeak.selected,[false,true]);
      assert.equal(cue(newPeak,"loss"),"retained");
    }
    assert.equal(cue(trade.get("right/hip/236"),"loss"),"absent");
    assert.equal(cue(trade.get("right/hip/248"),"twoViews"),"added");
    assert.equal(cue(step.get("right/hip/248"),"twoViews"),"absent");
    const held=metric(bottom.get("left/hip/181"),"drop");
    assert.ok(held.deltaMm < -7 && held.anchors[0][0].deltaInwardMm < -8);
    assert.equal(cue(bottom.get("right/hip/181"),"loss"),"retained");
    assert.ok(half.get("left/knee/75").tags.includes("fold"));
    assert.ok(raised.get("left/shoulder/7").tags.includes("fold"));
    const knee=raised.get("right/knee/113");
    assert.deepEqual(changeTags(knee),["switched","unknown"]);
    for(const side of ["left","right"]) {
      const shoulder=metric(raised.get(side+"/shoulder/96"),"fold");
      assert.equal(shoulder.deltaMm,undefined);
      assert.equal(shoulder.shifted,true);
    }
  });
