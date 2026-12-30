#!/usr/bin/env bash
# Check out the public FOCUS billing datasets used to train and evaluate the model.
#
#   bash data/fetch_datasets.sh            # the versions pinned in this repo
#   bash data/fetch_datasets.sh --update   # move to the latest upstream versions
#
# The data repos are git submodules under data/sources/ (see data/README.md).
# Both are shallow; the Microsoft toolkit (about 1 GB) is also a sparse, blob-less
# clone holding only its open-data folder. Large files are Git LFS objects. They
# are downloaded here directly rather than with `git lfs pull`, which lists the
# whole tree and would pull every blob of the partial clone. Each file is checked
# against the SHA-256 in its LFS pointer at the pinned commit.
set -euo pipefail
export GIT_LFS_SKIP_SMUDGE=1

ROOT="$(git -C "$(dirname "$0")" rev-parse --show-toplevel)"
cd "$ROOT"

FOCUS=data/sources/focus-sample-data
TOOLKIT=data/sources/finops-toolkit
TOOLKIT_SPARSE=(/.gitattributes /LICENSE /src/open-data/)

# submodule | owner/repo | path inside it (LFS files only)
LFS_FILES=(
  "$FOCUS|FinOps-Open-Cost-and-Usage-Spec/FOCUS-Sample-Data|FOCUS-1.0/focus_data_table.csv.gz"
  "$TOOLKIT|microsoft/finops-toolkit|src/open-data/dataset-examples/EA-Cost-FOCUS_1.0.csv"
)

update=false
case "${1:-}" in
  --update) update=true ;;
  "") ;;
  *) echo "usage: $0 [--update]" >&2; exit 2 ;;
esac

init_focus() {
  git submodule update --init --depth 1 "$FOCUS"
}

init_toolkit() {
  if [[ ! -e "$TOOLKIT/.git" ]]; then
    # Clone blob-less and set the sparse paths before anything is checked out,
    # then let `git submodule update` check out the pinned commit.
    git submodule init "$TOOLKIT"
    rmdir "$TOOLKIT" 2>/dev/null || true
    git clone --filter=blob:none --no-checkout --depth 1 \
      --branch "$(git config -f .gitmodules "submodule.$TOOLKIT.branch")" \
      "$(git config -f .gitmodules "submodule.$TOOLKIT.url")" "$TOOLKIT"
    git -C "$TOOLKIT" sparse-checkout set --no-cone "${TOOLKIT_SPARSE[@]}"
    git submodule absorbgitdirs "$TOOLKIT"
  fi
  git submodule update --depth 1 "$TOOLKIT"
}

fetch_lfs_file() {
  local sub=$1 repo=$2 path=$3
  local target="$sub/$path" commit pointer oid store
  commit=$(git -C "$sub" rev-parse HEAD)
  pointer=$(git -C "$sub" show "HEAD:$path")
  oid=$(sed -n 's/^oid sha256://p' <<<"$pointer")
  if [[ -z "$oid" ]]; then
    echo "ok (not LFS)  $target"
    return
  fi
  if [[ -f "$target" ]] && echo "$oid  $target" | sha256sum --check --status; then
    echo "ok (cached)   $target"
    return
  fi
  store="$(git -C "$sub" rev-parse --absolute-git-dir)/lfs/objects/${oid:0:2}/${oid:2:2}/$oid"
  if [[ ! -f "$store" ]] || ! echo "$oid  $store" | sha256sum --check --status; then
    echo "downloading   $target ($(sed -n 's/^size //p' <<<"$pointer") bytes)"
    mkdir -p "$(dirname "$store")"
    curl --fail --location --retry 3 --continue-at - --output "$store.part" \
      "https://media.githubusercontent.com/media/$repo/$commit/$path"
    if ! echo "$oid  $store.part" | sha256sum --check --status; then
      echo "checksum mismatch for $target; removing the partial file" >&2
      rm -f "$store.part"
      exit 1
    fi
    mv "$store.part" "$store"
  fi
  cp "$store" "$target"
  echo "ok            $target"
}

init_focus
init_toolkit

if $update; then
  before=$(git submodule status "$FOCUS" "$TOOLKIT")
  git submodule update --remote --depth 1 "$FOCUS" "$TOOLKIT"
  after=$(git submodule status "$FOCUS" "$TOOLKIT")
  if [[ "$before" == "$after" ]]; then
    echo "Already at the latest upstream versions."
  else
    echo "Updated:"
    git diff --submodule=log -- "$FOCUS" "$TOOLKIT" || true
    echo "Commit the new pins with: git add $FOCUS $TOOLKIT"
  fi
fi

for entry in "${LFS_FILES[@]}"; do
  IFS='|' read -r sub repo path <<<"$entry"
  fetch_lfs_file "$sub" "$repo" "$path"
done

echo "FOCUS versions available: $(cd "$FOCUS" && ls -d FOCUS-* | tr '\n' ' ')"
