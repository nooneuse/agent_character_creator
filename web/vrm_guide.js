// SPDX-License-Identifier: Apache-2.0
import { createStepNav } from "./stage_guide.js";

// Files determine which tools can be used. Counts and reports never imply visual approval.
export function vrmProgress(s, jobs = {}) {
  const preview = !!s.preview_vrm_exists;
  const editable = !!s.vrm_ready_blend_exists;
  const skeleton = !!(s.character_blend_exists && s.rig_fbx_exists && s.rig_input_meta_exists);
  const info = s.rig_inspection || {};
  const inspected = !!info.counts && !info.stale;
  const invalid = !!info.unreadable || info.correction?.state === "invalid";
  const trial = skeleton && !!s.has_rig_trials;
  const pending = Object.values(jobs).find(job => job.stage === "rig" &&
    !["success", "failed", "error", "cancelled", "canceled"].includes(job.status));
  const check = s.vrm_check || {};
  const count = check.base_expression_count ?? check.bound_expression_count;
  const hasExpressions = count > 0;
  const label = count == null ? "表情数量未确认" : count > 13 ? `绑定 ${count} 项` : `基础表情 ${count} / 13`;
  return {
    preview, editable, skeleton, inspected, invalid, trial, pending, hasExpressions, label,
    partial: count != null && count < 13,
    rig: preview ? "review" : pending ? "prepare" : trial ? "review" : skeleton ? "inspect" : "prepare",
    expr: preview && (hasExpressions || !editable || count == null) ? "review" : "make",
  };
}

const el = id => document.getElementById(id);
function describe(prefix, progress, title, hint) {
  el(prefix + "Progress").textContent = progress;
  el(prefix + "Title").textContent = title;
  el(prefix + "Hint").textContent = hint;
}

function emphasize(id, primary) {
  const button = el(id);
  button.classList.toggle("primary-btn", !!primary);
  button.classList.toggle("secondary-btn", !primary);
}

