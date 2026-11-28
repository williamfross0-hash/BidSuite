#!/usr/bin/env bash
# Stamp installer/install.sh with one release's values (design 4.5). Run by
# .github/workflows/release.yml; the tests run it with SAMPLE values.
#   stamp.sh --repo OWNER/REPO --tag TAG --app-image REF [--base-url URL] [--latest-url URL] IN OUT
# --base-url defaults to the GitHub Release download address for TAG; --latest-url (where
# bidsuite update looks for the newest release, B06b) to the latest-release download address.
# The signer identity is always the release workflow at TAG (design 4.5).
set -euo pipefail

repo="" tag="" app_image="" base_url="" latest_url=""
while (($# > 2)); do
  case "$1" in
    --repo) repo="$2"; shift 2 ;;
    --tag) tag="$2"; shift 2 ;;
    --app-image) app_image="$2"; shift 2 ;;
    --base-url) base_url="$2"; shift 2 ;;
    --latest-url) latest_url="$2"; shift 2 ;;
    *) echo "unknown option: $1" >&2; exit 2 ;;
  esac
done
(($# == 2)) || { echo "usage: stamp.sh --repo OWNER/REPO --tag TAG --app-image REF [--base-url URL] [--latest-url URL] IN OUT" >&2; exit 2; }
in="$1" out="$2"

[[ "$repo" =~ ^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$ ]] || { echo "bad --repo: $repo" >&2; exit 2; }
[[ "$tag" =~ ^v[0-9A-Za-z._-]+$ ]] || { echo "bad --tag (must start with v): $tag" >&2; exit 2; }
[[ "$app_image" =~ ^[a-z0-9][a-z0-9._/:-]*$ ]] || { echo "bad --app-image: $app_image" >&2; exit 2; }
base_url="${base_url:-https://github.com/$repo/releases/download/$tag}"
[[ "$base_url" =~ ^https://[A-Za-z0-9._:/-]+$ ]] || { echo "bad --base-url: $base_url" >&2; exit 2; }
latest_url="${latest_url:-https://github.com/$repo/releases/latest/download}"
[[ "$latest_url" =~ ^https://[A-Za-z0-9._:/-]+$ ]] || { echo "bad --latest-url: $latest_url" >&2; exit 2; }
identity="https://github.com/$repo/.github/workflows/release.yml@refs/tags/$tag"

sed -e "s|@RELEASE_TAG@|$tag|" \
    -e "s|@RELEASE_BASE_URL@|$base_url|" \
    -e "s|@RELEASE_LATEST_URL@|$latest_url|" \
    -e "s|@APP_IMAGE@|$app_image|" \
    -e "s|@SIGNER_IDENTITY@|$identity|" \
    "$in" > "$out"
chmod 0755 "$out"
if grep -nE '^(RELEASE_TAG|RELEASE_BASE_URL|RELEASE_LATEST_URL|APP_IMAGE|SIGNER_IDENTITY)="@' "$out" >&2; then
  echo "stamping left a placeholder" >&2; exit 1
fi
echo "Stamped $out for $repo $tag"
