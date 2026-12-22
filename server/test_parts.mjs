// SPDX-License-Identifier: Apache-2.0
import assert from "node:assert/strict";
import test from "node:test";
import { parse, read, Output, store } from "../web/part_glb.mjs";
import { describe, inspect, pack, install } from "../web/part_package.mjs";

import { placement, recipe as fitRecipe, sha256, neutral } from "../web/part_fit.mjs";

const recipe = {name:"羽翼",nodes:[5],revision:11};
function character(edit = () => {}) {
  const out = new Output(), d = out.doc;
  d.nodes = [
    {name:"root",children:[1,2]}, {name:"a",children:[3]}, {name:"b"},
    {name:"wing",translation:[0,0.5,0],children:[4]}, {name:"end"}, {mesh:0,skin:0,name:"feathers"},
  ];
  d.scenes[0].nodes.push(5);
  d.extensionsUsed = ["VRMC_vrm","VRMC_springBone"];
  d.extensions = {
    VRMC_vrm:{specVersion:"1.0",meta:{name:"Demo",authors:["Test"],thumbnailImage:0},
      humanoid:{humanBones:{hips:{node:0},upperChest:{node:1},head:{node:2}}}},
    VRMC_springBone:{specVersion:"1.0",colliders:[
      {node:0,shape:{capsule:{}}},{node:0,shape:{sphere:{}}}],
      colliderGroups:[{colliders:[1]}],springs:[
        {name:"s",center:0,joints:[{node:3,dragForce:0.3},{node:4}],colliderGroups:[0]}]},
  };
  const ibm = new Float32Array(48);
  for (let i=0;i<48;i+=16) for (let j=0;j<16;j+=5) ibm[i+j]=1;
  ibm[16+13]=-0.5;
  d.skins=[{joints:[2,3,1],inverseBindMatrices:store(out,ibm,"MAT4",5126)}];
  const a = {
    POSITION:store(out,new Float32Array([0,0,0, 1,0,0, 0,1,0]),"VEC3",5126),
    JOINTS_0:store(out,new Uint16Array([1,2,0,0, 1,0,0,0, 2,0,0,0]),"VEC4",5123),
    WEIGHTS_0:store(out,new Float32Array([.25,.75,0,0, 1,0,0,0, 1,0,0,0]),"VEC4",5126),
    TEXCOORD_0:store(out,new Float32Array([0,0,1,0,0,1]),"VEC2",5126),
  };
  d.images=[11,99].map(n=>({bufferView:out.append(new Uint8Array([n])),mimeType:"image/png"}));
  d.textures=[{source:0},{source:1}];
  d.materials=[{}, {extensions:{VRMC_materials_mtoon:{shadeMultiplyTexture:{index:1}}},
    pbrMetallicRoughness:{baseColorTexture:{index:1}}}];
  d.meshes=[{primitives:[{attributes:a,material:1}]}];
  edit(d,d.extensions.VRMC_springBone,a);
  return out.bytes();
}

test("compact a shared skin, keep the unweighted spring tip and only referenced atlas", async ()=>{
  const source = character(), part = await pack(source,recipe), info=await inspect(part);
  assert.equal(describe(source).nodes[0].i,5);
  assert.equal(info.source.revision,11);
  assert.equal(info.source.rights.thumbnailImage,undefined);
  assert.equal(info.images,1);
  assert.equal(info.anchor,"upperChest");
  const {doc:d,bin}=parse(part.subarray(40));
  assert.equal(d.nodes.length,4);
  assert.ok(!d.nodes.some(n=>n.name==="b"));
  assert.equal(d.materials[0].extensions.VRMC_materials_mtoon.shadeMultiplyTexture.index,0);
  assert.equal(bin[d.bufferViews[d.images[0].bufferView].byteOffset],99);
  assert.equal(d.skins[0].joints.length,2);
  assert.equal(info.springs[0].joints.length,2);
});

