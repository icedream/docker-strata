# docker-strata

Numbered patches and the container recipe for the site's Strata builds, applied onto a pinned
upstream snapshot. The applied tree is the content of the matching `icedream-*` branch on
`github.com/icedream/strata`; the build is the `Dockerfile.hip` recipe that tree carries.

## Layout

```
build.env     pins: upstream repo + release + commit, build flags
rocm.env      the ROCm base image, digest-pinned, checked against EXPECTED_HIPBLASLT
build.sh      variant table + local build entry point
patches/      0001-*.patch ... applied in numeric order onto the pinned upstream commit
.github/workflows/build.yml   builds every variant on push and on workflow_dispatch
```

## Patch conventions

One numbered patch per change, applied in numeric order; the count applied selects the variant.
A patch ported from an upstream PR carries an `Upstream-PR:` trailer with that PR's full URL. A
patch that is the site's own work carries no trailer at all. Generate new patches with `git
format-patch` from the fork branch.

## Variants

| Variant | Patches | Inkling engine | Tag suffix |
| --- | --- | --- | --- |
| `plain` | 1 | built | `-hip-gfx1100` |
| `looped` | 2 | built | `-looped-hip-gfx1100` |
| `q4lite` | 9 | not built | `-q4lite-hip-gfx1100` |

The plain image is a `flash_next` geometry build and refuses the Qwen4 GGUF packs; patch 2
compiles the looped-core adapter (`--loop-adapter`) into that geometry, patch 3 switches the
compiled geometry to `q4_lite`, patch 4 adds the serve guard ported from the PR named in its
trailer, patch 5 adds the int8 prompt kernels for i-quant down projections (upstream #8473), which a
mixed-type pack needs to read its prompts at full speed, and patch 6 switches the HIP dequant kernels
to the wide form and vectorizes the packed Q8_0 path (upstream #8430). Patches 7 and 8 add LoRA
adapter loading: 7 is upstream #3267, which adapts the projections that write the residual, and 8
extends it to the sparse-attention layers' q, k and v projections. Patch 9 adds the `bf16e6`
PLE table format, a lossless BF16 n-gram table that spends one byte a value on sign and mantissa
and six bits on the exponent, with `terminal/tools/ple_bf16_pack.py` to write one. The loop hook
is inert unless the build sets `BUILD_LOOP=1`, the guard is inert unless a run config sets
`tool_loop_max_repeats`, and an adapter only costs kernels when one is loaded and covers a
projection, so one `q4lite` image serves every Qwen4 pack. The former `q4lite-guard`
suffix is gone.

## Building

CI builds every variant and pushes to the registry in `build.env` (`ghcr.io/icedream/strata`).
Locally:

```sh
./build.sh build q4lite my-version
./build.sh build q4lite my-version --push   # needs registry credentials
```

## Rolling to a new upstream release

1. Carry the patch set onto the new release in the fork, as `icedream-<release>` and, when
   applicable, `icedream-<release>-guard`.
2. Update `build.env` and regenerate the numbered patches from the fork branch; re-check the
   variant table.
3. Re-check `EXPECTED_HIPBLASLT` against the new base image, and repin the digest if the base
   changed.
