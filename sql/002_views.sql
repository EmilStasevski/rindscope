-- Analytical views. Each answers a question the dashboard asks.
USE SCHEMA RINDSCOPE;

-- Accuracy per cheese family, for predictions where the truth is known.
--
-- Deliberately reports the sample count next to the rate: a 100% accuracy over two samples is not
-- a result, and a view that hides the denominator invites reading it as one.
CREATE OR REPLACE VIEW V_ACCURACY_BY_FAMILY AS
SELECT
    s.FAMILY                                            AS TRUE_FAMILY,
    p.MODEL_RUN_ID,
    COUNT(*)                                            AS N_PREDICTIONS,
    COUNT(DISTINCT s.PDO_ID)                            AS N_PDOS,
    SUM(IFF(p.PREDICTED_CLASS = s.FAMILY, 1, 0))        AS N_CORRECT,
    SUM(IFF(p.PREDICTED_CLASS = s.FAMILY, 1, 0)) / COUNT(*) AS ACCURACY,
    AVG(p.CONFIDENCE)                                   AS MEAN_CONFIDENCE,
    -- The gap between confidence and accuracy is the calibration problem, per family.
    AVG(p.CONFIDENCE) - (SUM(IFF(p.PREDICTED_CLASS = s.FAMILY, 1, 0)) / COUNT(*))
                                                        AS CONFIDENCE_GAP
FROM PREDICTIONS p
JOIN SAMPLES s ON s.RUN_ACCESSION = p.RUN_ACCESSION
GROUP BY s.FAMILY, p.MODEL_RUN_ID;

-- Confusion matrix, long form.
CREATE OR REPLACE VIEW V_CONFUSION AS
SELECT
    p.MODEL_RUN_ID,
    s.FAMILY            AS TRUE_FAMILY,
    p.PREDICTED_CLASS   AS PREDICTED_FAMILY,
    COUNT(*)            AS N
FROM PREDICTIONS p
JOIN SAMPLES s ON s.RUN_ACCESSION = p.RUN_ACCESSION
GROUP BY p.MODEL_RUN_ID, s.FAMILY, p.PREDICTED_CLASS;

-- Model comparison: every run side by side with how it was evaluated.
CREATE OR REPLACE VIEW V_MODEL_COMPARISON AS
SELECT
    MODEL_RUN_ID,
    MODEL_NAME,
    MODEL_VERSION,
    CV_PROTOCOL,
    N_SAMPLES,
    N_FEATURES,
    BALANCED_ACCURACY,
    MACRO_F1,
    ECE,
    TRAINED_AT,
    GIT_COMMIT
FROM MODEL_RUNS
ORDER BY BALANCED_ACCURACY DESC NULLS LAST;

-- Drift signal: how much of the model's feature space incoming profiles actually cover.
--
-- A falling overlap means the client's sketching settings changed or the data moved away from what
-- the model was trained on. Either way the predictions stop meaning what the metrics say.
CREATE OR REPLACE VIEW V_BIN_OVERLAP_DAILY AS
SELECT
    DATE_TRUNC('day', PREDICTED_AT)      AS DAY,
    MODEL_RUN_ID,
    COUNT(*)                             AS N_PREDICTIONS,
    AVG(MATCHED_BINS / NULLIF(MODEL_BINS, 0)) AS MEAN_BIN_OVERLAP,
    MIN(MATCHED_BINS / NULLIF(MODEL_BINS, 0)) AS MIN_BIN_OVERLAP,
    AVG(CONFIDENCE)                      AS MEAN_CONFIDENCE
FROM PREDICTIONS
GROUP BY 1, 2;

-- Cohort explorer: samples with their profile depth, for the dashboard's sample table.
CREATE OR REPLACE VIEW V_SAMPLE_COHORT AS
SELECT
    s.RUN_ACCESSION,
    s.FAMILY,
    s.PDO_ID,
    s.SITE,
    s.RIPENING_DAYS,
    s.PH,
    s.MILK_SOURCE,
    s.MILK_TREATMENT,
    s.SEASON,
    s.REGION,
    COUNT(pr.BIN)       AS OCCUPIED_BINS,
    SUM(pr.COUNT)       AS TOTAL_KMERS
FROM SAMPLES s
LEFT JOIN PROFILES pr ON pr.RUN_ACCESSION = s.RUN_ACCESSION
GROUP BY ALL;

-- Ripening profile per family, the relationship that makes ripening unusable as a feature.
CREATE OR REPLACE VIEW V_RIPENING_BY_FAMILY AS
SELECT
    FAMILY,
    COUNT(*)                   AS N,
    MIN(RIPENING_DAYS)         AS MIN_DAYS,
    MEDIAN(RIPENING_DAYS)      AS MEDIAN_DAYS,
    MAX(RIPENING_DAYS)         AS MAX_DAYS
FROM SAMPLES
WHERE RIPENING_DAYS IS NOT NULL
GROUP BY FAMILY;
