// SPDX-License-Identifier: Apache-2.0
// Shared, append-only blind review protocol. The original expression CLI uses the vrm field.
import {randomUUID} from "node:crypto";
import {mkdir, readFile, readdir} from "node:fs/promises";
import {join} from "node:path";
import {requireValue as check} from "../web/part_glb.mjs";
import {sha256} from "../web/part_fit.mjs";
import {exists, json, load, publish, read, save} from "./hair_checkpoint.mjs";

const filled = s => typeof s === "string" && s.trim() && s.length <= 4000;

export function previewRole(previews, role) {
  const target = role === undefined && previews.length === 1 ? previews[0].role : role;
  check(previews.some(row => row.role === target), "请用 role 指明具体 VRM 稿件，多稿时不可省略。");
  return target;
}

async function start(dir, {key, fingerprint, views, subject, binding, expectedImages, expression}) {
  await publish(dir, async stage => {
    const version = await fingerprint();
    const blind = join(stage, "blind");
    await mkdir(blind);
    const images = [];
    for (const path of views) {
      const bytes = await readFile(path);
      check(bytes.subarray(0, 8).toString("hex") === "89504e470d0a1a0a", "首看只接收 PNG。");
      images.push(await sha256(bytes));
      await save(join(blind, images.length + ".png"), bytes);
    }
    if (expectedImages) check(json(images) === json(expectedImages), "首看图已变，请重新自查。");
    const brief = Buffer.from(
      "请独立评审" + subject + "。只看本目录的编号图片，不读上级目录、项目、指南或历史。" +
      (expression ? "先看全脸原貌、过渡和峰值的轮廓、明暗与左右连续性，再看局部。只写可见结构问题、遮挡和需要查证的部位，不评审美。封存后再对照设定。" :
        "写下第一印象、是否愿意交付、想进一步查证的地方。") + "只回复原文，等候第二步。不得改模、上传或另派评审。\n");
    await save(join(blind, "brief.txt"), brief);
    return {session: randomUUID(), binding, [key]: version, images, brief: await sha256(brief)};
  });
  return {blind: join(dir, "blind"), next: "给一位不继承对话的新评审只发首看目录和 brief.txt。"};
}

// Maker dispositions are visible only after blind impressions. A rejected
// disposition stays in open like any other finding, with its original ID.
const shaFor = (previews, role) => previews?.find(p => p.role === role)?.sha;

function pending(parent, {dispositions = [], previews}, history = []) {
  const prior = [...(parent.open ?? [])];
  if (!previews) return prior;

  // Reconstruct which P00s were actually seen on these exact files. Only an
  // explicit evidence-based clearance on the same file cancels that observation.
  const known = new Map();
  for (const round of history) {
    if (round.interrupted) continue;
    const key = f => JSON.stringify([f.id, shaFor(round.previews, f.role)]);
    for (const f of round.open) {
      if (f.p00) known.set(key(f), {issue:f, sha:shaFor(round.previews, f.role)});
    }
    for (const f of round.followUp) if (f.p00 && f.result === "cleared") known.delete(key(f));
  }
  // Keep the source slot's follow-up. The same issue can also require a
  // separate check at its new location, identified by (id, role).
  for (const {issue,sha} of known.values()) {
    for (const preview of previews) {
      if (preview.sha !== sha) continue;
      const index = prior.findIndex(f => f.id === issue.id && f.role === preview.role);
      if (index < 0) prior.push({...issue, role:preview.role, rollback:true});
      else if (shaFor(parent.previews, preview.role) !== sha) prior[index] = {...prior[index], rollback:true};
    }
  }
  for (const {id,role,evidence,result,check,fromSha,toSha} of dispositions.slice(parent.checkedCount ?? 0)) {
    const item = {id,role,evidence,kind:"technical",confidence:"confirmed",p00:true,
      impact:"复核制作方撤项",maker:{result,check,fromSha,toSha}};
    if (result === "fixed" && fromSha === shaFor(previews, role)) item.rollback = true;
    prior.push(item);
  }
  return prior;
}

const checks = {initial:"初检任务", baseline:"同帧基线", protected:"保护动作"};

function hostForm(parent, version, previews) {
  const comparisons = previews.map(({role}) => ({
    role, ...Object.fromEntries(Object.keys(checks).map(k => [k, {state:"", check:""}]))
  }));
  return {parent, version, comparisons, findings:[]};
}

