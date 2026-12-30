// SPDX-License-Identifier: Apache-2.0
import { casesFor, landmarks } from "./joint_checks.js";
import { scenarios } from "./skirt_motion.js";

const sides=["left","right"];
const areas=new Map([
  ["髋","hip"],["髋部","hip"],["前髋","hip"],["腿根","hip"],["大腿根","hip"],["胯","hip"],["胯部","hip"],
  ["膝","knee"],["膝盖","knee"],["膝窝","knee"],["膝部","knee"],
  ["肩","shoulder"],["肩膀","shoulder"],["肩峰","shoulder"],["肩袖","shoulder"],["腋","shoulder"],
  ["肩部","shoulder"],["肩腋","shoulder"],["腋下","shoulder"],["肘","elbow"],["肘部","elbow"],["肘窝","elbow"],["胳膊肘","elbow"],
]);
const regions={Hip:"hip",Leg:"knee",Sleeve:"shoulder",Elbow:"elbow"};

// Prefer a scoped anatomical label. A camera can show more than its name
// suggests. Never parse the free-form observation or infer a positive rating.
function locate({area,shot}) {
  if(!area?.trim()) return;
  const [,prefix,label]=/^(?:(左右|双|左|右)侧?)?(.+)$/u.exec(area.trim());
  const zone=areas.get(label.replace(/(上缘|下缘|内侧|外侧)$/u,"").replace(/关节$/u,""));
  const side=prefix==="左"?"left":prefix==="右"?"right":null;
  const [,cameraSide,region]=/^(left|right)(.+)$/.exec(shot.region)||[];
  const cameraZone=Object.hasOwn(regions,region)?regions[region]:null;
  if(zone) {
    if((cameraZone && zone!==cameraZone) || (side && cameraSide && side!==cameraSide))
      return {skip:"部位与机位冲突，待核对"};
    return {zone,sides:side?[side]:sides};
  }
  // Do not let an unrecognised anatomical label or explicit laterality
  // silently turn into a different (possibly P00) joint via the camera.
  if(prefix || /[左右双髋胯膝肩腋肘腕踝手脚足]|腿根/u.test(area)) return;
  if(cameraZone) return {zone:cameraZone,sides:[cameraSide],byCamera:true};
}

// Reuse the pose library's eligibility checks and version guard. Keep
// notes, local paths and suggested edits out of measurements and exports.
export function poseInputs(data,revision) {
  if(data.revision!==revision || !Array.isArray(data.entries)) throw Error("姿态参照版本不匹配，请刷新。");
  return data.entries.filter(r=>!r.archived).map(({id,area,priority,kind,source,shot,motion_stale,
    blocked,sha,against,verification,needs_verification,reference})=>({id,area,priority,kind,source,shot,
    motion_stale,blocked,sha,against,verification,needs_verification,reference}));
}

export function checkPoses(before,after) {
  if(JSON.stringify(before)!==JSON.stringify(after)) throw Error("复查期间姿态记录变化，请重新取景。");
}

export function referenceFrames(entries,scope) {
  const frames=[], records=[];
  for(const row of entries) {
    if(row.archived) continue;
    const {id,area,priority,kind,source,shot,motion_stale,blocked,sha,against,verification}=row;
    const record={id,area,priority,kind,source,shot,sha,against,verification,
      reference:blocked || motion_stale || row.needs_verification?null:row.reference,blocked,
      needs_verification:row.needs_verification};
    records.push(record);
    if(!shot || motion_stale) {
      record.skip=motion_stale?"动作库变化，需重新定位":"待定位";
      continue;
    }
    const {mode,start,end,frame}=shot;
    if(scope && mode!==scope) { record.skip="本次未选该动作"; continue; }
    if(!Object.hasOwn(scenarios,mode) || ![start,frame,end].every(Number.isInteger) ||
        start<0 || start>frame || frame>end || end>scenarios[mode][1]) {
      record.skip="无法复现动作或帧段";
      continue;
    }
    const target=locate(row);
    if(!target || target.skip) { record.skip=target?.skip||"部位待核对"; continue; }
    record.target=target;
    // The stored shot (including physics) remains available separately.
    // The paired measurement always runs on both rigs with physics off.
    for(const side of target.sides) for(let f=start;f<=end;f++)
      frames.push({mode,side,zone:target.zone,frame:f,priority,entry:id,source:"history"});
  }
  return {frames,records};
}

export function pairPlan(plans,scans,{entries=[],manual=[],mode}={}) {
  if(plans.length!==2 || plans[0].fps!==plans[1].fps) throw Error("需两份同帧率的姿态图册。");
  if(mode && !Object.hasOwn(scenarios,mode)) throw Error("请核对复查动作。");
  if(mode && manual.some(m=>m.mode!==mode)) throw Error("补查帧和所选动作不一致。");
  const {records,frames}=referenceFrames(entries,mode);
  const extra=[...frames,...manual], poses=plans.map(landmarks);
  const modes=mode?[mode]:[...new Set([...Object.keys(scans),...poses.flat().concat(extra).map(t=>t.mode)])];
  return {modes,poses,extra,records};
}

const keyOf=c=>[c.side,c.zone,c.frame].join("/");
const priorities=["P00","P0","P1","P2"];

// Select independently, then expand BOTH jobs to the union. A probe or
// supplemental zone must not change which peaks a standalone scan selected.
export function pairJobs(reports,{poses,extra},peakZones) {
  const [{mode,fps},other]=reports;
  if(mode!==other.mode || fps!==other.fps || reports.some(r=>r.physics!==false))
    throw Error("两稿动作、帧率或物理状态不一致。");
  const selected=reports.map((r,i)=>{
    // A standalone review scans landmark zones too, e.g. hips in pickup
    // and knees in run. Supplemental probes must not expand that scope.
    const zones=new Set([...peakZones,...poses[i].filter(c=>c.mode===mode).map(c=>c.zone)]);
    return casesFor({...r,tracks:r.tracks.filter(t=>zones.has(t.zone))},poses[i],true);
  });
  const maps=selected.map(list=>new Map(list.map(job=>[keyOf(job),job])));
  const union=new Map();
  for(const c of [...selected.flat(),...extra.filter(x=>x.mode===mode)]) {
    const key=keyOf(c);
    if(!union.has(key)) {
      const {side,zone,frame}=c;
      union.set(key,{side,zone,frame,selected:maps.map(m=>m.has(key)),priority:"",entries:[],manual:false});
    }
    const job=union.get(key);
    if(c.entry) job.entries.push(c.entry);
    if(c.source==="manual") job.manual=true;
    job.priority=priorities.find(p=>p===job.priority || p===c.priority)||"";
  }
  const rows=[...union.values()].sort((a,b)=>a.frame-b.frame || a.zone.localeCompare(b.zone) || a.side.localeCompare(b.side));
  const jobs=reports.map((report,i)=>{
    // Keep per-rig phase and event provenance, even when only the other
    // rig selected this frame. Historical priority is orthogonal to phase.
    const phase=casesFor(report,rows.map(({side,zone,frame})=>({side,zone,frame,mode,source:"supplement"})),false);
    return rows.map((c,j)=>{
      const job=maps[i].get(keyOf(c))||phase[j];
      c.priority=priorities.find(p=>p===job.priority || p===c.priority)||"";
      return c.manual ? {...job,manual:true} : job;
    });
  });
  return {rows,jobs};
}
