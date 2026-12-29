// SPDX-License-Identifier: Apache-2.0
import { changedParts, weights } from "./motion_delta.js";

export function bindOnEdge(tracker,part,{edge,t}) {
  return tracker.bindPoint(part,edge[0]).lerp(tracker.bindPoint(part,edge[1]),t);
}

// A local glTF index is never a correspondence. Reuse the motion comparison
// checks for unique nodes, primitive order, every vertex, face and bind space.
export function surfacePairs(trackers) {
  const {matches,missing}=changedParts(...trackers.map(t=>t.parts));
  const byId=[matches,new Map()];
  const parts=[];
  for(const match of matches.values()) {
    const [a,b]=match.parts;
    byId[1].set(b.id,match);
    parts.push({name:a.name,primitive:a.primitive,ids:[a.id,b.id],edited:match.changed.size});
  }

  function edgeAt(source,{part,edge,t}) {
    const match=byId[source].get(part);
    if(!match) return null;
    return {part:match.parts[1-source].id,edge,t};
  }
  function influence(source,p) {
    const match=byId[source].get(p.part);
    if(!match) return null;
    return {edited:p.edge.filter(i=>match.changed.has(i)),
      weights:match.parts.map(part=>{
        const total=new Map();
        p.edge.forEach((vertex,i)=>{
          for(const [bone,w] of weights(part,vertex))
            total.set(bone.name,(total.get(bone.name)||0)+w*(i?p.t:1-p.t));
        });
        return [...total].filter(([,w])=>w>0).sort((a,b)=>b[1]-a[1]);
      })};
  }
  function location(a,b) {
    const match=byId[0].get(a.part);
    if(!match || !byId[1].has(b.part)) return {kind:"unmatched"};
    if(match!==byId[1].get(b.part)) return {kind:"part"};
    // Measure both points on ONE undeformed mesh. A changed skeleton or
    // different T pose must not masquerade as a shift of the silhouette.
    const bind=p=>bindOnEdge(trackers[0],match.parts[0],p);
    const bindMm=bind(a).distanceTo(bind(b))*1000;
    const common=a.edge.filter(i=>b.edge.includes(i)).length;
    return {kind:common===2?"edge":common===1?"adjacent":"different",bindMm};
  }
  return {edgeAt,influence,location,parts,missing};
}

// Probe the OTHER rig's chord in the current shot too. Keep the two flank
// points: support can disappear just before the visible turn. Never fall
// back to a nearest vertex when a retopology or a changed patch loses it.
export function followChord(points,match,sample) {
  return points.map(p=>{
    const edge=match(p);
    if(!edge) return {missing:"topology"};
    const q=sample(edge);
    if(!q) return {missing:"patch"};
    return q;
  });
}
