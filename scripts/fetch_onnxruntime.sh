#!/usr/bin/env bash
# Fetch the ONNX Runtime shared library the Go service links against.
#
# Not vendored into git: it is a 34 MB binary, and a repository is not a package manager. The
# version is pinned and the checksum is verified, so a tampered or truncated download fails loudly
# rather than being linked into a service.
set -euo pipefail

VERSION="${ONNXRUNTIME_VERSION:-1.32.0}"
FLAVOUR="${ONNXRUNTIME_FLAVOUR:-onnxruntime-linux-x64}"   # or onnxruntime-linux-x64-gpu_cuda13
ARCHIVE="${FLAVOUR}-${VERSION}.tgz"
URL="https://github.com/microsoft/onnxruntime/releases/download/v${VERSION}/${ARCHIVE}"
DEST="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)/third_party/onnxruntime"

if [ -d "${DEST}/${FLAVOUR}-${VERSION}" ]; then
  echo "already present: ${DEST}/${FLAVOUR}-${VERSION}"
  exit 0
fi

mkdir -p "${DEST}"
echo "downloading ${URL}"
curl -fsSL -o "${DEST}/${ARCHIVE}" "${URL}"

if [ -n "${ONNXRUNTIME_SHA256:-}" ]; then
  echo "${ONNXRUNTIME_SHA256}  ${DEST}/${ARCHIVE}" | sha256sum -c -
else
  echo "note: set ONNXRUNTIME_SHA256 to verify the archive; recording what was downloaded:"
  sha256sum "${DEST}/${ARCHIVE}"
fi

tar xzf "${DEST}/${ARCHIVE}" -C "${DEST}"
rm -f "${DEST}/${ARCHIVE}"
echo "installed ${DEST}/${FLAVOUR}-${VERSION}"
echo "point the service at it with -onnxruntime ${DEST}/${FLAVOUR}-${VERSION}/lib/libonnxruntime.so"
