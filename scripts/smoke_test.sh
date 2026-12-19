#!/usr/bin/env bash
# No-credentials/no-network smoke tests for the stlhunt CLI.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PYTHON="${PYTHON:-python3}"
cd "$ROOT"
export PYTHONPATH="$ROOT/src${PYTHONPATH:+:$PYTHONPATH}"
export NO_COLOR=1

TMP_HOME="$(mktemp -d)"
trap 'rm -rf "$TMP_HOME"' EXIT
export HOME="$TMP_HOME"

run() {
    local desc="$1"; shift
    if timeout 30 "$PYTHON" -m stlhunt "$@" >/tmp/stlhunt-smoke.out 2>/tmp/stlhunt-smoke.err; then
        echo "PASS: $desc"
    else
        rc=$?
        echo "FAIL: $desc (exit $rc)" >&2
        cat /tmp/stlhunt-smoke.err >&2 || true
        exit 1
    fi
}

run "--help" --help
grep -q "Report bugs to:" /tmp/stlhunt-smoke.out
run "--version" --version
grep -q "stlhunt" /tmp/stlhunt-smoke.out
grep -q "Copyright" /tmp/stlhunt-smoke.out
run "docs" docs
grep -q "# stlhunt" /tmp/stlhunt-smoke.out
run "completion bash" completion bash
grep -q "stlhunt_completion" /tmp/stlhunt-smoke.out
if grep -qi "stub" /tmp/stlhunt-smoke.out; then
    echo "FAIL: completion still contains stub text" >&2
    exit 1
fi
run "completion zsh" completion zsh
run "completion fish" completion fish
run "skill print" skill print
grep -q "name: stlhunt" /tmp/stlhunt-smoke.out
run "sources list --json" sources list --json
"$PYTHON" -c 'import json; d=json.load(open("/tmp/stlhunt-smoke.out")); assert isinstance(d, list) and len(d) == 29'
run "bulk list --json" bulk list --json
"$PYTHON" -c 'import json; d=json.load(open("/tmp/stlhunt-smoke.out")); assert len(d) == 84'
run "search --help" search --help
grep -q -- "--json" /tmp/stlhunt-smoke.out
echo "Smoke tests passed."
