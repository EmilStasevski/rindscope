// Command rindapi serves cheese-microbiome predictions over HTTP.
//
// It loads the ONNX graph exported by `py/scripts/export_onnx.py` and the sidecar that describes
// it, then answers POST /predict with a class and calibrated-as-far-as-they-go probabilities.
//
// The service refuses to start without a model. A prediction API that silently returns zeros when
// its model is missing is worse than one that will not boot.
package main

import (
	"context"
	"errors"
	"flag"
	"fmt"
	"log/slog"
	"net/http"
	"os"
	"os/signal"
	"path/filepath"
	"strings"
	"syscall"
	"time"

	"github.com/prometheus/client_golang/prometheus"
	"github.com/prometheus/client_golang/prometheus/promhttp"

	"github.com/EmilStasevski/rindscope/go/rindapi/internal/api"
	"github.com/EmilStasevski/rindscope/go/rindapi/internal/infer"
	"github.com/EmilStasevski/rindscope/go/rindapi/internal/model"
)

const version = "0.1.0"

func main() {
	var (
		addr        = flag.String("addr", envOr("RINDAPI_ADDR", ":8080"), "listen address")
		metricsAddr = flag.String("metrics-addr", envOr("RINDAPI_METRICS_ADDR", ":9090"), "metrics listen address")
		sidecar     = flag.String("model", envOr("RINDAPI_MODEL", "models/kmer_classifier.json"), "path to the model sidecar JSON")
		ortLib      = flag.String("onnxruntime", envOr("RINDAPI_ONNXRUNTIME", ""), "path to libonnxruntime.so")
		maxBatch    = flag.Int("max-batch", 16, "profiles per inference batch")
		healthcheck = flag.Bool("healthcheck", false,
			"probe the local service's /readyz and exit 0 or 1; for a container HEALTHCHECK")
		maxWait = flag.Duration("max-wait", time.Millisecond, "how long a batch waits to fill")
		origins = flag.String("allowed-origins", envOr("RINDAPI_ALLOWED_ORIGINS",
			"http://localhost:5173,http://127.0.0.1:5173,http://localhost:4173,http://127.0.0.1:4173"),
			"comma-separated browser origins allowed to call this service")
	)
	flag.Parse()

	// Probe mode: the container healthcheck runs this same binary, so the slim image needs no curl
	// and the probe cannot drift from the service it probes.
	if *healthcheck {
		os.Exit(probe(*addr))
	}

	log := slog.New(slog.NewJSONHandler(os.Stdout, &slog.HandlerOptions{Level: slog.LevelInfo}))

	spec, err := model.Load(*sidecar)
	if err != nil {
		log.Error("cannot load model", "path", *sidecar, "err", err)
		os.Exit(1)
	}
	log.Info("model loaded",
		"model", spec.Model,
		"classes", len(spec.Classes),
		"features", spec.NFeatures,
		"k", spec.Kmer.K,
		"bits", spec.Kmer.Bits,
		"balanced_accuracy", spec.LeaveOnePDOOut.BalancedAccuracy,
	)

	engine, err := infer.New(infer.Config{
		SharedLibraryPath: resolveRuntime(*ortLib),
		ModelPath:         spec.ONNXPath(),
		InputName:         spec.InputName,
		OutputNames:       spec.OutputNames,
		NFeatures:         spec.NFeatures,
		NClasses:          len(spec.Classes),
		MaxBatch:          *maxBatch,
		MaxWait:           *maxWait,
	})
	if err != nil {
		log.Error("cannot start inference engine", "err", err)
		os.Exit(1)
	}
	defer func() {
		if err := engine.Close(); err != nil {
			log.Error("engine shutdown", "err", err)
		}
	}()

	registry := prometheus.NewRegistry()
	registry.MustRegister(prometheus.NewGoCollector(), prometheus.NewProcessCollector(prometheus.ProcessCollectorOpts{}))

	server := &api.Server{
		AllowedOrigins: strings.Split(*origins, ","),
		Spec:           spec,
		Engine:         engine,
		Log:            log,
		Metrics:        api.NewMetrics(registry),
		Version:        version,
		Ready:          func() bool { return true },
	}

	httpServer := &http.Server{
		Addr:              *addr,
		Handler:           server.Routes(),
		ReadHeaderTimeout: 5 * time.Second,
		ReadTimeout:       30 * time.Second,
		WriteTimeout:      30 * time.Second,
		IdleTimeout:       60 * time.Second,
	}
	metricsServer := &http.Server{
		Addr:              *metricsAddr,
		Handler:           promhttp.HandlerFor(registry, promhttp.HandlerOpts{Registry: registry}),
		ReadHeaderTimeout: 5 * time.Second,
	}

	go func() {
		log.Info("metrics listening", "addr", *metricsAddr)
		if err := metricsServer.ListenAndServe(); err != nil && !errors.Is(err, http.ErrServerClosed) {
			log.Error("metrics server stopped", "err", err)
		}
	}()

	go func() {
		log.Info("rindapi listening", "addr", *addr, "version", version, "provider", engine.Provider())
		if err := httpServer.ListenAndServe(); err != nil && !errors.Is(err, http.ErrServerClosed) {
			log.Error("server stopped", "err", err)
			os.Exit(1)
		}
	}()

	// Graceful shutdown: in-flight predictions finish, new ones are refused.
	stop := make(chan os.Signal, 1)
	signal.Notify(stop, os.Interrupt, syscall.SIGTERM)
	<-stop
	log.Info("shutting down")

	ctx, cancel := context.WithTimeout(context.Background(), 15*time.Second)
	defer cancel()
	if err := httpServer.Shutdown(ctx); err != nil {
		log.Error("http shutdown", "err", err)
	}
	if err := metricsServer.Shutdown(ctx); err != nil {
		log.Error("metrics shutdown", "err", err)
	}
	log.Info("stopped")
}

// probe asks the local service whether it is ready. Returns a process exit code.
func probe(addr string) int {
	host := addr
	if strings.HasPrefix(host, ":") {
		host = "127.0.0.1" + host
	}
	client := &http.Client{Timeout: 3 * time.Second}
	response, err := client.Get("http://" + host + "/readyz")
	if err != nil {
		fmt.Fprintf(os.Stderr, "healthcheck: %v\n", err)
		return 1
	}
	defer func() { _ = response.Body.Close() }()
	if response.StatusCode != http.StatusOK {
		fmt.Fprintf(os.Stderr, "healthcheck: status %d\n", response.StatusCode)
		return 1
	}
	return 0
}

func envOr(key, fallback string) string {
	if value := os.Getenv(key); value != "" {
		return value
	}
	return fallback
}

// resolveRuntime finds libonnxruntime.so, preferring an explicit path, then the vendored copy.
func resolveRuntime(explicit string) string {
	if explicit != "" {
		return explicit
	}
	candidates := []string{
		"third_party/onnxruntime/onnxruntime-linux-x64-1.32.0/lib/libonnxruntime.so",
		"../../third_party/onnxruntime/onnxruntime-linux-x64-1.32.0/lib/libonnxruntime.so",
		"/usr/local/lib/libonnxruntime.so",
	}
	for _, candidate := range candidates {
		if absolute, err := filepath.Abs(candidate); err == nil {
			if _, err := os.Stat(absolute); err == nil {
				return absolute
			}
		}
	}
	return ""
}
