// SPDX-License-Identifier: Apache-2.0
// Shared headless Studio loader. Lock the network before transferring model data.
import { createRequire } from "node:module";
import { readFile } from "node:fs/promises";
import { createHash } from "node:crypto";
import { join } from "node:path";

const root = new URL("../web/",import.meta.url);
const origin = "http://127.0.0.1";
export const sha = bytes => createHash("sha256").update(bytes).digest("hex");

export async function readModel(file) {
  const model=await readFile(file);
  if (model.length<24 || model.toString("ascii",0,4)!=="glTF" || model.readUInt32LE(8)!==model.length ||
      JSON.parse(model.toString("utf8",20,20+model.readUInt32LE(12))).extensions?.VRMC_vrm?.specVersion!=="1.0")
    throw Error("需要导出的 VRM 1.0。");
  return model;
}

export async function withStudio(run, modules) {
  let chromium;
  try { ({chromium} = createRequire(import.meta.url)("playwright")); }
  catch { throw Error("找不到本地 Playwright。可用 Studio 检查工具手动取景。"); }
  const index = await readFile(new URL("index.html",root),"utf8");
  const map = index.match(/<script type="importmap">[\s\S]*?<\/script>/)[0];
  const browser = await chromium.launch({executablePath:process.env.ACC_CHROME || undefined,
    args:["--enable-unsafe-swiftshader","--disable-background-networking"]});
  try {
    const context = await browser.newContext({serviceWorkers:"block"});
    const page = await context.newPage();
    let ready = false;
    const banks = {};
    await context.route("**/*",async route=>{
      const request = route.request(), url = new URL(request.url());
      if (request.method()!=="GET" || url.search) return route.abort();
      if (!ready && request.resourceType()==="script" &&
          /^https:\/\/cdn\.jsdelivr\.net\/npm\/(three@0\.170\.0|@pixiv\/three-vrm@3)\/[\w./-]+\.js$/.test(url.href))
        return modules ? route.fulfill({
          contentType:"application/javascript", headers:{"Access-Control-Allow-Origin":"*"},
          body:await readFile(join(modules,url.pathname.split("/").pop())),
        }) : route.continue();
      if (url.origin!==origin) return route.abort();
      const path = url.pathname.slice(1);
      if (!ready && !path) return route.fulfill({contentType:"text/html",body:"<!doctype html><meta charset=utf-8>"+map});
      if (!ready && /^[a-z_]+\.(m?js)$/.test(path))
        return route.fulfill({contentType:"application/javascript",body:await readFile(new URL(path,root))});
      if (ready && /^motions\/(accad|100style)\.bin$/.test(path)) {
        const body = await readFile(new URL(path,root));
        banks[path] = sha(body);
        return route.fulfill({contentType:"application/octet-stream",body});
      }
      return route.abort();
    });
    page.on("crash",()=>console.error("浏览器渲染进程退出。"));
    page.on("requestfailed",r=>console.error("未载入",new URL(r.url()).pathname.slice(-50)));
    await page.goto(origin);
    return await run(page, banks, async () => {
      ready = true;
      await context.setOffline(true);
    });
  } finally {
    await browser.close();
  }
}