// Missing comparisons become open technical issues, never a score.
function assessHost(host, request, {previews, readonly}, prior, open) {
  check(host?.parent === request.parent && host.version === request.version, "主持人请使用同轮同版模板。");
  check(Array.isArray(host.comparisons) && host.comparisons.length === previews.length &&
    Array.isArray(host.findings), "主持人请逐稿记录对照与新增问题。");
  const gaps = [];
  for (const [i, row] of host.comparisons.entries()) {
    check(row?.role === previews[i].role, "请保留主持人对照表中的稿件与顺序。");
    for (const [key,label] of Object.entries(checks)) {
      const entry = row[key];
      const unavailable = readonly && key !== "protected" && entry?.state === "unavailable";
      check((unavailable || ["checked","missing"].includes(entry?.state)) && filled(entry.check),
        "主持人请填写" + label + "状态与复现依据。");
      if (entry.state !== "missing") continue;
      const evidence = row.role + " · " + label + " · " + entry.check;
      const old = prior.find(f => f.role === row.role && f.comparison === key);
      if (old) {
        const retained = open.find(f => f.id === old.id);
        check(retained, "主持人仍缺证，原对照项请保留 open。");
        retained.evidence = evidence;
      } else {
        gaps.push({role:row.role, comparison:key, kind:"technical", confidence:"uncertain",
          evidence, impact:"主持人对照缺证"});
      }
    }
  }
  return gaps;
}

function technicalScope(issue, previews) {
  if (issue.scope === "group") {
    check(!issue.p00 && issue.role === undefined, "整组问题不能指定 role 或标为 P00。");
    return {scope:"group"};
  }
  return {role:previewRole(previews, issue.role)};
}

// Earlier schema-3 reports stored reviewer gaps without a marker or role.
const reviewerGap = f => f.reviewGap || (!f.role && !f.scope && !f.source &&
  f.confidence === "uncertain" && f.impact === "关键项待验证");

function assessGaps(values, previews, prior, open) {
  const gaps = [], seen = new Set();
  for (const value of values) {
    const evidence = previews && typeof value !== "string" ? value?.evidence : value;
    check(filled(evidence), "请列明未验证的关键项，确认没有时填 []。");
    const gap = {kind:"technical", confidence:"uncertain", evidence, impact:"关键项待验证"};
    if (previews) {
      Object.assign(gap, technicalScope(value, previews));
      const key = JSON.stringify([gap.role, evidence]);
      if (seen.has(key)) continue;
      seen.add(key);
      const old = prior.find(f => reviewerGap(f) && f.role === gap.role && f.evidence === evidence);
      if (old) {
        check(open.some(f => f.id === old.id), "独审仍缺证，原缺证项请保留 open。");
        continue;
      }
    }
    gaps.push(gap);
  }
  return gaps;
}

// A new round cannot reuse an old form, even when the file is unchanged.
async function prepare(folder, parent, version, impression, options, history) {
  const {key, guide, p00Revision, previews} = options;
  const followUp = pending(parent, options, history).map(({id, evidence, impact, p00, role, preset, maker, rollback}) =>
    ({id, evidence, impact, p00, role, preset, maker, rollback, result: "", check: ""}));
  await publish(folder, async stage => {
    const form = {parent: parent.sha, [key]: version, coverage: "", [options.expression ? "artComparison" : "styleComparison"]: "", criticalGaps: null, followUp, findings: []};
    await save(join(stage, "form.json"), json(form));
    if (previews) await save(join(stage, "host.json"), json(hostForm(parent.sha,version,previews)));
    return {parent: parent.sha, [key]: version, impression, p00Revision};
  });
  return {form: join(folder, "form.json"), ...(previews && {hostForm:join(folder,"host.json")}),
    [key]: version, next: "交回同一评审，按 docs/" + guide + ".md 查证并另存报告。"};
}

