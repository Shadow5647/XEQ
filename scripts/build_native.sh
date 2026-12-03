#!/bin/zsh
# Build the native real-time helper (native/tapbridge.m -> native/build/libtapbridge.dylib).
# Needs only the Xcode Command Line Tools (clang). Run from anywhere.
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p native/build
clang -fobjc-arc -O2 -Wall -Wextra -Wno-unused-parameter \
  -dynamiclib -arch arm64 -mmacosx-version-min=14.2 \
  -framework Foundation -framework AVFoundation -framework CoreAudio \
  -o native/build/libtapbridge.dylib native/tapbridge.m
echo "built native/build/libtapbridge.dylib"
