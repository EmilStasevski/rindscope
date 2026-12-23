// Package health reports whether the service is ready to serve predictions.
package health

// Status is the payload of GET /healthz.
type Status struct {
	Status   string `json:"status"`
	Version  string `json:"version"`
	Provider string `json:"provider"` // ONNX Runtime execution provider in use
}

// New builds a Status. provider is "" until a model is loaded (milestone 7).
func New(version, provider string) Status {
	if provider == "" {
		provider = "none"
	}
	return Status{Status: "ok", Version: version, Provider: provider}
}