function assess(round, request, previous, report, options, host, history) {
  const {key, rigPreview, previews, p00Revision, dispositions} = options;
  const {parent, [key]: version, coverage, styleComparison, criticalGaps, followUp, findings} = report;
  check(parent === previous.sha && version === request[key], "请使用本轮、同版的评审模板。");
  const comparison = options.expression ? report.artComparison : styleComparison;
  check(filled(coverage) && filled(comparison), "请记录实际覆盖证据和造型对照，复验时说明影响范围。");
  check(Array.isArray(criticalGaps), "请列明未验证的关键项，确认没有时填 []。");
  const prior = pending(previous, options, history);
  check(Array.isArray(followUp) && followUp.length === prior.length, "请逐项复验原问题。");
  const open = [];
  for (const [i, item] of followUp.entries()) {
    const {maker, rollback, ...old} = prior[i];
    const outcomes = rollback ? ["cleared","open"] : maker ? ["verified","open"] : ["fixed","cleared","open"];
    check(item?.id === old.id && item.evidence === old.evidence && item.impact === old.impact && item.p00 === old.p00 && item.role === old.role && item.preset === old.preset &&
      item.maker?.result === maker?.result && item.maker?.check === maker?.check &&
      item.rollback === rollback && outcomes.includes(item.result) && filled(item.check),
      rollback ? "VRM 已回退到原问题版本，请保留 open 或补证排除后填 cleared。" :
        "保留原编号和证据，撤项复核填 verified / open，其他填 fixed / cleared / open，逐项写复验依据。");
    if (maker) {
      // Use the snapshots from the sealed self report, including for older templates.
      item.maker = maker;
      if (item.result === "open") open.push({...old, retries:0});
      continue;
    }
    if ((previews || options.expressionPreviews) && (reviewerGap(old) || old.comparison)) {
      check(item.result !== "fixed", "缺证项请保留 open 或补证后填 cleared。");
    }
    // Switching the expression under review changes its review version, but
    // does not establish that the maker changed the model.
    check(item.result !== "fixed" || (previous.assetVersion ?? previous[key]) !== (options.assetVersion ?? version),
      (key === "vrm" ? "VRM " : "成果") + "未变化，补证排除请填 cleared 并注明依据。");
    const changed = previews && old.role
      ? shaFor(previous.previews, old.role) !== shaFor(previews, old.role)
      : !old.p00 || previous.rigPreview !== rigPreview;
    check(item.result !== "fixed" || changed,
      "预览 VRM 未变化，补证排除请填 cleared 并注明依据。");
    if (item.result === "fixed" && options.expressionPreviews) {
      const current = shaFor(options.expressionPreviews, old.role);
      check(old.previewSha && current && current !== old.previewSha,
        "该问题对应的预览 VRM 未变化或缺少原摘要，不能用其他稿件或场景变化证明已修复。");
    }
    if (item.result === "open") {
      // The sealed first finding stays in history. Carry the last reviewed
      // version forward, never a version from an interrupted round.
      const next = {...old, retries: old.retries + 1};
      if (options.expressionPreviews && old.role)
        next.previewSha = shaFor(options.expressionPreviews, old.role);
      open.push(next);
    }
  }
  check(Array.isArray(findings), "请按数组提交新增发现。");
  // A plain missing check applies to the group unless a draft is named.
  const targets = previews ?? options.expressionPreviews;
  const gaps = options.expressionPreviews?.length > 1
    ? criticalGaps.map(g => typeof g === "string" ? {scope:"group", evidence:g} : g)
    : criticalGaps;
  const issues = [...findings, ...assessGaps(gaps, targets, prior, open)];
  const reviewerCount = issues.length;
  if (previews) {
    const gaps = assessHost(host, request, options, prior, open);
    issues.push(...host.findings, ...gaps);
  }
  const advice = [], notes = [];
  for (const [i, issue] of issues.entries()) {
    if (options.expression) check(issue?.kind !== "style", "表情只验结构、联动与照图偏差，不评审美。");
    const art = options.expression && issue?.kind === "art";
    check((art || ["technical", "style", "note"].includes(issue?.kind)) &&
      ["confirmed", "likely", "uncertain"].includes(issue.confidence) &&
      filled(issue.evidence) && filled(issue.impact), "每项请填写类别、置信度、可复现证据和影响。");
    const {kind, confidence, evidence, impact} = issue;
    const item = {id: round + "." + (i + 1), kind, confidence, evidence, impact};
    if (art) {
      check(typeof issue.preset === "string" &&
        Object.hasOwn(options.expressionRoles ?? {},issue.preset), "照图偏差请填写本轮对照项 preset。");
      item.preset = issue.preset;
    }
    if (i >= reviewerCount) item.source = "host";
    if (issue.p00 !== undefined) {
      check((rigPreview || previews) && issue.p00 === true && kind === "technical" && confidence === "confirmed",
        "仅新版绑骨已确认的技术问题可标 p00:true。");
      item.p00 = true;
    }
    if (options.expressionPreviews && i >= findings.length && i < reviewerCount) {
      item.reviewGap = true;
      if (issue.scope === "group") item.scope = "group";
    }
    if (options.expressionPreviews && (kind === "technical" || art) && !item.scope) {
      const models = options.expressionPreviews;
      const role = previewRole(models, issue.role);
      if (item.preset) check(options.expressionRoles[item.preset] === role, "照图偏差与送验稿件不符。");
      const model = models.find(m => m.role === role);
      Object.assign(item, {role, previewSha:model.sha});
    }
    if (previews && kind === "technical") {
      Object.assign(item, technicalScope(issue, previews));
      if (i >= findings.length && i < reviewerCount) item.reviewGap = true;
      if (i >= reviewerCount + host.findings.length) item.comparison = issue.comparison;
    }
    if (item.kind === "technical" || art) open.push({...item, retries: 0});
    else if (item.kind === "style" && item.confidence === "confirmed") advice.push(item);
    else notes.push(item);
  }
  return {parent: request.sha, [key]: version, assetVersion:options.assetVersion, expressionRoles:options.expressionRoles,
    p00Revision, rigPreview, previews, checkedCount:dispositions?.length,
    comparisons:host?.comparisons, coverage, [options.expression ? "artComparison" : "styleComparison"]:comparison, followUp, open, advice, notes};
}

