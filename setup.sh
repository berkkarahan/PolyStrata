#!/bin/sh
# PolyStrata for macOS and Linux, following START-HERE.bat's bootstrap flow:
# reuse .venv, find/install Python, create .venv, then choose model, quantization and context.
# The launcher hands the choices and original arguments to the Mac or Linux installer.
cd "$(dirname "$0")" || exit 1
# the Terminal's sources and everything setup writes live in terminal/ (0.2.16 layout); an older clone's .venv moves there once
if [ -f terminal/setup.py ]; then
  [ -e terminal/.venv ] || { [ -x .venv/bin/python ] && mv .venv terminal/.venv; }
  cd terminal || exit 1
fi
# A bundled Python runtime (the python/ folder of the terminal archive) is used when it is there: nothing to find,
# install or download. (./setup.sh --setup, --update)
if [ -x python/bin/python3 ]; then
  PYTHONNOUSERSITE=1; export PYTHONNOUSERSITE
  unset PYTHONHOME PYTHONPATH
  exec python/bin/python3 tools/setup_launcher.py "$@"
fi

finish() {
  status=$1
  # Keep errors readable in a terminal, like the batch launcher's pause. Automation never waits.
  # Ctrl-C is a normal way to stop the server, not an installation error.
  if [ "$status" -ne 0 ] && [ "$status" -ne 130 ] && [ "$status" -ne 143 ] && [ -t 0 ] && [ -t 1 ]; then
    printf '\nPress Enter to close ... '
    read -r answer || :
  fi
  exit "$status"
}

fail() {
  printf '\n%s\n' "$1" >&2
  finish 1
}

# Debian/Ubuntu's venv needs the separate python3-venv package to provide ensurepip.
ok_py() {
  "$1" -c 'import sys, venv, ensurepip; sys.exit(0 if sys.version_info >= (3, 10) and sys.maxsize > 2**32 else 1)' >/dev/null 2>&1
}

interp_ready() {
  [ -x .venv/bin/python ] &&
    .venv/bin/python -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) and sys.maxsize > 2**32 else 1)' >/dev/null 2>&1
}

pip_ready() {
  interp_ready && .venv/bin/python -m pip --version >/dev/null 2>&1
}

venv_ready() {
  # A uv-made environment keeps no pip on purpose: setup installs with uv. When no uv is at
  # hand (and none can be fetched later), the older pip-made environment still needs its pip.
  interp_ready || return 1
  .venv/bin/python -m pip --version >/dev/null 2>&1 && return 0
  [ -x .uv/uv ] || command -v uv >/dev/null 2>&1
}

find_python() {
  PY=""
  for candidate in python3 python python3.13 python3.12 python3.11 python3.10 .python/python/bin/python3; do
    if command -v "$candidate" >/dev/null 2>&1 && ok_py "$candidate"; then
      PY=$candidate
      return 0
    fi
  done
  return 1
}

install_mac_python() {
  [ "$(uname -m)" = arm64 ] || fail "Automatic Mac setup needs Apple Silicon running a native terminal (not Rosetta)."
  for utility in curl shasum tar mktemp; do
    command -v "$utility" >/dev/null 2>&1 || fail "Python could not be installed: $utility is missing. Install 64-bit Python 3.10 or newer, then run ./setup.sh again."
  done
  printf '\nPython 3.10+ is needed; downloading a standalone Python 3.12 into .python (25 MB, no sudo) ...\n'
  # Extract in a temporary folder so an interrupted download/extraction is never reused as Python.
  (
    mkdir -p .python || exit 1
    download_dir=$(mktemp -d .python/bootstrap.XXXXXX) || exit 1
    trap 'rm -rf "$download_dir"' 0
    trap 'exit 130' INT
    trap 'exit 143' HUP TERM
    pbs_url="https://github.com/astral-sh/python-build-standalone/releases/download/20261009/cpython-3.12.15%2B20261009-aarch64-apple-darwin-install_only.tar.gz"
    curl -fL --retry 3 -o "$download_dir/python.tar.gz" "$pbs_url" || exit 1
    digest=$(shasum -a 256 "$download_dir/python.tar.gz") || exit 1
    if [ "${digest%% *}" != "83dcb04777c798bd95f3687acf9ae84b09860272ee6bdfb05be8bcf9447f75b8" ]; then
      echo "The Python download does not match its pinned SHA-256." >&2
      exit 1
    fi
    tar xzf "$download_dir/python.tar.gz" -C "$download_dir" || exit 1
    ok_py "$download_dir/python/bin/python3" || exit 1
    rm -rf .python/python || exit 1
    mv "$download_dir/python" .python/python || exit 1
  ) || fail "Python could not be installed automatically. Install 64-bit Python 3.10 or newer, then run ./setup.sh again."
}

