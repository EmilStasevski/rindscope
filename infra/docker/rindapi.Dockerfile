# rindapi, CPU variant.
#
# Two stages: build against the ONNX Runtime headers, then ship a slim runtime image carrying only
# the binary, the shared library and the model. Distroless would be smaller still, but the cgo
# binary needs a libc and the glibc distroless image plus the runtime's own dependencies is close
# enough in size that the debugging cost is not worth it; the ADR for that decision is the comment
# you are reading.
#
# The model is baked in on purpose. The service refuses to start without one, and an image that
# needs a volume mount to do anything is not a demo.

ARG GO_VERSION=1.27
ARG ORT_VERSION=1.32.0

FROM golang:${GO_VERSION}-bookworm AS build
ARG ORT_VERSION
WORKDIR /src

# Fetch the ONNX Runtime first: it changes far less often than the code, so it stays cached.
RUN set -eux; \
    apt-get update; apt-get install -y --no-install-recommends ca-certificates curl; \
    rm -rf /var/lib/apt/lists/*; \
    curl -fsSL -o /tmp/ort.tgz \
      "https://github.com/microsoft/onnxruntime/releases/download/v${ORT_VERSION}/onnxruntime-linux-x64-${ORT_VERSION}.tgz"; \
    mkdir -p /opt/onnxruntime; \
    tar xzf /tmp/ort.tgz -C /opt/onnxruntime --strip-components=1; \
    rm /tmp/ort.tgz

COPY go/rindapi/go.mod go/rindapi/go.sum ./
RUN go mod download

COPY go/rindapi/ ./
RUN CGO_ENABLED=1 go build -trimpath -ldflags="-s -w" -o /out/rindapi ./cmd/rindapi

FROM debian:bookworm-slim AS runtime
RUN set -eux; \
    apt-get update; \
    apt-get install -y --no-install-recommends ca-certificates; \
    rm -rf /var/lib/apt/lists/*; \
    useradd --system --uid 10001 --no-create-home rindapi

COPY --from=build /opt/onnxruntime/lib/libonnxruntime.so* /usr/local/lib/
COPY --from=build /out/rindapi /usr/local/bin/rindapi
COPY models/ /models/
RUN ldconfig

USER 10001:10001
ENV RINDAPI_ADDR=:8080 \
    RINDAPI_METRICS_ADDR=:9090 \
    RINDAPI_MODEL=/models/kmer_classifier.json \
    RINDAPI_ONNXRUNTIME=/usr/local/lib/libonnxruntime.so
EXPOSE 8080 9090

# The service's own readiness endpoint, so the orchestrator waits for a loaded model rather than
# for a listening socket.
HEALTHCHECK --interval=10s --timeout=3s --start-period=10s --retries=3 \
  CMD ["/usr/local/bin/rindapi", "-healthcheck"]

ENTRYPOINT ["/usr/local/bin/rindapi"]
