// SPDX-License-Identifier: Apache-2.0
// Local evidence only. The host handles any actual image generation.
import {isDeepStrictEqual} from "node:util";
import {link,mkdir,mkdtemp,readFile,rm} from "node:fs/promises";
import {save,read,json as encode} from "./hair_checkpoint.mjs";
import {join,resolve,sep} from "node:path";
import {pathToFileURL} from "node:url";
import {readModel,sha,withStudio} from "./studio_page.mjs";

const presets={
  shoulder:["raise",84,"leftSleeve",14,.68,-7,0,0,"抬臂时肩峰、腋下与袖山承托"],
  elbow:["wave",58,"rightElbow",0,1.9,0,0,0,"屈肘的内折与外侧肘尖"],
  hip:["squat",117,"leftHip",122,.52,6,0,0,"前伸半蹲时骨盆到近侧大腿的承托"],
  knee:["crouch",225,"leftLeg",90,1.7,1,0,0,"屈膝的膝盖、腘窝与上下腿衔接"],
  hand:["wrist",90,"leftHand",45,1.35,0,.03,.035,"伸腕的腕口、掌根和掌缘，保留所有指尖的落点与间距"],
  torso:["lift",126,"torso",74,1.54,0,0,0,"提物前屈的胸廓、腋侧、胸下缘至腰腹和骨盆的连续过渡"],
};
export const fixed=Object.keys(presets);
const check=(ok,message)=>{if(!ok) throw Error(message);};
const object=x=>x && typeof x==="object" && !Array.isArray(x);
const text=x=>typeof x==="string" && x.trim() && x.length<=500;
function keys(value,allowed) {
  check(object(value) && Object.keys(value).every(k=>allowed.includes(k)),"配置含未知字段或槽位。");
}
function shot(key,options,extra=false) {
  const [mode,frame,region,angle,zoom,tilt,x,y,focus]=extra ? [] : presets[key];
  keys(options,["frame","angle","zoom","tilt","x","y","region","mask",...(extra?["mode","focus","reason"]:[])]);
  const s={key,mode,frame,region,angle,zoom,tilt:tilt??0,x:x??0,y:y??0,focus,...options};
  if(key==="hand" && s.frame!==90) s.focus=s.focus.replace("伸腕",s.frame===60?"屈腕":"手腕");
  check(!extra || text(s.reason),"自主参照需要说明缺口。");
  check(text(s.focus) && text(s.mode) && Number.isSafeInteger(s.frame) && s.frame>=0 &&
    [s.angle,s.zoom,s.tilt,s.x,s.y].every(Number.isFinite) && s.zoom>0 && s.zoom<=12 &&
    Math.abs(s.tilt)<=90 && Math.abs(s.angle)<=360 && Math.abs(s.x)<=1 && Math.abs(s.y)<=1 &&
    typeof s.region==="string" && /^(whole|headNeck|torso|(left|right)(Arm|Sleeve|Elbow|Hand|Leg|Hip|Foot))$/.test(s.region),
    "请核对取景参数 "+key);
  if(!extra) check(s.region.replace(/^(left|right)/,"")===region.replace(/^(left|right)/,""),"固定部位只能切换左右。");
  if(s.mask!==undefined) {
    check(s.region==="torso" && Array.isArray(s.mask) && s.mask.length>=3 && s.mask.length<=64 &&
      s.mask.every(p=>Array.isArray(p) && p.length===2 && p.every(n=>Number.isInteger(n) && n>=0 && n<1024)),
      "局部遮罩仅限胸腹图，按 1024 方图给出多边形。");
    const span=i=>Math.max(...s.mask.map(p=>p[i]))-Math.min(...s.mask.map(p=>p[i]));
    check(span(0)*span(1)<=1024**2*.15,"请缩小遮罩。");
  }
  return s;
}
export function plan(config={}) {
  keys(config,["only","extraLimit","overrides","extras"]);
  const {only=fixed,extraLimit=2,overrides={},extras=[]}=config;
  check(Array.isArray(only) && new Set(only).size===only.length && only.every(k=>fixed.includes(k)),"返工槽位无效。");
  check(Number.isSafeInteger(extraLimit) && extraLimit>=0 && Array.isArray(extras) && extras.length<=extraLimit,
    "自主参照超出额度或额度无效。");
  check(only.length+extras.length,"没有待取景部位。");
  keys(overrides,only);
  return {extraLimit,shots:[...only.map(k=>shot(k,overrides[k]??{})),...extras.map((s,i)=>shot("extra"+(i+1),s,true))]};
}

