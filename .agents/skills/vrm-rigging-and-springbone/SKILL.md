---
name: vrm-rigging-and-springbone
description: Build or review Stage 5 VRM 1.0 skeletons, skin weights and SpringBone physics. Use for joint corrections, pose checks, garment motion, attachment tracking and local rig repairs before or after expression work.
---
<!-- SPDX-License-Identifier: Apache-2.0 -->

# Stage 5 rigging and motion review

With a [Studio stage approval](../../../docs/stage-approval.md), check live scope and use `approvals` for covered uploads and paid tasks without asking again. The ordinary approval and submission steps below apply when no grant is active.

Identify the project, requested result and features to preserve. Use the latest `expected_revision` for writes. Pause writes and reconcile conflicts.

- **Review an existing VRM** directly in Studio. Verify the actual file and SHA-256. For a read-only bundle, check its scope, report observations and stop.
- **Skeleton-only task**. Use matching local inputs for [skeleton checks](references/skeleton-checks.md). Report missing inputs, check suspect joints and apply only requested corrections. Leave weights and previews untouched.
- **Repair approved work** in a [rework workspace](../../../docs/rework.md). Edit only selected copies. Keep the working scene and preview paired. Compare the model diff and matching frames, including protected expressions and gaze. Leave acceptance to the user.
- **Agent binding trial**. Follow the [per-character plan](../../../docs/agent-rigging.md) after checking inputs. Inspect the mesh inventory, joint locations, connected parts and garment seams. List existing trials and use the current template. Define what should move together, select a surface region and state the reason and regression poses. Keep experimental joint edits in the plan. Use `rig/plan` to try the complete plan, check the resulting audit and compare the exported VRMs at identical frames. Recheck previous successes and record regressions. Stop before adoption on a trial-only request. Use rework for local edits to a finished character.
- **First build or requested rebuild** starts from approved Stage 4 `work/character.blend`. Check assembly warnings and Stage 3 assignments. Verify `rig_handoff` attachment and motion expectations on the actual rig. Preview [overwrite impact](../../../docs/stage-impact.md) separately for `rig/export-input` and `rig/build-vrm`. Submit approved options with the current revision and `impact_token`.

## Preserve plausible body motion first

Start and finish with the complete outfit visible. Could a plausibly posed body fit inside it throughout the motion? The same priority applies when no inner body mesh exists. If fitted jeans supply the leg silhouette, protect that silhouette as part of the leg. Never flatten it to clear an outer skirt. Allow natural soft-tissue deformation and intentional compression in the design. A thickness change alone cannot decide whether a pose is valid.

Check joints, shape, seams and left/right independence before mounts, loose fabric and secondary motion. Hiding a separate occluder is optional. Keep the surface showing the limb visible. If hiding a part leaves a void, restore it and inspect adjacent contours, joint paths and neighboring frames. Mark insufficient evidence as unverified. An empty view cannot establish a pass.

For hip, leg or skirt work compare [body shape in motion](references/deformation.md#body-shape-in-motion) against the baseline through a partial squat, deep squat, run and forward bend. Compare physics off and on. Never shrink limbs or limit joint motion to reduce clipping. If the body regresses, retain the better limb deformation and work on the outer garment. Report residual clipping separately.

## Build from verified inputs

Reuse matching FBX and alignment metadata. For missing inputs or job recovery see [rig delivery](references/rig-delivery.md). Route external APIs and keys through Local Core. Preflight with `confirmed=false`. Show provider, endpoint, input version, parameters and task count. Submit only with user approval and `confirmed=true`. Verify the recorded `provider_task_id` and sync before retrying.

Use only bone positions from the external rig. Preserve local geometry, UVs, materials and groups. Run [skeleton checks](references/skeleton-checks.md) against the body and both hands **before** transfer. Resolve missing or ambiguous matches and investigate mesh issues. For a build, correct verified alignment problems on copies, recheck and proceed to transfer. Use the CC0 donor and standard VRM humanoid mapping.

Check [weight and pose evidence](references/deformation.md) for zero unweighted or fallback vertices, dominant weights on all ten fingertip bones and sleeve isolation. For pulling or gaps, inspect [hand strain and seams](../../../docs/deformation.md) during motion. Check [SpringBone and attachment evidence](references/springs-and-attachments.md) for actual collider links, chain centers and intended motion.

## Verify the exported result

Check T-pose, both fists, walking, physics off/on and reset. For skirts verify the default `center = hips`, [weights](../../../docs/skirt-weights.md) and [matching frames](../../../docs/skirt-dynamics.md) through stride, recovery, stationary left/right drag and sudden stop. Inspect clipping, folding and settling on the mesh. Verify [attachment points](../../../docs/attachment-tracking.md) against their intended surfaces.

During production, fix clear defects on working copies and repeat the failing pose. Keep file identity, camera and frame details with the evidence. Show the user the result and remaining issues. Lead with the interactive read-only viewer when available. List frame-specific comparisons separately. Hand off matching `work/character_vrm_ready.blend` and `exports/avatar_preview.vrm`. Before [Stage 6](../vrm-facial-expressions/SKILL.md), check that any pre-expression backup still matches the accepted rig.
