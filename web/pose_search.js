// SPDX-License-Identifier: Apache-2.0
import { diagnose } from "./pose_diagnosis.js";
import { measureFields, responseMatrix } from "./pose_matrix.js";
import { locationLimitMm } from "./joint_changes.js";
import { signals } from "./profile_metrics.js";
import { compareProbes, supportMoves } from "./weight_plan.js";

const round=x=>Math.round(x*1000)/1000;
const protectedPose=p=>p==="P00" || p==="P0";
const extent=mix=>Math.max(...mix.map(Math.abs));
const equal=(a,b)=>JSON.stringify(a)===JSON.stringify(b);

// Piecewise linear interpolation of the two single-field responses is
// ONLY a queue for fresh measurements. Never turn forecasts into edits.
export function forecast(row,[a,b]) {
  const {values:v,baseline:x}=row;
  if(!Number.isFinite(x)) return null;
  const delta=(weight,index)=>!weight?0:!Number.isFinite(v[index])?null:Math.abs(weight)*(v[index]-x);
  const left=delta(a,a<0?2:3), right=delta(b,b<0?4:5);
  return left==null || right==null?null:round(x+left+right);
}

export function queue(matrix,p,partner,protect=[]) {
  const guards=new Set(protect);
  const {frame,shots}=matrix.source;
  const focus=matrix.rows.find(q=>q.frame===frame && q.metric===p.metric && q.angle===shots[p.view].angle);
  if(!focus || !Number.isFinite(focus.baseline)) return [];
  const options=[];
  for(let i=-8;i<=8;i++) for(let j=-8;j<=8;j++) {
    const mix=[i/8,j/8];
    if(matrix.columns.some(m=>equal(m,mix))) continue;
    const estimate=forecast(focus,mix);
    if(estimate==null || estimate<0 || focus.baseline-estimate<focus.mmPerPixel/2) continue;
    if(partner) {
      if(!i || !j) continue;
      const second=forecast(partner,mix);
      if(second==null || second<0 || partner.baseline-second<partner.mmPerPixel/2) continue;
    }
    const item={mix,gain:round(focus.baseline-estimate),p1:0,p2:0};
    let conflict=false;
    for(const row of matrix.rows) {
      const value=forecast(row,mix);
      if(row.baseline==null || (value!=null && value<=row.baseline+row.mmPerPixel/2)) continue;
      if(protectedPose(row.priority) || guards.has(row.frame)) { conflict=true; break; }
      if(row.priority==="P1") item.p1++;
      else item.p2++;
    }
    if(!conflict) options.push(item);
  }
  // Keep a smaller control and a counteracting pair in the search, even
  // when the largest estimated gains all have nearly identical vectors.
  // Schedule the limited survey only. An explicit mix bypasses this queue.
  options.sort((a,b)=>a.p1-b.p1 || a.p2-b.p2 || b.gain-a.gain || extent(a.mix)-extent(b.mix));
  const out=[], used=new Set();
  const smallest=options.slice().sort((a,b)=>extent(a.mix)-extent(b.mix))[0];
  for(const option of [options[0],smallest,options.find(q=>q.mix[0]*q.mix[1]<0),
    options.find(q=>extent(q.mix)<=.25),options.find(q=>q.mix[0]===q.mix[1]),...options]) {
    if(!option || used.has(option.mix.join()) || used.has(option.mix.map(v=>-v).join())) continue;
    out.push(option);
    used.add(option.mix.join());
    if(out.length===6) break;
  }
  return out;
}

