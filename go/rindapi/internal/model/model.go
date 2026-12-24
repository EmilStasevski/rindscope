// Package model loads the exported k-mer classifier and turns a sparse profile into a prediction.
//
// The sidecar JSON written by `py/scripts/export_onnx.py` is the contract between the training
// code and this service: it names the bins the graph expects, in order, the class labels, and the
// k-mer settings a client must have used. Serving a profile built with a different k or a
// different bin count would produce confident nonsense, so those settings are checked, not assumed.
package model

import (
	"encoding/json"
	"fmt"
	"math"
	"os"
	"path/filepath"
	"sort"
)

// KmerSettings are the sketching parameters a request's profile must have been built with.
type KmerSettings struct {
	K             int    `json:"k"`
	Bits          int    `json:"bits"`
	MinCount      int    `json:"min_count"`
	MinQuality    int    `json:"min_quality"`
	Normalisation string `json:"normalisation"`
}

// Metrics as measured during export, carried so /healthz can report what is being served.
type Metrics struct {
	BalancedAccuracy float64 `json:"balanced_accuracy"`
	MacroF1          float64 `json:"macro_f1"`
	TopK             int     `json:"top_k"`
}

// Sidecar is the JSON that accompanies the ONNX graph.
type Sidecar struct {
	Model          string       `json:"model"`
	Classes        []string     `json:"classes"`
	FeatureBins    []uint32     `json:"feature_bins"`
	NFeatures      int          `json:"n_features"`
	Kmer           KmerSettings `json:"kmer"`
	InputName      string       `json:"input_name"`
	OutputNames    []string     `json:"output_names"`
	LeaveOnePDOOut Metrics      `json:"leave_one_pdo_out"`
	Note           string       `json:"note"`
}

// Spec is a loaded sidecar plus the lookup the hot path needs.
type Spec struct {
	Sidecar
	// binIndex maps a k-mer bin to its column in the model input.
	binIndex map[uint32]int
	onnxPath string
}

// Load reads the sidecar and checks the ONNX file next to it exists.
func Load(sidecarPath string) (*Spec, error) {
	raw, err := os.ReadFile(sidecarPath)
	if err != nil {
		return nil, fmt.Errorf("reading sidecar: %w", err)
	}
	var sidecar Sidecar
	if err := json.Unmarshal(raw, &sidecar); err != nil {
		return nil, fmt.Errorf("parsing sidecar %s: %w", sidecarPath, err)
	}
	if len(sidecar.Classes) == 0 {
		return nil, fmt.Errorf("sidecar %s lists no classes", sidecarPath)
	}
	if len(sidecar.FeatureBins) != sidecar.NFeatures {
		return nil, fmt.Errorf(
			"sidecar %s says %d features but lists %d bins",
			sidecarPath, sidecar.NFeatures, len(sidecar.FeatureBins),
		)
	}

	onnxPath := filepath.Join(filepath.Dir(sidecarPath), "kmer_classifier.onnx")
	if _, err := os.Stat(onnxPath); err != nil {
		return nil, fmt.Errorf("model graph missing next to sidecar: %w", err)
	}

	index := make(map[uint32]int, len(sidecar.FeatureBins))
	for i, bin := range sidecar.FeatureBins {
		index[bin] = i
	}
	return &Spec{Sidecar: sidecar, binIndex: index, onnxPath: onnxPath}, nil
}

// ONNXPath is where the graph lives.
func (s *Spec) ONNXPath() string { return s.onnxPath }

// Profile is a sparse k-mer profile as a client sends it.
type Profile struct {
	RunAccession string   `json:"run_accession"`
	K            int      `json:"k"`
	Bits         int      `json:"bits"`
	Bins         []uint32 `json:"bins"`
	Counts       []uint32 `json:"counts"`
	// TotalKmers is the count over the whole profile, including bins not sent. Normalisation at
	// training divided by the sample's full total, so a client that only sends the model's bins
	// must still say what the total was, or the scale is wrong.
	TotalKmers uint64 `json:"total_kmers"`
}

