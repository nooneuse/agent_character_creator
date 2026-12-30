// SPDX-License-Identifier: Apache-2.0
import { scanProfiles } from "./rig_profiles.js";
import { rigPlan } from "./rig_views.js";
import { measureJobs } from "./joint_review.js";
import { casesFor, landmarks, labels } from "./joint_checks.js";

// Add the existing two-view geometry checks at the critical transitions.
// Filter *after* the automatic peaks have been located in both views.
// Always retain the key poses and their short strips, even on a quiet rig.
function targets(plan, report, zone) {
  const requested=plan.sheets ? landmarks(plan).filter(t=>t.zone===zone) : [];
  const cases=casesFor(report,requested,true);
  return cases.filter(c=>c.sources.some(s=>s!=="peak") || c.events.some(e=>
    report.tracks.some(t=>c.side===t.side && t.angle===e.angle &&
      t.events.some(q=>q.inOverview && q.peak===c.frame && q.metric===e.metric))));
}

const key=c=>c.side+"/"+c.frame;

function collect(result) {
  const {mode,phases,cases,groups,missing,coverage}=result.report;
  const rows=cases.map(c=>({
    region:c.side+(c.zone==="hip"?"Hip":"Shoulder"),mode,frame:c.frame,phase:c.phase,
    priority:c.priority,outcome:c.outcome,flags:c.flags,events:c.events,
    command:[mode,c.side,c.zone,c.frame].join(":"),ratios:c.ratios,issues:c.issues,
    views:c.views.map(v=>({shot:v.shot,values:v.values})),
  }));
  const first=groups.map(g=>({...g,label:labels[g.reason],...rows[g.index]}));
  return {phases,rows,first,missing,coverage};
}

export async function postureChecks(models,job,signal,progress) {
  if (job.clip || !["crouch","raise"].includes(job.mode)) return [];
  const zone=job.mode==="crouch"?"hip":"shoulder";
  const scans=[], union=new Map();
  for (const model of models) {
    const {sim}=model;
    if (!model.landmarks) {
      try {model.landmarks=sim.hasLibrary?rigPlan(sim):{phases:null};}
      catch (err) {
        model.landmarks={phases:null};
        model.meta.missing.push("关键姿态取样失败 · "+err.message);
      }
    }
    const plan=model.landmarks;
    if (!plan.phases && job.mode==="crouch") return [];
    const scan=await scanProfiles(sim,job.mode,plan.phases,signal,[zone]);
    const jobs=targets(plan,scan.report,zone);
    for (const {side,frame} of jobs)
      union.set(key({side,frame}),{mode:job.mode,zone,side,frame,source:"peer"});
    scans.push({scan,plan,sim,local:jobs});
  }
  const results=[];
  for (const {sim,plan,scan,local} of scans) {
    const known=new Set(local.map(key));
    const extra=casesFor(scan.report,[...union.values()].filter(t=>!known.has(key(t))),false);
    const jobs=local.concat(extra).sort((a,b)=>a.frame-b.frame || a.side.localeCompare(b.side));
    const result=await measureJobs(sim,plan,scan,jobs,signal,(i,n)=>progress?.(job,null,{i,n}));
    results.push(collect(result));
  }
  return results;
}
