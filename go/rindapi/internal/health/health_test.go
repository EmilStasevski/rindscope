package health

import "testing"

func TestNewDefaultsProvider(t *testing.T) {
	s := New("0.1.0", "")
	if s.Status != "ok" || s.Provider != "none" || s.Version != "0.1.0" {
		t.Fatalf("unexpected status: %+v", s)
	}
}