as_root() {
  if [ "$(id -u)" = 0 ]; then
    "$@"
  else
    command -v sudo >/dev/null 2>&1 || fail "Installing Python needs sudo. Ask your administrator to install Python 3.10+ with venv and pip, then run ./setup.sh again."
    sudo "$@"
  fi
}

install_linux_python() {
  printf '\nPython 3.10+ with venv and pip is needed; installing it (sudo may ask for your password) ...\n'
  if command -v apt-get >/dev/null 2>&1; then
    as_root apt-get update && as_root apt-get install -y python3 python3-venv python3-pip
  elif command -v dnf >/dev/null 2>&1; then
    as_root dnf install -y python3 python3-pip
  elif command -v pacman >/dev/null 2>&1; then
    as_root pacman -S --noconfirm python python-pip
  else
    fail "No supported Python installer was found. Install uv, then run ./setup.sh again: uv brings its own Python."
  fi || fail "Python installation failed. Fix the package-manager error above, then run ./setup.sh again."
}

# uv makes .venv (and brings its own Python) when it is here: no python3-venv package, no
# interpreter search. Python's own venv module is the fallback for a PC where uv cannot be
# found or fetched (STRATA_NO_UV=1 forces that path). uv_bootstrap.py keeps the same pins.
UV_VERSION=0.13.10
UV_SHA_MAC_ARM=e419bf07533bdbf48795fc793601c834dd79db57a8c49ce8e25cfe3a8639958d
UV_SHA_MAC_X64=153e03197588204c04fc4c81cc4bafbfa4280222a385e4ee36a87aeec0ae63b4
UV_SHA_LNX_X64=bf65ac1a0af10f92c522d91ac096c7c0a39657647b155577e7836c2cbbb4526c
UV_SHA_LNX_ARM=14590f644805a6234ffe071154340669e38137f38e60aa9629690119704107d2
UV_SHA_LNX_X64_MUSL=5597970380083a340b7983af05a84824b4db1c62b7059c796935b7fd6dc95fd2
UV_SHA_LNX_ARM_MUSL=68174084fe40b6300361c5b2038066120dc62c92920c22a0f31f6fc74b066b57

uv_ok() {
  # A uv that runs, and is new enough for the flags the launcher passes (--managed-python).
  "$1" --version >/dev/null 2>&1 || return 1
  v=$("$1" --version 2>/dev/null | sed -n 's/^uv \([0-9][0-9]*\)\.\([0-9][0-9]*\).*/\1 \2/p')
  [ -n "$v" ] || return 1
  set -- $v
  [ "$1" -gt 0 ] && return 0
  [ "$1" -eq 0 ] && [ "$2" -ge 4 ]
}

hash_of() {
  if command -v sha256sum >/dev/null 2>&1; then
    sha256sum "$1" 2>/dev/null | cut -d' ' -f1
  elif command -v shasum >/dev/null 2>&1; then
    shasum -a 256 "$1" 2>/dev/null | cut -d' ' -f1
  else
    return 1
  fi
}

uv_pin() {
  # The archive and its SHA-256 for this machine, from uv's own sha256.sum. The musl build
  # runs where the gnu one's loader is missing (NixOS).
  case "$(uname -s):$(uname -m)" in
    Darwin:arm64) printf '%s %s' uv-aarch64-apple-darwin.tar.gz "$UV_SHA_MAC_ARM" ;;
    Darwin:*) printf '%s %s' uv-x86_64-apple-darwin.tar.gz "$UV_SHA_MAC_X64" ;;
    Linux:aarch64 | Linux:arm64)
      if grep -qi '^ID=nixos' /etc/os-release 2>/dev/null; then
        printf '%s %s' uv-aarch64-unknown-linux-musl.tar.gz "$UV_SHA_LNX_ARM_MUSL"
      else
        printf '%s %s' uv-aarch64-unknown-linux-gnu.tar.gz "$UV_SHA_LNX_ARM"
      fi ;;
    Linux:*)
      if grep -qi '^ID=nixos' /etc/os-release 2>/dev/null; then
        printf '%s %s' uv-x86_64-unknown-linux-musl.tar.gz "$UV_SHA_LNX_X64_MUSL"
      else
        printf '%s %s' uv-x86_64-unknown-linux-gnu.tar.gz "$UV_SHA_LNX_X64"
      fi ;;
    *) return 1 ;;
  esac
}

