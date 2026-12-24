package model

import (
	"encoding/json"
	"math"
	"os"
	"path/filepath"
	"testing"
)

// writeSpec lays down a sidecar and an ONNX placeholder, returning the sidecar's path.
func writeSpec(t *testing.T, sidecar Sidecar) string {
	t.Helper()
	dir := t.TempDir()
	raw, err := json.Marshal(sidecar)
	if err != nil {
		t.Fatalf("marshalling sidecar: %v", err)
	}
	path := filepath.Join(dir, "kmer_classifier.json")
	if err := os.WriteFile(path, raw, 0o600); err != nil {
		t.Fatalf("writing sidecar: %v", err)
	}
	if err := os.WriteFile(filepath.Join(dir, "kmer_classifier.onnx"), []byte("graph"), 0o600); err != nil {
		t.Fatalf("writing graph: %v", err)
	}
	return path
}

func testSidecar() Sidecar {
	return Sidecar{
		Model:       "kmer_logreg_topk",
		Classes:     []string{"PLCF", "PPC", "PPS"},
		FeatureBins: []uint32{10, 20, 30, 40},
		NFeatures:   4,
		Kmer:        KmerSettings{K: 21, Bits: 20, MinCount: 2, MinQuality: 20},
		InputName:   "X",
		OutputNames: []string{"label", "probabilities"},
	}
}

func TestLoadReadsSidecarAndFindsGraph(t *testing.T) {
	spec, err := Load(writeSpec(t, testSidecar()))
	if err != nil {
		t.Fatalf("Load: %v", err)
	}
	if spec.NFeatures != 4 || len(spec.Classes) != 3 {
		t.Fatalf("unexpected spec: %+v", spec.Sidecar)
	}
	if _, err := os.Stat(spec.ONNXPath()); err != nil {
		t.Fatalf("graph path wrong: %v", err)
	}
}

func TestLoadRejectsFeatureCountMismatch(t *testing.T) {
	sidecar := testSidecar()
	sidecar.NFeatures = 99 // lies about how many bins it lists
	_, err := Load(writeSpec(t, sidecar))
	if err == nil {
		t.Fatal("expected a mismatch error")
	}
}

func TestLoadRejectsMissingGraph(t *testing.T) {
	dir := t.TempDir()
	raw, _ := json.Marshal(testSidecar())
	path := filepath.Join(dir, "kmer_classifier.json")
	if err := os.WriteFile(path, raw, 0o600); err != nil {
		t.Fatal(err)
	}
	if _, err := Load(path); err == nil {
		t.Fatal("expected an error when the graph is absent")
	}
}

func loadTestSpec(t *testing.T) *Spec {
	t.Helper()
	spec, err := Load(writeSpec(t, testSidecar()))
	if err != nil {
		t.Fatalf("Load: %v", err)
	}
	return spec
}

func TestValidateAcceptsAMatchingProfile(t *testing.T) {
	spec := loadTestSpec(t)
	profile := &Profile{
		RunAccession: "ERR1", K: 21, Bits: 20,
		Bins: []uint32{10, 20}, Counts: []uint32{5, 10}, TotalKmers: 1000,
	}
	if err := spec.Validate(profile); err != nil {
		t.Fatalf("Validate: %v", err)
	}
}

func TestValidateRejectsMismatchedKmerSettings(t *testing.T) {
	spec := loadTestSpec(t)
	cases := []struct {
		name    string
		profile Profile
	}{
		{"wrong k", Profile{K: 31, Bits: 20, Bins: []uint32{10}, Counts: []uint32{1}, TotalKmers: 10}},
		{"wrong bits", Profile{K: 21, Bits: 22, Bins: []uint32{10}, Counts: []uint32{1}, TotalKmers: 10}},
		{"no total", Profile{K: 21, Bits: 20, Bins: []uint32{10}, Counts: []uint32{1}}},
		{"length mismatch", Profile{K: 21, Bits: 20, Bins: []uint32{10, 20}, Counts: []uint32{1}, TotalKmers: 10}},
		{"empty", Profile{K: 21, Bits: 20, TotalKmers: 10}},
		{"bin out of range", Profile{K: 21, Bits: 20, Bins: []uint32{1 << 21}, Counts: []uint32{1}, TotalKmers: 10}},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			profile := tc.profile
			if err := spec.Validate(&profile); err == nil {
				t.Fatalf("expected %s to be rejected", tc.name)
			}
		})
	}
}

