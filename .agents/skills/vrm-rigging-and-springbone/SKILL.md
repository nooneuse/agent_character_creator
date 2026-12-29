---
name: vrm-rigging-and-springbone
description: Build or review Stage 5 VRM 1.0 skeletons, skin weights and SpringBone physics. Use for joint corrections, pose checks, garment motion, attachment tracking and local rig repairs before or after expression work.
---
<!-- SPDX-License-Identifier: Apache-2.0 -->

# Stage 5 rigging and motion review

With a [Studio stage approval](../../../docs/stage-approval.md), check live scope and use `approvals` for covered uploads and paid tasks without asking again. The ordinary approval and submission steps below apply when this stage has no active grant or unresolved order.

Identify the project, requested result and features to preserve. Use the latest `expected_revision` for writes. Pause writes and reconcile conflicts.

- **Review an existing VRM** directly in Studio. Verify the actual file and SHA-256. For a read-only bundle, check its scope, report observations and stop.
- **Skeleton-only task**. Use matching local inputs for [skeleton checks](references/skeleton-checks.md). Report missing inputs, check suspect joints and apply only requested corrections. Leave weights and previews untouched.
- **Repair approved work** in a [rework workspace](../../../docs/rework.md). Edit only selected copies. Keep the working scene and preview paired. Compare the model diff and matching frames, including protected expressions and gaze. Leave acceptance to the user.
- **Agent binding trial**. Follow the [per-character plan](../../../docs/agent-rigging.md) after checking inputs. Inspect the mesh inventory, joint locations, connected parts and garment seams. List existing trials and use the current template. Define what should move together, select a surface region and state the reason and regression poses. Keep experimental joint edits in the plan. Use `rig/plan` to try the complete plan, check the resulting audit and compare the exported VRMs at identical frames. Recheck previous successes and record regressions. Stop before adoption on a trial-only request. Use rework for local edits to a finished character.
- **First build or requested rebuild** starts from approved Stage 4 `work/character.blend`. Check assembly warnings and Stage 3 assignments. Verify `rig_handoff` attachment and motion expectations on the actual rig. Preview [overwrite impact](../../../docs/stage-impact.md) separately for `rig/export-input` and `rig/build-vrm`. Submit approved options with the current revision and `impact_token`.

## Preserve plausible body motion first

Use the [pose library](../../../docs/pose-references.md) for builds and repairs. Retrieve relevant observations with `poses list`, capture previews before overwriting them and use `poses compare` to revisit each pose. Record scoped feedback and repair evidence via `poses add` directly from the conversation. Never require manual labels or infer a pin from encouragement, relative progress or adoption. Read-only checks only list and compare.

Start and finish with the complete outfit visible. Could a plausibly posed body fit inside it throughout the motion? Correct faulty body deformation when in scope. Never sacrifice the character’s intended shape, limb contours or natural range of motion for garment fit, fewer intersections or steadier physics. Protect fitted clothing that defines a limb when no inner body mesh exists. Allow soft-tissue compression, intentional shaping and stylization.

