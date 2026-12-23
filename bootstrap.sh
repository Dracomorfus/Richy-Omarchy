#!/usr/bin/env bash
set -euo pipefail

usage() {
  cat <<'EOF'
Usage:
  bootstrap.sh --repo HTTPS_URL --commit FULL_COMMIT [--dest PATH] [--yes] [--no-setup]

Fetches one pinned Git commit, verifies the checked-out commit ID, and creates a
new checkout without overwriting an existing path. The default destination is
~/Projects/Richy-Omarchy. A release must publish this script's SHA-256 and
provide its immutable download URL before it is used as a remote bootstrap.
Use --yes --no-setup to clone without a terminal, then run ./richy setup
interactively. Local Git directories are accepted for testing.
EOF
}

fail() {
  printf 'Richy bootstrap: %s\n' "$*" >&2
  exit 1
}

manual_packages() {
  local packages="$*"
  if command -v pacman >/dev/null 2>&1; then
    printf 'Manual steps: sudo pacman -S --needed -- %s\n' "$packages" >&2
  else
    printf 'Manual package names: %s\nInstall them with your distribution package manager, then retry.\n' \
      "$packages" >&2
  fi
}

choose_action() {
  local answer
  while true; do
    if ! read -r -p "$1 [install/skip/manual; default skip] " answer; then
      printf 'skip'
      return
    fi
    case "${answer,,}" in
      install|i|yes|y) printf 'install'; return ;;
      manual|m) printf 'manual'; return ;;
      ''|skip|s|no|n) printf 'skip'; return ;;
      *) printf 'Choose install, skip, or manual.\n' >&2 ;;
    esac
  done
}

python_ready() {
  [[ -x /usr/bin/python3 ]] \
    && /usr/bin/python3 -c 'import sys; raise SystemExit(sys.version_info < (3, 11))'
}

