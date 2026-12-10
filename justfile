set shell := ["sh", "-eu", "-c"]
set windows-shell := ["powershell.exe", "-NoLogo", "-NoProfile", "-Command"]

export PYTHONUTF8 := "1"

# List available recipes
default:
    @just --list --unsorted

# Run interactive setup or install/configure a model (e.g. just setup --family qwen --model IQ3_S)
[windows]
setup *args:
    @& .\START-HERE.bat --setup {{args}}; exit $LASTEXITCODE

# Run interactive setup or install/configure a model (e.g. just setup --family qwen --model IQ3_S)
[unix]
[positional-arguments]
setup *args:
    @exec ./setup.sh --setup "$@"

# Start a configured model server (or run default launcher if no model is given)
[windows]
run model="" *args:
    @$m = '{{model}}'; \
    if (-not $m) { & .\START-HERE.bat {{args}}; exit $LASTEXITCODE }; \
    $py = if (Test-Path 'terminal\python\python.exe') { 'terminal\python\python.exe' } elseif (Test-Path 'terminal\.venv\Scripts\python.exe') { 'terminal\.venv\Scripts\python.exe' }; \
    if ($py) { & $py terminal\polystrata.py start $m {{args}}; exit $LASTEXITCODE }; \
    $uv = if ($env:STRATA_NO_UV -ne '1') { if (Get-Command uv -ErrorAction SilentlyContinue) { 'uv' } elseif (Test-Path 'terminal\.uv\uv.exe') { 'terminal\.uv\uv.exe' } }; \
    if ($uv) { & $uv run --project terminal python terminal\polystrata.py start $m {{args}}; exit $LASTEXITCODE }; \
    Write-Error "No Python environment found. Run 'just setup' first."; exit 1

# Start a configured model server (or run default launcher if no model is given)
[unix]
[positional-arguments]
run model="" *args:
    @if [ -z "${1:-}" ]; then exec ./setup.sh; fi; \
    model="$1"; shift; \
    if [ -x terminal/python/bin/python3 ]; then exec terminal/python/bin/python3 terminal/polystrata.py start "$model" "$@"; fi; \
    if [ -x terminal/.venv/bin/python ]; then exec terminal/.venv/bin/python terminal/polystrata.py start "$model" "$@"; fi; \
    if [ "${STRATA_NO_UV:-}" != "1" ]; then \
      if command -v uv >/dev/null 2>&1; then exec uv run --project terminal python terminal/polystrata.py start "$model" "$@"; fi; \
      if [ -x terminal/.uv/uv ]; then exec terminal/.uv/uv run --project terminal python terminal/polystrata.py start "$model" "$@"; fi; \
    fi; \
    echo "No Python environment found. Run 'just setup' first." >&2; exit 1

# Stop the running PolyStrata engine and server
[windows]
stop *args:
    @$py = if (Test-Path 'terminal\python\python.exe') { 'terminal\python\python.exe' } elseif (Test-Path 'terminal\.venv\Scripts\python.exe') { 'terminal\.venv\Scripts\python.exe' }; \
    if ($py) { & $py terminal\polystrata.py stop {{args}}; exit $LASTEXITCODE }; \
    $uv = if ($env:STRATA_NO_UV -ne '1') { if (Get-Command uv -ErrorAction SilentlyContinue) { 'uv' } elseif (Test-Path 'terminal\.uv\uv.exe') { 'terminal\.uv\uv.exe' } }; \
    if ($uv) { & $uv run --project terminal python terminal\polystrata.py stop {{args}}; exit $LASTEXITCODE }; \
    Write-Error "No Python environment found. Run 'just setup' first."; exit 1

# Stop the running PolyStrata engine and server
[unix]
[positional-arguments]
stop *args:
    @if [ -x terminal/python/bin/python3 ]; then exec terminal/python/bin/python3 terminal/polystrata.py stop "$@"; fi; \
    if [ -x terminal/.venv/bin/python ]; then exec terminal/.venv/bin/python terminal/polystrata.py stop "$@"; fi; \
    if [ "${STRATA_NO_UV:-}" != "1" ]; then \
      if command -v uv >/dev/null 2>&1; then exec uv run --project terminal python terminal/polystrata.py stop "$@"; fi; \
      if [ -x terminal/.uv/uv ]; then exec terminal/.uv/uv run --project terminal python terminal/polystrata.py stop "$@"; fi; \
    fi; \
    echo "No Python environment found. Run 'just setup' first." >&2; exit 1

# List installed models and which one is currently in memory
[windows]
models *args:
    @$py = if (Test-Path 'terminal\python\python.exe') { 'terminal\python\python.exe' } elseif (Test-Path 'terminal\.venv\Scripts\python.exe') { 'terminal\.venv\Scripts\python.exe' }; \
    if ($py) { & $py terminal\polystrata.py --list-models {{args}}; exit $LASTEXITCODE }; \
    $uv = if ($env:STRATA_NO_UV -ne '1') { if (Get-Command uv -ErrorAction SilentlyContinue) { 'uv' } elseif (Test-Path 'terminal\.uv\uv.exe') { 'terminal\.uv\uv.exe' } }; \
    if ($uv) { & $uv run --project terminal python terminal\polystrata.py --list-models {{args}}; exit $LASTEXITCODE }; \
    Write-Error "No Python environment found. Run 'just setup' first."; exit 1

