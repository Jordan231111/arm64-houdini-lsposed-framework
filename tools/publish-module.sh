#!/usr/bin/env bash
# Publish the same checked APK once. Never overwrite an existing release.
set -euo pipefail
apk=app/build/outputs/apk/release/app-release.apk
tag="module-${GITHUB_SHA:?}"
[[ "$GITHUB_REF" == refs/heads/main && "$GITHUB_SHA" =~ ^[a-f0-9]{40}$ ]]
version=$(aapt2 dump badging "$apk" | sed -n "s/^package: .*versionName='\([^']*\)'.*/\1/p")
[[ "$version" =~ ^[a-zA-Z0-9_.+-]+$ ]]
if gh release view "$tag" --json assets > "$RUNNER_TEMP/existing-assets.json" 2>/dev/null; then
    expected=$(sha256sum "$apk" | cut -d' ' -f1)
    jq -e --arg sha "sha256:$expected" '[.assets[] | select(.name=="app-release.apk" and .state=="uploaded") | .digest] == [$sha]' "$RUNNER_TEMP/existing-assets.json"
    exit 0
fi
gh release create "$tag" "$apk" --target "$GITHUB_SHA" \
  --title "Module $version (${GITHUB_SHA:0:7})" --notes "Verified release APK with embedded Workshop packaging requirements."
