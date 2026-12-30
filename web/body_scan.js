// SPDX-License-Identifier: Apache-2.0
import { curveChanges, curveCues, firstPriority } from "./body_curves.js";
import { bilateralReviews, shapeFrames, shapeText, shapeFlags, shapeConcern, targetStops } from "./body_shape.js";
import { followGap } from "./body_evidence.js";
import { changedParts, weights } from "./motion_delta.js";
import { bodySurface, position, locateSurface } from "./body_surface.js";
import { matchSamples } from "./body_sampling.js";
import { postureChecks } from "./body_postures.js";
import { bodyProbes } from "./body_probes.js";
import { checkField, sideRegression } from "./body_fields.js";
import { keepControls, tryBody } from "./body_trial.js";
import { inspectContact } from "./body_contact.js";
import { pairedPicks, pickChange } from "./body_witness.js";
import { deliveryView } from "./body_projection.js";
import { neighbours } from "./body_regions.js";
import { FPS } from "./skirt_motion.js";
import { cueLevel, stream } from "./body_metrics.js";
import { bodyHistory, clipFocus, postureChanges, screeningPlan, findings, shortlist, brief,
  compareValue, samplePairs, changeState, projectionChange, coverageGaps } from "./body_plan.js";

const round=ms=>Math.round(ms);
const id=t=>t.region+"/"+t.kind;
const pause=()=>new Promise(resolve=>setTimeout(resolve,0));

function prepare({sim,surface,elapsed}) {
  const start=performance.now();
  const probes=bodyProbes(surface);
  const points=Array.from(surface.sampleSet);
  const meta={sha:sim.sha256,...surface.meta,vertices:points.length,prepareMs:round(elapsed+performance.now()-start)};
  function update(pose) {
    sim.restore(pose);
    for (const p of points) position(p);
  }
  function detail({part,vertex}) {
    const p=surface.parts.find(r=>r.id===part)?.refs[vertex];
    if (!p) return {part,vertex,missing:"未对应"};
    const influences=[...weights(p.part,vertex)].map(([b,weight])=>({
      role:sim.boneRoles.get(b)??null,bone:b.name,weight,
    }));
    return {part,vertex,name:p.part.nodeName,region:p.region,worldM:position(p).toArray(),restM:p.rest.toArray(),
      bindPositionM:sim.tracker.bindPoint(p.part,vertex).toArray(),influences};
  }
  return {sim,meta,surface,update,detail,probes};
}

async function scan(model,job,signal,progress) {
  const {sim,update,probes,detail}=model;
  const start=performance.now(), take=sim.simulate(job.mode,false,!job.physics);
  const motion=take.frames[Number(job.physics)], poseMs=round(performance.now()-start);
  const series=probes.map(p=>stream(p.region,p.kind,p.sample));
  let last=performance.now();
  for (let frame=job.start;frame<=job.end;frame++) {
    signal.throwIfAborted();
    update(motion[frame]);
    for (const t of series) t.read(frame);
    if (performance.now()-last>65 && frame<job.end) {
      progress?.(job,frame);
      await pause();
      last=performance.now();
    }
  }
  const report={job,sha:sim.sha256,ms:round(performance.now()-start),poseMs,tracks:series.map(t=>t.report())};
  const index=new Map(probes.map(p=>[id(p),p]));
  let current=-1;
  function at(frame) {
    if (frame!==current) {update(motion[frame]);current=frame;}
  }
  function measure(key,frame,full=false,shape=false) {
    const probe=index.get(key);
    if (!probe) return null;
    at(frame);
    const s=probe.sample(shape);
    if (!Number.isFinite(s?.value)) return null;
    if (full) {
      s.points=s.points.map(detail);
      if (s.restPoints) s.restPoints=s.restPoints.map(detail);
    }
    return s;
  }
  return {report,series,measure,at,detail,take};
}

