// SPDX-License-Identifier: Apache-2.0
// Local to the humanoid anchor. Offsets in mm, intrinsic XYZ in degrees, uniform scale in %.
export const neutral = [0,0,0,0,0,0,100];

export function validatePose(p) {
  if (!Array.isArray(p) || p.length!==7 || !p.every(Number.isFinite) ||
      p.slice(0,3).some(x=>Math.abs(x)>3000) || p.slice(3,6).some(x=>Math.abs(x)>360) ||
      p[6]<5 || p[6]>500) throw new Error("位移限 ±3000 mm，旋转限 ±360°，缩放限 5% 到 500%。");
  return p;
}

export function placement(pivot,pose) {
  const [x,y,z,a,b,c,s] = validatePose(pose);
  const [u,v,w] = [a,b,c].map(n=>n*Math.PI/360);
  const [i,j,k] = [u,v,w].map(Math.sin), [l,m,n] = [u,v,w].map(Math.cos);
  const rotation = [i*m*n+l*j*k, l*j*n-i*m*k, l*m*k+i*j*n, l*m*n-i*j*k];
  // T(offset) T(pivot) R S T(-pivot) keeps the attachment root fixed during rotation.
  const [qx,qy,qz,qw] = rotation;
  const cross = ([X,Y,Z]) => [qy*Z-qz*Y,qz*X-qx*Z,qx*Y-qy*X];
  const t = cross(pivot), r = cross(t);
  const translation = [x,y,z].map((d,h)=>d/1000+pivot[h]-(pivot[h]+2*(qw*t[h]+r[h]))*s/100);
  return {translation,rotation,scale:[s/100,s/100,s/100]};
}

export function recipe(plan,hash,ids) {
  const parts = plan?.parts;
  if (![1,2].includes(plan?.version) || plan.target!==hash) throw new Error("方案与当前角色版本不匹配，请核对原预览。");
  if (!Array.isArray(parts) || parts.length!==ids.length || new Set(ids).size!==ids.length ||
      new Set(parts.map(p=>p.id)).size!==ids.length) throw new Error("方案中的部件数量不一致或有重复。");
  return ids.map(id=>{
    const row = parts.find(p=>p.id===id);
    if (!row) throw new Error("部件与方案不匹配，请核对部件包。");
    if (row.anchor!==undefined && (plan.version!==2 || typeof row.anchor!=="string" || !row.anchor))
      throw new Error("自选挂点需要版本 2 的方案和有效的人形骨骼名。");
    return {id, anchor:row.anchor, pose:[...validatePose(row.pose)], recommended:[...validatePose(row.recommended ?? row.pose)]};
  });
}

export async function sha256(bytes) {
  const digest = await crypto.subtle.digest("SHA-256",bytes);
  return [...new Uint8Array(digest)].map(x=>x.toString(16).padStart(2,"0")).join("");
}
