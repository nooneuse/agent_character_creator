// SPDX-License-Identifier: Apache-2.0
// PR106 CLI and on-disk VRM reports stay backward compatible.
import {readFile} from "node:fs/promises";
import {pathToFileURL} from "node:url";
import {parse, requireValue as check} from "../web/part_glb.mjs";
import {sha256} from "../web/part_fit.mjs";
import {json} from "./hair_checkpoint.mjs";
import {runRounds} from "./review_rounds.mjs";

const usage = "node server/expression_review.mjs (start DIR MODEL.vrm VIEW.png ... | first DIR FIRST.md | submit DIR MODEL.vrm REPORT.json | recheck DIR MODEL.vrm | status DIR MODEL.vrm)";
async function fingerprint(path) {
  const bytes = await readFile(path);
  check(parse(bytes).doc.extensions?.VRMC_vrm?.specVersion === "1.0", "请使用导出的 VRM 1.0。");
  return sha256(bytes);
}

export async function review([cmd, dir, input, ...args]) {
  check(dir && input && (cmd === "start" ? args.length > 0 :
    cmd === "submit" ? args.length === 1 : ["first", "recheck", "status"].includes(cmd) && !args.length), usage);
  return runRounds(cmd, dir, {key:"vrm", fingerprint:()=>fingerprint(input),
    expression:true, subject:"这份角色表情与眼神", guide:"expression-review",
    views:args, impression:input, report:args[0]});
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  try { console.log(json(await review(process.argv.slice(2))).trim()); }
  catch (error) { console.error(error.message); process.exitCode = 1; }
}
