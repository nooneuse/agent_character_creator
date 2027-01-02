// SPDX-License-Identifier: Apache-2.0
// Local records only. A host supplies images and the separate reviewer's answers.
import {isDeepStrictEqual} from "node:util";
import {lstat, readFile, readdir, realpath} from "node:fs/promises";
import {basename, dirname, extname, join, resolve} from "node:path";
import {pathToFileURL} from "node:url";
import {parse, requireValue as check} from "../web/part_glb.mjs";
import {sha256} from "../web/part_fit.mjs";
import {digest, exists, json, load, publish, read} from "./hair_checkpoint.mjs";
import {rigEvidence} from "./rig_art_review.mjs";
import {expressionVerdict} from "./expression_verdict.mjs";
import {expressionDefaults} from "./expression_defaults.mjs";
import {runRounds, previewRole} from "./review_rounds.mjs";

const filled = s => typeof s === "string" && s.trim() && s.length <= 4000;
const image = /\.(png|jpeg|jpg|webp)$/i;
const model = /\.(glb|blend|fbx|vrm)$/i;

async function file(root, name, initialMorphs) {
  check(filled(name) && !name.includes("\\") && name.split("/").every(p => p && !p.startsWith(".")),
    "请使用项目或副本内的相对路径。");
  const path = join(root, name);
  const info = await lstat(path);
  check(info.isFile() && info.size > 0 && info.size <= 512 * 1024 ** 2 && await realpath(path) === path,
    "文件无效、过大或使用了链接。");
  const bytes = await readFile(path);
  const type = extname(name).toLowerCase();
  const head = bytes.subarray(0, 20).toString("latin1");
  if (type === ".vrm" || type === ".glb") {
    const {doc} = parse(bytes);
    if (type === ".vrm") {
      check(doc.extensions?.VRMC_vrm?.specVersion === "1.0", "需要 VRM 1.0。");
      if (initialMorphs) initialMorphs.push({path:name, active:expressionDefaults(doc)});
    }
  } else if (type === ".json") {
    JSON.parse(bytes.toString());
  } else {
    const ok = {
      ".png": head.startsWith("\x89PNG\r\n\x1a\n") && head.slice(12,16) === "IHDR",
      ".webp": head.startsWith("RIFF") && head.slice(8,12) === "WEBP",
      ".jpg": head.startsWith("\xff\xd8\xff"), ".jpeg": head.startsWith("\xff\xd8\xff"),
      ".fbx": /^(Kaydara FBX|; FBX)/.test(head),
      ".blend": /^(BLENDER|\x28\xb5\x2f\xfd|\x1f\x8b)/.test(head), ".zip": head.startsWith("PK\x03\x04"),
    };
    check(ok[type], "请核对文件类型和文件头。");
  }
  return {path:name, sha:await sha256(bytes)};
}

const rigReview = plan => plan.task === "rig" && [2,3].includes(plan.schema);
const scopedRig = plan => plan.task === "rig" && plan.schema === 3;
const previews = assets => assets.filter(a => !a.referenceOnly && /\.vrm$/i.test(a.path));
const fileIssue = (item,sha) => JSON.stringify([sha,item.evidence]);
const preview = "exports/avatar_preview.vrm";
const rigPreview = assets => (assets.find(a => a.path === preview) ?? assets.find(a => /\.vrm$/i.test(a.path))).sha;

