package api

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"io"
	"log/slog"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/prometheus/client_golang/prometheus"

	"github.com/EmilStasevski/rindscope/go/rindapi/internal/model"
)

// fakeEngine stands in for onnxruntime so the API can be tested without the native library.
type fakeEngine struct {
	probabilities []float32
	err           error
	lastFeatures  []float32
}

func (f *fakeEngine) Predict(_ context.Context, features []float32) ([]float32, error) {
	f.lastFeatures = features
	if f.err != nil {
		return nil, f.err
	}
	return f.probabilities, nil
}

func (f *fakeEngine) Provider() string { return "FakeExecutionProvider" }

func newServer(t *testing.T, engine Predictor) *Server {
	t.Helper()
	dir := t.TempDir()
	sidecar := model.Sidecar{
		Model:       "kmer_logreg_topk",
		Classes:     []string{"PLCF", "PPC", "PPS"},
		FeatureBins: []uint32{10, 20, 30, 40},
		NFeatures:   4,
		Kmer:        model.KmerSettings{K: 21, Bits: 20, MinCount: 2, MinQuality: 20},
		InputName:   "X",
		OutputNames: []string{"label", "probabilities"},
		LeaveOnePDOOut: model.Metrics{
			BalancedAccuracy: 0.633, MacroF1: 0.638, TopK: 8192,
		},
	}
	raw, err := json.Marshal(sidecar)
	if err != nil {
		t.Fatal(err)
	}
	path := filepath.Join(dir, "kmer_classifier.json")
	if err := os.WriteFile(path, raw, 0o600); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(dir, "kmer_classifier.onnx"), []byte("graph"), 0o600); err != nil {
		t.Fatal(err)
	}
	spec, err := model.Load(path)
	if err != nil {
		t.Fatal(err)
	}
	return &Server{
		Spec:    spec,
		Engine:  engine,
		Log:     slog.New(slog.NewTextHandler(io.Discard, nil)),
		Metrics: NewMetrics(prometheus.NewRegistry()),
		Version: "test",
		Ready:   func() bool { return true },
	}
}

func post(t *testing.T, handler http.Handler, path string, body any) *httptest.ResponseRecorder {
	t.Helper()
	raw, err := json.Marshal(body)
	if err != nil {
		t.Fatal(err)
	}
	request := httptest.NewRequest(http.MethodPost, path, bytes.NewReader(raw))
	recorder := httptest.NewRecorder()
	handler.ServeHTTP(recorder, request)
	return recorder
}

func TestHealthReportsProviderAndVersion(t *testing.T) {
	server := newServer(t, &fakeEngine{})
	request := httptest.NewRequest(http.MethodGet, "/healthz", nil)
	recorder := httptest.NewRecorder()
	server.Routes().ServeHTTP(recorder, request)

	if recorder.Code != http.StatusOK {
		t.Fatalf("status %d", recorder.Code)
	}
	var body map[string]any
	if err := json.Unmarshal(recorder.Body.Bytes(), &body); err != nil {
		t.Fatal(err)
	}
	if body["provider"] != "FakeExecutionProvider" || body["version"] != "test" {
		t.Fatalf("unexpected health body: %v", body)
	}
}

func TestModelEndpointPublishesMeasuredAccuracy(t *testing.T) {
	server := newServer(t, &fakeEngine{})
	request := httptest.NewRequest(http.MethodGet, "/model", nil)
	recorder := httptest.NewRecorder()
	server.Routes().ServeHTTP(recorder, request)

	var body map[string]any
	if err := json.Unmarshal(recorder.Body.Bytes(), &body); err != nil {
		t.Fatal(err)
	}
	metrics, ok := body["leave_one_pdo_out"].(map[string]any)
	if !ok {
		t.Fatalf("no metrics in /model: %v", body)
	}
	if metrics["balanced_accuracy"].(float64) != 0.633 {
		t.Fatalf("accuracy not published: %v", metrics)
	}
	if body["calibration_warning"] == "" {
		t.Fatal("the calibration warning must be published with the model")
	}
}

func TestPredictReturnsAClassAndProbabilities(t *testing.T) {
	engine := &fakeEngine{probabilities: []float32{0.2, 0.7, 0.1}}
	server := newServer(t, engine)
	recorder := post(t, server.Routes(), "/predict", model.Profile{
		RunAccession: "ERR1", K: 21, Bits: 20,
		Bins: []uint32{10, 30}, Counts: []uint32{100, 400}, TotalKmers: 1000,
	})

	if recorder.Code != http.StatusOK {
		t.Fatalf("status %d: %s", recorder.Code, recorder.Body.String())
	}
	var prediction model.Prediction
	if err := json.Unmarshal(recorder.Body.Bytes(), &prediction); err != nil {
		t.Fatal(err)
	}
	if prediction.Class != "PPC" {
		t.Fatalf("expected PPC, got %s", prediction.Class)
	}
	if prediction.MatchedBins != 2 {
		t.Fatalf("expected 2 matched bins, got %d", prediction.MatchedBins)
	}
	if len(engine.lastFeatures) != 4 {
		t.Fatalf("engine received %d features, want 4", len(engine.lastFeatures))
	}
}

