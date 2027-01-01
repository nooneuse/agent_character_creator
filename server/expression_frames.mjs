// SPDX-License-Identifier: Apache-2.0
// Capture isolated expression weights using the inspection panel's neutral camera.
import { mkdir, writeFile, readFile } from "node:fs/promises";
import { join, resolve } from "node:path";
import { pathToFileURL } from "node:url";
import { readModel, sha, withStudio } from "./studio_page.mjs";

const targets = ["blink","happy","angry","sad","surprised","relaxed"];

export async function renderExpressions([model, output, ...keys]) {
  if (!model || !output || new Set(keys).size !== keys.length || keys.some(k=>!targets.includes(k))) {
    throw Error("node server/expression_frames.mjs MODEL.vrm NEW_DIR [blink happy angry sad surprised relaxed]");
  }
  if (!keys.length) keys = targets;
  const bytes = await readModel(model);
  const sha256 = sha(bytes);
  return withStudio(async (page, _banks, offline) => {
    await page.evaluate(async () => {
      const THREE = await import("three");
      const {RoomEnvironment} = await import("three/addons/environments/RoomEnvironment.js");
      const {framing, makeCamera} = await import("/expression_inspection.js");
      const {readInspectionVrm} = await import("/skirt_simulation.js");
      const {createLights, lightingSnapshot} = await import("/preview_lighting.js");
      const chunks = [];
      window.append = text=>chunks.push(Uint8Array.from(atob(text),c=>c.charCodeAt(0)));
      window.prepare = async () => {
        const url = URL.createObjectURL(new Blob(chunks));
        chunks.length = 0;
        const {gltf,sha256} = await readInspectionVrm(url, new AbortController().signal, true);
        URL.revokeObjectURL(url);
        const vrm = gltf.userData.vrm, manager = vrm.expressionManager;
        const stage = new THREE.Scene();
        const renderer = new THREE.WebGLRenderer({antialias:true,preserveDrawingBuffer:true});
        renderer.setSize(1024,1024);
        const pmrem = new THREE.PMREMGenerator(renderer);
        stage.environment = pmrem.fromScene(new RoomEnvironment(),.04).texture;
        pmrem.dispose();
        createLights(stage,"vrm");
        stage.add(gltf.scene);
        gltf.scene.traverse(o=>{ if (o.isMesh) o.frustumCulled=false; });
        manager.resetValues();
        manager.update();
        stage.updateMatrixWorld(true);
        const {face} = framing(vrm);
        window.capture = ({key,weight,yaw})=>{
          manager.resetValues();
          if (key !== "neutral") {
            if (!manager.getExpression(key)) throw Error("缺少表情 "+key);
            manager.setValue(key,weight);
          }
          manager.update();
          stage.updateMatrixWorld(true);
          const camera = makeCamera(face, THREE.MathUtils.degToRad(yaw), 1, {x:0,y:0,zoom:1});
          renderer.render(stage,camera);
          return renderer.domElement.toDataURL().split(",")[1];
        };
        return {sha256,camera:{center:face.center.toArray(),span:face.span,light:lightingSnapshot()}};
      };
    });
    await offline();
    const chunk = 2**20;
    for (let i=0;i<bytes.length;i+=chunk)
      await page.evaluate(text=>window.append(text),bytes.subarray(i,i+chunk).toString("base64"));
    const info = await page.evaluate(()=>window.prepare());
    if (info.sha256 !== sha256) throw Error("送验 VRM 传输不完整。");
    await mkdir(output);
    const frames = [];
    for (const key of ["neutral",...keys]) {
      const poses = key === "neutral" ? [[0,0]] : [[0,.25],[0,.5],[0,.75],[0,1],[-45,1],[45,1],[-80,1],[80,1],[0,0]];
      for (const [yaw,weight] of poses) {
        const name = key === "neutral" || (yaw === 0 && weight === 1) ? key : [key,yaw,weight*100].join("_");
        const path = name + ".png";
        const data = Buffer.from(await page.evaluate(p=>window.capture(p),{key,yaw,weight}),"base64");
        await writeFile(join(output,path),data,{flag:"wx"});
        frames.push({path,key,yaw,weight,sha256:sha(data)});
      }
    }
    if (sha(await readFile(model)) !== sha256) throw Error("取景时 VRM 已变更，请重试。");
    await writeFile(join(output,"frames.json"), JSON.stringify({...info,vrm:resolve(model),frames},null,2),{flag:"wx"});
    return {sha256,output,count:frames.length};
  }, process.env.ACC_EXPRESSION_MODULES);
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  try { console.log(JSON.stringify(await renderExpressions(process.argv.slice(2)))); }
  catch (error) { console.error(error.message); process.exitCode = 1; }
}