function prompt(s,guide) {
  return "图一为唯一编辑底图。"+(guide?"图二为同机位、同姿态的原网格随胸骨投影。仅参考胸廓厚度、前凸与下缘，忽略截口和缺件。腹部随腰椎自然屈曲，勿照搬刚性腹部。":"")+
    (s.mask?"仅补全小块灰色遮挡，保护其前方肢体。":"")+
    "请局部修复三维动画角色蒙皮检查图中的不自然变形，重点看"+s.focus+"。保留原体型、关节角度和承重方向，允许自然挤压。"+
    "保持诊断分色、剪裁、光照、机位和正方形构图，保留前景遮挡与远侧肢体露出的小块颜色，其他区域不动。仅输出一幅无标注分色图。";
}
async function optional(path) {
  try{return await readFile(path);}catch(e){if(e.code!=="ENOENT") throw e;}
}
function png(bytes) {
  check(bytes?.length>32 && bytes.toString("hex",0,8)==="89504e470d0a1a0a" &&
    bytes.toString("ascii",12,16)==="IHDR" && bytes.toString("ascii",bytes.length-8,bytes.length-4)==="IEND",
    "请使用完整 PNG。");
  return bytes;
}

// Older captures used the wrong motion name. Keep their exact digests and
// camera locks, but supply the corrected instruction for new reservations.
export function matchesShots(shots,rows) {
  return isDeepStrictEqual(shots,rows.map(({shot})=>{
    if(shot.key==="hand" && shot.focus===presets.hand.at(-1).replace("伸腕","屈腕"))
      return {...shot,focus:shots.find(s=>s.key==="hand")?.focus};
    return shot;
  }));
}

async function workspaceArt(dir) {
  const parts=resolve(dir).split(sep);
  const index=parts.lastIndexOf(".rework");
  if(index<0 || parts[index+2]!=="scratch") return;
  const {task}=await read(join(parts.slice(0,index+2).join(sep),"task.json"));
  const source=(task.repair ?? task.origin).files["exports/avatar_preview.vrm"];
  check(task.review?.rigArt && source,"请先继续返工并核对改前 VRM。");
  return {source,extraLimit:task.review.rigArt.extraLimit};
}

export async function inspect(dir) {
  const data=await read(join(dir,"source.json"));
  const {shots,extraLimit}=plan(data.config);
  check(data.schema===1 && matchesShots(shots,data.rows),"底稿清单不匹配。");
  const id=sha(encode(data)),slots=[];
  for(const {shot:s,images,guide} of data.rows) {
    for(const type of ["native","color",...(guide?["rigid"]:[]),...(s.mask?["masked"]:[])]) {
      const bytes=await readFile(join(dir,s.key+"-"+type+".png"));
      check(sha(bytes)===images[type],"底图已变 "+s.key);
    }
    const pre=join(dir,s.key);
    const reserved=await optional(pre+".reserve.json"), image=await optional(pre+"-target.png");
    if(reserved) check(isDeepStrictEqual(JSON.parse(reserved),{id,key:s.key}),"预约与输入不匹配。");
    const receipt=await optional(pre+"-target.json");
    if(image || receipt) check(reserved && image && (!receipt ||
      isDeepStrictEqual(JSON.parse(receipt),{id,key:s.key,target:sha(image)})),"参照文件或回执不匹配。");
    if(image && !receipt)
      slots.push({key:s.key,state:"pendingReceipt",pending:sha(png(image)),target:null});
    else slots.push({key:s.key,state:image?"recorded":reserved?"reserved":"available",target:image?sha(png(image)):null});
  }
  const art=await workspaceArt(dir);
  if(art) check(data.model===art.source,"动作参照与返工改前 VRM 不符。");
  return {source:data.model,extraLimit:art?.extraLimit ?? extraLimit,id,slots,data};
}

export async function reserve(dir,key) {
  const {id,slots,data,extraLimit}=await inspect(dir);
  check(slots.some(s=>s.key===key && s.state==="available"),"槽位不存在或已用，先查 status，勿重复生图。");
  const {guide}=data.rows.find(r=>r.shot.key===key);
  const s=plan(data.config).shots.find(shot=>shot.key===key);
  if(!fixed.includes(key)) {
    const used=slots.filter(slot=>!fixed.includes(slot.key) && slot.state!=="available").length;
    check(used<extraLimit,"已达本轮自主参照上限。");
  }
  const inputs=[key+(s.mask?"-masked":"-color")+".png"];
  if(guide) inputs.push(key+"-rigid.png");
  await install(join(dir,key+".reserve.json"),encode({id,key}));
  return {key,inputs,prompt:prompt(s,guide),warning:s.region==="torso" && !guide?"缺少胸廓随动依据，须人工复核。":null};
}
// Publish complete files without overwriting a concurrent writer.
async function install(path,bytes) {
  const stage=await mkdtemp(path+".tmp-");
  try {
    const file=join(stage,"complete");
    await save(file,bytes);
    await link(file,path);
  } finally {
    await rm(stage,{recursive:true,force:true});
  }
}

