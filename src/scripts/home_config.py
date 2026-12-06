"""Project card configuration for the Home landing page.

Edit this file to update card descriptions and metrics.
Each entry's ``tab_label`` must match the label string in ``tabs.TABS``.
``metrics`` lists the types of metrics/data available in each dashboard.
"""

PROJECTS = [
    {
        "tab_label": "Fast Facts",
        "description": "Student and employee demographics snapshot for the current academic year.",
        "metrics": [
            "Student headcount by ethnicity, gender, age",
            "Student enrollment status breakdown",
            "Employee headcount by classification, ethnicity, gender",
            "Employee full-time/part-time ratios",
        ],
    },
    {
        "tab_label": "Seat Count Report",
        "description": "Section-level seat counts and fill rates by campus, division, and department.",
        "metrics": [
            "Current enrollment and fill rates",
            "Census enrollment and fill rates",
            "First day morning/evening/no-hours enrollment",
            "Crosslist-adjusted seat counts",
            "Department and division totals",
        ],
    },
    {
        "tab_label": "Class Schedule Heatmap",
        "description": "Heatmap visualization of class schedule enrollment by day of week and time of day.",
        "metrics": [
            "Section counts by day and time slot",
            "Enrollment density heatmap",
            "Campus-level comparisons",
        ],
    },
    {
        "tab_label": "Cost of Instruction vs Paid Validation",
        "description": "Validates COI estimated term salaries against NHRDIST actual payments.",
        "metrics": [
            "Total estimated vs actual payments",
            "Payment difference by term",
            "Top outlier employees",
            "Match status breakdown",
        ],
    },
    {
        "tab_label": "KPI - Persistence",
        "description": "Fall-to-spring and fall-to-fall persistence rates across all three campuses.",
        "metrics": [
            "Fall-to-spring persistence rates",
            "Fall-to-fall persistence rates",
            "Persistence by student type",
            "Multi-term trend lines for all campuses",
        ],
    },
    {
        "tab_label": "KPI - 1st Time Applied to Enrolled",
        "description": "Application-to-enrollment yield rates by student type across all three campuses.",
        "metrics": [
            "% of applicants who enrolled, by student type",
            "Count-weighted overall yield per campus",
            "Multi-term trend lines for all campuses",
            "Change in yield vs the Fall 2024 baseline",
        ],
    },
    {
        "tab_label": "KPI - Dual Enrollment",
        "description": "Dual enrollment headcount trends for the credit campuses (Cypress and Fullerton).",
        "metrics": [
            "Dual enrollment headcount by academic year",
            "Per-campus trend lines (credit campuses only)",
        ],
    },
    {
        "tab_label": "KPI - Student Headcount by Type",
        "description": "Fall headcount by student type: Cypress and Fullerton combined, plus NOCE.",
        "metrics": [
            "Credit headcount by student type, each student counted once",
            "Special admit and dual enrollment as one combined type",
            "NOCE noncredit headcount",
            "Change since the first selected Fall",
        ],
    },
    # SCFF cards hidden 2026-12 along with their tabs (see the note in
    # tabs/__init__.py). A card whose tab is gone would break on click, so
    # restore these together with the TABS rows.
    # {
    #     "tab_label": "SCFF Degrees - MIS SP Submitted",
    #     "description": "Compares MIS SP Submitted records against SCFF financial-aid awards.",
    #     "metrics": [
    #         "SCFF degree counts by DICD",
    #         "MIS SP submitted vs SCFF match rates",
    #         "Unmatched record detail",
    #     ],
    # },
    # {
    #     "tab_label": "SCFF Degrees - MIS SP Current",
    #     "description": "Compares MIS SP Current records against SCFF financial-aid awards.",
    #     "metrics": [
    #         "SCFF degree counts by DICD",
    #         "MIS SP current vs SCFF match rates",
    #         "Unmatched record detail",
    #     ],
    # },
    # {
    #     "tab_label": "SCFF Awards - MIS FA Submitted",
    #     "description": "Compares MIS FA Submitted records against SCFF financial-aid awards.",
    #     "metrics": [
    #         "SCFF award counts by DICD",
    #         "MIS FA submitted vs SCFF match rates",
    #         "Unmatched record detail",
    #     ],
    # },
    # {
    #     "tab_label": "SCFF CTE - MIS SX Submitted",
    #     "description": "Compares MIS SX Submitted records against SCFF CTE awards.",
    #     "metrics": [
    #         "SCFF CTE counts by DICD",
    #         "MIS SX submitted vs SCFF match rates",
    #         "Unmatched record detail",
    #     ],
    # },
    {
        "tab_label": "BOT Goal 1 - Students",
        "description": "Board of Trustees Goal 1 — Student enrollment headcount trends by campus.",
        "metrics": [
            "Distinct student headcount by campus",
            "NOCCCD unduplicated total",
            "5-year percentage change",
        ],
    },
    {
        "tab_label": "BOT Goal 2 - Certificates",
        "description": "Board of Trustees Goal 2 — Credit certificate awards by campus.",
        "metrics": [
            "Certificate headcount by campus",
            "NOCCCD unduplicated total",
            "5-year percentage change",
        ],
    },
    {
        "tab_label": "BOT Goal 2 - Noncredit Certificates",
        "description": "Board of Trustees Goal 2 — Noncredit certificate awards at NOCE.",
        "metrics": [
            "Noncredit certificate headcount",
            "Race/ethnicity and gender breakdowns",
            "5-year percentage change",
        ],
    },
    {
        "tab_label": "BOT Goal 2 - Associate Degrees",
        "description": "Board of Trustees Goal 2 — Associate degree awards by campus.",
        "metrics": [
            "Associate degree headcount by campus",
            "NOCCCD unduplicated total",
            "5-year percentage change",
        ],
    },
    {
        "tab_label": "BOT Goal 2 - ADT",
        "description": "Board of Trustees Goal 2 — Associate degrees for transfer by campus.",
        "metrics": [
            "ADT headcount by campus",
            "NOCCCD unduplicated total",
            "5-year percentage change",
        ],
    },
    {
        "tab_label": "BOT Goal 2 - Bachelor's Degrees",
        "description": "Board of Trustees Goal 2 — Bachelor's degree awards by campus.",
        "metrics": [
            "Bachelor's degree headcount by campus",
            "NOCCCD unduplicated total",
            "5-year percentage change",
        ],
    },
    {
        "tab_label": "BOT Goal 2 - Transfers",
        "description": "Board of Trustees Goal 2 — Student transfers to 4-year institutions by campus.",
        "metrics": [
            "Transfer headcount by campus",
            "Race/ethnicity and gender breakdowns",
            "5-year percentage change",
        ],
    },
    {
        "tab_label": "BOT Goal 2 - Living Wage",
        "description": "Board of Trustees Goal 2 — Students achieving a living wage by campus.",
        "metrics": [
            "Living wage headcount by campus",
            "Race/ethnicity and gender breakdowns",
            "5-year percentage change",
        ],
    },
    {
        "tab_label": "BOT Goal 3 - Financial Aid",
        "description": "Board of Trustees Goal 3 — Students receiving Pell or BOG financial aid by campus.",
        "metrics": [
            "Financial aid recipient headcount by campus",
            "Race/ethnicity and gender breakdowns",
            "5-year percentage change",
        ],
    },
    {
        "tab_label": "BOT Goal 3 - Average Units",
        "description": "Board of Trustees Goal 3 — Average units earned by ADT recipients at credit colleges.",
        "metrics": [
            "Average units by campus",
            "Race/ethnicity, gender, first-gen breakdowns",
            "5-year percentage change",
        ],
    },
    {
        "tab_label": "BOT Goal 4 - Transfer Ready",
        "description": "Board of Trustees Goal 4 — Students who are transfer ready at the credit colleges (GPA ≥ 2.0, 60+ transferable units, transfer-level Math + English).",
        "metrics": [
            "District-wide transfer-ready headcount by year",
            "Race/ethnicity, gender, first-gen proportions",
            "5-year percentage change",
        ],
    },
    {
        "tab_label": "Equity Analysis (PPG-1)",
        "description": "CCCCO Percentage Point Gap Minus One analysis across all BOT metrics. Identifies disproportionate impact by subgroup.",
        "metrics": [
            "Numerator/denominator by metric × subgroup × year",
            "PPG-1 adjusted gap with 95% margin of error",
            "Disproportionate-impact heatmap",
            "Auditable Excel formulas; analyst-editable thresholds",
        ],
    },
]
