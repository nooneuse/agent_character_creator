// SPDX-License-Identifier: Apache-2.0
// Stage 6. Record independent judgments, leaving visual checks to the existing inspector.
import {randomUUID} from "node:crypto";
import {mkdir, readFile, readdir} from "node:fs/promises";
import {join} from "node:path";
import {pathToFileURL} from "node:url";
import {parse, requireValue as check} from "../web/part_glb.mjs";
import {sha256} from "../web/part_fit.mjs";
import {exists, json, load, publish, read, save} from "./hair_checkpoint.mjs";

const usage = "node server/expression_review.mjs (start DIR MODEL.vrm VIEW.png ... | first DIR FIRST.md | submit DIR MODEL.vrm REPORT.json | recheck DIR MODEL.vrm | status DIR MODEL.vrm)";
const filled = s => typeof s === "string" && s.trim() && s.length <= 4000;

async function fingerprint(path) {
  const bytes = await readFile(path);
  check(parse(bytes).doc.extensions?.VRMC_vrm?.specVersion === "1.0", "请使用导出的 VRM 1.0。");
  return sha256(bytes);
}

async function start(dir, model, views) {
  await publish(dir, async stage => {
    const vrm = await fingerprint(model);
    const blind = join(stage, "blind");
    await mkdir(blind);
    const images = [];
    for (const path of views) {
      const bytes = await readFile(path);
      check(bytes.subarray(0, 8).toString("hex") === "89504e470d0a1a0a", "首看只接收 PNG。");
      images.push(await sha256(bytes));
      await save(join(blind, images.length + ".png"), bytes);
    }
    const brief = Buffer.from(
      "请独立评审这份角色表情与眼神。只看本目录的编号图片，不读上级目录、项目、指南或历史。" +
      "写下第一印象、是否愿意交付、想进一步查证的地方。只回复原文，等候第二步。不得改模、上传或另派评审。\n");
    await save(join(blind, "brief.txt"), brief);
    return {session: randomUUID(), vrm, images, brief: await sha256(brief)};
  });
  return {blind: join(dir, "blind"), next: "给一位不继承对话的新评审只发首看目录和 brief.txt。"};
}

// A new round cannot reuse an old form, even when the file is unchanged.
async function prepare(folder, parent, vrm, impression) {
  const followUp = (parent.open ?? []).map(({id, evidence, impact}) => ({id, evidence, impact, result: "", check: ""}));
  await publish(folder, async stage => {
    const form = {parent: parent.sha, vrm, coverage: "", styleComparison: "", criticalGaps: null, followUp, findings: []};
    await save(join(stage, "form.json"), json(form));
    return {parent: parent.sha, vrm, impression};
  });
  return {form: join(folder, "form.json"), vrm, next: "交回同一评审，按 docs/expression-review.md 查证并另存报告。"};
}

function assess(round, request, previous, report) {
  const {parent, vrm, coverage, styleComparison, criticalGaps, followUp, findings} = report;
  check(parent === previous.sha && vrm === request.vrm, "请使用本轮、同版的评审模板。");
  check(filled(coverage) && filled(styleComparison), "请记录实际覆盖证据和造型对照，复验时说明影响范围。");
  check(Array.isArray(criticalGaps) && criticalGaps.every(filled), "请列明未验证的关键项，确认没有时填 []。");
  const prior = previous.open ?? [];
  check(Array.isArray(followUp) && followUp.length === prior.length, "请逐项复验原问题。");
  const open = [];
  for (const [i, item] of followUp.entries()) {
    const old = prior[i];
    check(item?.id === old.id && item.evidence === old.evidence && item.impact === old.impact &&
      ["fixed", "cleared", "open"].includes(item.result) && filled(item.check),
      "保留原编号和证据，逐项填 fixed / cleared / open 和复验依据。");
    check(item.result !== "fixed" || previous.vrm !== vrm, "VRM 未变化，补证排除请填 cleared 并注明依据。");
    if (item.result === "open") open.push({...old, retries: old.retries + 1});
  }
  check(Array.isArray(findings), "请按数组提交新增发现。");
  const issues = [...findings, ...criticalGaps.map(evidence => ({
    kind: "technical", confidence: "uncertain", evidence, impact: "关键项待验证"
  }))];
  const advice = [], notes = [];
  for (const [i, issue] of issues.entries()) {
    check(["technical", "style", "note"].includes(issue?.kind) &&
      ["confirmed", "likely", "uncertain"].includes(issue.confidence) &&
      filled(issue.evidence) && filled(issue.impact), "每项请填写类别、置信度、可复现证据和影响。");
    const {kind, confidence, evidence, impact} = issue;
    const item = {id: round + "." + (i + 1), kind, confidence, evidence, impact};
    if (item.kind === "technical") open.push({...item, retries: 0});
    else if (item.kind === "style" && item.confidence === "confirmed") advice.push(item);
    else notes.push(item);
  }
  return {parent: request.sha, vrm, coverage, styleComparison, followUp, open, advice, notes};
}

export async function review([cmd, dir, input, ...args]) {
  check(dir && input && (cmd === "start" ? args.length > 0 :
    cmd === "submit" ? args.length === 1 : ["first", "recheck", "status"].includes(cmd) && !args.length), usage);
  if (cmd === "start") return start(dir, input, args);
  const base = await load(dir);
  const blind = join(dir, "blind");
  check((await readdir(blind)).length === base.images.length + 1 &&
    await sha256(await readFile(join(blind, "brief.txt"))) === base.brief, "首看材料有变，请核对目录。");
  for (const [i, hash] of base.images.entries())
    check(await sha256(await readFile(join(blind, i + 1 + ".png"))) === hash, "首看图有变，请核对版本。");
  if (cmd === "first") {
    const text = await readFile(input, "utf8");
    check(filled(text), "先保存第一印象原文（最多 4000 字符）。");
    return prepare(join(dir, "round-1"), base, base.vrm, text);
  }
  const vrm = await fingerprint(input);
  const rounds = (await readdir(dir)).filter(s => /^round-\d+$/.test(s)).length;
  check(rounds, "请先用 first 封存第一印象。");
  let previous = base;
  const advice = [], notes = [];
  for (let n = 1; n <= rounds; n++) {
    const folder = join(dir, "round-" + n);
    const request = await load(folder, previous);
    const result = join(folder, "result");
    if (n === rounds && !await exists(result)) {
      check(cmd === "submit", "本轮尚未提交，不能通过或开始下一轮。");
      check(vrm === request.vrm, "VRM 已变化，请核对送验版本。");
      const record = assess(n, request, previous, await read(args[0]));
      check(Buffer.byteLength(json(record)) < 1000000, "记录过长，请精简证据并引用文件。");
      await publish(result, async () => record);
    } else if (n === rounds) check(cmd !== "submit", "本轮已有留档，请用 recheck 复验。");
    previous = await load(result, request);
    advice.push(...previous.advice);
    notes.push(...previous.notes);
  }
  if (cmd === "recheck") return prepare(join(dir, "round-" + (rounds + 1)), previous, vrm);
  check(vrm === previous.vrm, "当前 VRM 与最后一次验收不一致，请复验。");
  const {open} = previous;
  return {rounds, vrm, technicalClear: !open.length, open,
    reconsider: open.filter(o => o.retries >= 2).map(o => o.id), advice, notes};
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  try { console.log(json(await review(process.argv.slice(2))).trim()); }
  catch (error) { console.error(error.message); process.exitCode = 1; }
}