export async function record(dir,key,path) {
  const {id,slots}=await inspect(dir);
  const slot=slots.find(s=>s.key===key);
  check(["reserved","pendingReceipt"].includes(slot?.state),"请先预约，已登记图不得覆盖。");
  const image=png(await readFile(path)), target=sha(image);
  check(!slots.some(s=>s!==slot && (s.target===target || s.pending===target)),"同图不能占多个槽位。");
  if(slot.pending) check(slot.pending===target,"待补回执的原图不符，请核对已保存的 PNG。");
  else await install(join(dir,key+"-target.png"),image);
  await install(join(dir,key+"-target.json"),encode({id,key,target}));
  return {key,target};
}

async function capture(model,output,config,source) {
  const old=source && await inspect(source);
  const shots=old ? old.data.rows.map(r=>r.shot) : plan(config).shots;
  const bytes=await readModel(model), hash=sha(bytes);
  if(old) check(isDeepStrictEqual(old.data.config,config),"取景配置已变化。");
  await mkdir(output);
  return withStudio(async(page,banks,offline)=>{
    await page.evaluate(async()=>{window.art=await import("/rig_art.js");window.blocks=[];});
    await offline();
    for(let i=0;i<bytes.length;i+=2**20)
      await page.evaluate(b=>window.blocks.push(Uint8Array.from(atob(b),c=>c.charCodeAt(0))),bytes.subarray(i,i+2**20).toString("base64"));
    const loaded=await page.evaluate(async()=>{
      const url=URL.createObjectURL(new Blob(window.blocks));
      window.blocks=[];
      window.session=await window.art.createSession(url);
      URL.revokeObjectURL(url);
      return window.session.sha;
    });
    check(loaded===hash,"模型摘要不符。");
    if(old) check(isDeepStrictEqual(banks,old.data.banks),"动作库已更换，不能沿用原机位。");
    const rows=[];
    for(const [i,s] of shots.entries()) {
      const locked=old?.data.rows[i].lock;
      const {lock,guide,images}=await page.evaluate(([shot,cam])=>window.session.render(shot,cam),[s,locked]);
      if(old) {
        check(isDeepStrictEqual(locked,lock),"机位变化。");
        const load=async type=>(await readFile(join(source,s.key+"-"+type+".png"))).toString("base64");
        const goal=old.slots[i].target;
        const cols=[["修前",await load("color")],[goal?"生成参照":"缺参照",goal?await load("target"):null],
          ["当前",images.color],["修前原材质",await load("native")],["当前原材质",images.native]];
        images.compare=await page.evaluate(c=>window.art.board(c),cols);
      }
      const hashes={};
      for(const [type,b64] of Object.entries(images)) {
        const image=png(Buffer.from(b64,"base64"));
        await save(join(output,s.key+"-"+type+".png"),image);
        hashes[type]=sha(image);
      }
      rows.push({shot:s,lock,guide:old?old.data.rows[i].guide:guide,images:hashes,
        target:old?.slots[i].target});
    }
    if(old) check(isDeepStrictEqual(old,await inspect(source)),"取景期间底图或参照有变化。");
    const result={schema:1,model:hash,banks,config,rows,source:old?.source,sourceId:old?.id};
    const path=join(output,old?"comparison.json":"source.json");
    await save(path,encode(result));
    return {path,model:hash,missing:rows.filter(r=>old && !r.target).map(r=>r.shot.key),
      missingGuide:rows.filter(r=>r.shot.region==="torso"&&!r.guide).map(r=>r.shot.key)};
  },process.env.ACC_RIG_MODULES);
}

async function main([command,a,b,c,...rest]) {
  if(!rest.length && a) {
    if(command==="prepare" && b) return capture(a,b,c?await read(c):{});
    if(command==="compare" && b && c) return capture(b,c,(await read(join(a,"source.json"))).config,a);
    if(command==="reserve" && b && !c) return reserve(a,b);
    if(command==="record" && b && c) return record(a,b,c);
    if(command==="status" && !b) {
      const {data,...status}=await inspect(a);
      return status;
    }
  }
  throw Error("用法见 docs/rig-art.md，prepare / reserve / record / status / compare。");
}
if(process.argv[1] && import.meta.url===pathToFileURL(process.argv[1]).href)
  main(process.argv.slice(2)).then(r=>console.log(encode(r))).catch(e=>{console.error(e.message);process.exitCode=1;});