export async function runRounds(cmd, dir, options) {
  const {key, fingerprint, report, impression} = options;
  const general = key === "version";
  if (cmd === "start") return start(dir, options);
  const base = await load(dir);
  if (general) check(base.binding === options.binding, "首看与任务不匹配。");
  const blind = join(dir, "blind");
  check((await readdir(blind)).length === base.images.length + 1 &&
    await sha256(await readFile(join(blind, "brief.txt"))) === base.brief, "首看材料有变，请核对目录。");
  for (const [i, hash] of base.images.entries())
    check(await sha256(await readFile(join(blind, i + 1 + ".png"))) === hash, "首看图有变，请核对版本。");
  if (cmd === "first") {
    const text = await readFile(impression, "utf8");
    check(filled(text), "先保存第一印象原文（最多 4000 字符）。");
    return prepare(join(dir, "round-1"), base, base[key], text, options);
  }
  const version = await fingerprint();
  const rounds = (await readdir(dir)).filter(s => /^round-\d+$/.test(s)).length;
  if (general && cmd === "status" && !rounds)
    return {state:version === base[key] ? "blind" : "stale", version, blind};
  check(rounds, "请先用 first 封存第一印象。");
  let previous = base;
  const history = [];
  const advice = [], notes = [];
  for (let n = 1; n <= rounds; n++) {
    const folder = join(dir, "round-" + n);
    const request = await load(folder, previous);
    const result = join(folder, "result");
    if (n === rounds && !await exists(result)) {
      // A maker's new P00 disposition requires a fresh check, even on unchanged files.
      const outdated = version !== request[key] || request.p00Revision !== options.p00Revision;
      if (general && cmd === "status") {
        const rollback = pending(previous, options, history).filter(f => f.rollback);
        return {state:outdated ? "stale" : "pending", version, history, open:previous.open,
          ...(rollback.length && {rollback, technicalClear:false}), updatedP00:outdated && version === request[key]};
      }
      if (general && cmd === "recheck" && outdated) {
        // Keep an interrupted round in the chain. Never accept its unfinished verdict.
        await publish(result, async () => ({parent:request.sha, version:previous.version,
          assetVersion:previous.assetVersion, expressionRoles:previous.expressionRoles,
          rigPreview:previous.rigPreview, previews:previous.previews, checkedCount:previous.checkedCount,
          interrupted:true, open:previous.open ?? [], advice:[], notes:[]}));
      } else {
        check(cmd === "submit", "本轮尚未提交，不能通过或开始下一轮。");
        check(version === request[key], (general ? "成果" : "VRM ") + "已变化，请核对送验版本。");
        check(request.p00Revision === options.p00Revision, "自查 P00 结论已更新，请用 recheck 复验。");
        const host = options.hostFile ? await read(options.hostFile) : undefined;
        const record = assess(n, request, previous, await read(report), options, host, history);
        check(Buffer.byteLength(json(record)) < 1000000, "记录过长，请精简证据并引用文件。");
        await publish(result, async () => record);
      }
    } else if (n === rounds) check(cmd !== "submit", "本轮已有留档，请用 recheck 复验。");
    previous = await load(result, request);
    if (general) history.push({...previous, impression:request.impression});
    advice.push(...previous.advice);
    notes.push(...previous.notes);
  }
  if (cmd === "recheck") return prepare(join(dir, "round-" + (rounds + 1)), previous, version, undefined, options, history);
  if (general && (version !== previous.version || previous.p00Revision !== options.p00Revision || previous.interrupted)) {
    const rollback = pending(previous, options, history).filter(f => f.rollback);
    return {state:"stale", version, history, open:previous.open, updatedP00:version === previous.version,
      ...(rollback.length && {rollback, technicalClear:false})};
  }
  check(version === previous[key], "当前 VRM 与最后一次验收不一致，请复验。");
  const {open} = previous;
  return {...(general ? {history, state:"reviewed"} : {}), rounds, [key]: version, technicalClear: !open.length, open,
    reconsider: open.filter(o => o.retries >= 2).map(o => o.id), advice, notes};
}
