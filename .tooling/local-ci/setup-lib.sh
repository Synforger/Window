# shellcheck shell=bash
# What the scripts of this folder share: the four log lines, a look for a command, and the toolchain versions of
# versions.yaml. Sourced by audit.sh, clean.sh, doctor.sh, lint-versions.sh, release-cut.sh and version-bump.sh,
# each from the repository's root. Works on the bash 3.2 of macOS, so that doctor.sh can run there and say that
# bash is too old.

# The log lines go to standard error, so that what a script prints as its result stays clean.
log_info() { printf '[info] %s\n' "$*" >&2; }
log_ok()   { printf '[ ok ] %s\n' "$*" >&2; }
log_warn() { printf '[warn] %s\n' "$*" >&2; }
log_fail() { printf '[fail] %s\n' "$*" >&2; }

# check_command <name> — whether the command is on PATH.
check_command() { command -v "$1" >/dev/null 2>&1; }

# _version_variable <name> — the variable that holds an entry's version: `python` in VERSION_PYTHON.
_version_variable() { printf 'VERSION_%s' "$(printf '%s' "${1//-/_}" | tr '[:lower:]' '[:upper:]')"; }

# version_of <name> — the version written for an entry; nothing when there is no such entry.
version_of() {
    local variable
    variable="$(_version_variable "$1")"
    printf '%s' "${!variable:-}"
}

# load_versions — read versions.yaml: each entry into VERSION_<NAME>, and the names, in order, into VERSION_NAMES.
load_versions() {
    local file=".tooling/repo/versions.yaml" line value
    # The template's own repository keeps it in the folder it ships.
    [ -f "${file}" ] || file="_core/.tooling/repo/versions.yaml"
    if [ ! -f "${file}" ]; then
        log_fail "no .tooling/repo/versions.yaml"
        return 1
    fi
    local entry='^([A-Za-z0-9_-]+):([^#]*)'
    VERSION_NAMES=""
    while IFS= read -r line || [ -n "${line}" ]; do
        [[ "${line}" =~ ${entry} ]] || continue
        value="$(printf '%s' "${BASH_REMATCH[2]}" | tr -d "\"' \t\r")"
        printf -v "$(_version_variable "${BASH_REMATCH[1]}")" '%s' "${value}"
        VERSION_NAMES="${VERSION_NAMES} ${BASH_REMATCH[1]}"
    done < "${file}"
}

# version_satisfies <version> <spec> — `>=X.Y` is a floor, `X.Y.Z` the exact version. Parts that are not written
# count as 0.
version_satisfies() {
    local -a have want
    local index part_have part_want
    IFS=. read -r -a have <<<"$1"
    IFS=. read -r -a want <<<"${2#>=}"
    for ((index = 0; index < ${#have[@]} || index < ${#want[@]}; index++)); do
        part_have="${have[index]:-0}"
        part_want="${want[index]:-0}"
        # The leading digits, read in base 10 so that `08` is eight.
        part_have=$((10#0${part_have%%[!0-9]*}))
        part_want=$((10#0${part_want%%[!0-9]*}))
        if [ "${part_have}" -ne "${part_want}" ]; then
            [ "${2#>=}" != "$2" ] && [ "${part_have}" -gt "${part_want}" ]
            return
        fi
    done
    return 0
}
