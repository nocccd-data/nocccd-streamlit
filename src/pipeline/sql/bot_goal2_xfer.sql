WITH
    -- First-gen per college, as EDW does (int_student_survey / dim_student_term_college):
    -- svbsgpd keeps one record per student, effective term AND college (dicd 861 Cypress,
    -- 862 Fullerton, 863 NOCE), so the window is built per college, and each college's answer
    -- is matched to the student's transfer row for that college (levl_code), then combined
    -- Y > N > unknown across those colleges (EDW's downstream rule). Partitioned by student
    -- alone, two colleges' records filed for the same term tied and Oracle kept either.
    first_gen AS (
        SELECT
            svbsgpd_pidm,
            svbsgpd_dicd_code,
            svbsgpd_eff_term AS from_term,
            LEAD(svbsgpd_eff_term, 1, '999999')
                 OVER (
                     PARTITION BY svbsgpd_pidm, svbsgpd_dicd_code
                     ORDER BY svbsgpd_eff_term NULLS LAST
                     ) AS to_term,
            CASE
                WHEN svbsgpd_guard_1_gedl_code IN ('4', '5', '6', '7') THEN 'N'
                WHEN svbsgpd_guard_2_gedl_code IN ('4', '5', '6', '7') THEN 'N'
                WHEN (
                    (svbsgpd_guard_1_gedl_code IN ('X', 'Y') OR svbsgpd_guard_1_gedl_code IS NULL)
                        AND (svbsgpd_guard_2_gedl_code IN ('X', 'Y') OR svbsgpd_guard_2_gedl_code IS NULL)
                    ) THEN NULL
                ELSE 'Y'
            END AS first_gen_ind
        FROM svbsgpd
    ),
    first_gen_acyr AS (
        SELECT
            b.stvterm_acyr_code AS acyr_code,
            a.svbsgpd_pidm AS pidm,
            SUBSTR(a.svbsgpd_dicd_code, 3, 1) AS camp_code,
            CASE MIN(CASE a.first_gen_ind WHEN 'Y' THEN 1 WHEN 'N' THEN 2 ELSE 3 END)
                WHEN 1 THEN 'Y'
                WHEN 2 THEN 'N'
                ELSE 'NULL'
            END AS first_gen_ind
        FROM first_gen a
            JOIN saturn.stvterm b
                ON (b.stvterm_code >= a.from_term
                AND b.stvterm_code < a.to_term)
        -- Credit colleges only, their credit-track records, and credit terms only (as EDW):
        -- a noncredit term would fold a credit record into the wrong year (202335, NOCE
        -- spring of acyr 2023, falls inside a record effective 202330, credit acyr 2024).
        WHERE a.svbsgpd_dicd_code IN ('861', '862')
          AND a.from_term LIKE '%0'
          AND b.stvterm_code LIKE '%0'
        GROUP BY
            b.stvterm_acyr_code,
            a.svbsgpd_pidm,
            SUBSTR(a.svbsgpd_dicd_code, 3, 1)
    ),

    shrtgpa_acyr AS (
        SELECT
            b.stvterm_acyr_code AS acyr_code,
            a.shrtgpa_pidm AS pidm,
            SUBSTR(a.shrtgpa_levl_code, 1, 1) AS levl_code,
            SUM(a.shrtgpa_hours_earned) AS sum_hrs,
            SUM(a.shrtgpa_hours_attempted) AS sum_hrs_a
        FROM saturn.shrtgpa a
            LEFT JOIN saturn.stvterm b
                ON (a.shrtgpa_term_code = b.stvterm_code)
        WHERE SUBSTR(a.shrtgpa_levl_code, 1, 1) <> '3'
        GROUP BY
            b.stvterm_acyr_code,
            a.shrtgpa_pidm,
            SUBSTR(a.shrtgpa_levl_code, 1, 1)
    ),

    shrtgpa_sum AS (
        SELECT
            :acyr_code AS acyr_code,
            a.pidm,
            a.levl_code,
            SUM(a.sum_hrs) AS tot_sum_hrs
        FROM shrtgpa_acyr a
        WHERE a.acyr_code < :acyr_code
        GROUP BY
            :acyr_code,
            a.pidm,
            a.levl_code
        HAVING SUM(a.sum_hrs) >= 12
    ),

    xfer AS (
        SELECT
            b.spbpers_pidm AS pidm,
            a.mis_acyr_id,
            '20' || SUBSTR(a.mis_acyr_id, 1, 2) - 1 AS acyr_code,
            (CASE
                 WHEN b.spbpers_gndr_code IN ('0B', '1B', '2B', 'B')
                     THEN 'NB'
                 ELSE COALESCE(b.spbpers_sex, 'N')
             END) AS gender,
            CASE COALESCE(ds.ipeds_ethnicity, baninst1.fz_get_student_ipeds_ethnicity(b.spbpers_pidm))
                WHEN 'A'
                    THEN 'Asian'
                WHEN 'B'
                    THEN 'Black or African American'
                WHEN 'H'
                    THEN 'Hispanic or Latino'
                WHEN 'N'
                    THEN 'American Indian or Alaska Native'
                WHEN 'P'
                    THEN 'Pacific Islander or Native Hawaiian'
                WHEN 'T'
                    THEN 'Multiethnicity'
                WHEN 'W'
                    THEN 'White Non-Hispanic'
                WHEN 'F'
                    THEN 'Filipino'
                WHEN 'X'
                    THEN 'Unreported'
                ELSE 'Unreported'
            END AS race_description
        FROM dwh.scff_xfer@dwhdb.nocccd.edu a
            INNER JOIN saturn.spbpers b
                ON (a.student_id = b.spbpers_ssn)
            LEFT JOIN edw_prod.dim_student@dwhdb.nocccd.edu ds
                ON (b.spbpers_pidm = ds.student_id)
    )
SELECT
    b.levl_code AS camp_code,
    a.acyr_code,
    a.pidm,
    a.gender,
    a.race_description,
    -- Y > N > unknown across the colleges where the student has transfer units, so each
    -- student has one value (EDW's downstream rule: combine the colleges they attended).
    CASE MIN(CASE c.first_gen_ind WHEN 'Y' THEN 1 WHEN 'N' THEN 2 ELSE 3 END)
             OVER (PARTITION BY a.acyr_code, a.pidm)
        WHEN 1 THEN 'Y'
        WHEN 2 THEN 'N'
        ELSE 'NULL'
    END AS first_gen_ind
FROM xfer a
    INNER JOIN shrtgpa_sum b
        ON (a.pidm = b.pidm
        AND a.acyr_code = b.acyr_code)
    LEFT JOIN first_gen_acyr c
        ON (a.pidm = c.pidm
        AND a.acyr_code = c.acyr_code
        AND b.levl_code = c.camp_code)
