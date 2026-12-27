#!/usr/bin/env bash
# deploy_dist.sh: publish the delayed public build to SERVE_DIR.
#
# Each tier is staged to <name>.tmp then swapped in with mv, so a crash
# mid-copy never leaves a half-written tier at the published path.
#
# Usage: SERVE_DIR=/path ./scripts/deploy_dist.sh
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(dirname "$HERE")"

: "${SERVE_DIR:?SERVE_DIR must be set to the publish directory}"
mkdir -p "$SERVE_DIR"

if [[ -e "$SERVE_DIR/subscriber" ]]; then
    echo "deploy: relocate the existing subscriber tree outside the web root first" >&2
    exit 1
fi
for tier in public; do
    src="$ROOT/dist/$tier"
    if [[ ! -d "$src" ]]; then
        echo "deploy: missing build $src (run make tier-$tier)" >&2
        exit 1
    fi
    dst="$SERVE_DIR/$tier"
    tmp="$dst.tmp"
    rm -rf "$tmp"
    cp -a "$src" "$tmp"
    rm -rf "$dst.old"
    if [[ -e "$dst" ]]; then
        mv "$dst" "$dst.old"
    fi
    mv "$tmp" "$dst"
    rm -rf "$dst.old"
    echo "deploy: $tier -> $dst"
done