// Measure both signs, including adverse changes on the other camera.
// Alerts stay attached to the response that produced them.
export function measureResponse(t,scaleMm,protect,sign) {
  const {plan}=t, response=plan.responses.find(q=>q.sign===sign);
  const warnings=[...response.reasons], changes=[];
  const result={sign,changes,smallRises:[],p1:0,p2:0};
  const base=t.controls[0], after=t.controls[sign>0?2:1];
  const wanted=new Set(protect);
  const add=(frame,reason,risk,detail={})=>{
    changes.push({frame:frame.frame,priority:frame.priority,reason,risk,...detail});
    if(risk) warnings.push(reason);
    else if(frame.priority==="P1") result.p1++;
    else result.p2++;
  };
  for(const [i,f] of base.frames.entries()) {
    const next=after.frames[i];
    const protectHere=protectedPose(f.priority) || wanted.has(f.frame);
    wanted.delete(f.frame);
    for(const [j,v] of f.views.entries()) {
      const b=next.views[j];
      for(const [metric,x] of Object.entries(v.metrics)) {
        const y=b.metrics[metric], detail={angle:v.angle,metric,beforeMm:x,afterMm:y};
        if(x==null || y==null) {
          if(x!==y) add(f,"coverage",protectHere,detail);
          continue;
        }
        const limit=signals[metric].level*scaleMm;
        // Match the original signal threshold before rounding to mm.
        const wasActive=v.active?.includes(metric)??(x>=limit);
        const active=b.active?.includes(metric)??(y>=limit);
        const added=!wasActive && active;
        const grows=y>x+v.mmPerPixel/2;
        if(added || grows) add(f,added?"added":"increase",protectHere,detail);
        else if(protectHere && y>x+.01)
          result.smallRises.push({frame:f.frame,priority:f.priority,...detail});
        // Half a pixel bounds scalar noise, not the distance between two
        // silhouettes. Even an identical depth can come from a new part.
        if(!(wasActive || active) || (!protectHere && Math.abs(y-x)<=v.mmPerPixel/2)) continue;
        const u=v.supports?.[metric], w=b.supports?.[metric];
        if(!u?.length || !w?.length || [...u,...w].some(q=>q.visibility!=="visible"))
          add(f,"visibility",protectHere,detail);
        else if(supportMoves(u,w,locationLimitMm(scaleMm))) add(f,"support",protectHere,detail);
      }
    }
  }
  if(wanted.size) warnings.push("missingGuard");
  if(t.patch.edits.length<2 || t.patch.edits.length>128) warnings.push("extent");
  const goal=plan.near.find(q=>q.frame===t.source.frame).probes;
  result.target=compareProbes(goal,sign);
  const {beforeMm,afterMm,limitations}=result.target;
  result.decreaseMm=limitations.length?null:round(beforeMm-afterMm);
  result.transfers=response.transfers;
  result.mix=t.mix.map(v=>v*sign);
  result.warnings=[...new Set(warnings)];
  return result;
}

export async function coordinate(run,structureAt,scaleMm,protect=[],partner,request) {
  const explain=result=>({...result,diagnosis:diagnose(result,structureAt(),scaleMm,partner?.structure)});
  const tests=[], trials=[];
  if(request) {
    // Rebuild from source even for a vector that the survey never scheduled.
    // The coefficients already carry both signs. Replay their positive control.
    if(partner && request.wide) throw Error("双区试验不支持缓降。");
    const t=await run(request.mix,!!request.wide,1);
    if(!equal(t.mix,request.mix) || !!t.wide!==!!request.wide) throw Error("组合未按请求执行。");
    trials.push(t);
  } else {
    const m=await measureFields(run);
    if(m.blocked) return explain({...m,status:"blocked"});
    const site=m.trials[0], p=structureAt().points[site.point];
    const j=site.site?.partnerPoint;
    const second=j==null?partner?.structure.points.find(q=>q.focus):partner?.structure.points[j];
    const other=second && m.rows.find(q=>q.frame===partner.structure.source.frame &&
      q.angle===partner.structure.source.shots[second.view].angle && q.metric===second.metric);
    if(partner && !other) throw Error("第二处目标读数缺失。");
    async function survey(group,wide) {
      trials.push(...group.trials);
      for(const test of queue(group,p,other,protect)) {
        const t=await run(test.mix,wide);
        if(!equal(t.mix,test.mix) || !!t.wide!==wide) throw Error("组合未按请求执行。");
        tests.push({...test,wide,index:trials.length});
        trials.push(t);
      }
    }
    await survey(m,false);
    if(!partner && site.patch.edits.length>2) {
      const wide=await measureFields(mix=>run(mix,true));
      if(!wide.blocked) await survey(wide,true);
    }
  }
  const measured=responseMatrix(trials);
  if(measured.blocked) return explain({...measured,trials,status:"blocked"});
  const readings=[], paired=[];
  for(const [index,t] of trials.entries()) {
    if(t.plan.status==="blocked") throw Error("组合的来源或对照不一致。");
    for(const sign of [-1,1])
      readings.push({index,wide:!!t.wide,...measureResponse(t,scaleMm,protect,sign)});
    if(!partner) continue;
    const peer=await partner.run(t.mix.slice().reverse(),request?1:undefined);
    if(peer.blocked || peer.plan.status==="blocked" || !equal(peer.source,partner.structure.source) || !equal(t.patch.roles,peer.patch.roles) ||
       !equal(t.patch.edits,peer.patch.edits) || !equal(peer.mix,t.mix.slice().reverse()))
      throw Error("两处未复现同一编辑。");
    const guards=[measured.source.frame,...protect];
    paired.push({index,trial:peer,readings:[-1,1].map(sign=>({
      index,wide:false,...measureResponse(peer,scaleMm,guards,sign)
    }))});
  }
  return explain({...measured,trials,tests,readings,protect,request,
    ...(partner?{paired,partner:partner.structure.source}:{}),status:request?"candidate":"review"});
}
