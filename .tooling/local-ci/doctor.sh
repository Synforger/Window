#!/usr/bin/env bash
# Says which commands of versions.yaml this machine has: one line for each entry (OK, TOO OLD or MISSING) and a
# line of the counts. Run by `task doctor`. A version is read as versions.yaml says: `>=X.Y` is the lowest one
# accepted, `X.Y.Z` the only one.
#
# It diagnoses and does not judge: it exits 0 whatever it finds, so that the checks `task doctor` runs after it
# still run (`task lint:versions` is what fails on a drift).

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
case "${SCRIPT_DIR}" in
    */_core/.tooling/local-ci) PROJECT_ROOT="$(cd "${SCRIPT_DIR}/../../.." && pwd)" ;;
    *)                         PROJECT_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"   ;;
esac
cd "${PROJECT_ROOT}"

# shellcheck source=setup-lib.sh
source "${SCRIPT_DIR}/setup-lib.sh"

# install_hint <name> — how to get the command of an entry.
install_hint() {
    case "$1" in
        node)   echo "brew install node | https://nodejs.org/" ;;
        python) echo "brew install python | apt install python3" ;;
        *)      echo "brew install $1 | apt install $1" ;;
    esac
}

load_versions

ok_count=0
old_count=0
missing_count=0
for name in ${VERSION_NAMES}; do
    spec="$(version_of "${name}")"
    case "${spec}" in
        ">="*) wanted="wants ${spec#>=} or newer" ;;
        *)     wanted="pinned to ${spec}" ;;
    esac
    command_name="${name}"
    [ "${name}" = python ] && command_name=python3

    if ! check_command "${command_name}"; then
        echo "MISSING  ${name} (${wanted}): $(install_hint "${name}")"
        missing_count=$((missing_count + 1))
        continue
    fi
    found="$("${command_name}" --version 2>&1 | grep -oE '[0-9]+(\.[0-9]+)*' | head -n 1 || true)"
    if [ -z "${found}" ]; then
        echo "TOO OLD  ${name}: cannot read a version from \`${command_name} --version\` (${wanted})"
        old_count=$((old_count + 1))
    elif version_satisfies "${found}" "${spec}"; then
        echo "OK       ${name} ${found} (${wanted})"
        ok_count=$((ok_count + 1))
    else
        echo "TOO OLD  ${name} ${found} (${wanted}): $(install_hint "${name}")"
        old_count=$((old_count + 1))
    fi
done

echo "doctor: ${ok_count} OK, ${old_count} TOO OLD, ${missing_count} MISSING"
