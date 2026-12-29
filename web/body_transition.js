// SPDX-License-Identifier: Apache-2.0
// Revisit every edge of the local transition at a suspect frame. One
// immobile vertex surrounded by corrected neighbours can pull a spike
// between otherwise healthy cuts. Compare the SAME edge, not two maxima.
export function pulledEdge(rest, before, after, height, moveA, moveB) {
  // A previously compressed fold is expected to widen. Look specifically
  // for isolated anchors on formerly neutral edges. Scale by the trunk.
  return Math.min(moveA,moveB)<.001*height && Math.max(moveA,moveB)>.015*height &&
    rest>0 && before>=.75*rest && before<=1.25*rest &&
    after>1.5*rest && after-before>Math.max(.01*height,.5*rest);
}

export function transition(surface,region) {
  const zones=[region];
  if (region==="chest") zones.push("abdomen");
  if (region.endsWith("Elbow")) {
    const side=region.slice(0,-5);
    zones.push(side+"UpperArm",side+"Forearm");
  }
  const edges=[...new Set(zones.flatMap(k=>surface.zones[k]?.edges || []))];
  if (!edges.length) return;
  const vertices=[...new Set(edges.flatMap(e=>[e.a,e.b]))];
  const index=new Map(vertices.map((p,i)=>[p,i]));
  const links=edges.map(e=>[index.get(e.a),index.get(e.b)]);
  function read(model,pair) {
    return vertices.map(p=>{
      const part=pair?pair.matches.get(p.part.id).parts[1]:p.part;
      return model.sim.tracker.position({part,vertex:p.i});
    });
  }
  function compare(before,after) {
    let count=0,worst;
    const {height}=surface.frame;
    const moves=before.map((p,i)=>p.distanceTo(after[i]));
    for (const [i,{a,b,length}] of edges.entries()) {
      const [l,r]=links[i], was=before[l].distanceTo(before[r]), now=after[l].distanceTo(after[r]);
      if (!Number.isFinite(was+now+moves[l]+moves[r])) return {missing:"局部边长无效"};
      if (!pulledEdge(length,was,now,height,moves[l],moves[r])) continue;
      count++;
      const gainMm=(now-was)*1000;
      if (!worst || gainMm>worst.gainMm)
        worst={part:a.part.id,edge:[a.i,b.i],regions:[a.region,b.region],
          movementMm:[moves[l]*1000,moves[r]*1000],restMm:length*1000,beforeMm:was*1000,afterMm:now*1000,gainMm};
    }
    return {edges:edges.length,count,worst};
  }
  return {read,compare};
}
