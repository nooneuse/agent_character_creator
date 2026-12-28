// SPDX-License-Identifier: Apache-2.0
// Offline first-look packet. The maker retains the key outside the image directory.
import {readFile, writeFile, mkdir} from "node:fs/promises";
import {createHash, randomInt} from "node:crypto";
import {isDeepStrictEqual} from "node:util";
import {join} from "node:path";
import {pathToFileURL} from "node:url";
import {loadModel} from "../web/observe_mesh.mjs";
import {framedCameras} from "./hair_views.mjs";
import {sheet} from "./avatar_views.mjs";

const path="exports/avatar_preview.vrm";

async function read(dir) {
  const {task}=JSON.parse(await readFile(join(dir,"task.json")));
  const data=await readFile(join(dir,"files",path));
  const digest=createHash("sha256").update(data).digest("hex");
  if (task.status!=="open" || digest!==task.avatar?.files[path]) throw Error("候选已关闭或预览发生变化");
  return {model:loadModel(data), trial:task.avatar, digest};
}

export function checkPair(a,b) {
  const settings=t=>[t.plan.source,t.plan.brief.locked??[],t.plan.brief.editable??null,t.plan.brief.morphs??[],t.plan.pins];
  if (!a.met || !b.met || a.actual!==b.actual || !isDeepStrictEqual(settings(a),settings(b)))
    throw Error("请使用母版、保护范围和实际面数一致的达标候选");
}

async function packet(left,right,out) {
  const entries=await Promise.all([read(left),read(right)]);
  checkPair(...entries.map(e=>e.trial));
  const models=entries.map(e=>e.model);
  const views=framedCameras(models,[["front",0,0],["back",180,0],["holdout",32,12],["holdout",-65,-8]]);
  const close=views[0].slice();
  close[0]="upper";
  close[2]+=close[4]*.29;
  close[4]*=.46;
  views.push(close);
  const order=views.map(c=>({camera:c,ids:randomInt(2)?[1,0]:[0,1]}));
  const control=randomInt(2);
  order.splice(randomInt(order.length+1),0,{camera:views[randomInt(views.length)],ids:[control,control]});
  await mkdir(out);
  await mkdir(join(out,"images"));
  for (const [i,{camera,ids}] of order.entries()) {
    await writeFile(join(out,"images",String(i+1)+".png"),sheet(ids.map(k=>({camera,model:models[k]}))));
  }
  const key={inputs:entries.map(e=>e.digest),triangles:entries[0].trial.actual,order};
  await writeFile(join(out,"key.json"),JSON.stringify(key,null,2));
}

if (process.argv[1] && import.meta.url===pathToFileURL(process.argv[1]).href)
  await packet(...process.argv.slice(2));
