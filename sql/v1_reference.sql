-- The caller supplies source_rows, reference_request (one row) and reference_basket.
-- Enumerate the six production months. Processing month never determines eligibility.
CREATE OR REPLACE TEMP VIEW reference_window_rows AS
SELECT s.*
FROM source_rows AS s
WHERE s.active
  AND s.AP_CMP IN (
      SELECT strftime(r.analytical_month - m.months_back * INTERVAL '1 month', '%Y%m')
      FROM reference_request AS r
      CROSS JOIN range(6) AS m(months_back)
  );

CREATE OR REPLACE TEMP TABLE reference_tokens AS
SELECT w.AP_CNSPCN
FROM reference_window_rows AS w
WHERE w.token_status = 'usable'
  AND w.AP_PRIPAL IN (SELECT code FROM reference_basket)
GROUP BY w.AP_CNSPCN
HAVING count(DISTINCT w.AP_CMP) >= (SELECT minimum_months FROM reference_request);

CREATE OR REPLACE TEMP TABLE reference_records AS
SELECT w.file_sha256, w.source_row, w.raw_record, w.AP_CNSPCN, w.AP_CODUNI, w.AP_CMP
FROM reference_window_rows AS w
WHERE EXISTS (
    SELECT 1
    FROM reference_tokens AS t
    WHERE t.AP_CNSPCN = w.AP_CNSPCN
);

DROP VIEW reference_window_rows;
