// SPDX-License-Identifier: Apache-2.0
// Read legacy reports only. They never certify a new delivery.
import {readFile} from "node:fs/promises";
import {pathToFileURL} from "node:url";
import {parse, requireValue as check} from "../web/part_glb.mjs";
import {sha256} from "../web/part_fit.mjs";
import {json} from "./hair_checkpoint.mjs";
import {runRounds} from "./review_rounds.mjs";

const usage = "历史查询仅支持 status DIR MODEL.vrm。制作与验收请使用第六阶段任务包及 server/agent_review.mjs。";
async function fingerprint(path) {
  const bytes = await readFile(path);
  check(parse(bytes).doc.extensions?.VRMC_vrm?.specVersion === "1.0", "请使用导出的 VRM 1.0。");
  return sha256(bytes);
}

export async function review([cmd, dir, input, ...args]) {
  check(cmd === "status" && dir && input && !args.length, usage);
  const history = await runRounds(cmd, dir, {key:"vrm", fingerprint:()=>fingerprint(input)});
  return {...history, historical:true, technicalClear:false, next:usage};
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  try { console.log(json(await review(process.argv.slice(2))).trim()); }
  catch (error) { console.error(error.message); process.exitCode = 1; }
}
