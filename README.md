# docker-strata

Numbered patches and the container recipe for the site's Strata builds, applied onto a pinned
upstream snapshot. The applied tree is the content of the matching `icedream-*` branch on
`github.com/icedream/strata`; the build is the `Dockerfile.hip` recipe that tree carries.

## Layout

```
build.env     pins: upstream repo + release + commit, ROCm base by digest, build flags
build.sh      variant table + local build entry point
patches/      0001-*.patch ... applied in numeric order onto the pinned upstream commit
.github/workflows/build.yml   builds every variant on push and on workflow_dispatch
```

## Patch conventions

- One numbered patch per change, applied in numeric order; the count applied selects the variant.
- Every patch carries an `Upstream-PR:` trailer in its commit message: the full URL of the upstream
  PR the change was ported from, or `Upstream-PR: none` when there is no upstream counterpart
  (build recipes, geometry switches). Generate new patches with `git format-patch` from the fork
  branch so the trailer travels with the commit, and keep this rule when adding patches by hand.

## Variants

| Variant | Patches | Inkling engine | Tag suffix |
| --- | --- | --- | --- |
| `plain` | 1 | built | `-hip-gfx1100` |
| `q4lite` | 2 | not built | `-q4lite-hip-gfx1100` |
| `q4lite-guard` | 3 | not built | `-q4lite-guard-hip-gfx1100` |

`q4lite` exists because the plain image is a `flash_next` geometry build and refuses the Qwen4
GGUF packs; patch 2 switches the compiled geometry. `q4lite-guard` adds the ported serve guard
from the upstream pull request named in patch 3's trailer.

## Building

CI builds every variant and pushes to the registry in `build.env` (`ghcr.io/icedream/strata`,
public). Locally:

```sh
./build.sh build q4lite-guard my-version
./build.sh build q4lite-guard my-version --push   # needs registry credentials
```

## Rolling to a new upstream release

1. Carry the patch set onto the new release in the fork (`github.com/icedream/strata`), as
   `icedream-<release>` and, when applicable, `icedream-<release>-guard`.
2. Update `build.env` (release, commit SHA) and regenerate the numbered patches from the fork
   branch. Re-check the variant table: patch counts and the geometry switch move with upstream.
3. Bump the `EXPECTED_HIPBLASLT` check against the new base image, and repin the digest if the
   base changed.
