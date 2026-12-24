-- Data tests. Each returns zero rows when the warehouse is sane; any row is a failure.
--
-- Written as SELECTs rather than a framework so they can run from anywhere, including a CI step
-- that fails when a result set is non-empty.
USE SCHEMA RINDSCOPE;

-- A PDO must map to exactly one family. If one does not, the grouping key is not what the models
-- assumed and every leakage-safe split built on it is suspect.
SELECT 'pdo_maps_to_multiple_families' AS TEST, PDO_ID, COUNT(DISTINCT FAMILY) AS FAMILIES
FROM SAMPLES
GROUP BY PDO_ID
HAVING COUNT(DISTINCT FAMILY) > 1;

-- Families must be from the known set.
SELECT 'unknown_family' AS TEST, RUN_ACCESSION, FAMILY
FROM SAMPLES
WHERE FAMILY NOT IN ('PPC', 'PPNC', 'PPS', 'PMCF', 'PMCL', 'PLCF', 'PLCL');

-- Every profile must belong to a known sample.
SELECT 'orphan_profile' AS TEST, p.RUN_ACCESSION
FROM PROFILES p
LEFT JOIN SAMPLES s ON s.RUN_ACCESSION = p.RUN_ACCESSION
WHERE s.RUN_ACCESSION IS NULL
GROUP BY p.RUN_ACCESSION;

-- All profiles must share one set of k-mer settings; mixing them makes bins incomparable.
SELECT 'mixed_kmer_settings' AS TEST, K, BITS, MIN_COUNT, MIN_QUALITY, COUNT(*) AS N
FROM PROFILES
GROUP BY K, BITS, MIN_COUNT, MIN_QUALITY
HAVING (SELECT COUNT(*) FROM (SELECT DISTINCT K, BITS, MIN_COUNT, MIN_QUALITY FROM PROFILES)) > 1;

-- Bins must fall inside the declared feature space.
SELECT 'bin_out_of_range' AS TEST, RUN_ACCESSION, BIN, BITS
FROM PROFILES
WHERE BIN >= POWER(2, BITS);

-- Counts below the recorded minimum should not exist: the sketcher filtered them.
SELECT 'count_below_min' AS TEST, RUN_ACCESSION, BIN, COUNT, MIN_COUNT
FROM PROFILES
WHERE COUNT < MIN_COUNT;

-- Probabilities must sum to about one.
SELECT 'probabilities_do_not_sum_to_one' AS TEST, PREDICTION_ID, TOTAL
FROM (
    SELECT PREDICTION_ID,
           (SELECT SUM(VALUE::FLOAT) FROM TABLE(FLATTEN(INPUT => PROBABILITIES))) AS TOTAL
    FROM PREDICTIONS
)
WHERE ABS(TOTAL - 1) > 0.001;

-- A prediction's confidence must equal the largest probability it reported.
SELECT 'confidence_not_max_probability' AS TEST, PREDICTION_ID, CONFIDENCE, MAX_PROBABILITY
FROM (
    SELECT PREDICTION_ID, CONFIDENCE,
           (SELECT MAX(VALUE::FLOAT) FROM TABLE(FLATTEN(INPUT => PROBABILITIES))) AS MAX_PROBABILITY
    FROM PREDICTIONS
)
WHERE ABS(CONFIDENCE - MAX_PROBABILITY) > 0.0001;

-- Ripening time must be plausible: no negative, no decade-long affinage.
SELECT 'implausible_ripening' AS TEST, RUN_ACCESSION, RIPENING_DAYS
FROM SAMPLES
WHERE RIPENING_DAYS IS NOT NULL AND (RIPENING_DAYS < 0 OR RIPENING_DAYS > 1825);