async function snapshot(root, plan, files) {
  check(Array.isArray(files) && files.length && files.length <= 100, "请列出实际交付文件。");
  const rows = [];
  const initialMorphs = plan.task === "expressions" ? [] : undefined;
  for (const {role, path, referenceOnly = false} of files) {
    check(filled(role) && !rows.some(r => r.role === role || r.path === path), "文件和角色名不能重复。");
    check(plan.paths ? plan.paths.includes(path) : /^(work|exports|parts|images|textures|candidates)\//.test(path)
      && !path.includes("agent-reviews/"), "文件不属于交付范围。");
    check(referenceOnly === false || (referenceOnly === true && plan.task === "expressions" &&
      /\.vrm$/i.test(path) && (plan.readonly || path !== preview)), "仅额外的表情对照 VRM 可标为 referenceOnly。");
    rows.push({role, ...(referenceOnly && {referenceOnly}), ...await file(root, path, referenceOnly ? undefined : initialMorphs)});
  }
  const paths = rows.map(r => r.path);
  if (plan.paths) check(plan.paths.every(p => paths.includes(p)), "请包含全部返工文件。");
  if (plan.task === "proportion") check(paths.some(p => model.test(p) || image.test(p)), "需要实际组装或贴图成果。");
  if (plan.task === "release")
    check(["avatar.vrm","avatar.blend","bundle.zip"].every(p => paths.includes("exports/" + p)), "请使用实际发布件。");
  else if ((rigReview(plan) || plan.task === "expressions") && !plan.readonly && !plan.workspace)
    check(paths.includes(preview) && paths.includes("work/character_vrm_ready.blend"),
      (plan.task === "rig" ? "正式绑骨" : "正式表情") + "验收请同时包含 exports/avatar_preview.vrm 和 work/character_vrm_ready.blend。");
  else if (["rig","expressions"].includes(plan.task))
    check(previews(rows).length, "请包含实际 VRM。");
  else if (plan.task === "refs") check(paths.every(p => image.test(p)), "需要参考图。");
  else if (plan.task !== "proportion") check(paths.some(p => model.test(p)), "需要实际模型。");
  return {assets:rows, initialMorphs, version:await digest({plan, rows})};
}

async function context(dir) {
  check(await realpath(dir) === dir && basename(dirname(dir)) === "agent-reviews", "请使用任务包给出的目录。");
  const manifest = join(dir, "plan.json");
  check(await realpath(manifest) === manifest && await sha256(await readFile(manifest)) === basename(dir),
    "验收任务已变动。");
  const plan = await read(manifest);
  const output = dirname(dirname(dir)), owner = dirname(output);
  const project = plan.workspace ? dirname(dirname(owner)) : owner;
  check(basename(project) === plan.project && (plan.workspace ?
    owner === join(project, ".rework", plan.workspace) && basename(output) === "scratch" :
    basename(output) === "work"), "项目或副本不匹配。");
  return {plan, project, root:plan.workspace ? join(owner,"files") : project, output};
}

// Keep the maker's open list simple. Only disappearing items need a disposition.
function rigChanges(last, count, openP00, followUp, assets, scoped, known) {
  const items = openP00.map(value => {
    if (!scoped) return {evidence:value};
    const evidence = typeof value === "string" ? value : value?.evidence;
    check(filled(evidence), "openP00 请逐项写明复现证据。");
    return {role:previewRole(previews(assets), value?.role), evidence};
  });
  const key = item => JSON.stringify([item.role, item.evidence]);
  const current = new Set(items.map(key));
  check(current.size === openP00.length, "openP00 请用侧别、动作和帧段区分重复问题。");
  // Reopen only exact files on which the maker previously recorded a defect.
  // Keep this separate from independent findings and out of the blind packet.
  const prior = last?.p00Items ?? [];
  const byEvidence = new Map(prior.map(item => [key(item),item]));
  for (const {role,sha} of previews(assets)) {
    for (const item of known.values()) {
      if (item.sha !== sha) continue;
      const restored = {role, evidence:item.evidence};
      if (byEvidence.has(key(restored)) || current.has(key(restored))) continue;
      openP00.push(restored);
      items.push({...restored, reopenedFrom:item.id});
      current.add(key(restored));
    }
  }
  const removed = prior.filter(item => !current.has(key(item)));
  check(Array.isArray(followUp) && followUp.length === removed.length, "请用 p00FollowUp 逐项说明撤下的 P00。");
  const byId = new Map(followUp.map(f => [f?.id,f]));
  const p00FollowUp = removed.map(item => {
    const entry = byId.get(item.id);
    check(["fixed","cleared"].includes(entry?.result) && filled(entry.check),
      "p00FollowUp 请按原编号填 fixed / cleared 和复验依据 check。");
    const fingerprint = rows => scoped ? rows.find(a => a.role === item.role).sha : rigPreview(rows);
    const fromSha = fingerprint(last.assets), toSha = fingerprint(assets);
    check(entry.result !== "fixed" || fromSha !== toSha,
      "预览 VRM 未变化，补证排除请填 cleared 并注明依据。");
    check(entry.result !== "fixed" || !known.has(fileIssue(item,toSha)),
      "VRM 已回退到原问题版本，请保留 P00 或补证排除后填 cleared。");
    return {...item, result:entry.result, check:entry.check, ...(scoped && {fromSha,toSha})};
  });
  const p00Items = items.map((item,i) => byEvidence.get(key(item))
    ?? {id:"M" + (count+1) + "." + (i+1), ...item});
  return {p00Items, p00FollowUp};
}