ensure_runtime() {
  local -a missing=()
  command -v git >/dev/null 2>&1 || missing+=(git)
  if [[ "$run_setup" == true ]] && ! python_ready; then
    missing+=(python)
  fi
  ((${#missing[@]} == 0)) && return

  printf 'Found:'
  command -v git >/dev/null 2>&1 && printf ' Git'
  python_ready && printf ' Python 3.11+'
  printf '\nMissing: %s\n' "${missing[*]}"
  if ! command -v omarchy >/dev/null 2>&1; then
    printf 'Omarchy package management is unavailable; nothing was installed.\n' >&2
    manual_packages "${missing[@]}"
    exit 2
  fi
  printf 'Install action: omarchy pkg add %s\n' "${missing[*]}"
  local action=install
  if [[ "$yes" != true ]]; then
    [[ -t 0 && -t 1 ]] || fail 'use an interactive terminal or pass --yes --no-setup.'
    printf 'This adds system packages. Nothing is installed until you confirm.\n'
    action=$(choose_action 'Install the missing bootstrap tools?')
  fi
  if [[ "$action" != install ]]; then
    printf 'No packages were installed.\n'
    manual_packages "${missing[@]}"
    exit 2
  fi
  omarchy pkg add "${missing[@]}"
  if [[ "$run_setup" == true ]] && ! python_ready; then
    fail 'Python 3.11+ is still missing after installation.'
  fi
  command -v git >/dev/null 2>&1 || fail 'Git is still missing after installation.'
}

repo=
commit=
dest="${HOME:?}/Projects/Richy-Omarchy"
yes=false
run_setup=true

while (($#)); do
  case "$1" in
    --repo)
      (($# >= 2)) || fail '--repo needs a URL or local test repository.'
      repo=$2
      shift 2
      ;;
    --commit)
      (($# >= 2)) || fail '--commit needs a full Git commit ID.'
      commit=${2,,}
      shift 2
      ;;
    --dest)
      (($# >= 2)) || fail '--dest needs a path.'
      dest=$2
      shift 2
      ;;
    --yes)
      yes=true
      shift
      ;;
    --no-setup)
      run_setup=false
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      fail "unknown option: $1"
      ;;
  esac
done

[[ -n "$repo" ]] || { usage >&2; fail 'choose a source repository.'; }
[[ "$commit" =~ ^[0-9a-f]{40}([0-9a-f]{24})?$ ]] || fail 'use a full 40- or 64-character commit ID.'
if [[ "$repo" == https://* ]]; then
  authority=${repo#https://}
  authority=${authority%%/*}
  if [[ "$authority" == *@* ]]; then
    fail 'do not embed credentials in the repository URL.'
  fi
  if [[ -z "$authority" || "$repo" == *[[:space:][:cntrl:]]* || "$repo" == *[\\?#]* ]]; then
    fail 'enter a valid HTTPS repository URL without a query or fragment.'
  fi
  protocol=https
elif [[ -d "$repo" ]]; then
  repo=$(cd -- "$repo" && pwd -P)
  protocol=file
else
  fail 'remote repositories must use HTTPS; a local source must be an existing directory.'
fi

[[ -n "$dest" ]] || fail 'choose a nonempty destination.'
while [[ "$dest" != / && "$dest" == */ ]]; do dest=${dest%/}; done
if [[ -e "$dest" || -L "$dest" ]]; then
  fail "destination already exists; keeping it: $dest"
fi

if [[ "$run_setup" == true && ( ! -t 0 || ! -t 1 ) ]]; then
  fail 'core setup needs a terminal. Use --yes --no-setup to clone unattended, then run ./richy setup.'
fi

ensure_runtime

if [[ "$yes" != true && ( ! -t 0 || ! -t 1 ) ]]; then
  fail 'use an interactive terminal or pass --yes --no-setup.'
fi

printf 'Source: %s\nPinned commit: %s\nDestination: %s\n' "$repo" "$commit" "$dest"
if [[ "$yes" != true ]]; then
  action=$(choose_action 'Create this verified checkout?')
  if [[ "$action" != install ]]; then
    if [[ "$action" == manual ]]; then
      printf 'Manual steps: git clone %q %q && git -C %q checkout --detach %q\n' \
        "$repo" "$dest" "$dest" "$commit"
    else
      printf 'Skipped. No files were written.\n'
    fi
    exit 0
  fi
fi

parent=$(dirname -- "$dest")
mkdir -p -- "$parent"
tmp=$(mktemp -d -- "$parent/.richy-bootstrap.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
if ! GIT_ALLOW_PROTOCOL="$protocol" git clone --quiet --no-checkout --no-local \
    --no-recurse-submodules -- "$repo" "$tmp/checkout"; then
  fail 'could not clone the source; check the URL, network and repository access. No destination was created.'
fi
if [[ $(git -C "$tmp/checkout" rev-parse --verify --quiet "$commit^{commit}") != "$commit" ]]; then
  fail "the pinned commit is unavailable in this repository. No destination was created."
fi
git -C "$tmp/checkout" checkout --quiet --detach "$commit"
actual=$(git -C "$tmp/checkout" rev-parse --verify HEAD)
[[ "$actual" == "$commit" ]] || fail "commit verification failed; expected $commit, got $actual."
[[ -f "$tmp/checkout/richy" && -x "$tmp/checkout/richy" && ! -L "$tmp/checkout/richy"
   && -d "$tmp/checkout/_tools" && ! -L "$tmp/checkout/_tools"
   && -f "$tmp/checkout/_tools/agent" && -x "$tmp/checkout/_tools/agent" && ! -L "$tmp/checkout/_tools/agent" ]] \
  || fail 'the pinned source is not a Richy checkout.'

if ! mv -nT -- "$tmp/checkout" "$dest" || [[ -e "$tmp/checkout" ]]; then
  fail "could not place the verified checkout without replacing the destination: $dest"
fi
printf 'Verified checkout installed at %s\n' "$dest"

if [[ "$run_setup" == true ]]; then
  if ! (cd -- "$dest" && ./richy setup --first-run); then
    printf 'Checkout kept at %s. Retry setup with: cd %q && ./richy setup\n' "$dest" "$dest" >&2
    exit 1
  fi

  if ! command -v tmux >/dev/null 2>&1; then
    printf 'Optional: Richy Terminal uses tmux.\n'
    if command -v omarchy >/dev/null 2>&1; then
      printf 'Install action: omarchy pkg add tmux\n'
      printf 'This adds a system package. Nothing is installed until you confirm.\n'
      action=$(choose_action 'Install tmux for Richy Terminal?')
      if [[ "$action" == install ]]; then
        if ! omarchy pkg add tmux || ! command -v tmux >/dev/null 2>&1; then
          printf 'tmux is still unavailable. You can start Richy without it.\n' >&2
        fi
      elif [[ "$action" == manual ]]; then
        manual_packages tmux
      else
        printf 'Skipped. You can add tmux later with `omarchy pkg add tmux`.\n'
      fi
    else
      printf 'Omarchy package management is unavailable; no packages were installed.\n'
      manual_packages tmux
    fi
  fi
fi

if [[ "$run_setup" != true ]]; then
  printf 'Next: cd %q && ./richy setup\n' "$dest"
elif command -v tmux >/dev/null 2>&1; then
  printf 'Next: cd %q && ./_tools/terminal\n' "$dest"
else
  printf 'Next: cd %q && ./_tools/agent\n' "$dest"
  printf 'Install tmux later to use the Richy Terminal profile.\n'
fi
