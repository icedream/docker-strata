# docker-strata

Numbered patches and the container recipe for the site's Strata builds, applied onto a pinned
upstream snapshot. The applied tree is the content of the matching `icedream-*` branch on
`github.com/icedream/strata`; the build is the `Dockerfile.hip` recipe that tree carries.

## Layout

```
build.env     shared and main-engine pins
nemochonk.env NemoChonk source repo, ref, and commit
rocm.env      the ROCm base image, digest-pinned, checked against EXPECTED_HIPBLASLT
build.sh      variant table + local build entry point
patches/      main-engine patches, applied in numeric order onto the pinned upstream commit
patches/nemochonk/  NemoChonk patches, applied to the standalone NemoChonk source tree
.github/workflows/build.yml   plans affected variants on push and selected variants on dispatch
.github/workflows/image.yml   builds one selected variant
```

## Patch conventions

One numbered patch per change, applied in numeric order; the range applied selects the variant.
A patch ported from an upstream PR carries an `Upstream-PR:` trailer with that PR's full URL. A
patch that is the site's own work carries no trailer at all. Patches already covered upstream are
dropped. Generate new patches with `git format-patch` from the fork branch.

## Variants

| Variant | Patches | Inkling engine | Tag suffix |
| --- | --- | --- | --- |
| `plain` | 1 to 2 | built | `-hip-gfx1100` |
| `looped` | 1 to 3 | built | `-looped-hip-gfx1100` |
| `q4lite` | 1 to 10 | not built | `-q4lite-hip-gfx1100` |
| `nemochonk` | 1 to 5 in `patches/nemochonk/` | not built | `-nemochonk-hip-gfx1100` |

`nemochonk` builds the standalone engine from `nemochonk.env` and applies patches 1 to 5. The main
engine's `STRATA_BUILD_NEMOCHONK` requires native CUDA, so AMD uses the standalone project
([engine PR #10138][pr10138]). GPU arbitration stays in the pool's `wait-for-vram` helper, not in
these patches.

## Main-engine patch index

| Patch | Purpose | Source |
| --- | --- | --- |
| [0001](patches/0001-hip-image-recipe.patch) | HIP image and entrypoint recipe | Site-specific |
| [0002](patches/0002-bf16e6-ple.patch) | Lossless BF16e6 PLE tables | Site-specific |
| [0003](patches/0003-looped-core.patch) | Looped core for `flash_next` geometry | [PR #7673][pr7673] |
| [0004](patches/0004-q4lite-geometry.patch) | `q4_lite` geometry for Qwen4 GGUFs | Site-specific |
| [0005](patches/0005-tool-loop-guard.patch) | Stop repeated no-progress tool loops | [PR #963][pr963] |
| [0006](patches/0006-dequant-wide.patch) | Wide HIP dequant and `Q8_0` vectorization | [PR #8430][pr8430] |
| [0007](patches/0007-lora-adapter.patch) | Load and switch LoRA adapter GGUFs | [PR #3267][pr3267] |
| [0008](patches/0008-lora-qkv.patch) | Apply LoRA to QSA q/k/v projections | Site extension of [PR #3267][pr3267] |
| [0009](patches/0009-lora-select.patch) | Select LoRA adapters per request | Site-specific |
| [0010](patches/0010-lora-listing.patch) | Publish loaded adapters on `/v1/models` | Site-specific |

## NemoChonk patch index

| Patch | Purpose | Source |
| --- | --- | --- |
| [0001](patches/nemochonk/0001-nemochonk-image.patch) | NemoChonk HIP image recipe | Site-specific |
| [0002](patches/nemochonk/0002-nemochonk-prefix-cache-opt-in.patch) | Make prompt-prefix reuse opt-in | Site-specific |
| [0003](patches/nemochonk/0003-nemochonk-hip-mmproj-fast.patch) | Fast Pixtral mmproj path on HIP | Site-specific |
| [0004](patches/nemochonk/0004-nemochonk-hip-fp8-guard.patch) | Exclude FP8 LT GEMM from HIP builds | Site-specific |
| [0005](patches/nemochonk/0005-nemochonk-tool-json-errors.patch) | Repair missing list closers; report other malformed calls at stop | [PR #11230][pr11230] plus site-specific error handling |

Patch numbers link to the full rationale and adaptation history. `Site-specific` means the patch has
no `Upstream-PR` trailer. Looping, the tool-loop guard, and LoRA kernels are inert unless enabled by
their build flag, run setting, or adapter.

[pr963]: https://github.com/Niko1221/Strata/pull/963
[pr3267]: https://github.com/Niko1221/Strata/pull/3267
[pr7673]: https://github.com/Niko1221/Strata/pull/7673
[pr8430]: https://github.com/Niko1221/Strata/pull/8430
[pr10138]: https://github.com/Niko1221/Strata/pull/10138
[pr11230]: https://github.com/Niko1221/Strata/pull/11230

## Building

CI plans affected variants on push and selected variants on workflow_dispatch, then dispatches
`image.yml` for each selected variant. Manual dispatches require explicit variants and an explicit
version when pushing images.

Locally:

```sh
./build.sh build q4lite my-version
./build.sh build q4lite my-version --push   # needs registry credentials
```

## Rolling to a new upstream release

1. Carry the patch set onto the new release in the fork, as `icedream-<release>` and, when
   applicable, `icedream-<release>-guard`.
2. Update `build.env` (and `nemochonk.env` for NemoChonk source changes) and regenerate the numbered
   patches from the fork branch; re-check the variant table and patch directories.
3. Re-check `EXPECTED_HIPBLASLT` against the new base image, and repin the digest if the base
   changed.

Main carry processes `patches/` only. NemoChonk source and patch updates are handled separately in
`nemochonk.env` and `patches/nemochonk/`.
