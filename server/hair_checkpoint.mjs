// SPDX-License-Identifier: Apache-2.0
// Append-only snapshots shared by structure analysis and blind review.
import {mkdtemp,readFile,rename,rm,stat,writeFile} from "node:fs/promises";
import {join} from "node:path";
import {sha256} from "../web/part_fit.mjs";
import {requireValue as check} from "../web/part_glb.mjs";

export const json=data=>JSON.stringify(data,null,2)+"\n";
export const save=(path,data)=>writeFile(path,data,{flag:"wx"});
export const digest=data=>sha256(Buffer.from(json(data)));

export async function read(path) {
  check((await stat(path)).size<=2**20,"请使用不超过 1 MiB 的检查 JSON。");
  return JSON.parse(await readFile(path,"utf8"));
}

export async function exists(path) {
  try { await stat(path); return true; }
  catch (err) { if (err.code==="ENOENT") return false; throw err; }
}

// Finish rendering before publishing a new round. A failed attempt can be retried.
export async function publish(path,build) {
  check(!await exists(path),"这一步已有留档，请保留旧稿，勿重复执行。");
  const stage=await mkdtemp(path+".tmp-");
  try {
    const record=await build(stage);
    const sha=await digest(record);
    await save(join(stage,"record.json"),json({sha,record}));
    await rename(stage,path);
    return record;
  } catch (error) {
    await rm(stage,{recursive:true,force:true});
    throw error;
  }
}

export async function load(folder,parent) {
  check(await exists(join(folder,"record.json")),"缺少上一轮记录，请依次执行 start、pair、两次 vote、reveal、finish。");
  const {record,sha}=await read(join(folder,"record.json"));
  check(sha===await digest(record) && record.parent===parent?.sha,
    "检查记录已改变或不属于本轮，请核对备份。");
  return {...record,sha};
}