// Match references.find_image_rel: prefer the live registration, then legacy
// files in the same order. A revision can advance for unrelated work.
async function currentHead(project, expectedRevision) {
  const manifest = join(project,"project.json");
  check(await realpath(manifest) === manifest && (await lstat(manifest)).isFile(), "请核对项目路径。");
  // The project job ledger can exceed the size limit for individual review forms.
  const loadProject = async () => JSON.parse(await readFile(manifest,"utf8"));
  let state = await loadProject();
  if (state.revision !== expectedRevision) {
    // Resync only this read-only lookup. Never change the sealed review plan.
    expectedRevision = state.revision;
    state = await loadProject();
  }
  check(state.id === basename(project) && Number.isSafeInteger(expectedRevision) &&
    state.revision === expectedRevision, "项目版本已变化，请刷新。");
  const registered = state.assets.head_front?.path;
  const fallback = ["png","jpg","jpeg","webp"].map(ext=>"images/head_front."+ext);
  if (registered) check(fallback.includes(registered), "请核对正面头图路径。");
  for (const path of new Set([registered,...fallback])) {
    if (!path) continue;
    const candidate = join(project,path);
    if (!await exists(candidate)) continue;
    const info = await lstat(candidate);
    check(!info.isSymbolicLink(), "正面头图不能使用链接。");
    if (info.isFile()) return path;
  }
  return undefined;
}

// Keep live image allowances separate from the plan hashed into every snapshot.
async function sameTargets(ctx, key) {
  const {plan,project,output} = ctx;
  const art = plan.expressionArt;
  try {
    const rig = plan.task === "rig" && !plan.readonly;
    if (rig && !plan.rigArt && (plan.workspace || plan.scope === "rig")) return false;
    if (plan.workspace && (rig || art)) {
      const {task} = await read(join(project, ".rework", plan.workspace, "task.json"));
      if (task.review?.key !== key) return false;
      if (rig) {
        const source = (task.repair ?? task.origin).files[preview];
        if (plan.rigArt.source !== undefined && plan.rigArt.source !== source) return false;
        ctx.rigArt = {source,extraLimit:task.review.rigArt.extraLimit};
      }
    } else if (rig && plan.rigArt) {
      ctx.rigArt = {extraLimit:plan.rigArt.extraLimit ?? await read(join(output,"agent-reviews",key,"rig-limit.json"))};
    }
    if (!art) return plan.task !== "expressions";
    if (await currentHead(project,plan.revision) !== art.neutral?.path) return false;
    const manifest = "work/expression_art.json";
    if (art.manifest ? (await file(project, manifest)).sha !== art.manifest : await exists(join(project, manifest)))
      return false;
    for (const row of [art.neutral, ...Object.values(art.confirmed)].filter(Boolean)) {
      if ((await file(project, row.path)).sha !== row.sha256) return false;
    }
    return true;
  } catch { return false; }
}

