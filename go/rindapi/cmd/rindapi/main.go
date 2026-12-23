// Command rindapi serves cheese-microbiome predictions over HTTP (and gRPC, milestone 7).
package main

import (
	"encoding/json"
	"log/slog"
	"net/http"
	"os"

	"github.com/EmilStasevski/rindscope/go/rindapi/internal/health"
)

const version = "0.1.0"

func main() {
	log := slog.New(slog.NewJSONHandler(os.Stdout, nil))

	mux := http.NewServeMux()
	mux.HandleFunc("GET /healthz", func(w http.ResponseWriter, _ *http.Request) {
		w.Header().Set("Content-Type", "application/json")
		_ = json.NewEncoder(w).Encode(health.New(version, ""))
	})

	addr := os.Getenv("RINDAPI_ADDR")
	if addr == "" {
		addr = ":8080"
	}
	log.Info("rindapi listening", "addr", addr, "version", version)
	if err := http.ListenAndServe(addr, mux); err != nil {
		log.Error("server stopped", "err", err)
		os.Exit(1)
	}
}
