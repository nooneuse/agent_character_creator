// SPDX-License-Identifier: Apache-2.0
// Optional local regression. No model, project ID or private path in git.
// A test here measures the queue and reloaded draft, never user approval.
import test from "node:test";
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { readFile } from "node:fs/promises";
import { join } from "node:path";
import { scenarios } from "../web/skirt_motion.js";
import { regions } from "../web/body_regions.js";

const root=process.env.ACC_BODY_HISTORY;
const read=(...parts)=>readFile(join(root,...parts));
const digest=b=>createHash("sha256").update(b).digest("hex");

async function run(id,sha) {
  const bytes=await read(id,"manifest.json");
  if (sha) assert.equal(digest(bytes),sha);
  const m=JSON.parse(bytes);
  assert.equal(m.schema,1);
  assert.equal(m.fps,60);
  assert.deepEqual(m.models.map(t=>t.sha),[m.sha].flat());
  assert.deepEqual(m.jobs.map(j=>j.id),m.reports.map(r=>r.id));
  for (const [i,j] of m.jobs.entries()) {
    const item=m.files[i];
    assert.equal(item.file,j.id+".json");
    assert.equal(digest(await read(id,item.file)),item.sha256);
  }
  for (const s of m.sheets) {
    assert.equal(s.sha,m.models[s.model].sha);
    assert.equal(digest(await read(id,s.image)),s.imageSha256);
  }
  return m;
}

function full(m) {
  assert.deepEqual(m.excluded,[]);
  assert.deepEqual(m.missing,[]);
  const jobs=m.jobs.filter(j=>!j.clip);
  assert.deepEqual(jobs.map(t=>t.mode).sort(),Object.keys(scenarios).sort());
  for (const j of jobs) {
    assert.equal(j.start,0);
    assert.equal(j.end,scenarios[j.mode][1]);
  }
  for (const counts of m.counts) for (const region of Object.keys(regions))
    assert.ok(counts[region+"/stretch"]>0,region);
}

test("unprompted first action catches both the trunk and the unrelated elbow",{skip:!root},async()=>{
  const m=await run("baseline"), final=await run("adopted");
  full(m);
  full(final);
  assert.equal(m.history.length,0);
  assert.ok(!m.jobs.some(j=>j.clip));
  assert.ok(!m.reports.some(r=>r.focus.length));
  const first=m.reports[0].stats[0].first;
  for (const [region,kind,frame] of [["chest","order",124],["leftElbow","width",197]]) {
    const matches=r=>r.region===region && r.kind===kind && r.level===2 && r.mode==="lift";
    const row=first.find(matches);
    assert.equal(row.frame,frame);
    if (kind==="width") assert.ok(row.start<=190 && row.end>=240);
    assert.ok(m.first[0].some(matches));
    assert.ok(!final.first[0].some(matches));
    const raw=JSON.parse(await read("adopted","lift.json"));
    assert.deepEqual(raw.versions[0].tracks.find(t=>t.region===region && t.kind===kind).events,[]);
  }
  assert.ok(final.first[0].some(r=>r.region==="rightElbow" && r.mode==="wave" && r.frame===242));
  assert.ok(m.timing.firstUrgentMs<=m.timing.screenMs);
  assert.equal(m.timing.firstUrgentMs,m.files[0].elapsedMs);
});

test("preserve the historical hip and shoulder cases in the combined screen",{skip:!root},async()=>{
  const baseline=await run("baseline");
  for (const [folder,mode,region,frame,flag] of [
    ["bottom","crouch","leftHip",181,"loss"],["half","crouch","rightHip",236,"loss"],
    ["step","crouch","rightHip",248,"twoViews"],["raised","raise","leftShoulder",96,"shoulder"],
    ["raised","raise","rightShoulder",96,"shoulder"],
  ]) {
    const m=await run(folder);
    assert.notEqual(m.sha,baseline.sha);
    assert.ok(m.excluded.length>0);
    const rows=async id=>JSON.parse(await read(id,mode+".json")).versions[0].postures.rows;
    const match=r=>r.region===region && r.frame===frame;
    const spot=(await rows(folder)).find(match);
    assert.ok(spot.flags.includes(flag),folder);
    if (mode==="crouch") {
      assert.equal(spot.outcome,"urgent");
      assert.ok(!(await rows("baseline")).find(match).flags.includes(flag));
    } else assert.equal(spot.outcome,"check");
  }
});