# List installed models and which one is currently in memory
[unix]
[positional-arguments]
models *args:
    @if [ -x terminal/python/bin/python3 ]; then exec terminal/python/bin/python3 terminal/polystrata.py --list-models "$@"; fi; \
    if [ -x terminal/.venv/bin/python ]; then exec terminal/.venv/bin/python terminal/polystrata.py --list-models "$@"; fi; \
    if [ "${STRATA_NO_UV:-}" != "1" ]; then \
      if command -v uv >/dev/null 2>&1; then exec uv run --project terminal python terminal/polystrata.py --list-models "$@"; fi; \
      if [ -x terminal/.uv/uv ]; then exec terminal/.uv/uv run --project terminal python terminal/polystrata.py --list-models "$@"; fi; \
    fi; \
    echo "No Python environment found. Run 'just setup' first." >&2; exit 1

# Open the Strata Terminal guided launcher TUI
[windows]
launch *args:
    @$uv = if ($env:STRATA_NO_UV -ne '1') { if (Get-Command uv -ErrorAction SilentlyContinue) { 'uv' } elseif (Test-Path 'terminal\.uv\uv.exe') { 'terminal\.uv\uv.exe' } }; \
    if ($uv) { & $uv run --project terminal --extra monitor python terminal\strata.py launch {{args}} } \
    elseif (Test-Path 'terminal\python\python.exe') { & 'terminal\python\python.exe' terminal\strata.py launch {{args}} } \
    elseif (Test-Path 'terminal\.venv\Scripts\python.exe') { & 'terminal\.venv\Scripts\python.exe' terminal\strata.py launch {{args}} } \
    else { Write-Error "No Python environment found. Run 'just setup' first."; exit 1 }; \
    exit $LASTEXITCODE

# Open the Strata Terminal guided launcher TUI
[unix]
[positional-arguments]
launch *args:
    @if [ "${STRATA_NO_UV:-}" != "1" ]; then \
      if command -v uv >/dev/null 2>&1; then exec uv run --project terminal --extra monitor python terminal/strata.py launch "$@"; fi; \
      if [ -x terminal/.uv/uv ]; then exec terminal/.uv/uv run --project terminal --extra monitor python terminal/strata.py launch "$@"; fi; \
    fi; \
    if [ -x terminal/python/bin/python3 ]; then exec terminal/python/bin/python3 terminal/strata.py launch "$@"; fi; \
    if [ -x terminal/.venv/bin/python ]; then exec terminal/.venv/bin/python terminal/strata.py launch "$@"; fi; \
    echo "No Python environment found. Run 'just setup' first." >&2; exit 1

# Pull the latest code and update the engine and settings
[windows]
update *args:
    @& .\START-HERE.bat --update {{args}}; exit $LASTEXITCODE

# Pull the latest code and update the engine and settings
[unix]
[positional-arguments]
update *args:
    @exec ./setup.sh --update "$@"

# Run the Terminal pytest suite
[windows]
test *args="terminal/tests/terminal":
    @$uv = if ($env:STRATA_NO_UV -ne '1') { if (Get-Command uv -ErrorAction SilentlyContinue) { 'uv' } elseif (Test-Path 'terminal\.uv\uv.exe') { 'terminal\.uv\uv.exe' } }; \
    if ($uv) { & $uv run --project terminal --extra dev python -m pytest {{args}} } \
    elseif (Test-Path 'terminal\.venv\Scripts\python.exe') { & 'terminal\.venv\Scripts\python.exe' -m pytest {{args}} } \
    elseif (Test-Path 'terminal\python\python.exe') { & 'terminal\python\python.exe' -m pytest {{args}} } \
    else { Write-Error "No Python environment found. Run 'just setup' first."; exit 1 }; \
    exit $LASTEXITCODE

# Run the Terminal pytest suite
[unix]
[positional-arguments]
test *args="terminal/tests/terminal":
    @if [ "${STRATA_NO_UV:-}" != "1" ]; then \
      if command -v uv >/dev/null 2>&1; then exec uv run --project terminal --extra dev python -m pytest "$@"; fi; \
      if [ -x terminal/.uv/uv ]; then exec terminal/.uv/uv run --project terminal --extra dev python -m pytest "$@"; fi; \
    fi; \
    if [ -x terminal/.venv/bin/python ]; then exec terminal/.venv/bin/python -m pytest "$@"; fi; \
    if [ -x terminal/python/bin/python3 ]; then exec terminal/python/bin/python3 -m pytest "$@"; fi; \
    echo "No Python environment found. Run 'just setup' first." >&2; exit 1
