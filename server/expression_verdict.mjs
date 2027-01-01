// SPDX-License-Identifier: Apache-2.0
// Describe the sealed observations. Only current, completed reports count.
export function expressionVerdict(plan, record, result) {
  if (!record.artComparison || result.state === "stale") return result;
  const pending = plan.method === "independent" && result.state !== "reviewed";
  // During recheck, open belongs to the previous sealed report. Keep the
  // current version's blockers visible, and label older ones for follow-up.
  const previous = result.history?.at(-1);
  const otherVersion = pending && previous && previous.version !== result.version;
  const previousOpen = otherVersion ? (result.open ?? []).map(f=>f.id) : [];
  const open = otherVersion ? [] : result.open ?? [];
  const issues = [...(record.structureIssues ?? []),
    ...open.filter(f=>!f.reviewGap && f.kind !== "art").map(f=>f.id)];
  const gaps = [...record.criticalGaps, ...(record.artGaps ?? []),
    ...open.filter(f=>f.reviewGap).map(f=>f.id)];
  const artIssues = open.filter(f=>f.kind === "art").map(({id,preset,role})=>({id,preset,role}));
  const targets = {};
  for (const [key,row] of Object.entries(record.artComparison)) {
    const differences = open.filter(f=>f.preset === key && f.role === row.role).map(f=>f.id);
    const evidence = !row.proof || row.result === "unverified" ? "insufficient" :
      row.sampling === "complete" && !row.manual ? "measured" : "manual";
    targets[key] = {role:row.role, maker:row.result, sampling:row.sampling, evidence, differences};
    if (evidence === "insufficient") gaps.push(key);
  }
  const different = artIssues.length > 0 || Object.values(targets).some(t=>t.maker === "different");
  const structure = issues.length ? "issues" : pending ? "pending" :
    record.criticalGaps.length || open.some(f=>f.reviewGap) ? "unverified" : "noIssuesReported";
  const delivery = issues.length ? "repair" : gaps.length ? "needsEvidence" :
    pending ? "pending" : different ? "difference" : "reviewComplete";
  // Existing consumers treat technicalClear as a combined gate. Never upgrade
  // a self check, an unverified target or a known difference to approval.
  if (result.technicalClear !== undefined && delivery !== "reviewComplete") result.technicalClear = false;
  return {...result, expressionReview:{structure, issues, targets, artIssues, gaps, pending, previousOpen, delivery}};
}
