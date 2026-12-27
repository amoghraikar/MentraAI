#!/usr/bin/env bash
set -euo pipefail

echo "==========================================="
echo "  MENTRA — Vercel Automated Web Build"
echo "==========================================="

FLUTTER_CHANNEL="${FLUTTER_CHANNEL:-stable}"

# Install Flutter SDK if not already available
if command -v flutter &> /dev/null; then
  echo "✓ Flutter is already present in PATH:"
  flutter --version
else
  echo "→ Downloading Flutter SDK ($FLUTTER_CHANNEL)..."
  if [ ! -d "$HOME/flutter" ]; then
    git clone https://github.com/flutter/flutter.git --depth 1 -b "$FLUTTER_CHANNEL" "$HOME/flutter"
  fi
  export PATH="$HOME/flutter/bin:$PATH"
  git config --global --add safe.directory "$HOME/flutter" || true
  echo "✓ Installed Flutter:"
  flutter --version
fi

# Disable analytics and precache web artifacts
flutter config --no-analytics
flutter precache --web

# Navigate to Flutter project directory
SCRIPT_DIR="$( cd "$( dirname "${BASH_SOURCE[0]}" )" && pwd )"
if [ -f "$SCRIPT_DIR/pubspec.yaml" ]; then
  cd "$SCRIPT_DIR"
elif [ -d "$SCRIPT_DIR/apps/mentra" ]; then
  cd "$SCRIPT_DIR/apps/mentra"
elif [ -f "pubspec.yaml" ]; then
  :
elif [ -d "apps/mentra" ]; then
  cd "apps/mentra"
else
  echo "Error: Could not locate apps/mentra directory!"
  exit 1
fi

echo "→ Resolving dependencies..."
flutter pub get

DART_DEFINES=()
if [ -n "${MENTRA_API_URL:-}" ]; then
  echo "→ Injecting MENTRA_API_URL into web build"
  DART_DEFINES+=("--dart-define=MENTRA_API_URL=${MENTRA_API_URL}")
fi
if [ -n "${GEMINI_API_KEY:-}" ]; then
  echo "→ Injecting GEMINI_API_KEY into web build"
  DART_DEFINES+=("--dart-define=GEMINI_API_KEY=${GEMINI_API_KEY}")
fi

echo "→ Compiling Mentra Web Release..."
if [ ${#DART_DEFINES[@]} -gt 0 ]; then
  flutter build web --release --base-href / "${DART_DEFINES[@]}"
else
  flutter build web --release --base-href /
fi

if [ ! -f "build/web/index.html" ]; then
  echo "Error: build/web/index.html was not generated!"
  exit 1
fi

echo "==========================================="
echo "  ✓ Mentra Web Build Succeeded!"
echo "  Output directory: $(pwd)/build/web"
echo "==========================================="
