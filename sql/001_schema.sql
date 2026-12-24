-- rindscope analytics and model-registry schema.
--
-- Nothing here has been run against a real account. See docs/snowflake.md for the cost footprint
-- and the order to apply these in.
--
-- Design notes that matter:
--   * PDO_ID is the grouping key the models split on. It is a column here, not a derived value,
--     because every leakage-safe evaluation depends on it and a view that recomputes it from a
--     sample alias would eventually disagree with the training code.
--   * RIPENING_DAYS lives on SAMPLES as a target. No view joins it into a feature set; the model
--     must never receive it as an input (docs/results.md, milestone 4).
--   * Profiles are stored sparse. A dense 2^20-wide row per sample would be 98 million numbers
--     for this dataset and mostly zeros.

CREATE SCHEMA IF NOT EXISTS RINDSCOPE;
USE SCHEMA RINDSCOPE;

-- One row per sequencing run, with the metadata ENA publishes for its sample.
CREATE TABLE IF NOT EXISTS SAMPLES (
    RUN_ACCESSION      VARCHAR(16)   NOT NULL PRIMARY KEY,
    SAMPLE_ACCESSION   VARCHAR(24)   NOT NULL,
    STUDY_ACCESSION    VARCHAR(16)   NOT NULL,
    FAMILY             VARCHAR(8)    NOT NULL,   -- PPC, PPNC, PPS, PMCF, PMCL, PLCF, PLCL
    PDO_ID             VARCHAR(16)   NOT NULL,   -- grouping key for leakage-safe splits
    SITE               VARCHAR(16),              -- coeur (core) or surf (rind)
    RIPENING_DAYS      NUMBER(6, 0),             -- target, never a feature
    PH                 NUMBER(4, 2),
    MILK_SOURCE        VARCHAR(32),
    MILK_TREATMENT     VARCHAR(16),
    SEASON             VARCHAR(16),
    REGION             VARCHAR(64),
    COLLECTION_DATE    DATE,
    LAB_COUNT_MRS      NUMBER(18, 0),
    AEROBIC_COUNT_BHI  NUMBER(18, 0),
    FUNGAL_COUNT_YEGC  NUMBER(18, 0),
    LOADED_AT          TIMESTAMP_NTZ NOT NULL DEFAULT CURRENT_TIMESTAMP()
);

-- Sparse k-mer profiles: one row per occupied bin per run.
CREATE TABLE IF NOT EXISTS PROFILES (
    RUN_ACCESSION  VARCHAR(16) NOT NULL,
    BIN            NUMBER(10, 0) NOT NULL,
    COUNT          NUMBER(12, 0) NOT NULL,
    K              NUMBER(3, 0)  NOT NULL,
    BITS           NUMBER(3, 0)  NOT NULL,
    MIN_COUNT      NUMBER(5, 0)  NOT NULL,
    MIN_QUALITY    NUMBER(3, 0)  NOT NULL,
    CONSTRAINT FK_PROFILES_SAMPLES FOREIGN KEY (RUN_ACCESSION) REFERENCES SAMPLES (RUN_ACCESSION)
)
-- Clustering on the run keeps a single sample's profile physically together, which is how every
-- query reads it.
CLUSTER BY (RUN_ACCESSION);

-- One row per training or evaluation run, so a prediction can be traced to the model that made it.
CREATE TABLE IF NOT EXISTS MODEL_RUNS (
    MODEL_RUN_ID       VARCHAR(64)   NOT NULL PRIMARY KEY,
    MODEL_NAME         VARCHAR(64)   NOT NULL,
    MODEL_VERSION      VARCHAR(32)   NOT NULL,
    GIT_COMMIT         VARCHAR(40),
    TRAINED_AT         TIMESTAMP_NTZ NOT NULL,
    CV_PROTOCOL        VARCHAR(64)   NOT NULL,   -- e.g. leave-one-PDO-out
    N_SAMPLES          NUMBER(8, 0)  NOT NULL,
    N_FEATURES         NUMBER(10, 0) NOT NULL,
    BALANCED_ACCURACY  NUMBER(5, 4),
    MACRO_F1           NUMBER(5, 4),
    LOG_LOSS           NUMBER(8, 4),
    ECE                NUMBER(5, 4),             -- calibration error; see docs/results.md
    NOTES              VARCHAR(1024)
);

-- One row per prediction served.
CREATE TABLE IF NOT EXISTS PREDICTIONS (
    PREDICTION_ID    VARCHAR(64)   NOT NULL PRIMARY KEY,
    RUN_ACCESSION    VARCHAR(16)   NOT NULL,
    MODEL_RUN_ID     VARCHAR(64)   NOT NULL,
    PREDICTED_CLASS  VARCHAR(8)    NOT NULL,
    CONFIDENCE       NUMBER(6, 5)  NOT NULL,
    PROBABILITIES    OBJECT        NOT NULL,     -- class -> probability
    MATCHED_BINS     NUMBER(8, 0)  NOT NULL,     -- overlap with the model's feature bins
    MODEL_BINS       NUMBER(8, 0)  NOT NULL,
    PREDICTED_AT     TIMESTAMP_NTZ NOT NULL DEFAULT CURRENT_TIMESTAMP(),
    CONSTRAINT FK_PREDICTIONS_MODEL_RUNS FOREIGN KEY (MODEL_RUN_ID)
        REFERENCES MODEL_RUNS (MODEL_RUN_ID)
);
