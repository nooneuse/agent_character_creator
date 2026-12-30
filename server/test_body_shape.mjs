// SPDX-License-Identifier: Apache-2.0
import assert from "node:assert/strict";
import test from "node:test";
import { shapeConcern, bendShape, panelShape, bilateralReviews, shapeFrames, shapeWarnings, shapeFlags, targetStops } from "../web/body_shape.js";
import { reviewRows } from "../web/body_queue.js";
import { guardChange, preferArc, preferField } from "../web/body_fields.js";
import { stream } from "../web/body_metrics.js";

// An analytic V with separate inner and outer radii. The optional pit
// stays well away from the central five section readings.
function bend({scale=1,pit=0,offset=0,tip=.32,limit=160,location=.19}={}) {
  const edges=[], x=[], y=[];
  for (const side of [1,-1]) {
    for (let i=-limit;i<=limit;i++) {
      const t=i/320;
      const h=side===1 ? .25+Math.abs(t-offset)-pit*Math.max(0,1-Math.abs(t-location)/.045)
        : -.25+tip*Math.abs(t);
      if (i!==-limit) edges.push(x.length-1,x.length);
      x.push(h*.1*scale);
      y.push(t*.1*scale);
    }
  }
  return {restMm:50*scale,shape:bendShape(edges,x,y,
    {low:-.025*scale,high:.025*scale,width:.05*scale},90)};
}

test("natural turn is not a dent, even away from centre and at different scales",()=>{
  for (const scale of [.1,1,8]) {
    const v=bend({scale,offset:.05});
    assert.ok(v.shape.dentMm<1e-9);
    assert.ok(Math.abs(v.shape.inside-1)<1e-9);
    assert.deepEqual(shapeFlags("leftElbow",v),[]);
    assert.deepEqual(targetStops("rightElbow",v),[]);
  }
});

test("a notch beyond the centre, a flat outer tip and missing samples are distinct",()=>{
  const plain=bend(), pit=bend({pit:.033});
  assert.equal(pit.shape.inside,plain.shape.inside);
  assert.ok(pit.shape.branches[1].dentMm>2);
  assert.ok(pit.shape.branches[0].dentMm<1e-9);
  assert.ok(targetStops("rightElbow",pit).includes("转折旁深坑"));
  assert.deepEqual(shapeWarnings("rightElbow",plain,pit),["转折旁局部内陷","分支出现新凹陷"]);
  assert.deepEqual(shapeWarnings("rightElbow",plain,bend({tip:0})),["外尖偏平","外尖变平"]);
  assert.ok(targetStops("leftElbow",bend({tip:0})).includes("外尖偏平"));
  assert.ok(bend({limit:35}).shape.missing);
  assert.ok(targetStops("rightElbow",bend({limit:35})).length);
});

test("a truncated branch cannot erase a previously measured dent",()=>{
  const pit=bend({pit:.06,location:.25});
  const cropped=bend({pit:.06,location:.25,limit:65});
  assert.ok(pit.shape.dentMm>4 && cropped.shape.dentMm<1e-8);
  assert.equal(shapeConcern({...pit,region:"leftElbow"},cropped,true).state,"unknown");
  // The peak remains visible but the far end of its chord is lost.
  assert.equal(shapeConcern({...pit,region:"leftElbow"},bend({limit:90}),true).state,"unknown");
  assert.deepEqual(shapeWarnings("leftElbow",pit,bend({limit:110})),[]);
  assert.deepEqual(shapeWarnings("leftElbow",bend(),cropped),[]);
  const reverse=shapeConcern({...cropped,region:"leftElbow"},pit,true);
  assert.equal(reverse.state,"unknown");
  assert.match(reverse.sideIssue,/新增测区/);
});

test("double misses stay actionable on protected frames only",()=>{
  const miss={region:"rightElbow",frame:196,missing:true,shape:{missing:"内折在测窗边缘"}};
  assert.equal(shapeConcern(miss,miss,false),null);
  const problem=shapeConcern(miss,miss,true);
  assert.equal(problem.state,"unknown");
  assert.equal(problem.frame,196);
  assert.match(problem.sideIssue,/测窗边缘/);
  assert.equal(shapeConcern(miss,bend(),false).state,"unknown");
});

function point(x,y) {
  return {x,y,clone(){return point(this.x,this.y);},
    sub(v){return point(this.x-v.x,this.y-v.y);},
    length(){return Math.hypot(this.x,this.y);},
    applyQuaternion(){return point(-this.y,this.x);},
    distanceTo(v){return this.sub(v).length();}};
}
function column(column,delta=0) {
  return {column,a:{rest:point(0,0),now:point(3,4)},b:{rest:point(1,0),now:point(3+delta,5)}};
}