export function createVrmGuide(navigate, syncJob, clearBundles) {
  let data, state, rigStep, exprStep, comparing = false;
  const channel = el("rigChannelSelect");
  const trials = el("rigTrials");
  const rigNav = createStepNav(el("rigGuide").querySelector("nav"), selectRig);
  const exprNav = createStepNav(el("exprGuide").querySelector("nav"), selectExpr);

  function selectRig(step, compare = false) {
    clearBundles();
    rigStep = step;
    comparing = compare || (step === "review" && !state.preview);
    renderRig();
    el("vrmRigPanel").parentElement.scrollTop = 0;
  }
  function selectExpr(step) {
    clearBundles();
    exprStep = step;
    renderExpr();
    el("vrmExprPanel").parentElement.scrollTop = 0;
  }

  el("rigGoAssemble").onclick = () => navigate("proportion");
  el("rigGoExpr").onclick = () => navigate("expressions");
  el("rigGoReview").onclick = () => selectRig("review");
  el("exprResume").onclick = () => selectExpr("make");
  el("exprGoRig").onclick = () => navigate("rig");
  el("exprGoRelease").onclick = () => navigate("vrm");
  el("exprPolish").onclick = () => selectExpr("polish");
  el("exprReturn").onclick = () => selectExpr("review");
  el("exprRework").onclick = el("rigRework").onclick = () => el("rwOpen").click();
  el("rigImport").onclick = () => el("rigUploadFbxInput").click();
  el("rigSync").onclick = () => syncJob(state.pending.job_id);
  el("rigContinue").onclick = () => selectRig(rigStep === "prepare" ? "inspect" : "prepare");
  el("rigShowTrials").onclick = () => {
    selectRig("review", !comparing);
    if (comparing) el("rtRefresh").click();
  };

  function renderRig() {
    const { preview, skeleton, inspected, invalid, pending, trial } = state;
    const prepare = rigStep === "prepare", inspect = rigStep === "inspect";
    const review = rigStep === "review";
    const mode = channel.value;
    const agent = mode === "agent_bundle", api = mode === "tripo_api";
    const ready = !!data.rig_input_meta_exists && (!api || data.rig_input_glb_exists);
    const done = [], disabled = [];
    if (skeleton) done.push("prepare");
    else disabled.push("inspect");
    if (inspected && !invalid) done.push("inspect");
    if (!preview && !trial && !comparing) disabled.push("review");
    rigNav(rigStep, done, disabled);

    el("rigGoAssemble").hidden = !prepare || data.character_blend_exists;
    el("rigPrepare").hidden = !prepare || !data.character_blend_exists;
    el("rigCheck").hidden = !inspect;
    el("rigInspection").hidden = !inspect;
    el("rigGoExpr").textContent = state.hasExpressions ? "去试演表情 →" : "动作满意，去做表情 →";
    el("rigReview").hidden = !review || comparing;
    el("rigGuide").classList.toggle("guide-playback", review && !comparing);
    el("rigShowTrials").hidden = !skeleton || (comparing && !preview);
    el("rigShowTrials").textContent = comparing ? "返回当前版" : trial ? "查看试做版本" : "试做另一版绑定";
    el("rigContinue").hidden = review || !skeleton;
    el("rigContinue").textContent = prepare ? "查看已有骨架" : "更换骨架或准备任务包";
    trials.hidden = !comparing;
    trials.open = comparing;
    el("rigRunApiBtn").hidden = !!pending || !ready;
    el("rigImport").hidden = !ready;
    el("rigAgentBundleBtn").hidden = !agent || !!pending;
    el("rigSync").hidden = !pending;
    el("rigMethodName").textContent = agent ? "Agent 任务包" : api ? "Tripo API" : "本地 FBX";
    emphasize("rigExportInputBtn", !ready && !pending);
    emphasize("rigExportInputBtn2", !ready && !pending);
    emphasize("rigImport", ready && !pending);
    emphasize("rigDryRunBtn", ready && !pending);
    emphasize("rigInspectBtn", !inspected && !invalid);
    emphasize("rigFixBundleBtn", invalid);
    el("rigGoReview").hidden = !preview || !inspected || invalid;
    emphasize("rigBuildVrmBtn", inspected && !invalid && !preview);
    el("rigBuildVrmBtn").hidden = !!invalid;
    el("rigBuildVrmBtn").textContent = preview ? "重新绑定并替换预览" : "绑定模型并生成动作预览";
    el("rigInspectBtn").textContent = inspected ? "重新检查骨架" : "生成骨架对照图";
    const trialOnly = el("rigTrialMode").checked;
    el("rigAgentBundleBtn").textContent = trialOnly ? "准备试做绑定任务包" : "准备绑骨与物理任务包";
    if (comparing) {
      describe("rig", "试做模式 · 保留当前版", preview ? "对照两版动作" : "先验收试做的绑定",
        preview ? "选择试做版和对照版本，打开只读验收。检查抬手、跑步和下蹲，确认采用后才替换当前绑定。"
          : "刷新候选后打开只读验收。只有一版也能单独查看，确认采用后才写入当前项目。");
    } else if (review) {
      describe("rig", "已有动作预览", "看看角色动起来的效果",
        "切换下方动作，观察肩膀、腿形和衣物跟随。只想调整局部时，可以在返工副本上修改。");
    } else if (inspect) {
      describe("rig", inspected ? "已有骨架对照图" : "已收到骨架",
        invalid ? "先处理无效的骨架校正" : "检查关节是否对齐",
        invalid ? "请重新校正或停用无效校正，再进行绑定。"
          : !inspected ? "对照全身、双手和双脚，看看关节是否贴合造型。生成对照图不会改变模型。"
          : "切换下方视角，核对全身、手指和脚趾转轴。" + (preview ? "重新绑定可能覆盖表情与物理，请优先试做。" : "绑定后可以用动作检验关节和衣物。"));
    } else if (!data.character_blend_exists) {
      describe("rig", "等待工作模型", "先把角色组装好", "回到贴图与比例，组装模型并检查头身比例。");
    } else if (pending) {
      describe("rig", "已有云端任务", "先取回绑骨结果", "同步会查询原任务并取回已完成的骨架，不会再次下单。");
    } else if (agent) {
      describe("rig", trialOnly ? "仅试做 · 保留当前版" : preview ? "已有预览 · 重新制作" : "模型已就绪",
        trialOnly ? "先试做一版绑定" : "让角色动起来",
        (preview && !trialOnly ? "重新制作可能覆盖已有表情和物理。" : "让 Agent 准备骨架并设置衣物摆动。") +
        "首轮绑定后按动作参照修形，使用宿主内置生图。生成任务包本身不扣费。");
    } else {
      describe("rig", api ? "Tripo API" : "本地导入", !ready ? "先导出绑骨模型" : api ? "核对绑骨任务" : "导入骨架",
        !ready ? "导出不带头发和饰品的模型，保存骨架与当前身体的比例关系。"
          : api ? "先预检参数。付费提交会把绑骨模型上传到所选站点。" : "请选择与当前角色比例匹配的 FBX，只读取骨骼位置。");
    }
  }

  function renderExpr() {
    const { preview, editable, label, hasExpressions } = state;
    const polish = preview && editable && (hasExpressions || !state.partial);
    if (!polish && exprStep === "polish") exprStep = state.expr;
    const make = exprStep === "make", review = exprStep === "review";
    exprNav(exprStep, data.vrm_check?.base_expression_count === 13 ? ["make"] : [],
      !preview ? ["review", "polish"] : polish ? [] : ["polish"]);
    const backupOnly = !editable && data.pre_expressions_backup_exists;
    el("exprGoRig").hidden = !make || editable || backupOnly;
    el("exprMake").hidden = !make || !(editable || backupOnly);
    el("exprAgentBundleBtn").hidden = !editable && !backupOnly;
    el("exprMethod").open = !!backupOnly;
    el("exprMethodName").textContent = backupOnly ? "按确认图从表情前备份制作" : "表情设定与补充要求";
    el("exprAgentNotesInput").closest("label").hidden = !editable;
    el("exprReview").hidden = !review;
    el("exprGuide").classList.toggle("guide-playback", review);
    el("exprResume").hidden = !state.partial || !editable;
    el("exprGoRelease").hidden = state.partial;
    el("exprPolish").hidden = !polish;
    el("exprRepair").hidden = exprStep !== "polish";
    el("frOpen").hidden = make || !editable || !preview;
    if (make && backupOnly) {
      describe("expr", "仅找到表情前备份", "从备份重新生成表情",
        "请先让 Agent 核对备份是否适合当前模型，再按已确认的设定图制作。");
    } else if (make && !editable) {
      describe("expr", "缺少可编辑模型", "先完成绑骨与物理", "制作表情需要第五阶段的可编辑工程，只有预览文件时可以试演。");
    } else if (make) {
      describe("expr", hasExpressions ? label : "已绑骨 · 可制作表情",
        hasExpressions ? "重新制作表情" : "让角色有自己的表情",
        hasExpressions ? "重做前请确认第一阶段的六张表情图。只改眼线、嘴角或眼神时，建议使用局部精修。"
          : "先确认第一阶段的六种表情图，再按图制作。试演时核对神态、侧面和动作。");
    } else if (review) {
      describe("expr", label, "检查表情与口型",
        "试试眨眼、微笑和说话，再从侧面看眼角和嘴角。绑定数量只能说明进度，仍需检查实际效果。");
    } else {
      describe("expr", "保留当前版", "只改不满意的地方",
        "在返工副本中说明要调整的表情和希望保留的细节。完成后对照两版，确认接受才写回。");
    }
  }

  return {
    update(s, jobs, reset = false) {
      const next = vrmProgress(s, jobs);
      // In the read-only viewer the production pipeline never loads. Keep the
      // original inspection controls there, with the renderer owning readiness.
      if (!state) {
        el("rigGuide").inert = el("exprGuide").inert = false;
        for (const [slot, id] of [["rigMotionAction", "motionReview"], ["exprInspectAction", "exprInspect"]]) {
          el(slot).append(el(id));
          emphasize(id, true);
        }
      }
      if (!state || reset || state.rig !== next.rig || (comparing && !next.skeleton)) {
        rigStep = next.rig;
        comparing = rigStep === "review" && !next.preview;
      }
      if (!state || reset || state.expr !== next.expr || state.editable !== next.editable) exprStep = next.expr;
      data = s;
      state = next;
      if (reset && (el("rigGuide").offsetHeight || el("exprGuide").offsetHeight)) {
        el("vrmRigPanel").parentElement.scrollTop = 0;
      }
      renderRig();
      renderExpr();
    },
    renderRig,
    selectRig,
  };
}