function expressionPreview(plan, assets, role) {
  const models = previews(assets);
  if (!plan.readonly) {
    const delivery = models.find(v=>v.path === preview);
    check(delivery && (role === undefined || role === delivery.role),
      "表情制作与返工请对照 exports/avatar_preview.vrm。");
    return delivery;
  }
  const selected = previewRole(models,role);
  return models.find(v=>v.role === selected);
}

// Evidence can be supplemented without changing the subject of an independent review.
// The asset hash already pins each unique role to a path and its bytes.
async function reviewIdentity(plan, assets, assetVersion, comparisons, structureRevision, rigComparison) {
  if (rigComparison) return {version:await digest({assetVersion,rigComparison}),assetVersion};
  if (!comparisons) return {version:assetVersion};
  const roles = Object.fromEntries(Object.keys(comparisons).sort().map(key =>
    [key, expressionPreview(plan,assets,comparisons[key].role).role]));
  return {version:await digest({assetVersion,roles,structureRevision}), assetVersion, roles};
}

function compatibleList(last, assets) {
  return assets.length === last.assets.length &&
    assets.every((row,i) => row.role === last.assets[i].role && row.path === last.assets[i].path &&
      row.referenceOnly === last.assets[i].referenceOnly);
}

// Supplemental evidence may omit unchanged findings. Explicit removals need a
// disposition, and a previous independent sign-off cannot cover that change.
function structureChanges(plan, last, assets, current, followUp) {
  const prior = last?.structureIssues ?? [];
  const structureIssues = current === undefined ? prior : current;
  check(Array.isArray(structureIssues) && structureIssues.every(filled) &&
    new Set(structureIssues).size === structureIssues.length, "请逐项记录表情结构或联动问题，区分重复项。");
  const removed = prior.filter(issue=>!structureIssues.includes(issue));
  check(Array.isArray(followUp) && followUp.length === removed.length,
    "请用 structureFollowUp 逐项说明撤下的结构或联动问题。");
  const structureFollowUp = removed.map(issue=>{
    const entry = followUp.find(f=>f?.issue === issue);
    check(entry && ["fixed","cleared"].includes(entry.result) && filled(entry.check),
      "structureFollowUp 需按原文填写 issue、fixed / cleared 和复验依据 check。");
    const model = expressionPreview(plan,assets,entry.role);
    const fromSha = last.assets.find(a=>a.role === model.role).sha;
    check(entry.result !== "fixed" || fromSha !== model.sha,
      "预览 VRM 未变化，补证排除请填 cleared 并注明依据。");
    return {issue, role:model.role, fromSha, toSha:model.sha, result:entry.result, check:entry.check};
  });
  return {structureIssues, structureFollowUp,
    structureRevision:removed.length ? last.sha : last?.structureRevision};
}