test("rib motion cancels, one outlier is insufficient, two displaced columns flag even at constant height",()=>{
  const good=panelShape([column(0,.8),column(1)]);
  assert.equal(good.drift,0);
  assert.ok(panelShape([column(1),column(1,.9)]).missing);
  const bad=panelShape([column(0,.91),column(1,.6),column(2)]);
  assert.ok(targetStops("chest",{shape:bad}).length);
  assert.ok(shapeWarnings("chest",{shape:good},{shape:bad}).length);
});

test("each side and model contributes peaks and flexion, plus explicit history",()=>{
  const track=stream("rightElbow","width",()=>({angle:angles.shift(),value:widths.shift(),confirmations:4}));
  const angles=[45,90,75], widths=[.7,.95,.62];
  [0,1,2].forEach(track.read);
  const probes=shapeFrames([{tracks:[track.report()]},{tracks:[
    {kind:"width",region:"leftElbow",peak:{frame:4}},
    {kind:"width",region:"rightElbow",peak:{frame:5}}]}],[{region:"leftElbow",frame:3}]);
  assert.deepEqual(probes.map(x=>x.frame).sort(),[0,1,2,3,4,5]);
  const row=(region,frame,value)=>({region,frame,value,level:1,kind:"width",flags:[]});
  const reports=[{id:"wave",shapes:[[row("rightElbow",2,.6)],[row("rightElbow",3,.8)]]},
    {id:"lift",shapes:[[row("leftElbow",4,.5),row("rightElbow",1,.7)],[]]}];
  const picks=bilateralReviews(reports,0);
  assert.equal(picks.length,8);
  assert.equal(picks.find(s=>s.region==="leftElbow").pick.job,"lift");
  assert.equal(picks.find(s=>s.region==="rightElbow").pick.job,"wave");
  assert.equal(bilateralReviews(reports,1).find(s=>s.region==="rightElbow").pick.frame,3);
  assert.equal(bilateralReviews(reports,1).find(s=>s.region==="leftElbow").samples,0);
  const results=reports.map(({id,shapes})=>({job:{id,mode:id},versions:shapes.map(shapes=>({shapes}))}));
  assert.deepEqual(reviewRows(results,[],"shapes","leftElbow").map(r=>r.frame),[4]);
});

test("a fresh dent at target cannot win on a smaller weight step",()=>{
  const choice={reasons:[],checks:[],risks:[],contact:[{},{}],maxStep:.4,
    shapeRisks:[{target:false,flags:["分支出现新凹陷"]}]};
  const worse={...choice,maxStep:.3,shapeRisks:[{target:true,flags:["分支出现新凹陷"]}]};
  assert.equal(preferField(worse,choice),false);
  assert.equal(preferField(choice,worse),true);
});

