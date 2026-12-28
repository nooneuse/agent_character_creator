// SPDX-License-Identifier: Apache-2.0
import { reviewSettings } from "./agent_review.js";

const CONFIGURABLE_PROVIDERS = ["tokenhub", "tripo_cn", "tripo_global", "gemini", "openai"];

function readTextFile(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result || ""));
    reader.onerror = () => reject(new Error("读取本地密钥文本文件失败"));
    reader.readAsText(file, "utf-8");
  });
}

function sourceBadgeLabel(info) {
  if (!info) return { cls: "pending", text: "未知" };
  if (info.configured) {
    if (info.source === "env") return { cls: "approved", text: `已就绪 · 环境变量 (${info.source_detail})` };
    if (info.source === "env_file") return { cls: "approved", text: "已就绪 · ENV 文件路径" };
    if (info.source === "config_file") return { cls: "approved", text: "已就绪 · 本地密钥文件" };
    return { cls: "approved", text: "已就绪" };
  }
  if (info.file_exists === false && info.configured_key_file) {
    return { cls: "needs_fix", text: "文件不存在" };
  }
  if (info.error) {
    return { cls: "needs_fix", text: "配置异常" };
  }
  return { cls: "pending", text: "未配置" };
}

export function createSettingsController({ onUpdated }) {
  const modal = document.getElementById("settingsModal");
  const closeBtn = document.getElementById("settingsCloseBtn");
  const cancelBtn = document.getElementById("settingsCancelBtn");
  const saveBtn = document.getElementById("settingsSaveBtn");
  const saveStatus = document.getElementById("setSaveStatus");
  const settingsDot = document.getElementById("settingsDot");

  const defaultImgSelect = document.getElementById("setDefaultImgProv");
  const defaultModelSelect = document.getElementById("setDefaultModelProv");
  const priceLookup = document.getElementById("setAgentPriceLookup");
  const blenderBinInput = document.getElementById("setBlenderBinInput");
  const blenderStatus = document.getElementById("setBlenderStatus");
  const providersContainer = document.getElementById("setProvidersContainer");
  const configPathNote = document.getElementById("setConfigPathNote");

  let latestPayload = null;
  let draftProviders = {};

  function updateTopbarDot(providers) {
    if (!settingsDot || !providers) return;
    const anyReady = CONFIGURABLE_PROVIDERS.some((k) => Boolean(providers[k]?.configured));
    settingsDot.classList.toggle("ok", anyReady);
  }

  function renderModal(payload) {
    latestPayload = payload;
    const settings = payload.settings || {};
    const providers = payload.providers || {};
    const blender = payload.blender || {};
    updateTopbarDot(providers);

    defaultImgSelect.value = settings.defaults?.image_provider || "tripo_cn";
    const modelProvider = settings.defaults?.model_provider || "tokenhub";
    defaultModelSelect.value = modelProvider === "manual_web" ? "tripo_web_cn" : modelProvider;
    priceLookup.checked = settings.defaults?.agent_price_lookup === true;
    blenderBinInput.value = settings.blender_bin || "";
    blenderStatus.textContent = blender.exists
      ? `当前检测到可用 Blender：${blender.active_bin}`
      : `当前未检测到有效 Blender 可执行文件（${blender.active_bin || "未找到"}）`;
    blenderStatus.className = `settings-path-preview ${blender.exists ? "" : "err"}`;
    configPathNote.textContent = `本地配置文件：${payload.config_path || "local/config.json"}（仅保存在本地，不提交 Git）`;

    draftProviders = {};
    providersContainer.innerHTML = "";

    CONFIGURABLE_PROVIDERS.forEach((key) => {
      const info = providers[key] || {};
      const cfg = settings.providers?.[key] || {};
      draftProviders[key] = {
        key_file: cfg.key_file || "",
        base_url: cfg.base_url || "",
      };

      const card = document.createElement("div");
      card.className = "settings-provider-card";

      const head = document.createElement("div");
      head.className = "settings-provider-head";

      const title = document.createElement("div");
      title.className = "settings-provider-title";
      const caps = (info.capabilities || []).map((c) => `<span class="grp-chip">${c}</span>`).join("");
      title.innerHTML = `<span>${info.label || key}</span>${caps}`;

      const badge = document.createElement("span");
      const badgeSpec = sourceBadgeLabel(info);
      badge.className = `status-pill ${badgeSpec.cls}`;
      badge.textContent = badgeSpec.text;

      head.appendChild(title);
      head.appendChild(badge);
      card.appendChild(head);

      const keyRow = document.createElement("div");
      keyRow.className = "settings-key-row";

      const pathInput = document.createElement("input");
      pathInput.type = "text";
      pathInput.value = draftProviders[key].key_file;
      pathInput.placeholder = `密钥文件路径（如 ~/Documents/${key}_key.txt 或留空用 ${info.env_var || "环境变量"}）`;
      pathInput.addEventListener("input", () => {
        draftProviders[key].key_file = pathInput.value.trim();
      });

      const importLabel = document.createElement("label");
      importLabel.className = "ghost-btn small-btn file-btn";
      importLabel.textContent = "导入 .txt";
      const fileInput = document.createElement("input");
      fileInput.type = "file";
      fileInput.accept = ".txt,.key,text/plain";
      fileInput.hidden = true;
      fileInput.addEventListener("change", async () => {
        const file = fileInput.files?.[0];
        fileInput.value = "";
        if (!file) return;
        saveStatus.textContent = `正在导入 ${key} 密钥文件到 local/keys/…`;
        saveStatus.className = "save-status";
        try {
          const text = await readTextFile(file);
          const res = await fetch("/api/settings/import-key-file", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ provider: key, filename: file.name, content: text }),
          });
          const out = await res.json();
          if (!res.ok) throw new Error(out.error || `HTTP ${res.status}`);
          renderModal(out);
          saveStatus.textContent = `已导入 ${file.name} 到 local/keys/${key}_key.txt（仅本地保存）`;
          saveStatus.className = "save-status ok";
          onUpdated?.(out);
        } catch (err) {
          saveStatus.textContent = `导入失败：${err.message || err}`;
          saveStatus.className = "save-status err";
        }
      });
      importLabel.appendChild(fileInput);

      const clearBtn = document.createElement("button");
      clearBtn.type = "button";
      clearBtn.className = "ghost-btn small-btn";
      clearBtn.textContent = "清除";
      clearBtn.addEventListener("click", async () => {
        saveStatus.textContent = `正在清除 ${key} 文件路径设置…`;
        saveStatus.className = "save-status";
        try {
          const res = await fetch("/api/settings/clear-key", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ provider: key, delete_managed_file: true }),
          });
          const out = await res.json();
          if (!res.ok) throw new Error(out.error || `HTTP ${res.status}`);
          renderModal(out);
          saveStatus.textContent = `已清除 ${key} 的密钥文件路径设置`;
          saveStatus.className = "save-status ok";
          onUpdated?.(out);
        } catch (err) {
          saveStatus.textContent = `清除失败：${err.message || err}`;
          saveStatus.className = "save-status err";
        }
      });

      keyRow.appendChild(pathInput);
      keyRow.appendChild(importLabel);
      keyRow.appendChild(clearBtn);
      card.appendChild(keyRow);

      const preview = document.createElement("div");
      preview.className = `settings-path-preview ${info.error ? "err" : ""}`;
      if (info.error) {
        preview.textContent = `解析提示：${info.error}`;
      } else if (info.configured) {
        const pathTxt = info.resolved_path ? `解析路径：${info.resolved_path} · ` : "";
        preview.textContent = `${pathTxt}已识别密钥（长度 ${info.key_length || 0} 字符，明文已屏蔽）`;
      } else {
        preview.textContent = `未配置文件；也可使用环境变量 ${info.env_var || "-"}${
          info.key_file_env ? ` 或 ${info.key_file_env}` : ""
        }`;
      }
      card.appendChild(preview);

      if (info.default_base_url) {
        const baseInput = document.createElement("input");
        baseInput.type = "text";
        baseInput.value = draftProviders[key].base_url;
        baseInput.placeholder = `可选自定义 Base URL（默认 ${info.default_base_url}）`;
        baseInput.addEventListener("input", () => {
          draftProviders[key].base_url = baseInput.value.trim();
        });
        card.appendChild(baseInput);
      }

      providersContainer.appendChild(card);
    });
  }

  async function refresh() {
    const res = await fetch("/api/settings");
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const payload = await res.json();
    renderModal(payload);
    return payload;
  }

  function closeModal() {
    modal.classList.add("hidden");
    saveStatus.textContent = "";
  }

  closeBtn.addEventListener("click", closeModal);
  cancelBtn.addEventListener("click", closeModal);
  modal.addEventListener("click", (ev) => {
    if (ev.target === modal) closeModal();
  });

  saveBtn.addEventListener("click", async () => {
    saveBtn.disabled = true;
    saveStatus.textContent = "正在校验路径并保存到 local/config.json…";
    saveStatus.className = "save-status";
    try {
      const res = await fetch("/api/settings", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          defaults: {
            image_provider: defaultImgSelect.value,
            model_provider: defaultModelSelect.value,
            agent_price_lookup: priceLookup.checked,
          },
          blender_bin: blenderBinInput.value.trim(),
          providers: draftProviders,
        }),
      });
      const out = await res.json();
      if (!res.ok) throw new Error(out.error || `HTTP ${res.status}`);
      renderModal(out);
      saveStatus.textContent = "已保存。查价设置对新生成的任务包生效。";
      saveStatus.className = "save-status ok";
      onUpdated?.(out);
    } catch (err) {
      saveStatus.textContent = `保存失败：${err.message || err}`;
      saveStatus.className = "save-status err";
    } finally {
      saveBtn.disabled = false;
    }
  });

  return {
    async open() {
      reviewSettings();
      saveStatus.textContent = "";
      modal.classList.remove("hidden");
      try {
        await refresh();
      } catch (err) {
        saveStatus.textContent = `读取设置失败：${err.message || err}`;
        saveStatus.className = "save-status err";
      }
    },
    syncFromPayload(providers, defaults) {
      updateTopbarDot(providers);
      if (latestPayload && defaults) {
        latestPayload.settings = { ...(latestPayload.settings || {}), defaults };
      }
    },
    refresh,
  };
}