function pairing(a,b) {
  const {missing,matches}=changedParts(a.sim.tracker.parts,b.sim.tracker.parts);
  const roles=new Set([...a.surface.frame.bones.keys(),...b.surface.frame.bones.keys()]);
  for (const role of roles) {
    const p=a.surface.frame.bones.get(role), q=b.surface.frame.bones.get(role);
    if (!p || !q || p.distanceTo(q)>1e-5) missing.push(role+" · 静置骨架不一致");
  }
  const changed=[...matches.values()].reduce((n,m)=>n+m.changed.size,0);
  const reverse=new Map([...matches.values()].map(m=>[m.parts[1].id,m]));
  return {missing,matches,reverse,changed};
}

// Each version contributes its own peaks. Measure both at the union,
// including peaks which have disappeared completely from the other scan.
function compareScans(pair,results,focus) {
  const [a,b]=results, entries=[], missing=new Set();
  function track(points,i) {
    return points.map(p=>{
      const match=(i?pair.reverse:pair.matches).get(p.part);
      if (!match) return null;
      const [x,y]=results.map((r,j)=>r.detail({part:match.parts[j].id,vertex:p.vertex}).worldM);
      if (!x || !y) return null;
      return Math.hypot(...x.map((v,k)=>v-y[k]))*1000;
    });
  }
  const maps=results.map(r=>new Map(r.series.map(t=>[id(t),t])));
  const keys=new Set(maps.flatMap(m=>[...m.keys()]));
  for (const key of keys) {
    const [region,kind]=key.split("/");
    const events=samplePairs(...maps.map(m=>m.get(key)));
    for (const t of focus) if (t.region===region && !events.has(t.frame)) events.set(t.frame,[]);
    for (const [frame,sources] of events) {
      const before=a.measure(key,frame), after=b.measure(key,frame);
      const comparable=pair.missing.length===0 && !!(before && after);
      const delta=compareValue(kind,before,after,comparable);
      const entry={region,kind,frame,sources,delta,before,after};
      if (comparable) {
        entry.witnessMm=track(before.points,0);
        entry.reverseMm=track(after.points,1);
        if ([...entry.witnessMm,...entry.reverseMm].some(x=>x==null)) {
          missing.add(key+" · 取样点未对应");
          entry.delta="unknown";
        }
      }
      const pinned=focus.some(t=>t.region===region && t.frame===frame);
      if (pinned && comparable && kind==="width") {
        const issue=sideRegression(before,after);
        if (issue) entry.sideIssue=issue;
      }
      entries.push({...entry,state:changeState(entry)});
    }
  }
  return {entries,missing:[...missing]};
}

// Weight changes can change the dominant bone or the rest section in
// the reloaded VRM. Apply the same trial guards to the observed surface.
function concern({region,kind,frame,state,delta,before,after,sideIssue},job) {
  const row={region,kind,frame,state,delta};
  if (!before || !after || !(kind==="width" || kind==="order")) return row;
  const measure=r=>({...r,level:cueLevel(region,kind,r.value,r.confirmations,r.displacement)});
  const a=measure(before),b=measure(after);
  row.values=[a.value,b.value];
  row.levels=[a.level,b.level];
  if (a.level===2) row.stops=checkField(kind,[{
    mode:job.mode,region,frame,before:a,after:b,target:true,
  }]);
  if (sideIssue) (row.stops??=[]).push(sideIssue);
  return row;
}

function inspectFocus(result,focus) {
  return focus.map(({frame,region})=>{
    const local=result.series.filter(s=>s.region===region);
    const measures=local.map(t=>({kind:t.kind,reading:result.measure(id(t),frame,true)}));
    return {region,frame,adjacent:neighbours(region),measures};
  });
}

