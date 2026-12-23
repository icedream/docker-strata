#!/bin/sh
# Build the site's Strata images from the numbered patches in patches/ and patches/nemochonk/.
# Modes: patch-count | patch-range | patch-dir | repo | sha | dockerfile | suffix | args | build
set -eu
cd "$(dirname "$0")"
. ./build.env
. ./rocm.env

MODE=${1:?mode required: patch-count | patch-range | patch-dir | repo | sha | dockerfile | suffix | args | build}
VARIANT=${2:?variant required}
# A variant names the patches it applies and the tree they apply to. The first three build the main
# engine from the pinned release; nemochonk builds the standalone engine from the NemoChonk branch,
# because the main engine's STRATA_BUILD_NEMOCHONK is CUDA-only.
VARIANT_REPO=$UPSTREAM_REPO
VARIANT_SHA=$UPSTREAM_SHA
PATCH_DIR=patches
PATCH_FROM=1
case "$VARIANT" in
  plain)        PATCHES=2; INKLING=1; LOOP=0; DOCKERFILE=Dockerfile.hip; SUFFIX=-hip-gfx1100 ;;
  looped)       PATCHES=3; INKLING=1; LOOP=1; DOCKERFILE=Dockerfile.hip; SUFFIX=-looped-hip-gfx1100 ;;
  q4lite)       PATCHES=10; INKLING=0; LOOP=0; DOCKERFILE=Dockerfile.hip; SUFFIX=-q4lite-hip-gfx1100 ;;
  nemochonk)
                if [ ! -r ./nemochonk.env ]; then
                  echo "nemochonk variant requires nemochonk.env" >&2; exit 2
                fi
                . ./nemochonk.env
                PATCH_DIR=patches/nemochonk
                PATCH_FROM=1; PATCHES=5; INKLING=0; LOOP=0; DOCKERFILE=Dockerfile.nemochonk-hip; SUFFIX=-nemochonk-hip-gfx1100
                VARIANT_REPO=$NEMOCHONK_REPO; VARIANT_SHA=$NEMOCHONK_SHA ;;
  *) echo "unknown variant '$VARIANT' (plain | looped | q4lite | nemochonk)" >&2; exit 2 ;;
esac

case "$MODE" in
  patch-count) echo "$PATCHES" ;;
  patch-range) echo "$PATCH_FROM $PATCHES" ;;
  patch-dir)   echo "$PATCH_DIR" ;;
  repo)        echo "$VARIANT_REPO" ;;
  sha)         echo "$VARIANT_SHA" ;;
  dockerfile)  echo "$DOCKERFILE" ;;
  suffix)      echo "$SUFFIX" ;;
  args)
    VERSION=${3-}
    REVISION=${4-}
    cat <<EOF
ROCM_IMAGE=$ROCM_IMAGE
HIP_ARCHITECTURES=$HIP_ARCHITECTURES
BUILD_VISION=$BUILD_VISION
BUILD_INKLING=$INKLING
BUILD_LOOP=$LOOP
EXPECTED_HIPBLASLT=$EXPECTED_HIPBLASLT
IMAGE_VERSION=$VERSION$SUFFIX
IMAGE_REVISION=$REVISION
EOF
    ;;
  build)
    VERSION=${3:?version required}
    shift 3
    PUSH=
    if [ "${1-}" = "--push" ]; then PUSH=1; fi
    WORK=$(mktemp -d)
    trap 'rm -rf "$WORK"' EXIT
    git clone --quiet --filter=blob:none "$VARIANT_REPO" "$WORK/strata"
    ( git -C "$WORK/strata" checkout -q "$VARIANT_SHA" ) || {
      git -C "$WORK/strata" fetch -q origin "$VARIANT_SHA"
      git -C "$WORK/strata" checkout -q FETCH_HEAD
    }
    # Patches are a range, not a count from one: a variant whose tree is not the pinned release starts
    # at its own first patch and leaves the main engine's patches unapplied.
    for p in $(ls "$PATCH_DIR"/*.patch | sed -n "${PATCH_FROM},${PATCHES}p"); do
      git -C "$WORK/strata" am -q "$PWD/$p"
    done
    REVISION=$(git -C "$WORK/strata" rev-parse HEAD)
    # shellcheck disable=SC2046
    docker buildx build \
      --file "$WORK/strata/$DOCKERFILE" \
      $( ./build.sh args "$VARIANT" "$VERSION" "$REVISION" | sed 's/^/--build-arg /' ) \
      --tag "$REGISTRY:$VERSION$SUFFIX" \
      ${PUSH:+--push} \
      "$WORK/strata"
    ;;
esac
