// SPDX-License-Identifier: Apache-2.0

export const candidateChannels = {
  tripo_web_cn: "Tripo 网页 · 国内站",
  tripo_web_global: "Tripo 网页 · 国际站",
  tripo_cn: "Tripo API · 国内站",
  tripo_global: "Tripo API · 国际站",
  tokenhub: "腾讯云 TokenHub API",
};

export function isCandidateApi(provider) {
  return ["tripo_cn", "tripo_global", "tokenhub"].includes(provider);
}

// Old projects used manual_web for the same CN browser task.
export function candidateRoute(provider, mode) {
  if (!Object.hasOwn(candidateChannels, provider)) provider = "tripo_web_cn";
  if (mode !== "agent" && mode !== "studio") mode = isCandidateApi(provider) ? "studio" : "agent";
  if (mode === "studio" && !isCandidateApi(provider)) {
    provider = provider === "tripo_web_global" ? "tripo_global" : "tripo_cn";
  }
  return { mode, provider };
}

export function candidateRequest(mode, provider, role, revision, options) {
  const payload = { provider, role, expected_revision: revision, confirmed: false };
  if (!isCandidateApi(provider)) {
    if (mode !== "agent") throw new Error("请选择 API 通道。");
    return payload;
  }
  const { model, quad, faceLimit, texture, seed, urls } = options;
  Object.assign(payload, { model, quad, face_limit: Number(faceLimit || 25000), texture, pbr: texture });
  if (seed !== "") payload.model_seed = Number(seed);
  if (mode === "studio" && provider === "tokenhub") {
    payload.public_urls = urls.split(/\r?\n/).map(url => url.trim()).filter(Boolean);
  }
  return payload;
}

export const segmentChannels = {
  agent_local: "Agent 本地自行拆件",
  tripo_web_cn: candidateChannels.tripo_web_cn,
  tripo_web_global: candidateChannels.tripo_web_global,
  tripo_cn: candidateChannels.tripo_cn,
  tripo_global: candidateChannels.tripo_global,
};

export function isSegmentApi(provider) {
  return provider === "tripo_cn" || provider === "tripo_global";
}

export function segmentRoute(provider, mode) {
  if (provider === "manual_web") provider = "tripo_web_cn";
  if (!Object.hasOwn(segmentChannels, provider)) provider = "agent_local";
  if (!mode) mode = isSegmentApi(provider) ? "studio" : "agent";
  if (mode === "studio" && !isSegmentApi(provider)) {
    provider = provider === "tripo_web_global" ? "tripo_global" : "tripo_cn";
  }
  return { mode, provider };
}