Inspect the candidate alone first. Trace both contours past the ends of each edited region, then recheck in the original material if you used [动态轮廓](../../../docs/motion-library.md#动态轮廓). Check joints, seams and left/right independence before mounts, loose fabric and secondary motion. If hiding an outer layer leaves a void, restore it and inspect adjacent contours, joint paths and neighboring frames. Mark insufficient evidence as unverified.

For hip, leg or skirt work inspect [body shape in motion](references/deformation.md#body-shape-in-motion) through a partial squat, deep squat, run and forward bend with physics off and on. Apply the [hip and thigh pose priorities](references/deformation.md#hip-and-thigh-pose-priorities) to both descent and recovery. Judge delivery readiness independently, including on a first build. When a baseline exists, separately report improvements, regressions and inherited defects at matching frames. Unchanged defects still count. Address them within scope and flag the rest. If clothing improves at the body’s expense, keep the better body as a working reference, revisit the garment and report remaining intersections separately.

## Build from verified inputs

Reuse matching FBX and alignment metadata. For missing inputs or job recovery see [rig delivery](references/rig-delivery.md). Route external APIs and keys through Local Core. Preflight with `confirmed=false`. Show provider, endpoint, input version, parameters and task count. Submit only with user approval and `confirmed=true`. Verify the recorded `provider_task_id` and sync before retrying.

Use only bone positions from the external rig. Preserve local geometry, UVs, materials and groups. Run [skeleton checks](references/skeleton-checks.md) against the body, hands and feet **before** transfer. Resolve missing or ambiguous matches and investigate mesh issues. For a build, correct verified alignment problems on copies, recheck and proceed to transfer. Use the CC0 donor and standard VRM humanoid mapping.

Check [weight and pose evidence](references/deformation.md) for zero unweighted or fallback vertices, dominant weights on all ten fingertip bones and sleeve isolation. For upper-body work, check both [shoulder seams and palm edges](../../../docs/deformation.md) through arm raises and fist closure. Check [SpringBone and attachment evidence](references/springs-and-attachments.md) for actual collider links, chain centers and intended motion.

## Verify the exported result

Before handing over a first build, rebuild or trial, proactively inspect each exported VRM with the [full-body pose sheets and worked examples](../../../docs/rig-first-pass.md). Use `node server/rig_views.mjs MODEL.vrm NEW_DIR` or open **全身关键姿态** in the single-preview motion viewer. Match the SHA. Watch the complete outfit in motion, then inspect each region including both sides, reach and recovery. Check neighboring frames and off-target changes. Record findings and gaps by region, even without feedback or an earlier model. Generated sheets do not establish a pass. For a local repair, check the target and affected regions within scope.

For each build or trial, run the [profile scan](../../../docs/rig-profiles.md) in the same viewer or with `node server/rig_views.mjs MODEL.vrm NEW_DIR --profiles` in a separate evidence directory. Revisit persistent and single-frame signals from both sides. Distinguish natural contact and projection changes from structural collapse. Record missing coverage. No threshold establishes a defect or a pass.

Use [joint review](../../../docs/rig-joints.md) in the pose book or `node server/rig_views.mjs MODEL.vrm NEW_DIR --joints`. Start with the current rig's key poses and signal peaks. Probe specific frames where needed. Check the unmarked views, visible parts, depth, contact and moving sections together. A deep inner fold can be natural. Check outside support separately, even when surfaces touch. Leave ambiguous layers unverified. Compare the same pose in [historical references](../../../docs/pose-references.md) after independent inspection. Keep each P00 concern separate. Never trace a guide as a repair target or infer user approval.

Trace a suspicious reading with [结构定位](../../../docs/joint-structure.md) or `node server/rig_views.mjs MODEL.vrm NEW_DIR --structure MODE:SIDE:ZONE:FRAME`. Check the visible surface, original edge, neighbours, seam candidates and the same point across poses. Use the evidence to form a hypothesis. Weight differences alone cannot identify a cause. Never copy VRM indices to Blender.

Use the [weight trial](../../../docs/weight-trial.md) to test one bone pair in memory with `--weight-trial`. Check the original point, current contour, contact, neighbours and other key poses independently. Stop at observations and suggestions for inspection-only tasks. A direction alone is insufficient. For an authorised repair with a supported candidate, run `python3 -m server.joint_candidate` on the matching scene and preview in a fresh scratch directory. Include `--project` and `--expected-revision` for a project. Keep every trial independent. Inspect new structural cues, P00 and P0 risks, missing evidence and both full rigs before considering a draft. Never auto-apply it.

When two previews are available, run [关节变化](../../../docs/joint-diff.md) in the same-frame viewer or use `node server/rig_views.mjs BEFORE.vrm NEW_DIR --joint-diff AFTER.vrm --project ID --expected-revision N`. After looking at each rig independently, check both sets of peaks, key poses and recorded intervals on both versions. Track the old and new surface points in both directions. Keep occlusion, changed support, missing history and any unresolved P00 visible. Replay the recorded camera and physics separately. A vanished cue still needs verification.

Check T-pose, both fists, walking, physics off/on and reset. For skirts verify the default `center = hips`, [weights](../../../docs/skirt-weights.md) and [matching frames](../../../docs/skirt-dynamics.md) through stride, recovery, stationary left/right drag and sudden stop. Inspect clipping, folding and settling on the mesh. Verify [attachment points](../../../docs/attachment-tracking.md) against their intended surfaces.

During production, fix clear defects on copies. Recheck the failing pose, the surfaces actually changed, adjoining seams and previously good motions. Keep file identity, camera and frame details with the evidence. Show the user the result and remaining issues. Lead with the interactive read-only viewer when available. List frame-specific comparisons separately. Hand off matching `work/character_vrm_ready.blend` and `exports/avatar_preview.vrm`. Before [Stage 6](../vrm-facial-expressions/SKILL.md), check that any pre-expression backup still matches the accepted rig.