// A viewport choice never selects geometry for release. Count serialized primitives
// in the active scene, before Three.js makes extra passes for outlines.
export function previewTriangles(doc) {
  const scene = doc.scenes[doc.scene ?? 0];
  let total = 0;
  function visit(i) {
    const node = doc.nodes[i];
    if (node.mesh != null) for (const p of doc.meshes[node.mesh].primitives) {
      const count = doc.accessors[p.indices ?? p.attributes.POSITION].count;
      if ((p.mode ?? 4) === 4) total += Math.floor(count / 3);
      else if (p.mode === 5 || p.mode === 6) total += Math.max(0, count - 2);
    }
    node.children?.forEach(visit);
  }
  scene.nodes?.forEach(visit);
  return total;
}

export function previewVersions(files, candidates = []) {
  const versions = [];
  const master = files.vrm_master || (files.vrm_preview !== files.release_vrm && files.vrm_preview);
  if (master) versions.push({key:"master", label:"制作母版", url:master});
  if (files.release_vrm) versions.push({key:"release", label:"当前发布版", url:files.release_vrm});
  for (const row of candidates) {
    if (!row.stale) versions.push({key:row.workspace,
      label:"减面候选 " + row.workspace.slice(0,8) + " · " + row.actual.toLocaleString("en-US") + (row.met ? "" : "（未达标）")});
  }
  return versions;
}

export async function checkedPreview(url, expected) {
  const response = await fetch(url, { cache: "no-store" });
  if (!response.ok) throw new Error("无法读取验收文件");
  const blob = await response.blob();
  const digest = await crypto.subtle.digest("SHA-256", await blob.arrayBuffer());
  const sha = [...new Uint8Array(digest)].map(n => n.toString(16).padStart(2, "0")).join("");
  if (sha !== expected) throw new Error("验收文件已变化，请刷新检查后重新打开。");
  return blob;
}
