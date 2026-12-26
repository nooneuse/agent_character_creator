// SPDX-License-Identifier: Apache-2.0
import {readFile,writeFile,mkdir} from "node:fs/promises";
import {basename,join} from "node:path";
import {createRequire} from "node:module";
import {faceViews} from "./face_views.mjs";
import {hairViews} from "./hair_views.mjs";
import {openSession,report,capture,sheet} from "../web/observe_render.mjs";

async function main([command,...args]) {
  let recipe,output,canvas,selection;
  if (command==="run") {
    recipe=JSON.parse(await readFile(args.shift(),"utf8"));
    output=args.shift();
  } else if (command==="face") {
    selection=JSON.parse(args.shift());
  } else if (command!=="init" && command!=="hair") throw Error("(init|hair|face PARTS_JSON) MODEL [MODEL] [IMAGE ...] | run PLAN.json NEW_DIR MODEL [MODEL] [IMAGE ...]");
  if (command==="run" || args.some(f=>!/\.(glb|vrm)$/i.test(f))) {
    try { canvas=createRequire(import.meta.url)("@napi-rs/canvas"); }
    catch { throw Error("批量出图需要 @napi-rs/canvas，安装方法见 docs/model-observation.md。"); }
  }
  const files=[];
  for (const path of args) files.push({name:basename(path),bytes:await readFile(path)});
  const session=await openSession(files,b=>canvas.loadImage(b),recipe);
  if (command==="face") session.views=faceViews(session.models,selection);
  if (command==="hair") session.views=hairViews(session.models);
  if (command!=="run") return report(session,[]);
  await mkdir(output);
  const results=[];
  for (const [i,v] of session.views.entries()) {
    const shot=capture(session,v,canvas.createCanvas);
    const png=sheet(session,v,shot,canvas.createCanvas);
    await writeFile(join(output,(i+1)+".png"),png.toBuffer("image/png"),{flag:"wx"});
    results.push(shot.result);
  }
  const data=report(session,results);
  await writeFile(join(output,"report.json"),JSON.stringify(data,null,2),{flag:"wx"});
  return data;
}
try {
  console.log(JSON.stringify(await main(process.argv.slice(2)),null,2));
} catch (error) {
  console.error(error.message);
  process.exitCode=1;
}
