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
patches/      0001-*.patch ... applied in numeric order onto the pinned upstream commit
.github/workflows/build.yml   builds affected variants on push and selected variants on dispatch
```

## Patch conventions

One numbered patch per change, applied in numeric order; the count applied selects the variant.
A patch ported from an upstream PR carries an `Upstream-PR:` trailer with that PR's full URL. A
patch that is the site's own work carries no trailer at all. Generate new patches with `git
format-patch` from the fork branch.

## Variants

| Variant | Patches | Inkling engine | Tag suffix |
| --- | --- | --- | --- |
| `plain` | 2 | built | `-hip-gfx1100` |
| `looped` | 3 | built | `-looped-hip-gfx1100` |
| `q4lite` | 11 | not built | `-q4lite-hip-gfx1100` |
| `nemochonk` | 12 to 15 | not built | `-nemochonk-hip-gfx1100` |

`nemochonk` is the exception to the "patches onto the pinned release" rule: the NemoChonk engine is not
upstream yet, so this variant builds the standalone engine from `NEMOCHONK_SHA` in `nemochonk.env` and
applies patches 12 to 15 to it. The main engine's `STRATA_BUILD_NEMOCHONK` requires native CUDA,
which is why the AMD path is the standalone project.

Four patches: the image recipe (12), which builds the standalone engine for the card's gfx target and
carries the terminal/serve tree with the Python dependencies server.py imports; prompt-prefix reuse as
opt-in (13) because the snapshots it restores are not provably the caller's own state; the Pixtral
encoder compiled for HIP instead of falling back to its CPU path (14); and the FP8 LT GEMM left out of
HIP builds, where it needs cuBLASLt and hardware this card does not have (15).

Everything else this variant needed has gone upstream: the HIP compatibility layer, the bf16 `__ldg`
and `__float2bfloat16_rn` spellings, the vision encode cache, and the cold-expert PCIe split's
`ExpertHit` fields.

The vision encode cache is not here because upstream has it (`--image-cache-mib`, keyed on a content
hash and refusing to cache a shrunk encode).

Patches that used to be here were dropped once upstream covered them: the HIP compatibility layer,
and a guard for the MTP verify rollback. Both compiled and behaved the same without them on the
pinned tree, so carrying them only put something between us and the next rebase.

What those five patches carry, beyond the HIP shims that make the engine compile at all (12) and the
image recipe (13): a rejected draft can no longer be rolled back from GDP history that outlives a
reset (14), prompt-prefix reuse is opt-in because the snapshots it restores are not provably the
caller's own state (15), and `wait-for-vram` holds a member's boot until the driver reports room on
the card, since a drained Pod does not mean released VRAM (16).

The plain image is a `flash_next` geometry build and refuses the Qwen4 GGUF packs; patch 2 adds the
`bf16e6` n-gram table format, which sits second so every variant reads those tables (one byte a value
for sign and mantissa, six bits for the exponent, written by
`terminal/tools/ple_bf16_pack.py`), patch 3 compiles the looped-core adapter (`--loop-adapter`) into
that geometry, patch 4 switches the compiled geometry to `q4_lite`, patch 5 adds the serve guard
ported from the PR named in its trailer, patch 6 adds the int8 prompt kernels for i-quant down
projections (upstream #8473), which a mixed-type pack needs to read its prompts at full speed, and
patch 7 switches the HIP dequant kernels to the wide form and vectorizes the packed Q8_0 path
(upstream #8430). Patches 8 and 9 add LoRA adapter loading: 8 is upstream #3267, which adapts the
projections that write the residual, and 9 extends it to the sparse-attention layers' q, k and v
projections. Patch 10 lets a request pick which of the loaded adapters it runs under
(`lora=all|none|TAG[,TAG]`): the tables are installed once as the union of every `--lora` file, and a
selection zeroes the rank blocks of the files it leaves out, because the captured graphs hold the
tables' addresses, coverage and launch geometry. The loop hook
is inert unless the build sets `BUILD_LOOP=1`, the guard is inert unless a run config sets
`tool_loop_max_repeats`, and an adapter only costs kernels when one is loaded and covers a
projection, so one `q4lite` image serves every Qwen4 pack. Patch 11 publishes the loaded adapters
on `/v1/models` (`params.lora`: the tags and the default selection), so a client can offer them per
session instead of learning the engine flags; it is inert without `--lora`. The former
`q4lite-guard` suffix is gone.

## Building

CI builds affected variants on push and selected variants on workflow_dispatch, pushing to the
registry in `build.env` (`ghcr.io/icedream/strata`). Manual dispatches require explicit variants and
an explicit version when pushing images.
Locally:

```sh
./build.sh build q4lite my-version
./build.sh build q4lite my-version --push   # needs registry credentials
```

## Rolling to a new upstream release

1. Carry the patch set onto the new release in the fork, as `icedream-<release>` and, when
   applicable, `icedream-<release>-guard`.
2. Update `build.env` (and `nemochonk.env` for NemoChonk source changes) and regenerate the numbered
   patches from the fork branch; re-check the variant table.
3. Re-check `EXPECTED_HIPBLASLT` against the new base image, and repin the digest if the base
   changed.