test("remap by role, collider shape and palette, preserve target data, refuse duplicates",async ()=>{
  const part = await pack(character(),recipe);
  const target = character((d,sb)=>{
    d.extensions.VRMC_vrm.humanoid.humanBones={hips:{node:1},upperChest:{node:0},head:{node:2}};
    sb.colliders.reverse();
    sb.colliders.forEach(c=>c.node=1);
  });
  const before = parse(target), after = parse(await install(target,[part])), d=after.doc;
  assert.deepEqual(after.bin.subarray(0,before.bin.length),new Uint8Array(before.bin));
  assert.deepEqual(d.extensions.VRMC_vrm,before.doc.extensions.VRMC_vrm);
  const mount=d.nodes[0].children.at(-1);
  const sb=d.extensions.VRMC_springBone,s=sb.springs.at(-1);
  assert.equal(s.center,1);
  assert.deepEqual(sb.colliderGroups[s.colliderGroups[0]].colliders,[0]);
  assert.equal(d.nodes[s.joints[1].node].name,"end_2");
  assert.equal(s.joints[0].dragForce,.3);
  assert.deepEqual(d.nodes[s.joints[0].node].translation,[0,.5,0]);
  assert.deepEqual(d.skins[1].joints,[s.joints[0].node,mount]);
  assert.equal(read(after,d.skins[1].inverseBindMatrices,"MAT4",[5126])[13],-.5);
  const attr=d.meshes[1].primitives[0].attributes;
  assert.deepEqual([...read(after,attr.JOINTS_0,"VEC4",[5123])].slice(0,4),[0,1,0,0]);
  assert.deepEqual([...read(after,attr.TEXCOORD_0,"VEC2",[5126])],[0,0,1,0,0,1]);
  await assert.rejects(install(target,[part,part]),/已经安装/);
});

test("reject missing anchors, centers and ambiguous or wrong-shaped colliders",async ()=>{
  const part=await pack(character(),recipe);
  await assert.rejects(install(character(d=>delete d.extensions.VRMC_vrm.humanoid.humanBones.upperChest),[part]),/upperChest/);
  const center=await pack(character((d,sb)=>sb.springs[0].center=2),recipe);
  await assert.rejects(install(character(d=>delete d.extensions.VRMC_vrm.humanoid.humanBones.head),[center]),/head/);
  await assert.rejects(install(character((d,sb)=>sb.colliders.pop()),[part]),/hips.*sphere.*0/);
  await assert.rejects(install(character((d,sb)=>sb.colliders.push(sb.colliders[1])),[part]),/hips.*sphere.*2/);
});

test("reject mixed anchors, broken chains, unsupported geometry and external resources",async ()=>{
  await assert.rejects(pack(character(d=>d.skins[0].joints[2]=2),recipe),/多个挂点/);
  await assert.rejects(pack(character((d,sb)=>sb.springs[0].joints.reverse()),recipe),/断开/);
  await assert.rejects(pack(character(d=>d.meshes[0].primitives[0].targets=[{}]),recipe),/形态键/);
  await assert.rejects(pack(character(d=>d.images[1].uri="external.png"),recipe),/内嵌/);
  await assert.rejects(pack(character((d,sb,a)=>d.accessors[a.POSITION].byteOffset=99),recipe),/越界/);
});

test("fail closed for a damaged package and for invalid references even with a matching hash",async ()=>{
  const part=await pack(character(),recipe);
  const bad=part.slice();
  bad[bad.length-1]^=1;
  await assert.rejects(install(character(),[bad]),/校验/);
  const out = new Output(parse(part.subarray(40)));
  out.doc.asset.extras.accPart.springs[0].joints[1].node=1234;
  const payload=out.bytes(), changed=new Uint8Array(40+payload.length);
  changed.set(part.subarray(0,8));
  changed.set(new Uint8Array(await crypto.subtle.digest("SHA-256",payload)),8);
  changed.set(payload,40);
  await assert.rejects(install(character(),[changed]),/索引/);
});

test("attach an Agent's rigid GLB in local coordinates alongside a skinned part",async ()=>{
  const glb=character((d,sb,a)=>{
    delete d.extensions;
    delete d.nodes[5].skin;
    delete a.JOINTS_0;
    delete a.WEIGHTS_0;
    d.nodes[5].translation=[.1,0,0];
  });
  await assert.rejects(pack(glb,recipe),/指定挂点/);
  await assert.rejects(pack(glb,{...recipe,anchor:"hed"}),/未知/);
  const part=await pack(glb,{...recipe,anchor:"head"});
  const d=parse(await install(character(),[part,await pack(character(),recipe)])).doc;
  const mount=d.nodes[d.nodes[2].children[0]];
  assert.deepEqual(d.nodes[mount.children[0]].translation,[.1,0,0]);
  assert.equal(d.meshes.length,3);
});


