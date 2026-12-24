// Package infer runs the ONNX graph behind a small batching queue.
//
// Requests arrive one profile at a time but the graph is cheaper per sample when fed several at
// once, so requests wait a few milliseconds for company. The wait is bounded, so a lone request
// is never held hostage to a batch that will not fill.
package infer

import (
	"context"
	"errors"
	"fmt"
	"sync"
	"time"

	ort "github.com/yalue/onnxruntime_go"
)

// ErrClosed is returned once the engine is shutting down.
var ErrClosed = errors.New("inference engine is closed")

// Config controls batching and where the runtime lives.
type Config struct {
	// SharedLibraryPath is libonnxruntime.so. Empty uses the loader's default search path.
	SharedLibraryPath string
	ModelPath         string
	InputName         string
	OutputNames       []string
	NFeatures         int
	NClasses          int
	// MaxBatch caps how many profiles go through the graph at once.
	MaxBatch int
	// MaxWait is how long the first request in a batch waits for others to join.
	MaxWait time.Duration
}

type job struct {
	features []float32
	result   chan result
}

type result struct {
	probabilities []float32
	err           error
}

// Engine owns the ONNX session and the batching goroutine.
type Engine struct {
	config    Config
	jobs      chan job
	closeOnce sync.Once
	done      chan struct{}
	wg        sync.WaitGroup

	// session is created once and reused. Only the batching goroutine calls Run, so no mutex is
	// needed; the queue is what serialises access.
	session *ort.DynamicAdvancedSession

	// Provider reports which execution provider the session actually uses.
	provider string
}

// New initialises the runtime, loads the graph and starts the batcher.
func New(config Config) (*Engine, error) {
	if config.MaxBatch <= 0 {
		config.MaxBatch = 16
	}
	if config.MaxWait <= 0 {
		// 1 ms measured best: at 5 ms a lone request pays the full wait (p50 9.1 ms), at 1 ms it
		// pays almost none (p50 4.9 ms) and throughput under 16 clients is within 3%.
		config.MaxWait = time.Millisecond
	}
	if config.SharedLibraryPath != "" {
		ort.SetSharedLibraryPath(config.SharedLibraryPath)
	}
	if err := ort.InitializeEnvironment(); err != nil {
		return nil, fmt.Errorf("initialising onnxruntime: %w", err)
	}

	session, err := ort.NewDynamicAdvancedSession(
		config.ModelPath,
		[]string{config.InputName},
		config.OutputNames,
		nil,
	)
	if err != nil {
		return nil, fmt.Errorf("loading %s: %w", config.ModelPath, err)
	}

	engine := &Engine{
		config:   config,
		jobs:     make(chan job, 256),
		done:     make(chan struct{}),
		session:  session,
		provider: "CPUExecutionProvider",
	}
	engine.wg.Add(1)
	go engine.loop()
	return engine, nil
}

// Provider names the execution provider in use.
func (e *Engine) Provider() string { return e.provider }

// Predict queues one profile and waits for its probabilities.
func (e *Engine) Predict(ctx context.Context, features []float32) ([]float32, error) {
	if len(features) != e.config.NFeatures {
		return nil, fmt.Errorf(
			"expected %d features, got %d", e.config.NFeatures, len(features),
		)
	}
	j := job{features: features, result: make(chan result, 1)}
	select {
	case e.jobs <- j:
	case <-e.done:
		return nil, ErrClosed
	case <-ctx.Done():
		return nil, ctx.Err()
	}

	select {
	case r := <-j.result:
		return r.probabilities, r.err
	case <-ctx.Done():
		return nil, ctx.Err()
	}
}

// loop gathers jobs into batches and runs them.
func (e *Engine) loop() {
	defer e.wg.Done()
	for {
		var batch []job
		select {
		case first, ok := <-e.jobs:
			if !ok {
				return
			}
			batch = append(batch, first)
		case <-e.done:
			return
		}

		timer := time.NewTimer(e.config.MaxWait)
	gather:
		for len(batch) < e.config.MaxBatch {
			select {
			case next, ok := <-e.jobs:
				if !ok {
					break gather
				}
				batch = append(batch, next)
			case <-timer.C:
				break gather
			}
		}
		timer.Stop()

		probabilities, err := e.runBatch(batch)
		for i, j := range batch {
			if err != nil {
				j.result <- result{err: err}
				continue
			}
			start := i * e.config.NClasses
			stop := start + e.config.NClasses
			if stop > len(probabilities) {
				j.result <- result{err: fmt.Errorf("short output from graph")}
				continue
			}
			row := make([]float32, e.config.NClasses)
			copy(row, probabilities[start:stop])
			j.result <- result{probabilities: row}
		}
	}
}

// runBatch builds the tensors, runs the session and returns flat probabilities.
//
// A session per batch was the first implementation and cost 15.9 ms at p50 for a seven-class
// logistic regression: almost all of it was constructing the session, not running the graph. One
// dynamic session, reused, moved that to the numbers in docs/results.md. Only this goroutine
// touches it, so the queue is the synchronisation.
func (e *Engine) runBatch(batch []job) ([]float32, error) {
	rows := int64(len(batch))
	flat := make([]float32, 0, len(batch)*e.config.NFeatures)
	for _, j := range batch {
		flat = append(flat, j.features...)
	}

	inputShape := ort.NewShape(rows, int64(e.config.NFeatures))
	inputTensor, err := ort.NewTensor(inputShape, flat)
	if err != nil {
		return nil, fmt.Errorf("building input tensor: %w", err)
	}
	defer inputTensor.Destroy()

	labelShape := ort.NewShape(rows)
	labelTensor, err := ort.NewEmptyTensor[int64](labelShape)
	if err != nil {
		return nil, fmt.Errorf("building label tensor: %w", err)
	}
	defer labelTensor.Destroy()

	probabilityShape := ort.NewShape(rows, int64(e.config.NClasses))
	probabilityTensor, err := ort.NewEmptyTensor[float32](probabilityShape)
	if err != nil {
		return nil, fmt.Errorf("building output tensor: %w", err)
	}
	defer probabilityTensor.Destroy()

	if err := e.session.Run(
		[]ort.Value{inputTensor},
		[]ort.Value{labelTensor, probabilityTensor},
	); err != nil {
		return nil, fmt.Errorf("running graph: %w", err)
	}
	out := make([]float32, len(probabilityTensor.GetData()))
	copy(out, probabilityTensor.GetData())
	return out, nil
}

// Close stops the batcher and releases the runtime.
func (e *Engine) Close() error {
	e.closeOnce.Do(func() {
		close(e.done)
	})
	e.wg.Wait()
	if e.session != nil {
		e.session.Destroy()
	}
	return ort.DestroyEnvironment()
}
