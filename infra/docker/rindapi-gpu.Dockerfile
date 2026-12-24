# rindapi, CUDA variant.
#
# Uses the GPU build of ONNX Runtime on a CUDA runtime base. Whether it is faster than the CPU
# image for this model is an open question and deliberately not claimed: the served model is a
# seven-class logistic regression over 8192 features, whose arithmetic is trivial next to the
# per-request overhead measured in docs/results.md. This image exists so the GPU path is testable,
# not because it is known to win.
#
# Requires the NVIDIA container toolkit on the host: docker run --gpus all ...

ARG GO_VERSION=1.27
ARG ORT_VERSION=1.32.0
ARG CUDA_IMAGE=nvidia/cuda:12.8.1-cudnn-runtime-ubuntu24.04

FROM golang:${GO_VERSION}-bookworm AS build
ARG ORT_VERSION
WORKDIR /src
RUN set -eux; \
    apt-get update; apt-get install -y --no-install-recommends ca-certificates curl; \
    rm -rf /var/lib/apt/lists/*; \
    curl -fsSL -o /tmp/ort.tgz \
      "https://github.com/microsoft/onnxruntime/releases/download/v${ORT_VERSION}/onnxruntime-linux-x64-gpu-${ORT_VERSION}.tgz"; \
    mkdir -p /opt/onnxruntime; \
    tar xzf /tmp/ort.tgz -C /opt/onnxruntime --strip-components=1; \
    rm /tmp/ort.tgz

COPY go/rindapi/go.mod go/rindapi/go.sum ./
RUN go mod download
COPY go/rindapi/ ./
RUN CGO_ENABLED=1 go build -trimpath -ldflags="-s -w" -o /out/rindapi ./cmd/rindapi

FROM ${CUDA_IMAGE} AS runtime
RUN set -eux; \
    apt-get update; \
    apt-get install -y --no-install-recommends ca-certificates; \
    rm -rf /var/lib/apt/lists/*; \
    useradd --system --uid 10001 --no-create-home rindapi

COPY --from=build /opt/onnxruntime/lib/libonnxruntime*.so* /usr/local/lib/
COPY --from=build /out/rindapi /usr/local/bin/rindapi
COPY models/ /models/
RUN ldconfig

USER 10001:10001
ENV RINDAPI_ADDR=:8080 \
    RINDAPI_METRICS_ADDR=:9090 \
    RINDAPI_MODEL=/models/kmer_classifier.json \
    RINDAPI_ONNXRUNTIME=/usr/local/lib/libonnxruntime.so
EXPOSE 8080 9090
ENTRYPOINT ["/usr/local/bin/rindapi"]
