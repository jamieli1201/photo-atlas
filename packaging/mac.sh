#!/bin/bash
# Run from the repository root after packaging/build.py.
set -euo pipefail
stage=$(mktemp -d)
app="$stage/Photo Atlas.app"
image="$PWD/dist/Photo-Atlas-$GITHUB_REF_NAME-macOS-arm64.dmg"
chain=""
cleanup() {
    if [[ -n "$chain" ]]; then security delete-keychain "$chain" || true; fi
    rm -rf "$stage"
}
trap cleanup EXIT
mkdir -p dist
ditto --norsrc --noextattr "build/desktop/Photo Atlas.app" "$app"
ln -s /Applications "$stage/Applications"
if [[ -n "${MAC_CERTIFICATE:-}" && -n "${MAC_CERTIFICATE_PASSWORD:-}" && -n "${MAC_IDENTITY:-}" &&
      -n "${APPLE_ID:-}" && -n "${APPLE_PASSWORD:-}" && -n "${APPLE_TEAM_ID:-}" ]]; then
    chain="$RUNNER_TEMP/atlas.keychain-db"
    password=$(openssl rand -hex 32)
    security create-keychain -p "$password" "$chain"
    security set-keychain-settings -lut 3600 "$chain"
    security unlock-keychain -p "$password" "$chain"
    printf %s "$MAC_CERTIFICATE" | base64 -D > "$RUNNER_TEMP/atlas.p12"
    security import "$RUNNER_TEMP/atlas.p12" -P "$MAC_CERTIFICATE_PASSWORD" -k "$chain" -T /usr/bin/codesign
    rm "$RUNNER_TEMP/atlas.p12"
    security set-key-partition-list -S apple-tool:,apple:,codesign: -s -k "$password" "$chain" >/dev/null
    security list-keychains -d user -s "$chain" "$HOME/Library/Keychains/login.keychain-db"
    sign=(codesign --force --timestamp --options runtime --keychain "$chain" --sign "$MAC_IDENTITY")
    while IFS= read -r -d '' binary; do
        "${sign[@]}" "$binary"
    done < <(find "$app/Contents/Resources/python" -type f \( -name '*.so' -o -name '*.dylib' -o -name 'python3.12' \) -print0)
    "${sign[@]}" --entitlements packaging/entitlements.plist "$app"
    signed=true
else
    # Apple Silicon requires a local code seal even without a Developer ID.
    codesign --force --sign - --timestamp=none "$app"
    signed=false
fi
codesign --verify --deep --strict "$app"
"$app/Contents/MacOS/PhotoAtlas" --self-test
hdiutil create -volname "Photo Atlas" -srcfolder "$stage" -fs HFS+ -format UDZO "$image"
if [[ "$signed" == true ]]; then
    codesign --force --timestamp --keychain "$chain" --sign "$MAC_IDENTITY" "$image"
    xcrun notarytool submit "$image" --apple-id "$APPLE_ID" --password "$APPLE_PASSWORD" --team-id "$APPLE_TEAM_ID" --wait
    xcrun stapler staple "$image"
    xcrun stapler validate "$image"
fi
hdiutil verify "$image"
echo "signed=$signed" >> "$GITHUB_OUTPUT"