// Optional replays from three independent body_candidate output directories.
// No assets in git. They must exercise actual export and reload, including
// cases where a wider bend still has residual or unrelated review holds.
for (const [region,key] of [["leftElbow","LEFT"],["rightElbow","RIGHT"],["chest","CHEST"]]) {
  const root=process.env["ACC_SHAPE_"+key];
  test("round trip contour evidence for "+region,{skip:!root},async()=>{
    const {readFile}=await import("node:fs/promises");
    const {createHash}=await import("node:crypto");
    const {join}=await import("node:path");
    const load=async(file,sha)=>{
      const bytes=await readFile(join(root,file));
      assert.equal(createHash("sha256").update(bytes).digest("hex"),sha);
      return bytes;
    };
    const r=JSON.parse(await readFile(join(root,"report.json")));
    const [mode,part,frame]=r.target.split(":");
    assert.equal(part,region);
    await load("candidate/exports/avatar_preview.vrm",r.candidate.vrm);
    const m=JSON.parse(await load("comparison/manifest.json",r.comparison));
    assert.deepEqual(m.sha,[r.source.vrm,r.candidate.vrm]);
    const trial=JSON.parse(await load("probe/trial.json",r.trial.sha256));
    const selected=trial.variants[trial.choice.index];
    // Old archived trials predate the explicit per-shot replay list.
    if (selected.checks.some(t=>t.shapeRequired)) {
      const checks=selected.checks.filter(t=>t.shapeRequired);
      for (let i=-3;i<=3;i++) assert.ok(checks.some(t=>t.job===mode && t.frame===Number(frame)+i));
      for (const t of checks) {
        const job=m.jobs.find(j=>j.id===t.job);
        assert.equal(job.mode,t.mode);
        assert.equal(job.physics,t.physics);
        const report=m.reports.find(j=>j.id===t.job);
        for (const rows of report.shapes)
          assert.equal(rows.filter(s=>s.region===region && s.frame===t.frame).length,1);
      }
    }
    if (selected.checks.some(t=>t.priority)) {
      const replay=r.review.curveReplay;
      assert.equal(replay.length,selected.checks.filter(t=>t.shapeRequired).length);
      assert.equal(replay.find(t=>t.target).frame,Number(frame));
      if (replay.some(t=>!t.reproduced)) assert.equal(r.status,"hold");
      const seed=selected.parent ?? trial.choice.index;
      const parent=trial.variants[seed];
      assert.ok(parent && !parent.reasons.length);
      const attempts=trial.variants.filter(t=>t.parent===seed);
      assert.ok(attempts.length>0);
      // The structural pass must survive when every refinement loses a guard.
      const winner=attempts.reduce((best,t)=>preferArc(t,best,parent)?t:best,parent);
      assert.equal(trial.variants.indexOf(winner),trial.choice.index);
      assert.ok(selected.guardChanges.every(t=>t.reviewOnly));
      for (const attempt of attempts.filter(t=>t.risks)) {
        for (const {job,mode,frame,physics,...delta} of attempt.guardChanges) {
          assert.deepEqual(guardChange(delta.before,delta.after),delta);
          assert.ok(parent.checks.some(t=>t.job===job && t.mode===mode &&
            t.frame===frame && t.physics===physics));
          const code=[job,frame,delta.after.region,delta.after.kind].join("/");
          assert.equal(attempt.reasons.includes(code+" · 相对结构稿"+delta.issue),!delta.reviewOnly);
        }
      }
      if (selected!==parent) {
        for (const row of [parent,selected]) {
          assert.equal(row.contact.length,2);
          for (const counts of row.contact) for (const k of ["within","between"])
            assert.ok(Number.isInteger(counts[k]) && counts[k]>=0);
        }
        const arcs=v=>v.checks.find(t=>t.target).after.shape.curves;
        const a=arcs(parent), b=arcs(selected);
        if (region==="chest") {
          assert.ok(b[0].hollowMm<a[0].hollowMm);
          const reversed=attempts.slice().reverse().reduce((best,t)=>preferArc(t,best,parent)?t:best,parent);
          assert.equal(reversed,selected);
        } else assert.ok(Math.max(b[0].jumpDeg,b[1].jumpDeg)<Math.max(a[0].jumpDeg,a[1].jumpDeg));
      }
    }
    for (const [i,rows] of m.bilateral.entries()) {
      assert.deepEqual(rows,bilateralReviews(m.reports,i));
      for (const side of ["leftShoulder","rightShoulder"]) {
        const c=rows.find(r=>r.region===side).coverage;
        assert.ok(c.total>0 && c.references>0 && c.curves>0);
      }
    }
    for (const row of m.reports) {
      const [before,after]=row.shapes;
      for (const [i,b] of after.entries()) for (const f of b.flags) {
        if (before[i].flags.includes(f) || !/转折集中|支线反折|原凸弧反凹/.test(f)) continue;
        assert.ok(r.review.risks.some(t=>t.kind==="curve" && t.job===row.id && t.region===b.region &&
          t.frame===b.frame && (t.state==="unknown" || t.sideIssue.includes(f))));
      }
    }
    assert.equal(m.excluded.length,0);
    const job=m.reports.find(t=>t.id===mode);
    const [a,b]=job.shapes.map(rows=>rows.find(t=>t.region===region && t.frame===Number(frame)));
    assert.equal(a.missing,false);
    assert.equal(b.missing,false);
    assert.deepEqual(b.stops,[]);
    assert.equal(r.review.target.state,"replay");
    if (region==="chest") {
      assert.ok(a.shape.drift>.34 && b.shape.drift<=.34);
    } else {
      for (const rows of m.bilateral) {
        for (const side of ["leftElbow","rightElbow"]) assert.ok(rows.find(row=>row.region===side).pick);
      }
      assert.ok(b.shape.inside>a.shape.inside && b.shape.outside>a.shape.outside);
      assert.ok(b.shape.inset<a.shape.inset && b.shape.tipMm>a.shape.tipMm);
      assert.ok(b.shape.branches[1].dentMm<.02*b.restMm);
    }
  });
}

test("structure, live curves and neutral references have independent coverage",async()=>{
  const {coverageText}=await import("../web/body_queue.js");
  const arc={spanMm:20}, missing={missing:"断开"};
  const row=(region,curves)=>({region,kind:"support",level:1,value:.8,frame:1,shape:{curves}});
  const rows=[row("leftShoulder",[{...arc,reference:missing}]),
    row("rightShoulder",[{...missing,reference:arc}]),row("leftElbow",[arc,arc,missing,arc])];
  const bilateral=bilateralReviews([{id:"lift",shapes:[rows]}],0);
  const coverage=r=>bilateral.find(t=>t.region===r).coverage;
  assert.deepEqual(coverage("leftShoulder"),{total:1,structure:1,curves:1,references:0});
  assert.deepEqual(coverage("rightShoulder"),{total:1,structure:1,curves:0,references:1});
  assert.deepEqual(coverage("leftElbow"),{total:1,structure:1,curves:0,references:null});
  const text=coverageText({models:[{sha:"test",coverage:{},ignored:[],missing:[]}],
    counts:[{}],bilateral:[bilateral],missing:[],excluded:[],reports:[],jobs:[],history:[]});
  assert.match(text,/左肩腋 · 结构 1\/1，完整弧线 1\/1，静置弧线 0\/1/);
});
