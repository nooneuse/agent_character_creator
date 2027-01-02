// SPDX-License-Identifier: Apache-2.0
// Keep source sheets and generated targets out of the blind image list.
import {isDeepStrictEqual as equal} from "node:util";
import {join} from "node:path";
import {readFile} from "node:fs/promises";
import {fixed,matchesShots,plan} from "./rig_art.mjs";
import {sha} from "./studio_page.mjs";
import {json} from "./hair_checkpoint.mjs";

const text=x=>typeof x==="string" && x.trim() && x.length<=2000;
function requireThat(value) {
  if(!value) throw Error("请按 docs/rig-art.md 核对 rigComparison 的角色、额度、同帧证据和逐图判断。");
}

export async function rigEvidence(ctx,previews,input,file) {
  requireThat(Array.isArray(input) && input.length===previews.length);
  const art=ctx.rigArt ?? ctx.plan.rigArt;
  const gaps=[], rows=[], proof=new Map();
  let sourceId,targets;
  async function pin(path,expected) {
    requireThat(text(path) && !path.includes("agent-reviews/"));
    if(!proof.has(path)) proof.set(path,await file(ctx.output,path));
    requireThat(proof.get(path).sha===expected);
  }
  async function manifest(folder,name) {
    requireThat(text(folder) && !folder.includes("agent-reviews/"));
    const path=folder+"/"+name+".json";
    const info=await file(ctx.output,path);
    const bytes=await readFile(join(ctx.output,path));
    requireThat(info.sha===sha(bytes));
    proof.set(path,info);
    return JSON.parse(bytes);
  }
  for(const asset of previews) {
    const row=input.find(x=>x?.role===asset.role);
    requireThat(row);
    const gap=reason=>gaps.push(asset.role+" · "+reason);
    if(text(row.unavailable)) {
      gap(row.unavailable);
      rows.push({role:asset.role,unavailable:row.unavailable});
      continue;
    }
    if(ctx.plan.workspace && text(row.notApplicable)) {
      rows.push({role:asset.role,notApplicable:row.notApplicable});
      continue;
    }
    const src=await manifest(row.source,"source"), out=await manifest(row.comparison,"comparison");
    const id=sha(json(src));
    sourceId??=id;
    const goals=out.rows.map(r=>r.target);
    targets??=goals;
    requireThat(equal(targets,goals) && new Set(goals.filter(Boolean)).size===goals.filter(Boolean).length);
    requireThat(id===sourceId && src.schema===1 && out.schema===1 && out.sourceId===id &&
      out.source===src.model && out.model===asset.sha && equal(src.banks,out.banks) && equal(src.config,out.config));
    if(ctx.plan.workspace) requireThat(text(art.source) && src.model===art.source);
    const {shots}=plan(src.config);
    requireThat(matchesShots(shots,src.rows) &&
      equal(out.rows.map(r=>r.shot),src.rows.map(r=>r.shot)));
    if(!ctx.plan.workspace) requireThat(fixed.every(key=>shots.some(s=>s.key===key)));
    const checks={};
    let used=0;
    for(const [i,{key,mask,region}] of shots.entries()) {
      const before=src.rows[i], after=out.rows[i];
      requireThat(before.lock?.world?.length===16 && before.lock?.projection?.length===16 &&
        equal(before.lock,after.lock) && equal(before.guide,after.guide));
      const prefix=row.source+"/"+key;
      for(const type of ["color","native",...(before.guide?["rigid"]:[]),...(mask?["masked"]:[])])
        await pin(prefix+"-"+type+".png",before.images[type]);
      for(const type of ["color","native","compare"])
        await pin(row.comparison+"/"+key+"-"+type+".png",after.images[type]);
      if(!fixed.includes(key)) {
        const reservation=prefix+".reserve.json";
        try {
          await pin(reservation,sha(json({id,key})));
          used++;
        } catch(error) {
          if(error.code!=="ENOENT" || after.target) throw error;
        }
      }
      if(after.target) {
        await pin(prefix+"-target.png",after.target);
        await pin(prefix+"-target.json",sha(json({id,key,target:after.target})));
        await pin(prefix+".reserve.json",sha(json({id,key})));
      } else gap(key+" 缺少生成参照");
      if(region==="torso" && !before.guide) gap(key+" 缺少随动依据");
      const detail=row.checks?.[key];
      requireThat(text(detail?.check) && ["match","different","unverified"].includes(detail.result) &&
        (after.target || detail.result==="unverified"));
      if(detail.result==="unverified" && after.target) gap(key+" 未验证");
      checks[key]={result:detail.result,check:detail.check};
    }
    requireThat(used<=art.extraLimit);
    rows.push({role:asset.role,source:row.source,comparison:row.comparison,checks});
  }
  return {rows,proof:[...proof.values()],gaps};
}