async function expressionEvidence(ctx, rows, gaps, assets) {
  const art = ctx.plan.expressionArt;
  const full = !ctx.plan.workspace && !ctx.plan.readonly;
  check(rows && typeof rows === "object" && !Array.isArray(rows) && Object.keys(rows).length,
    "请在 artComparison 中逐项写明原图对照或局部要求。");
  const results = {};
  for (const [key, row] of Object.entries(rows)) {
    check((Object.hasOwn(art.confirmed,key) || (!full && key === "local")) &&
      ["match","different","unverified"].includes(row?.result) && filled(row.check),
      "请对照确认图记录 match、different 或 unverified 和查证依据。");
    const proof = row.path ? await file(ctx.output,row.path) : null;
    check(!proof || /\.png$/i.test(proof.path), "请使用 PNG 对照图。");
    check(row.result !== "match" || proof, "符合项需附同版对照图。");
    const target = expressionPreview(ctx.plan,assets,row.role);
    let measurements, frames, sampling;
    check(row.frames === undefined || (key !== "local" && row.measurements),
      "原帧需附同版测量记录，局部对照请使用 path。");
    if (key !== "local" && (row.result === "match" || row.measurements)) {
      check(proof, "测量需附对应的 PNG 对照图。");
      measurements = await file(ctx.output, row.measurements);
      check(measurements.path.endsWith(".json"), "请附 compare 生成的 measurements.json。");
      const data = await read(join(ctx.output, measurements.path));
      check(data.inputs?.preset === key && data.pair_sha256 === proof.sha &&
        data.target?.sha256 === art.confirmed[key].sha256 && isDeepStrictEqual(data.target.notes, art.confirmed[key].notes) &&
        data.neutral?.sha256 === art.neutral.sha256 &&
        target.sha === data.inputs?.sha256, "原图、对照图或 VRM 不属于同版。");
      check(typeof data.aligned === "boolean", "缺少定位状态。");
      if (!data.aligned && row.result === "match") {
        check(filled(row.manual) && row.frames !== undefined,
          "定位不可靠，请记录局部复核依据并附满幅、中性原帧，或记录未验证。");
      }
      if (row.frames !== undefined) {
        check(Array.isArray(row.frames) && row.frames.length === 2, "请依次提供满幅和中性两张原帧。");
        frames = await Promise.all(row.frames.map(path=>file(ctx.output,path)));
        check(frames.every(f=>/\.png$/i.test(f.path)) &&
          isDeepStrictEqual(frames.map(f=>f.sha),data.frame_sha256), "满幅、中性原帧与测量记录不属于同版。");
      }
      const bands = Object.values(data.bands ?? {});
      check(bands.length && bands.every(b => Array.isArray(b) && b.length), "请提供实际采样列。");
      sampling = !data.aligned ? "unaligned" :
        bands.some(band=>band.some(r=>r.unverified)) ? "partial" : "complete";
      if (row.result === "match" && sampling === "partial") {
        check(filled(row.manual), "有未测列，请记录未标记原图复核依据或列为未验证。");
      }
    }
    if (row.manual !== undefined) check(filled(row.manual), "请写明人工复核依据。");
    results[key] = {role:target.role, check:row.check, result:row.result, proof, measurements, frames, sampling, manual:row.manual};
  }
  if (full) {
    for (const key of [...art.missing,...art.stale]) gaps.push(key+" · 待确认目标");
    for (const key of Object.keys(art.confirmed)) if (!results[key]) gaps.push(key+" · 未对照");
  }
  return results;
}

function checkRigViews(views,comparison) {
  if (!comparison) return;
  const {proof,rows} = comparison;
  const outputs = new Set(rows.map(r=>r.comparison).filter(Boolean));
  // Unchanged regions may have byte-identical before and after crops.
  const current = new Set(proof.filter(p=>outputs.has(dirname(p.path))
    && /-(native|color)\.png$/.test(p.path)).map(p=>p.sha));
  const forbidden = new Set(proof.filter(p=>/-(compare|rigid|masked|target)\.png$/.test(p.path)
    || (/-(native|color)\.png$/.test(p.path) && !current.has(p.sha))).map(p=>p.sha));
  check(!views.some(v=>forbidden.has(v.sha)), "首看请只用本稿，修前图、参照和拼图留到封存后。");
}

