// SPDX-License-Identifier: Apache-2.0
import { Vector2 } from "three";
import { paint, swatch } from "./observe_render.mjs";
import { lightingSnapshot } from "./preview_lighting.js";
import { scenarios } from "./skirt_motion.js";
import { signals } from "./profile_metrics.js";
import { focusIssue, labels, outcomes, reasonOrder } from "./joint_checks.js";
import { posedSurfaces, visibleSurface } from "./joint_view.js";

const ink="#edf4ff", sub="#c2d6ed", mint="#67e8ce", amber="#ffd092";
const contacts={apart:"未见近接",near:"接近",touching:"接触",crossing:"相交"};
const status={visible:"可见",unknown:"归属待查",blocked:"被挡",outside:"画外"};
const top=116, stride=438;
const caption=(ctx,x,y,s,color=ink,pt=19,width=354,bold=false)=>{
  ctx.font=(bold?"600 ":"")+pt+"px system-ui, sans-serif";
  ctx.fillStyle=color;
  ctx.fillText(s,x,y,width);
};
function surfaceDepth(ctx,screen,x,y,span,point) {
  const {n,depth,mmPerPixel}=screen;
  const image=ctx.createImageData(n,n);
  for(let i=0;i<depth.length;i++) {
    if(!Number.isFinite(depth[i])) {
      image.data.set([27,31,48,255],i*4);
      continue;
    }
    const t=Math.max(0,Math.min(1,.5+depth[i]*mmPerPixel/(2*span)));
    const j=4*i;
    image.data[j]=52+164*t*t;
    image.data[j+1]=69+184*t;
    image.data[j+2]=126+113*t;
    image.data[j+3]=255;
  }
  ctx.putImageData(image,x,y);
  // The dot is a measured surface sample, never a proposed contour.
  if(point?.status!=="visible") return;
  ctx.save();
  ctx.beginPath(); ctx.rect(x,y,n,n); ctx.clip();
  ctx.beginPath();
  ctx.arc(x+point.pixel[0]+.5,y+point.pixel[1]+.5,6,0,2*Math.PI);
  ctx.fillStyle="#ff8757"; ctx.fill();
  ctx.lineWidth=3; ctx.strokeStyle="#131e32"; ctx.stroke();
  ctx.restore();
}

function sections(ctx,c,reference,x) {
  const {cuts,ratios,contact,seam,strain,scaleMm}=c;
  caption(ctx,x,top+31,"随骨截面  /  面积比",ink,21,300,true);
  caption(ctx,x,top+63,"实线为当前，虚线为平举参考",sub,18);
  const extent=Math.max(.15,...cuts.concat(reference.cuts).flatMap(s=>s.line?.flat().map(Math.abs)||[]));
  for(const [i,cut] of cuts.entries()) {
    const y=top+141+127*i;
    ctx.fillStyle="#101b2c";
    ctx.fillRect(x,y-56,112,112);
    for(const [line,color,dash] of [[reference.cuts[i].line,sub,[4,4]],[cut.line,mint,[]]]) {
      if(!line) continue;
      ctx.beginPath();
      for(const [u,v] of line) ctx.lineTo(x+56+50*u/extent,y-50*v/extent);
      ctx.closePath();
      ctx.setLineDash(dash); ctx.strokeStyle=color; ctx.lineWidth=2; ctx.stroke();
    }
    ctx.setLineDash([]);
    caption(ctx,x+132,y-14,"距关节 "+(cut.station*scaleMm).toFixed(1)+" mm",sub,17,173);
    caption(ctx,x+132,y+25,ratios[i]==null?"截面待核":(ratios[i]*100).toFixed(1)+" %",
      ratios[i]==null?amber:mint,24,173,true);
  }
  const y=top+490;
  caption(ctx,x,y,"邻近两侧表面",ink,21,305,true);
  caption(ctx,x,y+38,contact?contacts[contact.state]+(contact.distanceMm==null?"  ·  搜索范围外":
    "  ·  最近 "+contact.distanceMm.toFixed(2)+" mm"):"表面未测",sub,18,298);
  caption(ctx,x,y+71,"相交面对 "+(contact?.crossings??"—")+"   相向近邻 "+(contact?.opposed??"—"),sub,18,300);
  caption(ctx,x,y+110,"同位候选最大间距  "+(seam?seam.gapMm.toFixed(2)+" mm":"未测"),sub,18,298);
  caption(ctx,x,y+145,"局部边最长拉伸比  "+(strain.worst?strain.worst.ratio.toFixed(2)+" ×":"未测"),sub,18,298);
  caption(ctx,x,y+200,"复查提示",ink,21,298,true);
  const reasons=[...reasonOrder,"remote"].filter(key=>c.flags.includes(key));
  for(const [i,key] of reasons.slice(0,3).entries())
    caption(ctx,x,y+237+i*32,labels[key],i?sub:mint,18,299);
}