test("fit rotates and scales around the attachment pivot, with independent recommendations",async()=>{
  const part=await pack(character(),recipe);
  const target=character(), {id}=await inspect(part), hash=await sha256(target);
  const plan={version:1,target:hash,parts:[{id,pose:[10,20,-5,0,0,90,200]}]};
  const [fit]=fitRecipe(plan,hash,[id]);
  fit.pose[0]=50;
  assert.equal(fit.recommended[0],10);
  assert.equal(plan.parts[0].pose[0],10);
  // This skin uses both the mount itself and an offset joint.
  const d=parse(await install(target,[part],plan)).doc;
  const mount=d.nodes.find(n=>n.extras?.accPart?.id===id);
  assert.deepEqual(mount.extras.accPart.pivot,[0,.5,0]);
  assert.equal(mount.extras.accPart.meshes.length,1);
  assert.deepEqual(mount.scale,[2,2,2]);
  const [x,y,z]=mount.translation;
  assert.ok(Math.abs(x-1.01)<1e-7 && Math.abs(y-.52)<1e-7 && z===-.005);
  assert.ok(Math.abs(mount.rotation[2]-Math.SQRT1_2)<1e-7);
  assert.deepEqual(placement([0,.5,0],neutral).translation,[0,0,0]);
});

test("bind the plan to the exact target and package ids, reject unsafe values",async()=>{
  const part=await pack(character(),recipe),{id}=await inspect(part);
  const target=character(),hash=await sha256(target);
  const plan={version:1,target:hash,parts:[{id,pose:neutral}]};
  await assert.rejects(install(character(d=>d.nodes[0].name="other"),[part],plan),/角色版本/);
  await assert.rejects(install(target,[await pack(character(),{...recipe,name:"新版"})],plan),/部件与方案/);
  await assert.rejects(install(target,[part,part],plan),/数量/);
  for (const value of [0,Infinity,NaN,501,null,"100"]) {
    const pose=[0,0,0,0,0,0,value];
    assert.throws(()=>fitRecipe({...plan,parts:[{id,pose}]},hash,[id]),/缩放/);
  }
});

test("override one mount in the fit without rebinding physics or changing the package",async()=>{
  const part=await pack(character(),recipe), other=await pack(character(),{...recipe,name:"other"});
  const {id}=await inspect(part),otherId=(await inspect(other)).id;
  const target=character(), pose=[12,-5,7,0,0,0,100];
  assert.deepEqual(describe(target).anchors,["hips","upperChest","head"]);
  const plan={version:2,target:await sha256(target),parts:[{id:otherId,pose:neutral},{id,pose,anchor:"head"}]};
  const d=parse(await install(target,[part,other],plan)).doc;
  const mount=d.nodes.findIndex(n=>n.extras?.accPart?.id===id);
  assert.ok(d.nodes[2].children.includes(mount));
  assert.equal(d.nodes[mount].extras.accPart.anchor,"head");
  assert.deepEqual(d.nodes[mount].extras.accPart.pose,pose);
  assert.ok(d.nodes[1].children.some(i=>d.nodes[i].extras?.accPart?.id===otherId));
  const sb=d.extensions.VRMC_springBone;
  assert.equal(sb.springs[1].center,0);
  assert.equal(sb.colliders[sb.colliderGroups[sb.springs[1].colliderGroups[0]].colliders[0]].node,0);
  assert.equal((await inspect(part)).anchor,"upperChest");
  await assert.rejects(install(target,[part,other],{...plan,version:1}),/版本 2/);
  for (const anchor of ["shoulder","jaw","",false,null]) {
    plan.parts[1].anchor=anchor;
    await assert.rejects(install(target,[part,other],plan),/挂点|缺少人形骨骼/);
  }
});
