// SPDX-License-Identifier: Apache-2.0
import test from "node:test";
import assert from "node:assert/strict";
import { candidateChannels, candidateRequest, candidateRoute, isCandidateApi, segmentRoute, segmentChannels, isSegmentApi } from "../web/candidate_channels.js";

test("legacy browser and API projects keep their old route until explicitly switched", () => {
  assert.deepEqual(candidateRoute("manual_web"), { mode: "agent", provider: "tripo_web_cn" });
  assert.equal(candidateRoute("tripo_web_global", "studio").provider, "tripo_global");
  assert.equal(candidateRoute("tripo_web_cn", "studio").provider, "tripo_cn");
  assert.equal(Object.keys(candidateChannels).filter(isCandidateApi).length, 3);
  for (const provider of Object.keys(candidateChannels)) {
    assert.equal(candidateRoute(provider).mode, isCandidateApi(provider) ? "studio" : "agent");
    assert.deepEqual(candidateRoute(provider, "agent"), { mode: "agent", provider });
  }
});

test("browser packages ignore hidden API fields and never carry billing confirmation", () => {
  const browser = candidateRequest("agent", "tripo_web_global", "body", 8);
  assert.deepEqual(browser, { provider: "tripo_web_global", role: "body", expected_revision: 8, confirmed: false });
  assert.throws(() => candidateRequest("studio", "tripo_web_cn", "head", 9));
});

test("share API settings, keeping private URLs only on the direct TokenHub request", () => {
  const opts = { model: "demo", quad: false, faceLimit: "14000", seed: "0", texture: false, urls: " https://a \r\nhttps://b" };
  for (const provider of ["tripo_global", "tripo_cn", "tokenhub"]) {
    const agent = candidateRequest("agent", provider, "head", 9, opts);
    const studio = candidateRequest("studio", provider, "head", 9, opts);
    assert.equal(agent.model_seed, 0);
    assert.equal(agent.face_limit, 14000);
    assert.equal(agent.pbr, false);
    assert.equal(agent.confirmed, false);
    assert.ok(!("public_urls" in agent));
    assert.deepEqual(studio, provider === "tokenhub" ? { ...agent, public_urls: ["https://a", "https://b"] } : agent);
  }
});

test("segmentation keeps local and web routes on Agent and offers only Tripo APIs in Studio", () => {
  assert.deepEqual(segmentRoute("tokenhub"), { mode: "agent", provider: "agent_local" });
  assert.deepEqual(segmentRoute("manual_web"), { mode: "agent", provider: "tripo_web_cn" });
  assert.equal(segmentRoute("tripo_web_global", "studio").provider, "tripo_global");
  assert.equal(segmentRoute("tripo_cn").mode, "studio");
  for (const key of Object.keys(segmentChannels)) {
    assert.deepEqual(segmentRoute(key, "agent"), { provider: key, mode: "agent" });
    assert.ok(isSegmentApi(segmentRoute(key, "studio").provider));
  }
});
