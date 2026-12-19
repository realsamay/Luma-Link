#!/usr/bin/env bash
# Build a device IPA for a sideloading tool to sign. Requires macOS + Xcode.
set -euo pipefail
project_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
if [[ "$(uname -s)" != Darwin ]] || ! command -v xcodebuild >/dev/null; then
  echo "An iPhone IPA requires macOS with Xcode. Run the Build iPhone IPA GitHub Actions workflow instead." >&2
  exit 1
fi
if ! command -v xcodegen >/dev/null; then
  echo "Install XcodeGen first: brew install xcodegen" >&2
  exit 1
fi
output_dir="${1:-$project_root/dist/ios}"
mkdir -p "$output_dir"
output_dir="$(cd -- "$output_dir" && pwd)"
staging_dir="$(mktemp -d)"
trap 'rm -rf -- "$staging_dir"' EXIT
xcodegen generate --spec "$project_root/ios/project.yml"
xcodebuild \
  -project "$project_root/ios/LumaLink.xcodeproj" \
  -scheme LumaLink \
  -configuration Release \
  -sdk iphoneos \
  -destination 'generic/platform=iOS' \
  -derivedDataPath "$staging_dir/build" \
  CODE_SIGNING_ALLOWED=NO CODE_SIGNING_REQUIRED=NO build
app_path="$staging_dir/build/Build/Products/Release-iphoneos/LumaLink.app"
test -f "$app_path/LumaLink"
# Refuse to package a simulator build accidentally.
platform="$(/usr/libexec/PlistBuddy -c 'Print :CFBundleSupportedPlatforms:0' "$app_path/Info.plist")"
[[ "$platform" == iPhoneOS ]]
lipo -verify_arch arm64 "$app_path/LumaLink"
mkdir -p "$staging_dir/package/Payload"
ditto "$app_path" "$staging_dir/package/Payload/LumaLink.app"
ditto -c -k --keepParent "$staging_dir/package/Payload" "$output_dir/LumaLink.ipa"
/usr/bin/unzip -tq "$output_dir/LumaLink.ipa"
echo "Device IPA: $output_dir/LumaLink.ipa"
echo "This IPA is unsigned. Import it into iLoader to sign and install it."
