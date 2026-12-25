// SPDX-License-Identifier: Apache-2.0
import {framedCameras} from "./hair_views.mjs";
import {newView} from "../web/observation.mjs";

// Frame the actual edit in both versions. Keep the rest visible for occlusion checks.
export function faceViews(models, names) {
  if (!Array.isArray(names) || !names.length || !names.every(n=>typeof n==="string" && n.startsWith("head__")))
    throw Error("请传入头部零件名列表。");
  const selection=new Set(names);
  const local=models.map(model=>{
    const found=new Set();
    const parts=model.parts.filter(({nodeName})=>{
      const key=nodeName?.startsWith("head__") ? nodeName : "head__"+nodeName;
      if (!selection.has(key)) return false;
      found.add(key);
      return true;
    });
    if (found.size!==selection.size) throw Error("模型缺少布线目标件，请核对名称。");
    return {parts};
  });
  const angles=[["原貌",0,0],["接触边",0,0],["左前",45,0],["右前",-45,0],
    ["左侧",90,0],["右侧",-90,0],["斜仰",35,-25],["反侧斜仰",-35,-25]];
  return framedCameras(local,angles).map((camera,i)=>{
    camera[4]*=1.3;
    const view=newView(camera,models.length);
    if (i===1) local.forEach((model,j)=>view.parts[j].selected=model.parts.map(p=>p.id));
    view.gray=i>=6;
    return view;
  });
}
