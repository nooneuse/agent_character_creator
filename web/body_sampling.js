// SPDX-License-Identifier: Apache-2.0
// A change of dominant bone can change which edges get sampled on an
// otherwise identical mesh. Test the union in both directions, using
// each rig's own neutral endpoints. Never transfer world coordinates.
export function matchSamples(a,b,pair) {
  if (pair.missing.length) return;
  const surfaces=[a,b], maps=[pair.matches,pair.reverse];
  const lookup=surfaces.map(s=>new Map(s.parts.map(p=>[p.id,p.refs])));
  const batches=[];
  for (const region of Object.keys(a.zones)) {
    for (const kind of ["test","pairs"]) {
      const lists=surfaces.map(s=>s.zones[region][kind]);
      const keys=new Set(), rows=[];
      for (const [j,list] of lists.entries()) {
        for (const edge of list) {
          function mapPoint(p) {
            const match=maps[j].get(p.part.id);
            const refs=match && lookup[1-j].get(match.parts[1-j].id);
            return refs?.[p.i];
          }
          const x=mapPoint(edge.a), y=mapPoint(edge.b);
          const length=x && y ? x.rest.distanceTo(y.rest) : NaN;
          if (!Number.isFinite(length) || kind==="test" && !length) {
            pair.missing.push(region+" · 采样边无法配对");
            return;
          }
          const other={a:x,b:y,length}, row=j?[other,edge]:[edge,other];
          const key=[row[0].a,row[0].b].map(p=>p.part.id+"/"+p.i).sort().join("-");
          if (keys.has(key)) continue;
          rows.push(row);
          keys.add(key);
        }
      }
      batches.push({region,kind,rows});
    }
  }
  for (const {region,kind,rows} of batches) {
    for (const [j,s] of surfaces.entries()) {
      const count=kind==="test"?"pairedEdges":"pairedSeams";
      s.meta.coverage[region][count]=rows.length;
      const edges=rows.map(r=>r[j]);
      s.zones[region][kind]=edges;
      for (const {a,b} of edges) {s.track(a);s.track(b);}
    }
  }
}
