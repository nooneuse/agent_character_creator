// SPDX-License-Identifier: Apache-2.0
import { diagnose } from "./pose_diagnosis.js";
import { measureFields, responseMatrix } from "./pose_matrix.js";
import { locationLimitMm } from "./joint_changes.js";
import { signals } from "./profile_metrics.js";
import { supportMoves } from "./weight_plan.js";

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

function order(a,b) {
  return a.p1-b.p1 || a.p2-b.p2 || b.gain-a.gain || extent(a.mix)-extent(b.mix);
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
  options.sort(order);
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

// Re-check all measured poses, including the second camera. Preserve the
// old point, visibility, support and section gates from the single trial.
export function adjudicate(t,scaleMm,protect=[]) {
  const {plan}=t, stops=[...plan.reasons], changes=[];
  const result={stops,changes,smallRises:[],p1:0,p2:0};
  if(!plan.direction) {
    if(!stops.length) stops.push("unclear");
    return result;
  }
  const sign=plan.direction.sign, base=t.controls[0], after=t.controls[sign>0?2:1];
  const wanted=new Set(protect);
  const add=(frame,reason,stop,detail={})=>{
    changes.push({frame:frame.frame,priority:frame.priority,reason,stop,...detail});
    if(stop) stops.push(reason);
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
  if(wanted.size) stops.push("missingGuard");
  if(t.patch.edits.length<2 || t.patch.edits.length>128) stops.push("extent");
  if(plan.status!=="candidate" || !plan.proposal) stops.push("single");
  const goal=plan.near.find(q=>q.frame===t.source.frame).probes;
  result.gain=round(goal[0].envelopeMm-goal[sign>0?2:1].envelopeMm);
  result.mix=t.mix.map(v=>v*sign);
  result.stops=[...new Set(stops)];
  return result;
}

export async function coordinate(run,structureAt,scaleMm,protect=[],partner) {
  const m=await measureFields(run);
  const explain=result=>({...result,diagnosis:diagnose(result,structureAt(),scaleMm,partner?.structure)});
  if(m.blocked) return explain({...m,status:"blocked",selected:null});
  const p=structureAt().points[m.trials[0].point], tests=[], trials=[], decisions=[];
  const j=m.trials[0].site?.partnerPoint;
  const second=j==null?partner?.structure.points.find(q=>q.focus):partner?.structure.points[j];
  const other=second && m.rows.find(q=>q.frame===partner.structure.source.frame &&
    q.angle===partner.structure.source.shots[second.view].angle && q.metric===second.metric);
  if(partner && !other) throw Error("第二处目标读数缺失。");
  async function search(group,wide) {
    function add(t,mix) {
      if(!equal(t.mix,mix) || !!t.wide!==wide) throw Error("组合未按请求执行。");
      const index=trials.length;
      trials.push(t);
      decisions.push({index,wide,...adjudicate(t,scaleMm,protect)});
    }
    for(const t of group.trials) add(t,t.mix);
    for(const test of queue(group,p,other,protect)) {
      tests.push({...test,wide,index:trials.length});
      add(await run(test.mix,wide),test.mix);
    }
  }
  await search(m,false);
  // A larger falloff is a new set of controls, not an edit on an edit.
  if(!partner && !decisions.some(d=>!d.stops.length && !d.changes.length && !d.smallRises.length) &&
     m.trials[0].patch.edits.length>2) {
    const wide=await measureFields(mix=>run(mix,true));
    if(!wide.blocked) await search(wide,true);
  }
  const measured=responseMatrix(trials);
  // The guard's own material point and neighbours require an independent
  // replay. A favourable primary view never certifies the second site.
  const paired=[];
  if(partner) for(const [index,t] of trials.entries()) {
    const d=decisions[index];
    if(!t.mix.every(Boolean)) { d.stops.push("oneSite"); continue; }
    const peer=await partner.run(t.mix.slice().reverse());
    if(peer.blocked || !equal(peer.source,partner.structure.source) || !equal(t.patch.roles,peer.patch.roles) ||
       !equal(t.patch.edits,peer.patch.edits)) throw Error("两处未复现同一编辑。");
    const check=adjudicate(peer,scaleMm,[m.source.frame,...protect]);
    paired.push({index,trial:peer,decision:check});
    if(check.stops.length || t.plan.direction?.sign!==peer.plan.direction?.sign) d.stops.push("partner");
    d.p1+=check.p1;
    d.p2+=check.p2;
  }
  const options=decisions.filter(d=>!d.stops.length).sort(order);
  const selected=options[0]?.index??null;
  return explain({...measured,trials,tests,decisions,protect,selected,
    ...(partner?{paired,partner:partner.structure.source}:{}),status:selected==null?"review":"candidate"});
}