async function selfCheck(dir, ctx, input, last, count, known) {
  const {coverage, criticalGaps, files, evidence = [], artComparison, rigComparison, structureIssues, structureFollowUp = [],
    openP00, p00FollowUp = []} = await read(input);
  // Require an explicit maker judgment on new rig plans. Keep old plans readable.
  const rig = {};
  if (rigReview(ctx.plan) || openP00 !== undefined || last?.openP00?.length) {
    check(ctx.plan.task === "rig" && Array.isArray(openP00) && (scopedRig(ctx.plan) || openP00.every(filled)),
      "仅绑骨验收使用 openP00。请逐项列明仍阻断的结构问题，复验后确认没有时显式填写 []。");
    rig.openP00 = openP00;
  }
  check(filled(coverage) && Array.isArray(criticalGaps) && criticalGaps.every(filled), "请记录实际覆盖和关键未验项。");
  const {assets, version:assetHash, initialMorphs} = await snapshot(ctx.root, ctx.plan, files);
  if (last) check(compatibleList(last,assets), "请沿用原交付清单的角色、顺序和路径。");
  if (ctx.plan.rigArt) {
    rig.rigComparison = await rigEvidence(ctx,previews(assets),rigComparison,file);
    criticalGaps.push(...rig.rigComparison.gaps);
  }
  if (ctx.plan.expressionArt) {
    Object.assign(rig, structureChanges(ctx.plan,last,assets,structureIssues,structureFollowUp));
    rig.artGaps = [];
    rig.artComparison = await expressionEvidence(ctx,artComparison,rig.artGaps,assets);
  }
  const {version,assetVersion} = await reviewIdentity(ctx.plan,assets,assetHash,rig.artComparison,rig.structureRevision,rig.rigComparison);
  if (rigReview(ctx.plan)) Object.assign(rig, rigChanges(last, count, openP00, p00FollowUp, assets, scopedRig(ctx.plan), known));
  check(Array.isArray(evidence) && (ctx.plan.method === "self" || evidence.length) && evidence.length <= 100, "请提供同版证据。");
  const views = [];
  for (const {path, conditions} of evidence) {
    check(filled(conditions) && /\.png$/i.test(path) && !path.includes("agent-reviews/"), "请标明 PNG 机位及实际检查条件。");
    views.push({conditions, ...await file(ctx.output, path)});
  }
  checkRigViews(views,rig.rigComparison);
  const record = {parent:last?.sha, binding:basename(dir), version, assetVersion, assets, coverage, criticalGaps, views, ...rig};
  check(Buffer.byteLength(json(record)) < 1000000, "自查记录过长，请精简证据并引用文件。");
  await publish(join(dir, "self-"+(count+1)), async () => record);
  return expressionVerdict(ctx.plan,record,{state:"self", version, initialMorphs, criticalGaps, ...rig,
    independentPending:ctx.plan.method === "independent"});
}

async function checkTree(dir, depth) {
  check(depth < 6, "验收目录层级无效。");
  for (const entry of await readdir(dir, {withFileTypes:true})) {
    if (entry.isDirectory()) await checkTree(join(dir, entry.name), depth+1);
    else check(entry.isFile(), "验收记录不能使用链接。");
  }
}

