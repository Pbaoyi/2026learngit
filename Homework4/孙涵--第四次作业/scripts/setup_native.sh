#!/usr/bin/env bash
# Run in an active Python environment with matching PyTorch and CUDA toolkit.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
export MAX_JOBS="${MAX_JOBS:-2}"
export CMAKE_BUILD_PARALLEL_LEVEL="${CMAKE_BUILD_PARALLEL_LEVEL:-2}"
if [[ -z "${TORCH_CUDA_ARCH_LIST:-}" ]]; then
  TORCH_CUDA_ARCH_LIST="$(python -c 'import torch; print("%d.%d" % torch.cuda.get_device_capability())')"
  export TORCH_CUDA_ARCH_LIST
fi
mkdir -p third_party
prepare_dependency() {
  local url="$1" directory="$2" revision="$3"
  if [[ ! -e "$directory" ]]; then
    git clone --no-checkout "$url" "$directory"
    git -C "$directory" checkout --detach "$revision"
  elif [[ ! -d "$directory/.git" || "$(git -C "$directory" rev-parse HEAD)" != "$revision" ]]; then
    printf 'Expected a checkout at %s in %s. Existing directory left unchanged.\n' "$revision" "$directory" >&2
    exit 1
  fi
}
prepare_dependency https://github.com/TencentARC/FreeSplatter.git \
  "${SHOEBOX_FREESPLATTER_DIR:-third_party/FreeSplatter}" 70ef1ff0a8b618d80aab6eaad3cc580536da2ece
renderer=third_party/diff-gaussian-rasterization
prepare_dependency https://github.com/ashawkey/diff-gaussian-rasterization.git \
  "$renderer" 8829d14f814fccdaf840b7b0f3021a616583c0a1
git -C "$renderer" submodule update --init --recursive
python -m pip install --no-build-isolation --no-deps "$renderer"
python -c 'import torch; import diff_gaussian_rasterization; print("Renderer import OK")'