func TestVectoriseAppliesTheTrainingTransform(t *testing.T) {
	spec := loadTestSpec(t)
	profile := &Profile{
		K: 21, Bits: 20,
		Bins:       []uint32{10, 30},
		Counts:     []uint32{100, 400},
		TotalKmers: 1000,
	}
	features, matched := spec.Vectorise(profile)
	if matched != 2 {
		t.Fatalf("expected 2 matched bins, got %d", matched)
	}
	// log1p(count/total * 1e6)
	want0 := float32(math.Log1p(100.0 / 1000.0 * 1e6))
	want2 := float32(math.Log1p(400.0 / 1000.0 * 1e6))
	if features[0] != want0 || features[2] != want2 {
		t.Fatalf("transform wrong: got %v, want [%v _ %v _]", features, want0, want2)
	}
	if features[1] != 0 || features[3] != 0 {
		t.Fatalf("absent bins must stay zero, got %v", features)
	}
}

func TestVectoriseIgnoresBinsTheModelDoesNotUse(t *testing.T) {
	spec := loadTestSpec(t)
	profile := &Profile{
		K: 21, Bits: 20,
		Bins:       []uint32{10, 999999},
		Counts:     []uint32{100, 100},
		TotalKmers: 1000,
	}
	_, matched := spec.Vectorise(profile)
	if matched != 1 {
		t.Fatalf("expected only the known bin to match, got %d", matched)
	}
}

func TestVectoriseIsIndependentOfSequencingDepth(t *testing.T) {
	// The same composition at ten times the depth must produce identical features, which is the
	// whole point of normalising by the sample's own total.
	spec := loadTestSpec(t)
	shallow := &Profile{K: 21, Bits: 20, Bins: []uint32{10, 20}, Counts: []uint32{10, 20}, TotalKmers: 100}
	deep := &Profile{K: 21, Bits: 20, Bins: []uint32{10, 20}, Counts: []uint32{100, 200}, TotalKmers: 1000}
	a, _ := spec.Vectorise(shallow)
	b, _ := spec.Vectorise(deep)
	for i := range a {
		if a[i] != b[i] {
			t.Fatalf("depth changed the features at %d: %v vs %v", i, a[i], b[i])
		}
	}
}

func TestDecidePicksTheHighestProbability(t *testing.T) {
	spec := loadTestSpec(t)
	prediction := spec.Decide("ERR1", []float32{0.1, 0.7, 0.2}, 3)
	if prediction.Class != "PPC" {
		t.Fatalf("expected PPC, got %s", prediction.Class)
	}
	if prediction.Confidence < 0.69 || prediction.Confidence > 0.71 {
		t.Fatalf("confidence wrong: %v", prediction.Confidence)
	}
	if len(prediction.Probabilities) != 3 {
		t.Fatalf("expected a probability per class, got %v", prediction.Probabilities)
	}
	if prediction.Calibration == "" {
		t.Fatal("the calibration warning must travel with every prediction")
	}
}

func TestDecideReportsBinOverlap(t *testing.T) {
	spec := loadTestSpec(t)
	prediction := spec.Decide("ERR1", []float32{0.5, 0.3, 0.2}, 1)
	if prediction.MatchedBins != 1 || prediction.ModelBins != 4 {
		t.Fatalf("overlap not reported: %+v", prediction)
	}
}