// Validate checks a request against the settings the model was trained with.
func (s *Spec) Validate(p *Profile) error {
	if len(p.Bins) != len(p.Counts) {
		return fmt.Errorf("bins and counts differ in length: %d vs %d", len(p.Bins), len(p.Counts))
	}
	if len(p.Bins) == 0 {
		return fmt.Errorf("profile has no bins")
	}
	if p.K != 0 && p.K != s.Kmer.K {
		return fmt.Errorf("profile built with k=%d, model expects k=%d", p.K, s.Kmer.K)
	}
	if p.Bits != 0 && p.Bits != s.Kmer.Bits {
		return fmt.Errorf("profile built with %d bits, model expects %d", p.Bits, s.Kmer.Bits)
	}
	if p.TotalKmers == 0 {
		return fmt.Errorf("total_kmers is required: counts are normalised by the sample total")
	}
	limit := uint32(1) << uint(s.Kmer.Bits)
	for _, bin := range p.Bins {
		if bin >= limit {
			return fmt.Errorf("bin %d is outside the %d-bin feature space", bin, limit)
		}
	}
	return nil
}

// Vectorise turns a sparse profile into the dense input the graph expects.
//
// Applies the training transform exactly: relative abundance against the sample's own total,
// scaled by 1e6, then log1p. Bins the model does not use are ignored; bins the model wants that
// the client did not send stay zero, which is what an absent k-mer means.
func (s *Spec) Vectorise(p *Profile) ([]float32, int) {
	features := make([]float32, s.NFeatures)
	matched := 0
	total := float64(p.TotalKmers)
	for i, bin := range p.Bins {
		column, ok := s.binIndex[bin]
		if !ok {
			continue
		}
		relative := float64(p.Counts[i]) / total
		features[column] = float32(math.Log1p(relative * 1e6))
		matched++
	}
	return features, matched
}

// Prediction is what the service returns.
type Prediction struct {
	RunAccession  string             `json:"run_accession"`
	Class         string             `json:"predicted_class"`
	Confidence    float64            `json:"confidence"`
	Probabilities map[string]float64 `json:"probabilities"`
	// MatchedBins says how many of the request's bins the model actually uses. A low number means
	// the client's profile and this model barely overlap, and the prediction is near-meaningless.
	MatchedBins int `json:"matched_bins"`
	ModelBins   int `json:"model_bins"`
	// Calibration carries the measured warning: these probabilities are overconfident.
	Calibration string `json:"calibration_warning,omitempty"`
}

// Decide turns raw graph output into a prediction.
func (s *Spec) Decide(runAccession string, probabilities []float32, matched int) Prediction {
	best, bestIndex := float32(-1), 0
	byClass := make(map[string]float64, len(s.Classes))
	for i, class := range s.Classes {
		if i >= len(probabilities) {
			break
		}
		byClass[class] = float64(probabilities[i])
		if probabilities[i] > best {
			best, bestIndex = probabilities[i], i
		}
	}
	return Prediction{
		RunAccession:  runAccession,
		Class:         s.Classes[bestIndex],
		Confidence:    float64(best),
		Probabilities: byClass,
		MatchedBins:   matched,
		ModelBins:     s.NFeatures,
		Calibration:   s.CalibrationWarning(),
	}
}

// CalibrationWarning states the model's measured accuracy next to its confidence.
//
// Built from the sidecar rather than hardcoded, so it cannot drift away from the model actually
// being served. Overconfidence was measured at export; a caller reading a 0.99 should know that
// the model is right about two thirds of the time.
func (s *Spec) CalibrationWarning() string {
	return fmt.Sprintf(
		"Probabilities are not calibrated. Measured leave-one-PDO-out balanced accuracy is %.1f%% "+
			"(macro F1 %.1f%%); confidence is systematically higher than that. Treat it as a "+
			"ranking, not a probability.",
		100*s.LeaveOnePDOOut.BalancedAccuracy, 100*s.LeaveOnePDOOut.MacroF1,
	)
}

// SortedClasses returns the class labels in a stable order, for the API's schema.
func (s *Spec) SortedClasses() []string {
	out := append([]string(nil), s.Classes...)
	sort.Strings(out)
	return out
}
