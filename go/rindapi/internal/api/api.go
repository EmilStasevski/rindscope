// Package api is the HTTP surface of rindapi.
package api

import (
	"context"
	"encoding/json"
	"errors"
	"log/slog"
	"net/http"
	"time"

	"github.com/prometheus/client_golang/prometheus"
	"github.com/prometheus/client_golang/prometheus/promauto"

	"github.com/EmilStasevski/rindscope/go/rindapi/internal/model"
)

// Predictor is what the API needs from the inference engine. Narrow on purpose: the tests
// substitute a fake rather than loading onnxruntime.
type Predictor interface {
	Predict(ctx context.Context, features []float32) ([]float32, error)
	Provider() string
}

// Metrics are the Prometheus series this service exposes.
type Metrics struct {
	Requests  *prometheus.CounterVec
	Latency   *prometheus.HistogramVec
	BinsMatch prometheus.Histogram
}

// NewMetrics registers the series on the given registry.
func NewMetrics(registry prometheus.Registerer) *Metrics {
	factory := promauto.With(registry)
	return &Metrics{
		Requests: factory.NewCounterVec(
			prometheus.CounterOpts{
				Name: "rindapi_requests_total",
				Help: "Requests by route and outcome.",
			},
			[]string{"route", "status"},
		),
		Latency: factory.NewHistogramVec(
			prometheus.HistogramOpts{
				Name:    "rindapi_request_duration_seconds",
				Help:    "Request latency by route.",
				Buckets: prometheus.DefBuckets,
			},
			[]string{"route"},
		),
		BinsMatch: factory.NewHistogram(prometheus.HistogramOpts{
			Name: "rindapi_matched_bin_fraction",
			Help: "Fraction of the model's bins present in a request, a data-drift signal.",
			// A healthy client overlaps heavily; a collapsing fraction means the client's
			// sketching settings or its data have drifted away from the trained model.
			Buckets: []float64{0.01, 0.05, 0.1, 0.25, 0.5, 0.75, 0.9, 0.99},
		}),
	}
}

// Server wires the model, the engine and the metrics into handlers.
type Server struct {
	// AllowedOrigins are the browser origins permitted to call this service. The dashboard is
	// served from a different port than the API, so without this every fetch from it fails CORS
	// and the browser reports only "Failed to fetch". Empty means same-origin only.
	AllowedOrigins []string

	Spec     *model.Spec
	Engine   Predictor
	Log      *slog.Logger
	Metrics  *Metrics
	Version  string
	Ready    func() bool
	MaxBytes int64
}

// Routes builds the mux.
func (s *Server) Routes() http.Handler {
	mux := http.NewServeMux()
	mux.Handle("GET /healthz", s.instrument("healthz", s.handleHealth))
	mux.Handle("GET /readyz", s.instrument("readyz", s.handleReady))
	mux.Handle("GET /model", s.instrument("model", s.handleModel))
	mux.Handle("POST /predict", s.instrument("predict", s.handlePredict))
	// Preflight for the dashboard's cross-origin POST.
	mux.Handle("OPTIONS /", http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		s.applyCORS(w, r)
		w.WriteHeader(http.StatusNoContent)
	}))
	return s.cors(mux)
}

// cors answers preflights and tags responses for the allowed origins.
func (s *Server) cors(next http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		s.applyCORS(w, r)
		next.ServeHTTP(w, r)
	})
}

func (s *Server) applyCORS(w http.ResponseWriter, r *http.Request) {
	origin := r.Header.Get("Origin")
	if origin == "" {
		return
	}
	for _, allowed := range s.AllowedOrigins {
		// "*" is accepted for local development only; the flag's default lists real origins.
		if allowed == "*" || allowed == origin {
			w.Header().Set("Access-Control-Allow-Origin", origin)
			w.Header().Set("Vary", "Origin")
			w.Header().Set("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
			w.Header().Set("Access-Control-Allow-Headers", "Content-Type")
			w.Header().Set("Access-Control-Max-Age", "600")
			return
		}
	}
}

func (s *Server) instrument(route string, next http.HandlerFunc) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		started := time.Now()
		recorder := &statusRecorder{ResponseWriter: w, status: http.StatusOK}
		next(recorder, r)
		elapsed := time.Since(started)
		if s.Metrics != nil {
			s.Metrics.Latency.WithLabelValues(route).Observe(elapsed.Seconds())
			s.Metrics.Requests.WithLabelValues(route, http.StatusText(recorder.status)).Inc()
		}
		s.Log.Info("request",
			"route", route,
			"method", r.Method,
			"status", recorder.status,
			"duration_ms", elapsed.Milliseconds(),
		)
	})
}

type statusRecorder struct {
	http.ResponseWriter
	status int
}

func (r *statusRecorder) WriteHeader(code int) {
	r.status = code
	r.ResponseWriter.WriteHeader(code)
}

func writeJSON(w http.ResponseWriter, status int, payload any) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(payload)
}

type errorBody struct {
	Error string `json:"error"`
}

func (s *Server) handleHealth(w http.ResponseWriter, _ *http.Request) {
	writeJSON(w, http.StatusOK, map[string]any{
		"status":   "ok",
		"version":  s.Version,
		"provider": s.Engine.Provider(),
		"model":    s.Spec.Model,
	})
}

func (s *Server) handleReady(w http.ResponseWriter, _ *http.Request) {
	if s.Ready != nil && !s.Ready() {
		writeJSON(w, http.StatusServiceUnavailable, map[string]any{"status": "not ready"})
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"status": "ready"})
}

// handleModel reports what is being served, including how well it scored. A service that will not
// say how accurate it is invites its output being trusted more than it should be.
func (s *Server) handleModel(w http.ResponseWriter, _ *http.Request) {
	writeJSON(w, http.StatusOK, map[string]any{
		"model":               s.Spec.Model,
		"classes":             s.Spec.Classes,
		"features":            s.Spec.NFeatures,
		"kmer":                s.Spec.Kmer,
		"leave_one_pdo_out":   s.Spec.LeaveOnePDOOut,
		"calibration_warning": s.Spec.CalibrationWarning(),
	})
}

func (s *Server) handlePredict(w http.ResponseWriter, r *http.Request) {
	limit := s.MaxBytes
	if limit <= 0 {
		limit = 32 << 20
	}
	r.Body = http.MaxBytesReader(w, r.Body, limit)

	var profile model.Profile
	decoder := json.NewDecoder(r.Body)
	decoder.DisallowUnknownFields()
	if err := decoder.Decode(&profile); err != nil {
		writeJSON(w, http.StatusBadRequest, errorBody{Error: "cannot parse body: " + err.Error()})
		return
	}
	if err := s.Spec.Validate(&profile); err != nil {
		writeJSON(w, http.StatusUnprocessableEntity, errorBody{Error: err.Error()})
		return
	}

	features, matched := s.Spec.Vectorise(&profile)
	if s.Metrics != nil && s.Spec.NFeatures > 0 {
		s.Metrics.BinsMatch.Observe(float64(matched) / float64(s.Spec.NFeatures))
	}

	probabilities, err := s.Engine.Predict(r.Context(), features)
	if err != nil {
		if errors.Is(err, r.Context().Err()) {
			writeJSON(w, http.StatusRequestTimeout, errorBody{Error: "request cancelled"})
			return
		}
		s.Log.Error("inference failed", "err", err)
		writeJSON(w, http.StatusInternalServerError, errorBody{Error: "inference failed"})
		return
	}

	prediction := s.Spec.Decide(profile.RunAccession, probabilities, matched)
	writeJSON(w, http.StatusOK, prediction)
}
