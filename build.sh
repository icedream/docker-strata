#!/bin/sh
# Build the site's Strata images from the numbered patches in patches/.
# Modes: patch-count <variant> | dockerfile <variant> | suffix <variant> | args <variant> <version> <revision> | build <variant> <version> [--push]
set -eu
cd "$(dirname "$0")"
. ./build.env
. ./rocm.env

MODE=${1:?mode required: patch-count | dockerfile | args | build}
VARIANT=${2:?variant required}
case "$VARIANT" in
  plain)        PATCHES=1; INKLING=1; LOOP=0; DOCKERFILE=Dockerfile.hip; SUFFIX=-hip-gfx1100 ;;
  looped)       PATCHES=2; INKLING=1; LOOP=1; DOCKERFILE=Dockerfile.hip; SUFFIX=-looped-hip-gfx1100 ;;
  q4lite)       PATCHES=3; INKLING=0; LOOP=0; DOCKERFILE=Dockerfile.hip; SUFFIX=-q4lite-hip-gfx1100 ;;
  q4lite-guard) PATCHES=4; INKLING=0; LOOP=0; DOCKERFILE=Dockerfile.hip; SUFFIX=-q4lite-guard-hip-gfx1100 ;;
  *) echo "unknown variant '$VARIANT' (plain | looped | q4lite | q4lite-guard)" >&2; exit 2 ;;
esac

case "$MODE" in
  patch-count) echo "$PATCHES" ;;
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
    WORK=$(mktemp -d)
    trap 'rm -rf "$WORK"' EXIT
    git clone --quiet --filter=blob:none "$UPSTREAM_REPO" "$WORK/strata"
    ( git -C "$WORK/strata" checkout -q "$UPSTREAM_SHA" ) || {
      git -C "$WORK/strata" fetch -q origin "$UPSTREAM_SHA"
      git -C "$WORK/strata" checkout -q FETCH_HEAD
    }
    for p in $(ls patches/*.patch | head -n "$PATCHES"); do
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
