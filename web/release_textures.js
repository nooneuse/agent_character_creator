// SPDX-License-Identifier: Apache-2.0
const regions = { head: "头部", hair: "头发", upper_body: "上身", lower_body: "下身", accessories: "独立饰品", other: "其他" };
const profiles = {
  lossless: ["无损优化 · 推荐", "合并相同图像数据，重新压缩 PNG。像素和尺寸不变。"],
  original: ["原始品质", "保留 Blender 导出的原始 VRM，不处理贴图。"],
  quality: ["品质优先", "头发长边最高 4K，上下身和独立饰品 2K。保留头部原图，不将 PNG 转为 JPEG。"],
  compact: ["轻量优先", "头发长边最高 2K，上下身和独立饰品 1K。保留头部原图，其余符合条件的颜色贴图尝试 JPEG 90。"],
  custom: ["自定义", "分别设置长边上限和 JPEG 质量。共用贴图按更高要求处理，原格式可避免 PNG 转为 JPEG。"],
};
const size = n => (n / 1048576).toFixed(1) + " MiB";

function showReport(container, report) {
  container.replaceChildren();
  if (!report || !profiles[report.options?.mode]) return;
  const { before_bytes: before, after_bytes: after, images, duplicates, resized } = report;
  const title = document.createElement("strong"), note = document.createElement("div");
  title.textContent = size(before) + " → " + size(after);
  note.textContent = profiles[report.options.mode][0].split(" ·")[0] + " · 节省 " +
    (100 * (1 - after / before)).toFixed(1) + "% · 去重 " + duplicates + " 份 · 缩小 " + resized + " 张";
  container.append(title, note);
  if (!images?.length) return;
  const details = document.createElement("details"), summary = document.createElement("summary");
  summary.textContent = "查看逐图处理结果";
  details.append(summary);
  const reasons = { thumbnail: "头像", data: "数据贴图", alpha: "透明材质", channels: "保留通道",
    format: "保留格式", no_gain: "保留较小原图", eyes: "眼部细节" };
  for (const image of images) {
    const row = document.createElement("div");
    const area = image.regions.map(r => regions[r]).join(" / ") || "其他";
    const dims = image.before && image.after ? image.before.join("×") +
      (image.before.join() === image.after.join() ? "" : " → " + image.after.join("×")) : "";
    row.textContent = ["#" + image.indices.join(" + "), area, dims, image.mime.split("/")[1].toUpperCase(),
      reasons[image.protected]].filter(Boolean).join(" · ");
    details.append(row);
  }
  container.append(details);
}

export function geometryLabel(workspace, count) {
  const name = workspace ? "候选 " + workspace.slice(0, 8) : "母版";
  return count ? name + " · " + count.toLocaleString("en-US") + " 面" : name;
}

export function setupReleaseTextures(project) {
  const get = id => document.getElementById("relTexture" + id);
  const mode = get("Mode"), grid = get("Grid"), preview = get("Preview"), result = get("Result");
  const link = get("Compare"), status = get("Status");
  const fields = {};
  for (const [key, [label]] of Object.entries(profiles)) mode.add(new Option(label, key));
  function select(label, options) {
    const field = document.createElement("select");
    field.setAttribute("aria-label", label);
    for (const [value, text] of options) field.add(new Option(text, value));
    return field;
  }
  for (const [key, label] of Object.entries(regions)) {
    const side = select(label + "长边", [[0, "原尺寸"], [4096, "4K"], [2048, "2K"], [1024, "1K"], [512, "512"]]);
    const jpeg = select(label + "编码", [[0, "原格式"], ...[95, 90, 85, 80, 75].map(q => [q, "JPEG " + q])]);
    grid.append(label, side, jpeg);
    fields[key] = { side, jpeg };
  }
  function collect() {
    const options = { mode: mode.value };
    if (mode.value === "custom") {
      options.regions = {};
      for (const [key, { side, jpeg }] of Object.entries(fields)) {
        options.regions[key] = { max_size: Number(side.value), jpeg_quality: Number(jpeg.value) };
      }
    }
    return options;
  }
  let generation = 0, geometry;
  const selection = () => geometry ? { geometry } : {};
  function choose(workspace, count, viewer) {
    geometry = workspace;
    get("Source").textContent = "本次发布 · " + geometryLabel(geometry, count);
    get("Viewer").hidden = get("Master").hidden = !geometry;
    if (viewer) get("Viewer").href = viewer;
    else get("Viewer").removeAttribute("href");
    refresh();
  }
  get("Master").onclick = () => choose();
  function refresh() {
    generation++;
    get("Hint").textContent = profiles[mode.value][1];
    grid.hidden = mode.value !== "custom";
    preview.hidden = mode.value === "original";
    link.hidden = true;
    status.textContent = "";
    result.replaceChildren();
  }
  get("Box").addEventListener("change", refresh);
  preview.onclick = async () => {
    const { id, revision } = project(), token = ++generation;
    const active = () => token === generation && id === project().id && revision === project().revision;
    preview.disabled = true;
    link.hidden = true;
    result.replaceChildren();
    status.textContent = "正在本地试压高清预览，请稍候…";
    try {
      const response = await fetch("/api/projects/" + encodeURIComponent(id) + "/release-textures", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ action: "preview", expected_revision: revision, ...selection(), texture_compression: collect() }),
      });
      const data = await response.json();
      if (!active()) return;
      if (!response.ok) throw Error(data.error || "试压失败");
      showReport(result, data.texture_compression);
      link.href = data.static_comparison.url;
      link.hidden = false;
      status.textContent = "预览试压完成，正式版以导出结果为准。";
    } catch (error) {
      if (active()) status.textContent = error.message;
    } finally {
      preview.disabled = false;
    }
  };
  function sync(data) {
    const options = data?.release_meta?.texture_compression;
    mode.value = Object.hasOwn(profiles, options?.mode) ? options.mode : "lossless";
    for (const [key, { side, jpeg }] of Object.entries(fields)) {
      const rule = options?.regions?.[key];
      side.value = rule?.max_size ?? 0;
      const quality = rule?.jpeg_quality ?? 0;
      if (![...jpeg.options].some(o => Number(o.value) === quality)) jpeg.add(new Option("JPEG " + quality, quality));
      jpeg.value = quality;
    }
    choose();
    const check = data?.release_check;
    get("Delivered").textContent = check?.geometry ? "已导出 · " +
      geometryLabel(check.geometry.workspace, check.triangles) : "";
    showReport(get("Final"), check?.texture_compression);
  }
  return { sync, collect, choose, selection };
}
