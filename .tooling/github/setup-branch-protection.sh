#!/usr/bin/env bash
# Protects main and develop on GitHub. Run by `task setup:branch-protection`, and by post-init-github-settings.sh,
# which names the repository in GITHUB_OWNER and GITHUB_REPO; without them it is the one `origin` points at.
# Each run writes the whole protection of a branch, so running it again gives the same result, and a setting added
# by hand is replaced.
#
# Needs `gh`, signed in as a user with admin rights on the repository.
# Exit codes: 0 done, 1 neither branch exists or GitHub refused, 2 the repository cannot be named or no `gh`.

set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
CHOICES_FILE="${REPO_ROOT}/.tooling/repo/repo-choices.yaml"
BRANCHES=(main develop)

if [ -n "${GITHUB_OWNER:-}" ] && [ -n "${GITHUB_REPO:-}" ]; then
    repository="${GITHUB_OWNER}/${GITHUB_REPO}"
else
    # The last two parts of the URL, whatever host name the remote is written with (an SSH alias too).
    url="$(git -C "${REPO_ROOT}" remote get-url origin 2>/dev/null || true)"
    repository="$(printf '%s\n' "${url}" | sed -nE 's#/$##; s#\.git$##; s#^.*[:/]([^/:]+/[^/:]+)$#\1#p')"
fi
if [ -z "${repository}" ]; then
    echo "error: cannot name the repository; set GITHUB_OWNER and GITHUB_REPO, or add an origin remote" >&2
    exit 2
fi
if ! command -v gh >/dev/null 2>&1; then
    echo "error: gh is not installed (https://cli.github.com)" >&2
    exit 2
fi

# The checks to require are the jobs ci.yml runs: `gates`, or `gates (k/N)` for each of N shards.
shard_count=""
if [ -f "${CHOICES_FILE}" ]; then
    shard_count="$(sed -nE "s/^ci_shards:[[:space:]]*[\"']?([0-9]+).*/\1/p" "${CHOICES_FILE}")"
fi
shard_count="${shard_count:-1}"
checks='{"context": "gates"}'
if [ "${shard_count}" -gt 1 ]; then
    checks="{\"context\": \"gates (1/${shard_count})\"}"
    for ((shard = 2; shard <= shard_count; shard++)); do
        checks="${checks}, {\"context\": \"gates (${shard}/${shard_count})\"}"
    done
fi

# A pull request with no required approval, so that one maintainer can merge their own; no way around it for admins.
protection="{
  \"required_status_checks\": {\"strict\": false, \"checks\": [${checks}]},
  \"enforce_admins\": true,
  \"required_pull_request_reviews\": {\"required_approving_review_count\": 0},
  \"restrictions\": null,
  \"allow_force_pushes\": false,
  \"allow_deletions\": false
}"

existing="$(gh api --paginate "repos/${repository}/branches" --jq '.[].name')"
protected_count=0
for branch in "${BRANCHES[@]}"; do
    if ! grep -qxF "${branch}" <<<"${existing}"; then
        echo "    ${repository} has no branch ${branch}; skipped"
        continue
    fi
    printf '%s\n' "${protection}" \
        | gh api -X PUT "repos/${repository}/branches/${branch}/protection" --input - >/dev/null
    echo "    ${branch} of ${repository}: protected"
    protected_count=$((protected_count + 1))
done

if [ "${protected_count}" -eq 0 ]; then
    echo "error: ${repository} has neither main nor develop" >&2
    exit 1
fi