download_uv() {
  # A pinned uv release, checked against its SHA-256 and kept in .uv (the Windows launcher
  # keeps the same copy there). Nothing is kept before the hash matches.
  pin=$(uv_pin) || { echo "uv has no pinned build for this machine; install it yourself." >&2; return 1; }
  name=${pin%% *}; digest=${pin#* }
  base="${STRATA_UV_BASE:-https://github.com/astral-sh/uv/releases/download/$UV_VERSION}"
  for utility in curl tar; do
    command -v "$utility" >/dev/null 2>&1 ||
      { echo "uv could not be fetched: $utility is missing. Install uv yourself, then run ./setup.sh again." >&2; return 1; }
  done
  hash_of /dev/null >/dev/null 2>&1 ||
    { echo "uv could not be fetched: no sha256sum or shasum. Install uv yourself, then run ./setup.sh again." >&2; return 1; }
  mkdir -p .uv || return 1
  work=$(mktemp -d .uv/bootstrap.XXXXXX) || return 1
  (
    trap 'rm -rf "$work"' 0
    trap 'exit 130' INT
    trap 'exit 143' HUP TERM
    curl -fL --retry 3 -o "$work/$name" "$base/$name" || exit 1
    [ "$(hash_of "$work/$name")" = "$digest" ] || { echo "The uv download does not match its SHA-256." >&2; exit 1; }
    tar xzf "$work/$name" -C "$work" || exit 1
    binary=$(find "$work" -type f -name uv | head -n 1)
    [ -n "$binary" ] || { echo "The uv archive held no uv program." >&2; exit 1; }
    mv "$binary" .uv/uv || exit 1
    chmod +x .uv/uv
  ) || { rm -f .uv/uv; return 1; }
}

find_uv() {
  # uv on PATH, then the copy the launcher keeps in .uv, then a pinned download.
  if command -v uv >/dev/null 2>&1 && uv_ok "$(command -v uv)"; then
    command -v uv
    return 0
  fi
  if [ -x .uv/uv ] && uv_ok .uv/uv; then
    printf '%s\n' "$PWD/.uv/uv"
    return 0
  fi
  download_uv && printf '%s\n' "$PWD/.uv/uv"
}

create_venv() {
  # uv makes the environment (and brings its own Python) when it is here. Python's own venv
  # module is the fallback for a PC where uv cannot be found or fetched. A working .venv is
  # always reused, as on Windows.
  # Remove a broken active venv before searching PATH, which may still start with .venv/bin.
  if [ -e .venv ] || [ -L .venv ]; then
    echo "Recreating the incomplete or incompatible Python environment in .venv ..."
    rm -rf .venv || fail "Could not remove the broken .venv. Check its permissions, then run ./setup.sh again."
  fi
  UV=""
  if [ "${STRATA_NO_UV:-}" != 1 ]; then
    if found=$(find_uv) && uv_ok "$found"; then
      UV=$found
    fi
  fi
  if [ -n "$UV" ]; then
    echo "Creating the private Python environment in .venv with uv ..."
    if "$UV" venv --managed-python --python 3.12 .venv && interp_ready; then
      return 0
    fi
    echo "uv could not create the Python environment. Falling back to an installed Python ..."
  fi
  if ! find_python; then
    if [ "$(uname -s)" = Darwin ]; then
      install_mac_python
    else
      install_linux_python
    fi
    find_python || fail "Python 3.10+ with venv and pip is still unavailable. On Ubuntu/Debian, install python3-venv; then run ./setup.sh again."
  fi
  echo "Creating the private Python environment in .venv ..."
  "$PY" -m venv .venv || fail "Could not create the Python environment in .venv. On Ubuntu/Debian, install python3-venv; then run ./setup.sh again."
  pip_ready || fail "The Python environment in .venv is incomplete (Python 3.10+, 64-bit, and pip are required). Run ./setup.sh again to repair it."
}

run_setup() {
  if [ ! -t 0 ] || [ ! -t 1 ]; then
    # Preserve exit codes, process identity and signals for scripts and services.
    exec .venv/bin/python tools/setup_launcher.py "$@"
  fi
  .venv/bin/python tools/setup_launcher.py "$@"
  finish "$?"
}

# Match START-HERE.bat: a usable environment goes straight to setup, without another install.
if [ ! -x .venv/bin/python ] || ! venv_ready; then
  platform=$(uname -s)
  case "$platform" in
    Darwin|Linux) create_venv ;;
    *) fail "setup.sh supports macOS and Linux. On Windows, run START-HERE.bat." ;;
  esac
fi
run_setup "$@"
