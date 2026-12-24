# core_pack — Provenance Record

**Pack:** `core_pack`  
**Version:** 1.0.1  
**Schema version:** 1  
**Approved:** pending for 1.0.1 (1.0.0 was approved 2026-04-20)  
**Approver:** pending for 1.0.1 (J, project lead, approved 1.0.0)

This file records the origin, transformation pipeline, and approval status of
every asset category in `core_pack`. It is the shipping-content provenance
manifest required by PR-13.

---

## Asset categories

### `character/` — body sprite and animation frames

| Attribute | Value |
|-----------|-------|
| Source | MapleStory v83 WZ character images (body, head, face, hair and equipment) from a local data dump, composited per frame; the outfit is `combinations/last_combo.json` |
| Transformation | `tools/importers/export_runtime_character_sprites.py`, which renders each frame with `tools/importers/render_character_frame.py`, face included → a PNG per pose, a sheet per animation and its JSON animation manifest |
| IP posture | Derived visual output, no raw WZ/NX committed |
| Notes | Frame anchors extracted from WZ navel metadata; pivots are floor-relative. Consult `docs/product/CONTENT_SCHEMA.md` for coordinate conventions. The face is baked into every picture (`faceMode: embedded`; the runtime has no face overlay), with the expression `manifest.json` maps to the pose (`visual.emotes`). The gift animation (`animations/gift*`) is exported from the same combo with no weapon, so the gift box fits between the hands. |
| Status | Waiting for the project lead's sign-off on 1.0.1 (1.0.0 was approved for V1 shipping on 2026-04-20) |

### `character/emotes/` — face overlay frames

| Attribute | Value |
|-----------|-------|
| Source | MapleStory v83 face WZ data (reference) |
| Transformation | Python emote export pipeline → PNG frames + `manifest.json` |
| IP posture | Derived visual output, no raw WZ/NX committed |
| Notes | The semantic `manifest.json` remains tracked. Workstation-local face PNG paths are not shipping dependencies and are rejected by the runtime. |
| Status | Optional only; not required by the V1 shipping closure |

### Portable missing-visual fallback — approved repository asset

| Attribute | Value |
|-----------|-------|
| Source | Existing tracked and approved `character/idle.png` composed character asset |
| Implementation | `scripts/visual/portable_buddy_fallback.gd` selects and fits the existing asset; `buddy_overlay.gd` renders it through `draw_texture_rect` |
| Runtime behavior | Preserves embedded face artwork and displays the tracked idle asset if selected visual content is missing or unusable |
| Generated graphics | None; the shipping path does not construct replacement eyes, faces, or emergency characters in code |
| Status | Required portable V1 fallback; this provenance statement does not resolve repository licensing or public-release authority |

### `character/animations/*.json` — animation manifests

| Attribute | Value |
|-----------|-------|
| Source | MapleStory v83 WZ action data (timing / frame structure reference) |
| Transformation | Python export pipeline; durations rounded to 20ms grid |
| IP posture | No proprietary timing data; values are re-derived measurements |
| Status | ✅ Approved for V1 shipping |

### `effects/` — overlay effect PNGs

| Attribute | Value |
|-----------|-------|
| Source | MapleStory v83 Effect.wz (visual reference) |
| Transformation | Baked to standalone PNG via Python export; no WZ binary committed |
| IP posture | Derived output only |
| Status | ✅ Approved for V1 shipping |

### `terrain/` — ground tile

| Attribute | Value |
|-----------|-------|
| Source | Original artwork (not derived from WZ) |
| Transformation | None — authored directly |
| Status | ✅ Approved for V1 shipping |

### `ui/` — UI chrome assets

| Attribute | Value |
|-----------|-------|
| Source | Original artwork |
| Transformation | None |
| Status | ✅ Approved for V1 shipping |

### `progression/bond_tiers.json` — progression data

| Attribute | Value |
|-----------|-------|
| Source | Original — authored by project |
| Transformation | None |
| Status | ✅ Approved for V1 shipping |

### `manifest.json` — pack manifest

| Attribute | Value |
|-----------|-------|
| Source | Original — authored by project |
| Schema | `schemaVersion: 1` per `docs/product/CONTENT_SCHEMA.md` |
| Status | ✅ Approved for V1 shipping |

---

## Promotion procedure

To promote a snapshot of `core_pack` to shipping:

1. Run the character/emote export pipeline and verify output in
   `content/core_pack/character/` and `content/core_pack/character/emotes/`.
2. Update `manifest.json` version field (semver bump).
3. Update this file: set **Approved** date and sign off under **Approver**.
4. Open a PR targeting main. CI `validate-content` must pass.
5. Merge. CI's exact positive PCK inventory and portable `SHA256SUMS` include
   every approved shipping dependency.

No WZ/NX or other proprietary binary files may be committed at any stage.