export function sheetView(canvas,event) {
  const box=canvas.getBoundingClientRect();
  const x=(event.clientX-box.left)*canvas.width/box.width;
  const y=(event.clientY-box.top)*canvas.height/box.height-top;
  if(x>=16 && x<1200 && y>=0 && y<stride*2) return Math.floor(y/stride);
}

// Reuse the analysed take. Verify the depth mask when repainting. Never
// borrow a saved view from a different model or a different pose.
export function drawJointSheet(sim,renderer,{report,take},index,selected) {
  const c=report.cases[index];
  if(!c?.views.length || sim.sha256!==report.sha || take.report.action!==report.mode)
    throw Error("缺少同版关节机位。");
  const canvas=document.createElement("canvas"), ctx=canvas.getContext("2d");
  canvas.width=1552; canvas.height=1000;
  ctx.fillStyle="#101d2f"; ctx.fillRect(0,0,canvas.width,canvas.height);
  const light=lightingSnapshot();
  const {mode,sha}=report, {label,frame,outcome,priority,scaleMm}=c;
  const title=[label,scenarios[mode][0],"F"+frame,priority,c.phase!==mode?c.phase:null].filter(Boolean).join("   ·   ");
  caption(ctx,18,40,title,ink,28,800,true);
  caption(ctx,855,38,outcomes[outcome],outcome==="urgent"?amber:mint,22,225,true);
  caption(ctx,1120,38,"SHA "+sha.slice(0,12)+"   /   物理关   /   "+report.fps+" fps",sub,18,415);
  const span=.55*scaleMm;
  caption(ctx,18,91,"原材质  /  正交机位",sub,20);
  caption(ctx,416,91,"可见分件  /  灰色为选区外",sub,20);
  caption(ctx,814,91,"相对关节深度  /  浅色近  ±"+span.toFixed(0)+" mm",sub,20,380);
  const original=renderer.getSize(new Vector2()), ratio=renderer.getPixelRatio();
  const tile=document.createElement("canvas");
  const focus=focusIssue(c.issues);
  sim.restore(take.frames[0][frame]);
  const parts=posedSurfaces(sim.tracker);
  const chosen=c.parts.map(p=>p.id);
  try {
    for(const [i,v] of c.views.entries()) {
      const {shot,n,framing,readings}=v, y=top+i*stride;
      renderer.setDrawingBufferSize(n,n,1);
      sim.draw(ctx,take,frame,0,16,y,n,{...shot,surface:"studio"},renderer);
      if(renderer.getContext().isContextLost()) throw Error("渲染中断，请重新载入预览。");
      const screen=visibleSurface(parts,framing,n,false);
      if(JSON.stringify(screen.runs(new Set(chosen)))!==JSON.stringify(v.runs))
        throw Error("回读可见轮廓不符，请重新取景。");
      tile.width=tile.height=n;
      paint(tile,screen,{parts},chosen,false,n);
      ctx.drawImage(tile,414,y);
      const probe=selected?.view===i?selected:null;
      const metric=probe?.metric || focus?.metric || (readings.drop?"drop":"fold");
      const reading=readings[metric], middle=reading?.points.length===3?1:0;
      const lossPoint=c.issues.find(q=>q.metric===metric && q.angle===shot.angle)?.lossPoint;
      const point=reading?.points[probe?.index??lossPoint??middle];
      surfaceDepth(ctx,screen,812,y,span,point?.visibility);
      caption(ctx,18,y+n+32,shot.angle+"°   ·   "+signals[metric].name+"   "+
        (reading?(reading.value*scaleMm).toFixed(2)+" mm":"缺测"),ink,20,375,true);
      const part=parts.findIndex(p=>p.id===point?.part);
      if(part!==-1) {
        ctx.fillStyle=swatch(part); ctx.fillRect(416,y+n+17,15,15);
        caption(ctx,440,y+n+32,point.part+"  "+parts[part].name,sub,18,350);
      }
      let note=point?status[point.visibility.status]:"未定位";
      if(lossPoint!=null && (!probe || probe.index===lossPoint)) {
        const change=point.reference.radiusMm-point.trace[1].radiusMm;
        const where=metric==="drop"?"近端":lossPoint===middle?"折点":"折点旁";
        note="橙点  ·  "+where+"相对平举内收 "+change.toFixed(2)+" mm";
      } else if(point?.visibility.status==="visible") note+="  ·  橙点为实测位置";
      else if(point?.visibility.status==="blocked") note+="  ·  前方分件 "+point.visibility.owner;
      caption(ctx,814,y+n+32,note,sub,18,373);
    }
  } finally {
    renderer.setDrawingBufferSize(original.x,original.y,ratio);
  }
  ctx.fillStyle="#1d3149"; ctx.fillRect(1213,top,323,861);
  sections(ctx,c,report.references[c.side+":"+c.zone],1226);
  return {canvas,light};
}