func TestPredictRejectsAMismatchedProfile(t *testing.T) {
	server := newServer(t, &fakeEngine{probabilities: []float32{0.2, 0.7, 0.1}})
	recorder := post(t, server.Routes(), "/predict", model.Profile{
		RunAccession: "ERR1", K: 31, Bits: 20,
		Bins: []uint32{10}, Counts: []uint32{100}, TotalKmers: 1000,
	})
	if recorder.Code != http.StatusUnprocessableEntity {
		t.Fatalf("expected 422 for a k mismatch, got %d: %s", recorder.Code, recorder.Body.String())
	}
}

func TestPredictRejectsUnknownFields(t *testing.T) {
	// A client sending a field the server does not know is probably using a different schema;
	// accepting it silently would hide the mismatch until the predictions looked odd.
	server := newServer(t, &fakeEngine{})
	request := httptest.NewRequest(
		http.MethodPost, "/predict",
		bytes.NewReader([]byte(`{"run_accession":"ERR1","bins":[10],"counts":[1],"total_kmers":10,"surprise":true}`)),
	)
	recorder := httptest.NewRecorder()
	server.Routes().ServeHTTP(recorder, request)
	if recorder.Code != http.StatusBadRequest {
		t.Fatalf("expected 400, got %d", recorder.Code)
	}
}

func TestPredictReportsInferenceFailure(t *testing.T) {
	server := newServer(t, &fakeEngine{err: errors.New("graph exploded")})
	recorder := post(t, server.Routes(), "/predict", model.Profile{
		RunAccession: "ERR1", K: 21, Bits: 20,
		Bins: []uint32{10}, Counts: []uint32{100}, TotalKmers: 1000,
	})
	if recorder.Code != http.StatusInternalServerError {
		t.Fatalf("expected 500, got %d", recorder.Code)
	}
	if bytes.Contains(recorder.Body.Bytes(), []byte("graph exploded")) {
		t.Fatal("internal error detail must not leak to the client")
	}
}

func TestReadyReflectsReadiness(t *testing.T) {
	server := newServer(t, &fakeEngine{})
	server.Ready = func() bool { return false }
	request := httptest.NewRequest(http.MethodGet, "/readyz", nil)
	recorder := httptest.NewRecorder()
	server.Routes().ServeHTTP(recorder, request)
	if recorder.Code != http.StatusServiceUnavailable {
		t.Fatalf("expected 503 when not ready, got %d", recorder.Code)
	}
}

func TestMetricsRecordBinOverlap(t *testing.T) {
	registry := prometheus.NewRegistry()
	server := newServer(t, &fakeEngine{probabilities: []float32{0.2, 0.7, 0.1}})
	server.Metrics = NewMetrics(registry)

	post(t, server.Routes(), "/predict", model.Profile{
		RunAccession: "ERR1", K: 21, Bits: 20,
		Bins: []uint32{10, 20}, Counts: []uint32{1, 2}, TotalKmers: 10,
	})

	families, err := registry.Gather()
	if err != nil {
		t.Fatal(err)
	}
	var found bool
	for _, family := range families {
		if family.GetName() == "rindapi_matched_bin_fraction" {
			found = true
			if family.GetMetric()[0].GetHistogram().GetSampleCount() != 1 {
				t.Fatal("bin overlap not observed")
			}
		}
	}
	if !found {
		t.Fatal("rindapi_matched_bin_fraction not registered")
	}
}

func TestCORSAllowsTheDashboardOrigin(t *testing.T) {
	// Without these headers the browser reports only "Failed to fetch" and the dashboard looks
	// like the service is down. This is a regression test for exactly that.
	server := newServer(t, &fakeEngine{probabilities: []float32{0.2, 0.7, 0.1}})
	server.AllowedOrigins = []string{"http://localhost:5173"}

	request := httptest.NewRequest(http.MethodGet, "/healthz", nil)
	request.Header.Set("Origin", "http://localhost:5173")
	recorder := httptest.NewRecorder()
	server.Routes().ServeHTTP(recorder, request)

	if got := recorder.Header().Get("Access-Control-Allow-Origin"); got != "http://localhost:5173" {
		t.Fatalf("allow-origin header is %q", got)
	}
	if recorder.Header().Get("Vary") != "Origin" {
		t.Fatal("Vary: Origin is required when the header depends on the request origin")
	}
}

func TestCORSRefusesAnUnknownOrigin(t *testing.T) {
	server := newServer(t, &fakeEngine{})
	server.AllowedOrigins = []string{"http://localhost:5173"}

	request := httptest.NewRequest(http.MethodGet, "/healthz", nil)
	request.Header.Set("Origin", "https://example.invalid")
	recorder := httptest.NewRecorder()
	server.Routes().ServeHTTP(recorder, request)

	if recorder.Header().Get("Access-Control-Allow-Origin") != "" {
		t.Fatal("an unlisted origin must not be allowed")
	}
}

func TestPreflightIsAnswered(t *testing.T) {
	server := newServer(t, &fakeEngine{})
	server.AllowedOrigins = []string{"http://localhost:5173"}

	request := httptest.NewRequest(http.MethodOptions, "/predict", nil)
	request.Header.Set("Origin", "http://localhost:5173")
	recorder := httptest.NewRecorder()
	server.Routes().ServeHTTP(recorder, request)

	if recorder.Code != http.StatusNoContent {
		t.Fatalf("preflight returned %d", recorder.Code)
	}
	if !strings.Contains(recorder.Header().Get("Access-Control-Allow-Methods"), "POST") {
		t.Fatal("preflight must allow POST")
	}
}
