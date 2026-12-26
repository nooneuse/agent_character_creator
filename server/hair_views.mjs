// SPDX-License-Identifier: Apache-2.0
import {axes} from "../web/observe_mesh.mjs";
import {newView} from "../web/observation.mjs";

// Include both versions. A high bun or a lateral strand can otherwise fall
// outside an oblique view sized only by height or by the first model.
export function hairViews(models) {
  const angles = [
    ["整头",0,0], ["正面分色",0,0], ["左前",45,0], ["右前",-45,0],
    ["左侧",90,0], ["右侧",-90,0], ["后脑",180,0], ["头顶",180,70], ["仰视",0,-60],
  ];
  return framedCameras(models, angles).map((camera,index)=>{
    const view=newView(camera,models.length);
    view.gray=index===0;
    if (index===1) models.forEach((m,i)=>view.parts[i].selected=m.parts.map(p=>p.id));
    return view;
  });
}

// Use identical framing for observation and reduction, including body parts.
export function framedCameras(models, angles) {
  const min=[Infinity,Infinity,Infinity], max=min.map(n=>-n);
  for (const model of models) for (const {points} of model.parts) {
    for (let j=0; j<points.length; j++) {
      min[j%3]=Math.min(min[j%3],points[j]);
      max[j%3]=Math.max(max[j%3],points[j]);
    }
  }
  const center=min.map((lo,i)=>(lo+max[i])/2);
  return angles.map(([title,yaw,pitch])=>{
    const camera=[title,...center,1,yaw,pitch];
    const span=axis=>axis.reduce((s,n,i)=>s+Math.abs(n)*(max[i]-min[i]),0);
    const [right,down]=axes(camera);
    camera[4]=Math.max(.00001,span(right)*1.08,span(down)*1.08);
    return camera;
  });
}

// Keep the same local frame for each layer and every angle of a junction.
// A world-space override allows a root close-up even on a single long mesh.
export function structureViews(parts,focus,angles) {
  const box=focus??framedCameras([{parts}],[["局部",0,0]])[0].slice(1,5);
  if (!focus) {
    const depth=framedCameras([{parts}],[["侧面",90,0]])[0][4];
    box[3]=Math.max(depth,box[3])*Math.sqrt(3);
  }
  return angles.map(([yaw,pitch],i)=>["局部 "+(i+1),...box,yaw,pitch]);
}
