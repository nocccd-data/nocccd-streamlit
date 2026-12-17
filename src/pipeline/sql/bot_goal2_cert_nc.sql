WITH

    -- First-gen per college, as EDW does (int_student_survey / dim_student_term_college):
    -- svbsgpd keeps one record per student, effective term AND college (dicd 861 Cypress,
    -- 862 Fullerton, 863 NOCE), so the window is built per college and each row takes its
    -- own college's answer. Partitioned by student alone, two colleges' records filed for
    -- the same term tied and Oracle kept either. As in EDW, credit records count only on
    -- the credit track (one stamped with a noncredit term still ends the previous record's
    -- window, leaving a gap), and the legacy district code 860 is not used.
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

    cte_shrdgmr AS (
        SELECT
            stvterm_acyr_code AS acyr_code,
            shrdgmr_pidm AS pidm,
            camp_code
        FROM (
            SELECT
                ROW_NUMBER() OVER (PARTITION BY shrdgmr.shrdgmr_term_code_completed, shrdgmr.shrdgmr_coll_code_1, shrdgmr.shrdgmr_pidm, shrdgmr.shrdgmr_program ORDER BY shrdgmr.shrdgmr_seq_no DESC) AS rnum,
                shrdgmr.shrdgmr_pidm,
                SUBSTR(shrdgmr.shrdgmr_coll_code_1, 1, 1) AS camp_code,
                stvterm.stvterm_acyr_code,
                shrdgmr.shrdgmr_degc_code,
                SUBSTR(stvdegs.stvdegs_desc, 1, 30) AS status
            FROM saturn.shrdgmr shrdgmr
                LEFT JOIN saturn.stvterm stvterm
                    ON (shrdgmr.shrdgmr_term_code_completed = stvterm.stvterm_code)
                LEFT JOIN saturn.stvdegs stvdegs
                    ON (shrdgmr.shrdgmr_degs_code = stvdegs.stvdegs_code)
        )
        WHERE rnum = 1
          AND status IN ('Awarded', 'Auto-Award')
          AND camp_code = '3'
        GROUP BY
            stvterm_acyr_code,
            shrdgmr_pidm,
            camp_code
    ),

    base AS (
        SELECT
            t.stvterm_acyr_code AS acyr_code,
            SUBSTR(r.sfrstcr_camp_code, 1, 1) AS camp_code,
            CASE
                WHEN SUBSTR(r.sfrstcr_camp_code, 1, 1) = '1' THEN 'Cypress'
                WHEN SUBSTR(r.sfrstcr_camp_code, 1, 1) = '2' THEN 'Fullerton'
                WHEN SUBSTR(r.sfrstcr_camp_code, 1, 1) = '3' THEN 'NOCE'
            END AS camp_desc,
            CASE
                WHEN SUBSTR(r.sfrstcr_camp_code, 1, 1) IN ('1', '2') THEN 'Credit'
                WHEN SUBSTR(r.sfrstcr_camp_code, 1, 1) = '3' THEN 'Noncredit'
            END AS site,
            n.stvacyr_desc AS academic_year,
            r.sfrstcr_term_code AS term_code,
            r.sfrstcr_pidm AS pidm,
            r.sfrstcr_crn AS crn,
            -- The year's answer: Y > N > unknown over the student's rows at this site (credit,
            -- or NOCE), so it combines the colleges they enrolled at, EDW's downstream rule.
            -- Computed here, before any join narrows the rows to one college, so every extract
            -- carries the same per-student value as bot_goal1_students, its rate base.
            CASE MIN(CASE f.first_gen_ind WHEN 'Y' THEN 1 WHEN 'N' THEN 2 ELSE 3 END)
                     OVER (PARTITION BY t.stvterm_acyr_code, r.sfrstcr_pidm,
                                        CASE WHEN SUBSTR(r.sfrstcr_camp_code, 1, 1) IN ('1', '2') THEN 1 ELSE 2 END)
                WHEN 1 THEN 'Y'
                WHEN 2 THEN 'N'
                ELSE 'NULL'
            END AS first_gen_ind,
            (CASE
                 WHEN d.spbpers_gndr_code IN ('0B', '1B', '2B', 'B')
                     THEN 'NB'
                 ELSE COALESCE(d.spbpers_sex, 'N')
             END) AS gender,
            CASE COALESCE(ds.ipeds_ethnicity, baninst1.fz_get_student_ipeds_ethnicity(r.sfrstcr_pidm))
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
            END AS race_description,
            FLOOR(MONTHS_BETWEEN(stvterm_start_date, spbpers_birth_date) / 12) AS age
        FROM sfrstcr r
            LEFT JOIN first_gen f
                ON (
                r.sfrstcr_pidm = f.svbsgpd_pidm
                    AND r.sfrstcr_term_code >= f.from_term
                    AND r.sfrstcr_term_code < f.to_term
                    AND SUBSTR(f.svbsgpd_dicd_code, 3, 1) = SUBSTR(r.sfrstcr_camp_code, 1, 1)
                    AND (f.svbsgpd_dicd_code = '863' OR f.from_term LIKE '%0')
                )
            INNER JOIN stvterm t
                ON (r.sfrstcr_term_code = t.stvterm_code)
            INNER JOIN stvacyr n
                ON (t.stvterm_acyr_code = n.stvacyr_code)
            INNER JOIN stvrsts v
                ON (r.sfrstcr_rsts_code = v.stvrsts_code)
            INNER JOIN spbpers d
                ON (r.sfrstcr_pidm = d.spbpers_pidm)
            LEFT JOIN edw_prod.dim_student@dwhdb.nocccd.edu ds
                ON (r.sfrstcr_pidm = ds.student_id)
            LEFT JOIN ssbsect z
                ON (r.sfrstcr_crn = z.ssbsect_crn
                AND r.sfrstcr_term_code = z.ssbsect_term_code
                AND SUBSTR(r.sfrstcr_camp_code, 1, 1) = SUBSTR(z.ssbsect_camp_code, 1, 1))
            LEFT JOIN edw_prod.dim_section@dwhdb.nocccd.edu zs
                ON (z.ssbsect_term_code = zs.term_code
                AND z.ssbsect_crn = zs.crn)
        WHERE t.stvterm_acyr_code = :acyr_code
          AND (SUBSTR(r.sfrstcr_camp_code, 1, 1) = '3' AND v.stvrsts_apport_ind = 'Y')
          AND (COALESCE(zs.division_code, fz_get_course_division(z.ssbsect_subj_code, z.ssbsect_crse_numb, z.ssbsect_term_code))
            IN ('VBMT', 'VMDC', 'CPLB', 'COMP', 'VECE', 'VELE', 'VFSR', 'VMED', 'VPHM', 'VMDA', 'VBOT', 'WFPR', 'PARN',
                'VBSK', 'VCIS', 'VBUS', 'CPAA', 'VCON')
            OR z.ssbsect_subj_code LIKE 'IHS%'
            OR z.ssbsect_subj_code LIKE 'ABE%'
                AND COALESCE(zs.division_code, fz_get_course_division(z.ssbsect_subj_code, z.ssbsect_crse_numb, z.ssbsect_term_code)) NOT IN ('EMER', 'OAP', 'LEAP')
            OR ssbsect_subj_code = 'ESLA')
    )

SELECT
    a.acyr_code,
    a.camp_code,
    a.camp_desc,
    a.site,
    a.academic_year,
    a.term_code,
    a.pidm,
    a.crn,
    a.first_gen_ind,
    a.gender,
    a.race_description,
    a.age
FROM base a
    INNER JOIN cte_shrdgmr b
        ON (a.pidm = b.pidm
        AND a.acyr_code = b.acyr_code
        AND a.camp_code = b.camp_code)
WHERE a.site = 'Noncredit'

