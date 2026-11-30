# rtl-env-eda: the rtl-env image plus one pinned OSS CAD Suite build. The build needs no network: the base
# image is local and the suite tarball is vendored in vendor/ (checked against its sha256 here).
#
#   suites/timing/image/build.sh            (builds rtl-env-eda for this machine's architecture)
#
# Python 3.12, cocotb 2.1.0, Icarus Verilog 12 and Verilator come from the base image, unchanged, so the existing
# graders and tests behave exactly as before. Only the flow tools come from the suite, through shims in
# /opt/eda/bin that call the suite's own wrapper scripts by absolute path (those wrappers find the suite's
# bundled libraries; the suite's python, iverilog and verilator are not put on PATH).
ARG BASE=rtl-env:latest
FROM ${BASE}

ARG OSS_DATE=2026-10-21
ARG OSS_STAMP=20261021
ARG TARGETARCH
# Digests published by GitHub for the 2026-10-21 release assets (checked again after download).
ARG OSS_SHA256_X64=dde9f1700dece195a98a9b15845a4f4043b2aab1dacf9be498bbad0c3be1f247
ARG OSS_SHA256_ARM64=f550d9c71988f474ba4e420677c39955255e6929db02d887aea40c5614c6e51b
ARG BASE_ID=unknown

COPY vendor/ /tmp/vendor/
RUN set -e; \
    case "$TARGETARCH" in \
      amd64) P=linux-x64;   S=$OSS_SHA256_X64 ;; \
      arm64) P=linux-arm64; S=$OSS_SHA256_ARM64 ;; \
      *) echo "unsupported architecture: $TARGETARCH"; exit 1 ;; \
    esac; \
    F=/tmp/vendor/oss-cad-suite-$P-$OSS_STAMP.tgz; \
    echo "$S  $F" | sha256sum -c -; \
    tar -xzf "$F" -C /opt; \
    rm -rf /tmp/vendor; \
    echo "$P $S" > /opt/oss-cad-suite.sha256

RUN set -e; mkdir -p /opt/eda/bin; \
    for t in yosys yosys-abc yosys-config yosys-smtbmc nextpnr-ice40 nextpnr-ecp5 icepack icetime icebox_vlog ecppack; do \
      if [ -e /opt/oss-cad-suite/bin/$t ]; then \
        printf '#!/bin/sh\nexec /opt/oss-cad-suite/bin/%s "$@"\n' "$t" > /opt/eda/bin/$t; chmod +x /opt/eda/bin/$t; \
      fi; \
    done
ENV PATH=/opt/eda/bin:$PATH

RUN { echo "image rtl-env-eda"; \
      echo "base $BASE_ID"; \
      echo "oss-cad-suite $OSS_DATE $(cat /opt/oss-cad-suite.sha256)"; \
      echo "yosys: $(yosys -V)"; \
      echo "nextpnr-ice40: $(nextpnr-ice40 --version 2>&1 | head -1)"; \
      echo "nextpnr-ecp5: $(nextpnr-ecp5 --version 2>&1 | head -1)"; \
      echo "icepack: $(readlink -f /opt/oss-cad-suite/bin/icepack 2>/dev/null || echo present)"; \
      echo "iverilog (base image): $(iverilog -V 2>&1 | head -1)"; \
      echo "verilator (base image): $(verilator --version)"; \
      echo "python (base image): $(python3 --version)"; \
      echo "cocotb (base image): $(python3 -c 'import cocotb; print(cocotb.__version__)')"; \
    } > /opt/tool_versions.txt && cat /opt/tool_versions.txt

WORKDIR /work
