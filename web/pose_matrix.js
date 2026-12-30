// SPDX-License-Identifier: Apache-2.0
// One target, one motion, identical guard frames. Positive values in
// a column are absolute measurements, never an aesthetic preference.
export const fields=[
  {name:"both",mix:[1,1]}, {name:"a",mix:[1,0]}, {name:"b",mix:[0,1]}
];

export function matrixTarget(requests) {
  const [target]=requests;
  if(!target || requests.some(q=>q.mode!==target.mode || q.side!==target.side || q.zone!==target.zone))
    throw Error("响应矩阵需指定同一动作、同侧、同一关节。第一帧为目标，其余为保护帧。");
  if(new Set(requests.map(q=>q.frame)).size!==requests.length)
    throw Error("目标和保护帧不能重复。");
  return target;
}

function poseRows(frames) {
  return frames.flatMap(({frame,priority,phase,views})=>views.flatMap(({angle,metrics,mmPerPixel})=>
    Object.entries(metrics).map(([metric,value])=>({frame,priority,phase,angle,metric,mmPerPixel,value}))));
}

// Re-derive the columns from the exact controls. Do not infer zero for a
// missing pose or put a blocked field on another field's axis.
export function responseMatrix(trials) {
  const first=trials[0];
  const same=(a,b)=>JSON.stringify(a)===JSON.stringify(b);
  const base=first.controls[0]?.frames;
  const rows=base?poseRows(base).map(({value,...q})=>({...q,baseline:value,values:[]})):[];
  for(const t of trials) {
    if(!same(first.source,t.source) || t.point!==first.point || !same(t.site,first.site) || t.limit!==first.limit ||
       !same(t.blocked,first.blocked)) throw Error("试调来源或范围变化。");
    if(t.blocked) continue;
    if(!t.restored || !same(t.patch.roles,first.patch.roles) || !same(t.patch.mix,t.mix) ||
       !same(t.controls.map(q=>q.sign),[0,-1,1,0]) || !same(t.controls[0].frames,base) ||
       !same(t.controls[3].frames,base)) throw Error("试调基线、骨对或还原结果不一致。");
    for(const {frames} of t.controls.slice(1,3)) {
      if(!same(frames.map(f=>f.views.map(v=>v.shot)),base.map(f=>f.views.map(v=>v.shot))))
        throw Error("试调机位变化。");
      const column=poseRows(frames);
      if(column.length!==rows.length) throw Error("试调缺少测量。");
      column.forEach(({value,frame,angle,metric,mmPerPixel},i)=>{
        const r=rows[i];
        if(r.frame!==frame || r.angle!==angle || r.metric!==metric || r.mmPerPixel!==mmPerPixel)
          throw Error("试调帧、角度或读数不一致。");
        r.values.push(value);
      });
    }
  }
  return {schema:1,source:first.source,blocked:first.blocked,rows,
    wideColumns:trials.flatMap(t=>t.blocked?[]:[!!t.wide,!!t.wide]),
    columns:trials.flatMap(t=>t.blocked?[]:[-1,1].map(sign=>t.mix.map(v=>sign*v)))};
}

export async function measureFields(run) {
  const trials=[];
  for(const {mix} of fields) {
    const t=await run(mix);
    trials.push(t);
    if(t.blocked) break;
  }
  return {...responseMatrix(trials),trials};
}
