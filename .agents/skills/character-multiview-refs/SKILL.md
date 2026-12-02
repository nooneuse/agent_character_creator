---
name: character-multiview-refs
description: Generate, clean, align, visually verify, and register the 8 orthographic modeling views (head_front/left/back/right + body_front/left/back/right) from character concept art into a project manifest.
---
<!-- SPDX-License-Identifier: Apache-2.0 -->

# Stage 1: Orthographic Multiview Reference Sheets (`character-multiview-refs`)

Use this skill whenever preparing modeling reference images for a character from concept art (supporting both Codex and Antigravity, with automatic fallback to external/web image tools on quota limits).

## 1. Prerequisites & Coordinate Convention

1. Inspect the character project manifest first (`python3 -m server.cli project-get --id <id>`) and note the current `revision`. If no project exists yet, create it (`project-create`) and register the concept art under `concept_three_view` (`asset-register`).
2. Inspect the concept art visually and lock an **Asymmetric Details Checklist** before generating any view:
   - Eye colors (heterochromia: note character's **right eye** vs **left eye** explicitly).
   - Single-side hairpins, ahoge direction, ribbons, back bows, tail shape.
   - Single-side leg/arm accessories (thigh garters, asymmetrical socks, cuffs).
3. **Strict Character-Perspective Left / Right Convention**:
   - `left` = character's **own left side** faces the camera (profile faces toward the **left** edge of the frame).
   - `right` = character's **own right side** faces the camera (profile faces toward the **right** edge of the frame).

## 2. Hard Rules for Head 4-View Generation (Anti-Jellyfish Rule)

All 4 head views (`head_front`, `head_left`, `head_back`, `head_right`) must be pure solid `#FFFFFF` white background, crisp orthographic anime cel-shading, neutral closed-mouth expression, and **NO neck, NO shoulders, NO clothes**.

- **`head_front` & `head_back`**: Generated from the concept sheet (`head_back` may also reference `head_front` for exact color/hairpin lock).
- **`head_left` & `head_right` (CRITICAL — DO NOT ATTACH `head_front`)**:
  - Image generators frequently copy the front-view wide symmetric lower hair mass if given `head_front`, causing hair to billow forward under the chin (creating a hollow "jellyfish helmet" in 3D that intersects the chest).
  - Reference **ONLY** the concept sheet's side-profile silhouette (horizontally mirrored for the opposite side), and explicitly constrain: empty pure `#FFFFFF` space below and forward of the chin/jawline, with long back hair falling strictly behind the ear and back of the head.

## 3. Hard Rules for Body 4-View Generation (Anti-Zombie-Arm Rule)

All 4 body views (`body_front`, `body_left`, `body_back`, `body_right`) must be full-body centered on pure `#FFFFFF`, **completely headless with a slender neck ending in a clean flat horizontal cut**, zero hair touching neck/shoulders/back, and clear white separation between sleeves, torso, and skirt.

- **Pose consistency between front/back and side views (CRITICAL)**:
  - If `body_front` and `body_back` use a **relaxed 45° A-pose** (arms angled outward at sides), `body_left` / `body_right` MUST show the near arm hanging naturally **straight down along the torso/hip centerline** (true 90° orthographic projection of A-pose). NEVER prompt "extend arm forward toward viewer" unless front/back arms are actually raised to 90° horizontal T-pose—otherwise side arms stick out in front of the chest ("zombie arms") and confuse 3D reconstruction.
- **High-symmetry side view trick (Mirror + Targeted Inpaint)**:
  - When left and right sides differ only by one small single-side accessory (e.g., a thigh garter on one leg), generate ONLY one side view cleanly (`body_right`), create a pixel-exact mirror with Blender:
    ```bash
    /Applications/Blender.app/Contents/MacOS/Blender --background --factory-startup \
      --python blender/align_views.py -- mirror \
      --input <body_right> --output <body_left_raw_mirror.png>
    ```
  - Then run a single **targeted image-edit prompt** on `<body_left_raw_mirror.png>` to remove only that accessory while keeping pose, fingertips, clothing, and silhouette identical. Avoid pixel-heuristic erasing on overlapping hand/skirt areas, and avoid generating the second side from scratch.

## 4. Quota / HTTP 429 Fallback Workflow

- Use the host's built-in image tool (`image-generator` in Antigravity or native image tool in Codex) when available.
- If image generation hits a rate limit (e.g., HTTP 429) or fails after 1–2 attempts:
  1. Do NOT keep retrying failing paid/rate-limited calls.
  2. Provide the user ready-to-copy English orthographic prompts (front, left, right, back) paired with exact upload instructions (which reference images to attach for each view).
  3. Inspect user-returned images directly via `read_file` before proceeding.

## 5. Local Neck Cleanup, Alignment, Overview QA & Registration

1. If `body_back` retains a small chin/jaw stub above the collar, normalize it cleanly from `body_front` instead of regenerating:
   ```bash
   /Applications/Blender.app/Contents/MacOS/Blender --background --factory-startup \
     --python blender/align_views.py -- transplant-neck \
     --front <body_front> --back <body_back> --output <body_back_clean.png>
   ```
2. Normalize all 8 views onto uniform `900×1200` `#FFFFFF` canvases and build a `2×4` contact sheet (`head_*` top row, `body_*` bottom row):
   ```bash
   /Applications/Blender.app/Contents/MacOS/Blender --background --factory-startup \
     --python blender/align_views.py -- align \
     --view head_front=... --view head_left=... --view head_back=... --view head_right=... \
     --view body_front=... --view body_left=... --view body_back=... --view body_right=... \
     --out-dir <aligned_dir> --overview <overview.png>
   ```
3. Visually inspect `<overview.png>` (and any edited view like `body_left` / `body_back`) with `read_file` to confirm cross-view height, asymmetry, pose, and clean white backgrounds.
4. Register all 8 aligned PNGs into `projects/<id>/project.json` (remember `--expected-revision` if concurrency applies):
   ```bash
   python3 -m server.cli asset-register --id <id> --slot <slot> --file <aligned_dir>/<slot>.png
   ```
5. Present the `2×4` overview to the user for confirmation before moving to `tripo-multiview-candidates`.
