#!/bin/zsh
# Build a self-contained Python runtime with the engine and all libraries installed,
# for embedding in LocalLingua.app (Contents/Resources/python).
#
#   app/bundle-python.sh     -> build/python
#
# Uses python-build-standalone (relocatable CPython). Re-running reuses the download.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PBS_TAG="20261124"
PBS_PY="3.13.18"
URL="https://github.com/astral-sh/python-build-standalone/releases/download/${PBS_TAG}/cpython-${PBS_PY}%2B${PBS_TAG}-aarch64-apple-darwin-install_only.tar.gz"
CACHE="$ROOT/build/cache"
OUT="$ROOT/build/python"
SPACY_MODEL="https://github.com/explosion/spacy-models/releases/download/en_core_web_sm-3.8.0/en_core_web_sm-3.8.0-py3-none-any.whl"

mkdir -p "$CACHE"
TAR="$CACHE/cpython-${PBS_PY}-${PBS_TAG}.tar.gz"
[[ -f "$TAR" ]] || curl -fL --retry 3 -o "$TAR" "$URL"

rm -rf "$OUT"
mkdir -p "$ROOT/build"
tar -xzf "$TAR" -C "$ROOT/build"   # creates build/python
PY="$OUT/bin/python3"
export PIP_DISABLE_PIP_VERSION_CHECK=1 PYTHONNOUSERSITE=1

"$PY" -m pip install -q --upgrade pip
# spacy must come from a binary wheel (its sdist build fails on recent Python)
"$PY" -m pip install -q --only-binary=:all: "spacy>=3.8"
# llama.cpp with Metal
# (no HTTP/openssl: the engine never downloads through llama.cpp, and Homebrew openssl must not be linked)
CMAKE_ARGS="-DGGML_METAL=on -DLLAMA_CURL=OFF -DLLAMA_OPENSSL=OFF -DLLAMA_HTTPLIB=OFF -DLLAMA_BUILD_TOOLS=OFF -DLLAMA_BUILD_SERVER=OFF" \
  "$PY" -m pip install -q --no-cache-dir "llama-cpp-python>=0.3"
"$PY" -m pip install -q "$ROOT/engine[mlx]"
"$PY" -m pip install -q --no-deps "$SPACY_MODEL"
# torchcodec dlopens a system FFmpeg; pyannote works without it when given waveforms (which the engine does)
"$PY" -m pip uninstall -q -y torchcodec

# trim what the app never uses
rm -rf "$OUT/share" "$OUT/include"
find "$OUT/lib" -name "*.a" -delete
find "$OUT/lib/python3.13" -type d \( -name "tests" -o -name "test" \) -path "*site-packages*" -prune -exec rm -rf {} + 2>/dev/null || true
rm -rf "$OUT/lib/python3.13/test" "$OUT/lib/python3.13/idlelib" "$OUT/lib/python3.13/tkinter" "$OUT/lib/python3.13/turtledemo"
# precompile so nothing is written inside the signed bundle at run time
"$PY" -m compileall -q -j 0 "$OUT/lib/python3.13" >/dev/null 2>&1 || true

# nothing may depend on Homebrew or /usr/local
BAD=$(find "$OUT" \( -name "*.so" -o -name "*.dylib" \) -exec otool -L {} + 2>/dev/null | grep -E "^\s+(/opt/homebrew|/usr/local)" || true)
if [[ -n "$BAD" ]]; then echo "ERROR: bundled libraries link to Homebrew:"; echo "$BAD"; exit 1; fi

# smoke test
"$PY" -c "import locallingua, mlx.core, mlx_lm, mlx_whisper, llama_cpp, av, pypdfium2, silero_vad, pyannote.audio, mlx_audio, misaki.en, spacy; spacy.load('en_core_web_sm'); print('bundle ok')"
du -sh "$OUT"
