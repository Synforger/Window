#!/usr/bin/env bash
# Test on the Mac, without Xcode, that what an agent asks the iPhone to open opens only on the person's yes.
# Usage: bash shell/ios/tools/confirm-test/run.sh
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
out="$(mktemp -d)"
trap 'rm -rf "$out"' EXIT
started=$SECONDS
swiftc -o "$out/confirm-test" "$here/../../App/App/Device/ConfirmedOpen.swift" "$here/main.swift"
"$out/confirm-test"
echo "elapsed: $((SECONDS - started))s"
