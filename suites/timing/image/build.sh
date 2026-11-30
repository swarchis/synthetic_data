#!/bin/bash
# Build rtl-env-eda offline for this machine's architecture. Needs the local rtl-env image and the matching
# OSS CAD Suite tarball in vendor/ (linux-arm64 on Apple Silicon, linux-x64 on x86 machines).
set -euo pipefail
cd "$(dirname "$0")"
BASE_ID=$(docker image inspect rtl-env:latest --format '{{.Id}}')
docker build --network none --build-arg BASE=rtl-env:latest --build-arg BASE_ID="$BASE_ID" -t rtl-env-eda .
docker image inspect rtl-env-eda --format 'rtl-env-eda {{.Id}} {{.Architecture}} {{.Size}} bytes'