export async function agentReview([cmd, folder, input, ...rest]) {
  const needsFile = ["self", "first", "submit"].includes(cmd);
  check(folder && (!rest.length || (cmd === "submit" && rest.length === 1)) && (needsFile ? input : !input && ["start","recheck","status"].includes(cmd)),
    "用法见 docs/agent-review.md。");
  const dir = resolve(folder);
  const ctx = await context(dir);
  if (!await sameTargets(ctx,basename(dir))) {
    check(cmd === "status", "设定图、修注或返工目标有变，请刷新任务包。");
    return {state:"stale", technicalClear:false, changedTargets:true};
  }
  if (cmd === "submit") {
    const needsHost = scopedRig(ctx.plan) && ctx.plan.method === "independent";
    check(needsHost ? filled(rest[0]) : !rest.length,
      needsHost ? "新版绑骨精细档请在独审报告后另附主持人对照表。" : "本任务无需主持人对照表。");
  }
  // The status endpoint only follows records owned by this task.
  await checkTree(dir, 0);
  const count = (await readdir(dir)).filter(s => /^self-\d+$/.test(s)).length;
  let last, p00Revision;
  const structureHistory = [], dispositions = [], known = new Map();
  for (let i=1; i<=count; i++) {
    const prior = last;
    last = await load(join(dir, "self-"+i), prior);
    check(last.binding === basename(dir), "自查与任务不匹配。");
    if (last.structureFollowUp) structureHistory.push(...last.structureFollowUp);
    if (rigReview(ctx.plan)) {
      last.p00Items ??= last.openP00.map((evidence,j) => ({id:"M" + i + "." + (j+1), evidence}));
      if (scopedRig(ctx.plan)) {
        for (const f of last.p00Items) {
          const sha = last.assets.find(a => a.role === f.role).sha;
          known.set(fileIssue(f,sha), {...f,sha});
        }
        for (const f of last.p00FollowUp ?? []) {
          // Earlier schema-3 records already bind both snapshots in the chain.
          f.fromSha ??= prior.assets.find(a => a.role === f.role).sha;
          f.toSha ??= last.assets.find(a => a.role === f.role).sha;
          if (f.result === "cleared") known.delete(fileIssue(f,f.toSha));
        }
      }
      if (last.p00FollowUp?.length) {
        dispositions.push(...last.p00FollowUp);
        p00Revision = last.sha;
      }
    }
  }
  if (cmd === "self") return selfCheck(dir, ctx, input, last, count, known);
  if (!last && cmd === "status") return {state:"new"};
  check(last, "请先完成制作方自查。");
  const {version:assetHash, initialMorphs} = await snapshot(ctx.root, ctx.plan, last.assets);
  const independent = ctx.plan.method === "independent";
  const session = join(dir, "review");
  const self = {initialMorphs, coverage:last.coverage, criticalGaps:last.criticalGaps, views:last.views, assets:last.assets};
  if (last.rigComparison) {
    self.rigComparison = last.rigComparison;
    try {
      for (const proof of last.rigComparison.proof)
        check((await file(ctx.output,proof.path)).sha === proof.sha, "动作参照证据已变化。");
    } catch {
      check(cmd === "status", "动作参照证据与送验稿不符，请重新自查。");
      return {state:"stale", technicalClear:false, changedProof:true};
    }
  }
  if (last.artComparison) {
    self.artComparison = last.artComparison;
    self.structureIssues = last.structureIssues ?? [];
    self.structureFollowUp = structureHistory;
    try {
      for (const row of Object.values(last.artComparison)) {
        const target = expressionPreview(ctx.plan,last.assets,row.role);
        for (const proof of [row.proof,row.measurements,...(row.frames ?? [])]) {
          if (proof) check((await file(ctx.output,proof.path)).sha === proof.sha, "对照证据已变化。");
        }
        // Records made before role binding could use any VRM in the file list.
        if (row.measurements && row.role === undefined) {
          const data = await read(join(ctx.output,row.measurements.path));
          check(data.inputs?.sha256 === target.sha, "原对照未使用交付预览。");
        }
      }
    } catch {
      check(cmd === "status", "设定对照证据与送验稿不符，请重新自查。");
      return {state:"stale", technicalClear:false, changedProof:true};
    }
  }
  if (last.openP00) self.openP00 = last.openP00;
  if (rigReview(ctx.plan)) Object.assign(self, {p00Items:last.p00Items, p00FollowUp:dispositions});
  // Old self records stored just the asset hash. Recalculate the review identity
  // even for those records so a pre-binding approval cannot sign a new target.
  const {version,assetVersion,roles} = await reviewIdentity(ctx.plan,last.assets,assetHash,last.artComparison,last.structureRevision,last.rigComparison);
  if ((last.assetVersion ?? last.version) !== assetHash) {
    check(cmd === "status", "交付文件已变，请先更新自查。");
    return {state:"stale", version, previous:last.version};
  }
  if (cmd === "status" && (!independent || !await exists(session))) return expressionVerdict(ctx.plan,last,{state:"self", version, self});
  check(independent, "本次仅自查。");
  const views = [];
  if (cmd === "start") {
    checkRigViews(last.views,last.rigComparison);
    for (const view of last.views) {
      check((await file(ctx.output, view.path)).sha === view.sha, "首看图已变，请重新自查。");
      views.push(join(ctx.output, view.path));
    }
  }
  const result = await runRounds(cmd, session, {key:"version", fingerprint:async()=>version,
    hostFile:rest[0], readonly:ctx.plan.readonly, expression:ctx.plan.task === "expressions",
    assetVersion, expressionRoles:roles,
    expressionPreviews:roles ? previews(last.assets) : undefined,
    previews:scopedRig(ctx.plan) ? previews(last.assets) : undefined,
    dispositions:scopedRig(ctx.plan) ? dispositions : undefined,
    p00Revision, rigPreview:ctx.plan.task === "rig" && ctx.plan.schema === 2 ? rigPreview(last.assets) : undefined,
    binding:basename(dir), expectedImages:last.views.map(v=>v.sha),
    subject:ctx.plan.task === "rig" ? "这组角色作品，先看完整造型与动作，再看局部" : "这组角色作品，请逐稿判断",
    guide:"agent-review", views, impression:input, report:input});
  if (ctx.plan.task === "expressions" && (cmd === "first" || cmd === "recheck")) {
    const art = ctx.plan.expressionArt;
    if (art) {
      const target = ({path,sha256,notes}) => ({path:join(ctx.project,path),sha256,notes});
      result.targets = Object.fromEntries(Object.entries(art.confirmed).map(([k,v])=>[k,target(v)]));
      if (art.neutral) result.neutral = target(art.neutral);
    }
    if (roles) result.expressionRoles = roles;
    result.previews = previews(last.assets);
    result.references = last.assets.filter(a => a.referenceOnly);
    result.next += " 多份送验 VRM 的技术问题逐项填写 role。references 仅供对照，旧稿观察可记 note。";
    result.next += " 按 docs/expression-review.md 只核结构、联动与确认图和修注。artComparison 写对照依据，照图偏差填 art 并加 preset，结构与联动问题填 technical，缺证列 criticalGaps。不评审美。";
  }
  if (ctx.plan.task === "hair_rebuild" && (cmd === "first" || cmd === "recheck")) {
    result.next += " 同一评审按 docs/hair-form.md 做整组审视，独立追查跨束明暗、主次、发根、梢端与体量。" +
      "在 coverage 记录机位和证据，关键缺证写入 criticalGaps，造型取舍与技术问题分开报。";
  }
  if (ctx.plan.task === "rig" && (cmd === "first" || cmd === "recheck")) {
    if (last.rigComparison) {
      result.rigComparisons = last.rigComparison.rows.map(({role,source,comparison,unavailable,notApplicable})=>
        ({role,source,comparison,unavailable,notApplicable}));
      result.next += " 首看已封存。按 docs/rig-art.md 独立复核原材质、分色与生成参照，styleComparison 记可用轮廓与偏差，勿按生图抹掉遮挡。";
    }
    if (dispositions.length) result.p00FollowUp = dispositions;
    if (scopedRig(ctx.plan)) {
      result.previews = previews(last.assets);
      result.next += " 主持人另填 hostForm，逐稿核对初检、同帧基线与保护动作，记录新增退步。submit 依次传独审报告、主持人对照表。";
    }
    result.next += " 同一评审按 docs/rig-first-pass.md 先单看本稿，再与可用基线同帧查退步。" +
      "回看原问题、反侧、邻帧与保护动作。确认的 P00 以 technical、confirmed 记录，缺证另列 criticalGaps。" +
      (rigReview(ctx.plan) ? "确认的 P00 另标 p00:true。核实制作方撤下的 P00 及其复验依据。" : "") +
      (scopedRig(ctx.plan) ? "多稿的技术问题和 criticalGaps 填 role 和 evidence，整组非 P00 问题填 scope=group。缺证项只填 open 或补证后填 cleared。followUp 带 rollback 的回退项只能填 cleared 或 open，其他带 maker 的撤项填 verified 或 open，均须填写依据 check。" : "") +
      (cmd === "recheck" ? "原问题按 followUp 编号逐项复验，findings 只写新增问题。" : "发现写入 findings。");
  }
  if (cmd === "status" || cmd === "submit") {
    if (last.criticalGaps.length || last.openP00?.length || (roles && result.state === "stale"))
      result.technicalClear = false;
    return expressionVerdict(ctx.plan,last,{...result, self});
  }
  return result;
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  try { console.log(json(await agentReview(process.argv.slice(2))).trim()); }
  catch (error) { console.error(error.message); process.exitCode = 1; }
}
