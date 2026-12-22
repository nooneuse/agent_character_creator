// SPDX-License-Identifier: Apache-2.0
import { readFile, writeFile } from "node:fs/promises";
import { basename } from "node:path";
import { describe, inspect, pack, install } from "../web/part_package.mjs";

async function main([command,input,...args]) {
  const bytes = await readFile(input);
  if (command==="list" && !args.length) return describe(bytes);
  if (command==="inspect" && !args.length) return inspect(bytes);
  if (command==="pack" && args.length===2) {
    const recipe = JSON.parse(await readFile(args[0],"utf8"));
    const result = await pack(bytes,{source:basename(input),...recipe});
    await writeFile(args[1],result,{flag:"wx"});
    return inspect(result);
  }
  if (command==="fit" && args.length>=3) {
    const [plan,output,...files] = args;
    const result = await install(bytes,await Promise.all(files.map(f=>readFile(f))),
      JSON.parse(await readFile(plan,"utf8")));
    await writeFile(output,result,{flag:"wx"});
    return {output,parts:files.length,bytes:result.length};
  }
  if (command==="install" && args.length>=2) {
    const [output,...files] = args;
    const result = await install(bytes,await Promise.all(files.map(f=>readFile(f))));
    await writeFile(output,result,{flag:"wx"});
    return {output,parts:files.length,bytes:result.length};
  }
  throw new Error("list SOURCE | pack SOURCE RECIPE.json OUT.accpart | inspect PART | install TARGET.vrm OUT.vrm PART... | fit TARGET.vrm PLAN.json OUT.vrm PART...");
}
try {
  console.log(JSON.stringify(await main(process.argv.slice(2)),null,2));
} catch (e) {
  console.error(e.message);
  process.exitCode = 1;
}