test("a wider old line can mask a moved minimum in both delivery shots",{skip:!root},async()=>{
  const a=await run("light"), b=await run("restored");
  assert.equal(a.sha[1],b.sha[0]);
  for (const run of [a,b]) {
    assert.ok(run.pairing.changed>0);
    assert.deepEqual(run.pairing.missing,[]);
    for (const [i,frame] of [190,240].entries()) {
      assert.equal(run.jobs[i].clip.frame,frame);
      assert.ok(run.jobs[i].physics);
      assert.equal(run.jobs[i].clip.angle,i?65:90);
      const row=run.reports[i];
      assert.deepEqual(row.located.map(p=>p.region),["leftElbow","leftElbow"]);
      assert.ok(row.view[0].aligned);
    }
  }
  const weak=a.reports.map(r=>r.view?.[0]);
  for (const row of weak.slice(0,2)) {
    assert.equal(row.status,"negligible");
    assert.ok(Math.abs(row.deltaMm)<.1);
  }
  assert.ok(weak[1].fixed.deltaMm>6);
  assert.equal(b.reports[0].view[0].status,"changed");
  assert.equal(b.reports[1].view[0].status,"boundary");
  assert.ok(b.reports[1].view[0].fixed.deltaMm>15);
});

test("three independent Blender returns improve the target and retain the holds",{skip:!root},async()=>{
  for (const [id,region,n] of [["chest","chest",1],["elbow","leftElbow",2],["right","rightElbow",2]]) {
    const r=JSON.parse(await read(id,"report.json"));
    const [a,b]=await Promise.all([run(id+"/probe",r.probe),run(id+"/comparison",r.comparison)]);
    full(a);
    full(b);
    assert.deepEqual(b.sha,[r.source.vrm,r.candidate.vrm]);
    assert.equal(a.sha,r.source.vrm);
    assert.equal(digest(await read(id,"candidate","exports","avatar_preview.vrm")),b.sha[1]);
    assert.equal(digest(await read(id,"candidate","work","character_vrm_ready.blend")),r.candidate.blend);
    assert.ok(b.sheets.length);
    assert.equal(r.rows,b.pairing.changed);
    assert.equal(r.parts.length,n);
    assert.deepEqual(r.review.target.levels,[2,0]);
    assert.deepEqual(r.review.target.stops,[]);
    assert.equal(r.review.target.region,region);
    assert.equal(r.status,"hold");
    assert.ok(r.review.reasons.length>0);
    assert.ok(r.review.risks.length>0);
    assert.deepEqual(r.review.stretch,[]);
    assert.ok(r.review.followUp.some(t=>t.job==="raise" && t.reason==="未能确认"));
    const local=b.reports.find(t=>t.id===r.review.target.job).contact.find(t=>
      t.frame===r.review.target.frame && t.region===region);
    assert.ok(local.stretch.edges>0);
    assert.equal(local.stretch.count,0);
    if (region==="chest") {
      assert.ok(r.review.target.values[0]<0 && r.review.target.values[1]>.55);
      assert.ok(!r.review.risks.some(c=>c.region==="abdomen" && c.state==="risk"));
      assert.ok(r.review.followUp.some(t=>t.job==="lift" && t.region==="leftElbow"));
    } else if (region==="leftElbow") {
      const [original,second]=r.review.views;
      assert.equal(original.pick.status,"changed");
      assert.equal(original.status,"changed");
      assert.ok(original.deltaMm>7);
      assert.equal(second.status,"boundary");
      assert.ok(r.review.followUp.some(t=>t.job==="wave" && t.region==="rightElbow"));
    } else {
      assert.equal(local.more,false);
      assert.ok(r.review.target.values[1]>.9);
    }
  }
});