export function bodySession(sims,options={}) {
  const plan=screeningPlan(sims.every(s=>s.hasLibrary),options);
  const replay=options.shapeReplay || [];
  for (const t of replay) {
    if (!plan.jobs.some(j=>j.id===t.job && j.mode===t.mode && j.physics===t.physics &&
        j.start<=t.frame && t.frame<=j.end)) throw Error("回导轮廓的动作、帧段或物理状态不符。");
  }
  const data=sims.map(sim=>{
    const start=performance.now(), surface=bodySurface(sim);
    return {sim,surface,elapsed:performance.now()-start};
  });
  const pair=sims.length===2 ? pairing(...data) : null;
  if (pair) matchSamples(data[0].surface,data[1].surface,pair);
  const models=data.map(prepare);
  const counts=sims.map(()=>({}));
  const history=bodyHistory(options.entries || [],plan.jobs);
  const summary={schema:1,fps:FPS,...plan,history,models:models.map(m=>m.meta),reports:[],counts,
    pairing:pair?{missing:pair.missing,changed:pair.changed}:null};
  const all=sims.map(()=>[]), controls=[];
  async function run(index,signal,progress) {
    signal.throwIfAborted();
    if (!plan.jobs[index] || index!==summary.reports.length) throw Error("快查动作顺序不一致");
    const job=plan.jobs[index], results=[];
    for (const model of models) results.push(await scan(model,job,signal,progress));
    const {clip}=job;
    const postures=await postureChecks(models,job,signal,progress);
    for (const [i,check] of postures.entries())
      for (const m of check.missing) summary.missing.push([i,job.id,m.side,m.zone].join("/"));
    const located=clip?.xy ? sims.map((sim,i)=>locateSurface(sim,clip,clip.xy,results[i].take)) : [];
    const focus=clip ? clipFocus(clip,located) :
      (options.focus || []).filter(t=>t.mode===job.mode).map(t=>({...t}));
    if (!clip) for (const row of history) if (row.shot?.mode===job.mode) for (const region of row.regions) {
      const frame=row.shot.frame;
      let entry=focus.find(t=>t.frame===frame && t.region===region);
      if (!entry) {entry={mode:job.mode,frame,region,historyOnly:true};focus.push(entry);}
      (entry.history??=[]).push(row.id);
      entry.priority=firstPriority(entry.priority,row.priority);
    }
    if (clip && !focus.length) summary.missing.push(job.id+" · 原机位未定位到部位，请指定 focus 或有效 xy");
    if (options.trial) keepControls(controls,results[0],options.trial,focus);
    const picks=pairedPicks(located,pair);
    // Keep contour replay separate from the camera, contact and gap focus list.
    const required=[...focus,...replay.filter(t=>t.job===job.id)];
    const frames=shapeFrames(results.map(r=>r.report),required);
    const versions=[];
    for (const [i,r] of results.entries()) {
      const rows=findings(r.report);
      for (const t of r.report.tracks) counts[i][id(t)]=(counts[i][id(t)]||0)+t.measured;
      all[i].push(...rows);
      const targets=[...focus,...shortlist(rows,4).filter(row=>!focus.some(f=>f.region===row.region && f.frame===row.frame))];
      const shapes=frames.map(({region,kind,frame})=>{
        const r0=r.measure(region+"/"+kind,frame,false,true);
        const level=r0 ? cueLevel(region,kind,r0.value,r0.confirmations) : 0;
        const common={region,kind,frame,view:r0?.view,value:r0?.value,level};
        const support=kind==="support", curve=curveCues(region,r0?.shape);
        const missing=!r0?.shape || !!r0.shape.missing;
        const flags=[...(support?[]:shapeFlags(region,r0)),...curve.flags];
        const observation=support ? (r0?"外缘投影 "+r0.currentMm.toFixed(1)+" mm":"外缘缺测") :
          shapeText(region,r0);
        return {...common,shape:r0?.shape,restMm:r0?.restMm,stops:support?[]:targetStops(region,r0),flags,missing,
          level:Math.max(level,flags.length && !missing ? 1 : 0),
          observation:[observation,curve.text].filter(Boolean).join("，")};
      });
      versions.push({...r.report,shapes,postures:postures[i],focus:inspectFocus(r,targets),located:located[i],
        view:clip && deliveryView(models[i],r,clip,focus,picks,versions[0]?.view)});
    }
    for (const t of focus) {
      const m=versions[0].focus.find(v=>v.region===t.region && v.frame===t.frame);
      t.view=m?.measures.find(v=>v.kind==="width")?.reading?.view;
    }
    const comparison=pair ? compareScans(pair,results,focus) : null;
    if (comparison) comparison.posture=postureChanges(...postures);
    if (clip && comparison) comparison.view=versions[0].view.map((v,i)=>{
      const other=versions[1].view[i], a=v.width, b=other.width;
      const aligned=!pair.missing.length && v.framing.view.every((x,j)=>
        j===0 || Math.abs(x-other.framing.view[j])<1e-5);
      const row={region:v.region,aligned};
      if (a || b) {
        Object.assign(row,projectionChange(a,b,aligned));
        // If the new minimum moves to the window boundary, keep that
        // warning AND report the width on the original horizontal line.
        if (b?.reference) row.fixed=projectionChange(a,b.reference,aligned);
      }
      if (clip.xy) row.pick=pickChange(v.region,located,v.tracked,other.tracked,aligned);
      return row;
    });
    const stats=versions.map(brief);
    const priority=stats.flatMap(s=>s.first.filter(t=>t.level===2 && ["width","order"].includes(t.kind)).slice(0,2));
    const contact=inspectContact(models,results,pair,[...focus.filter(t=>!t.historyOnly),...priority]);
    // The broad pass stays cheap. Only explicit focus frames and shots
    // run both physics states on the chosen pair of gap endpoints.
    for (const [i,v] of versions.entries()) {
      let take=job.physics?results[i].take:null;
      for (const t of focus) {
        if (t.historyOnly) continue;
        const hit=v.focus.find(q=>q.frame===t.frame && q.region===t.region);
        const gap=hit?.measures.find(m=>m.kind==="gap")?.reading;
        if (!gap || !cueLevel(t.region,"gap",gap.value,gap.confirmations)) continue;
        hit.follow=followGap(sims[i],{...job,frame:t.frame},gap,()=>take??=sims[i].simulate(job.mode));
        if (hit.follow.missing) summary.missing.push(i+"/"+job.id+"/"+t.region+" "+hit.follow.missing);
      }
    }
    const concerns=comparison?.entries.filter(e=>e.state==="risk" || e.state==="unknown" || e.state==="persists" ||
      focus.some(t=>t.region===e.region && t.frame===e.frame)).map(e=>concern(e,job));
    if (comparison) concerns.push(...comparison.posture.filter(e=>e.state!=="observe"));
    if (comparison) {
      comparison.shapes=versions[0].shapes.flatMap((a,i)=>{
        const b=versions[1].shapes[i];
        const pinned=required.some(t=>t.region===a.region && t.frame===a.frame);
        const flags=curveChanges(a.region,a.shape,b.shape,pinned);
        const changes=a.kind==="support" ? [] : [shapeConcern(a,b,pinned)].filter(Boolean);
        if (flags.length) changes.push({region:a.region,frame:a.frame,kind:"curve",
          state:flags.some(f=>/缺测|不可比/.test(f))?"unknown":"risk",sideIssue:flags.join("、")});
        return changes;
      });
      concerns.push(...comparison.shapes);
    }
    const landmarks=postures.map(p=>p.first.map(({command,frame,region,priority,phase,outcome,label,frames})=>
      ({command,frame,region,priority,phase,outcome,label,frames})));
    summary.reports.push({id:job.id,stats,landmarks,shapes:versions.map(v=>v.shapes),focus,located,view:comparison?.view,contact,concerns});
    for (const m of comparison?.missing || []) summary.missing.push(job.id+"/"+m);
    for (const p of located) if (p.missing) summary.missing.push(job.id+"/"+p.missing);
    if (index===plan.jobs.length-1) {
      summary.missing.push(...coverageGaps(summary.models,counts),...(pair?.missing || []));
    }
    summary.bilateral=models.map((_,i)=>bilateralReviews(summary.reports,i));
    summary.first=all.map(rows=>shortlist(rows));
    return {job,versions,comparison,stats,contact};
  }
  function trial() {
    if (summary.reports.length!==plan.jobs.length || models.length!==1 || !options.trial) throw Error("试验缺少单稿快查");
    return tryBody(models[0],options.trial,controls);
  }
  return {summary,run,trial};
}
