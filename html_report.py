import datetime
import os
import sys

import pandas as pd
from jinja2 import Environment, FileSystemLoader, select_autoescape

import question_filter
import relevancy_results
import test_config

sys.stdout.reconfigure(encoding="utf-8", errors="replace")


# ============================================================
# SHAREABLE HTML REPORT
# ============================================================
# Builds one self-contained page covering every customer in the
# run. Everything is embedded, so the file can be emailed or
# attached to a ticket and opened on a machine with no Python,
# no Excel and no network.
#
# The same page is then printed to PDF, for attaching where a
# browser is not wanted. Same numbers, same layout, one file.
#
# It runs once, after every customer has finished, and reads
# what the earlier stages left on disk:
#
#   results/final_report.csv                     one row per customer
#   results/customer_<id>_relevancy_summary.csv  per question scores
#   results/customer_<id>_relevancy_meta.json    which test, when
#   customer_<id>_raw_results.csv                measured timings


TEMPLATE_FILE = "report_template.html"

SUMMARY_TEMPLATE_FILE = "summary_template.html"

REPORT_FILE = os.path.join(
    test_config.RESULTS_DIR,
    "lucy_index_test_report.html"
)

SUMMARY_FILE = os.path.join(
    test_config.RESULTS_DIR,
    "lucy_index_test_summary.html"
)

PDF_FILE = os.path.join(
    test_config.RESULTS_DIR,
    "lucy_index_test_report.pdf"
)

COMBINED_REPORT = os.path.join(
    test_config.RESULTS_DIR,
    "final_report.csv"
)

# A question is called slow when it takes more than this multiple
# of the customer's own median, which is what makes it worth a
# second look rather than any absolute number of milliseconds
SLOW_MULTIPLE = 2.0


# ------------------------------------------------------------
# Formatting
# ------------------------------------------------------------

def text(value):
    """A string, or None when the column is missing or empty."""

    if value is None:
        return None

    try:

        if pd.isna(value):
            return None

    except (TypeError, ValueError):
        pass

    value = str(value).strip()

    return value or None


def seconds(value):

    if value is None or pd.isna(value):
        return "n/a"

    return f"{float(value):.2f} s"


def number(value, places=2):

    if value is None or pd.isna(value):
        return "n/a"

    return f"{float(value):.{places}f}"


def whole(value):

    if value is None or pd.isna(value):
        return "n/a"

    return f"{int(value):,}"


def pct(value, places=1):

    if value is None or pd.isna(value):
        return "n/a"

    return f"{float(value):.{places}f}%"


def over_goal(value, goal):
    """True when a timing misses its goal."""

    if value is None or pd.isna(value):
        return False

    return float(value) > goal


def band_of(score):
    """The five bands from the Phi scoring prompt."""

    if score is None or pd.isna(score):
        return "not scored", "none"

    score = float(score)

    if score >= 90:
        return "answers fully", "full"

    if score >= 70:
        return "mostly answers", "most"

    if score >= 40:
        return "partially answers", "part"

    if score > 0:
        return "slightly related", "slight"

    return "irrelevant", "none"


# ------------------------------------------------------------
# Per-question detail
# ------------------------------------------------------------

def relevance_by_question(company_id):
    """Scores keyed so they can be matched to the measured questions."""

    path = os.path.join(
        test_config.RESULTS_DIR,
        f"customer_{company_id}_relevancy_summary.csv"
    )

    if not os.path.exists(path):
        return {}, pd.DataFrame()

    frame = pd.read_csv(path)

    scores = {}

    for row in frame.itertuples():

        # Matching on the deduplication key rather than the raw text
        # keeps casing and punctuation differences from breaking the
        # join between the two halves of the test
        key = question_filter.dedupe_key(row.question)

        scores.setdefault(key, row)

    return scores, frame


def questions_for(company_id):
    """Every tested question with its timing and its scores."""

    path = test_config.raw_results_file(company_id)

    if not os.path.exists(path):
        return []

    raw = pd.read_csv(path)

    per_question = (
        raw[["question_id", "question", "response_time_s", "status_code"]]
        .drop_duplicates(subset=["question_id"])
    )

    scores, _ = relevance_by_question(company_id)

    timings = per_question["response_time_s"].dropna()

    slowest = float(timings.max()) if not timings.empty else 0.0

    median = float(timings.median()) if not timings.empty else 0.0

    questions = []

    for row in per_question.itertuples():

        score = scores.get(question_filter.dedupe_key(row.question))

        best = getattr(score, "max_relevance", None) if score is not None else None

        average = getattr(score, "avg_relevance", None) if score is not None else None

        rank = getattr(score, "best_answer_rank", None) if score is not None else None

        label, band_class = band_of(best)

        elapsed = (
            None
            if pd.isna(row.response_time_s)
            else float(row.response_time_s)
        )

        questions.append({
            "qid": row.question_id,
            "text": row.question,
            "time_label": seconds(elapsed),
            "bar_pct": (
                round(100.0 * elapsed / slowest, 1)
                if elapsed and slowest
                else 0
            ),
            "slow": bool(
                elapsed and median and elapsed > median * SLOW_MULTIPLE
            ),
            "best_relevance": (
                "n/a" if best is None else f"{float(best):.0f}"
            ),
            "avg_relevance": (
                "n/a" if average is None else f"{float(average):.1f}"
            ),
            "rank": "n/a" if rank is None else int(rank),
            "band": label,
            "band_class": band_class,
        })

    return questions


# ------------------------------------------------------------
# One customer
# ------------------------------------------------------------

def environment_of(row, meta):
    """Where this customer was actually tested.

    Taken from what was answered at the prompt, which final_report.py
    saved alongside the numbers. Older rows predate that column, so
    the relevancy service's own record of the run is used next, and
    only then the current process.
    """

    name = (
        text(row.get("environment"))
        or text(meta.get("environment"))
        or test_config.LUCY_ENVIRONMENT
    )

    url = (
        text(row.get("lucy_url"))
        or test_config.ENVIRONMENTS.get(name)
        or test_config.LUCY_BASE
    ).rstrip("/")

    return name, url


def build_customer(row):

    company_id = int(row["customer_id"])

    meta = relevancy_results.read_relevancy_meta(company_id) or {}

    environment, url = environment_of(row, meta)

    questions = questions_for(company_id)

    selected = meta.get("selected_questions")

    target = meta.get("target_questions")

    short = (
        selected is not None
        and target is not None
        and selected < target
    )

    relevance_rows = [
        {"label": "Questions requested", "value": whole(meta.get("requested_questions"))},
        {"label": "Returned by Lucy", "value": whole(meta.get("sampled_questions"))},
        {"label": "Passed the filter", "value": whole(meta.get("valid_questions"))},
        {
            "label": "Selected for testing",
            "value": (
                f"{selected} of {target}"
                if short
                else whole(selected)
            ),
            "flag": short,
        },
        {"label": "Answer units scored", "value": whole(row.get("answer_units"))},
        {
            "label": "Avg relevance, every sampled question",
            "value": number(row.get("avg_relevance_all")),
        },
        {
            "label": "Avg relevance, tested questions",
            "value": number(row.get("avg_relevance_valid")),
        },
        {
            "label": "Avg best-answer relevance",
            "value": number(row.get("avg_best_answer_relevance")),
        },
        {
            "label": "Avg rank of the best answer",
            "value": number(row.get("avg_best_answer_rank"), 1),
        },
        {
            "label": "Best answer in top 3",
            "value": f"{number(row.get('pct_best_answer_top3'), 1)} %",
        },
        {
            "label": "Top 3 %, all sampled (service)",
            "value": pct(row.get("service_pct_best_answer_top3")),
        },
        {
            "label": "NDCG@3 (service)",
            "value": number(row.get("service_ndcg_at_3"), 3),
        },
        {
            "label": "NDCG@12 (service)",
            "value": number(row.get("service_ndcg_at_12"), 3),
        },
    ]

    failed = int(row.get("failed") or 0)

    performance_rows = [
        {"label": "Questions tested", "value": whole(row.get("questions_tested"))},
        {"label": "Successful", "value": whole(row.get("successful"))},
        {"label": "Failed", "value": whole(failed), "flag": failed > 0},
        {
            "label": "Error rate",
            "value": f"{number(row.get('error_rate_pct'), 1)} %",
            "flag": failed > 0,
        },
        {"label": "Average", "value": seconds(row.get("avg_response_s"))},
        {"label": "Median", "value": seconds(row.get("median_response_s"))},
        {"label": "Fastest", "value": seconds(row.get("min_response_s"))},
        {"label": "Slowest", "value": seconds(row.get("max_response_s"))},
    ]

    median = row.get("median_response_s")

    slowest = row.get("max_response_s")

    median_pct = (
        round(100.0 * float(median) / float(slowest), 1)
        if median and slowest and not pd.isna(median) and not pd.isna(slowest)
        else None
    )

    # Answer units per question, so the detail table can say what the
    # average is an average of
    tested = row.get("questions_tested")

    units = row.get("answer_units")

    per_question_units = (
        int(round(float(units) / float(tested)))
        if tested and units and float(tested)
        else None
    )

    return {
        "id": company_id,
        "name": (
            text(row.get("customer_name"))
            or test_config.customer_name(company_id)
        ),
        "environment": environment,
        "url": url,
        "answers_endpoint": f"{url}/api/qna/answers",
        "test_id": meta.get("test_id"),
        "scored_at": (meta.get("created_date") or "")[:16].replace("T", " "),
        "relevance_rows": relevance_rows,
        "performance_rows": performance_rows,
        "questions": questions,
        "median_pct": median_pct,
        "median_label": seconds(median),
        "answers_per_question": per_question_units or 12,
        "short": short,
        "selected": selected,
        "target": target,
        # The one line version of this customer, for the summary table
        "summary": {
            "name": (
                text(row.get("customer_name"))
                or test_config.customer_name(company_id)
            ),
            "questions": whole(row.get("questions_tested")),
            "relevance_avg": number(row.get("avg_relevance_valid")),
            "relevance_max": number(row.get("avg_best_answer_relevance")),
            "rank": number(row.get("avg_best_answer_rank"), 1),
            "service_top3": pct(row.get("service_pct_best_answer_top3")),
            "ndcg3": number(row.get("service_ndcg_at_3"), 3),
            "ndcg12": number(row.get("service_ndcg_at_12"), 3),
            "avg_time": number(row.get("avg_response_s")),
            "max_time": number(row.get("max_response_s")),
            "avg_over": over_goal(
                row.get("avg_response_s"),
                test_config.GOAL_AVG_RESPONSE_SECONDS
            ),
            "max_over": over_goal(
                row.get("max_response_s"),
                test_config.GOAL_MAX_RESPONSE_SECONDS
            ),
        },
    }


# ------------------------------------------------------------
# Findings
# ------------------------------------------------------------

def build_findings(customers):
    """Things a reader should know before trusting the tables."""

    findings = []

    # -- results from more than one environment ---------------

    environments = sorted({c["environment"] for c in customers})

    if len(environments) > 1:

        findings.append({
            "tone": "warning",
            "title": (
                "This page covers more than one environment: "
                + ", ".join(environments)
            ),
            "body": (
                "The customers below were not all tested against the same "
                "index, so the run-level counts add up figures that are not "
                "comparable. Each section names its own environment."
            ),
        })

    # -- customers that could not reach the target ------------

    thin = [c for c in customers if c["short"]]

    for customer in thin:

        findings.append({
            "tone": "warning",
            "title": (
                f"{customer['name']} was tested on {customer['selected']} "
                f"questions, not {customer['target']}"
            ),
            "body": (
                "Lucy returned fewer usable questions than were asked for, so "
                "every figure for this customer rests on a smaller sample. "
                "Treat it as indicative rather than settled."
            ),
        })

    # -- zero relevance still counted as a top 3 hit ----------

    for customer in customers:

        _, frame = relevance_by_question(customer["id"])

        if frame.empty:
            continue

        flag = "selected" if "selected" in frame.columns else "valid_question"

        empty_hits = frame[
            (frame[flag] == True)  # noqa: E712
            & (frame["max_relevance"] == 0)
            & (frame["best_in_top3"] == True)  # noqa: E712
        ]

        if empty_hits.empty:
            continue

        findings.append({
            "tone": "danger",
            "title": (
                f"{customer['name']}: {len(empty_hits)} question(s) score zero "
                "yet count as a top 3 hit"
            ),
            "body": (
                "Every answer unit scored 0, but the first of those zeros is "
                "still recorded as rank 1 and counted in the top 3 figure. "
                "Ranking means nothing when nothing is relevant, so the top 3 "
                "percentage is flattered by these. First one: "
                f"\"{empty_hits.iloc[0]['question'][:110]}\""
            ),
        })

    # -- one slow question pulling the average up -------------

    for customer in customers:

        slow = [q for q in customer["questions"] if q["slow"]]

        if not slow:
            continue

        findings.append({
            "tone": "info",
            "title": (
                f"{customer['name']}: {len(slow)} question(s) far slower than "
                "the rest"
            ),
            "body": (
                f"{', '.join(q['qid'] for q in slow)} took over "
                f"{SLOW_MULTIPLE:g}x this customer's median of "
                f"{customer['median_label']}, which is what pulls the average "
                "above the median. Those bars are marked in red in the chart "
                "below."
            ),
        })

    # -- failures ---------------------------------------------

    for customer in customers:

        failed = [
            r for r in customer["performance_rows"]
            if r["label"] == "Failed" and r.get("flag")
        ]

        if failed:

            findings.append({
                "tone": "danger",
                "title": f"{customer['name']} had failed requests",
                "body": (
                    f"{failed[0]['value']} question(s) did not return an "
                    "answer. Response time figures cover the successful ones "
                    "only, so read them alongside the error rate."
                ),
            })

    return findings


# ------------------------------------------------------------
# Render
# ------------------------------------------------------------

def templates():

    return Environment(
        loader=FileSystemLoader(os.path.dirname(os.path.abspath(__file__))),
        autoescape=select_autoescape(["html"]),
        trim_blocks=True,
        lstrip_blocks=True,
    )


def build_run(customers):
    """The header facts, shared by both pages."""

    # Normally one environment for the whole run. More than one only
    # happens when a report is built over results from separate runs,
    # and then every environment is named rather than one of them
    # standing in for all of them.
    environments = []

    for customer in customers:

        entry = {"name": customer["environment"], "url": customer["url"]}

        if entry not in environments:
            environments.append(entry)

    return {
        "environments": environments,
        "generated": datetime.datetime.now().strftime("%d %b %Y, %H:%M"),
        "window": f"{test_config.START_DATE} to {test_config.END_DATE}",
        "sampled": test_config.SAMPLE_QUESTIONS,
        "target": test_config.TARGET_QUESTIONS,
        "title_environment": " and ".join(e["name"] for e in environments),
        "csv_name": COMBINED_REPORT.replace("\\", "/"),
        "goal_avg": f"{test_config.GOAL_AVG_RESPONSE_SECONDS:g}",
        "goal_max": f"{test_config.GOAL_MAX_RESPONSE_SECONDS:g}",
        "full_report": os.path.basename(REPORT_FILE),
    }


def render(customers, findings, run):

    template = templates().get_template(TEMPLATE_FILE)

    totals = {
        "customers": len(customers),
        "questions": sum(
            len(c["questions"]) for c in customers
        ),
        "failed": sum(
            int(r["value"].replace(",", ""))
            for c in customers
            for r in c["performance_rows"]
            if r["label"] == "Failed" and r["value"] != "n/a"
        ),
        "answer_units": sum(
            int(r["value"].replace(",", ""))
            for c in customers
            for r in c["relevance_rows"]
            if r["label"] == "Answer units scored" and r["value"] != "n/a"
        ),
    }

    html = template.render(
        run=run,
        totals=totals,
        customers=customers,
        findings=findings,
    )

    os.makedirs(test_config.RESULTS_DIR, exist_ok=True)

    with open(REPORT_FILE, "w", encoding="utf-8") as f:
        f.write(html)

    return totals


def render_summary(customers, run):
    """One table, one row per customer, nothing else.

    The same numbers as the full report, arranged the way they are
    read when the question is how a release did overall rather than
    what happened inside one customer.
    """

    html = templates().get_template(SUMMARY_TEMPLATE_FILE).render(
        run=run,
        rows=[customer["summary"] for customer in customers],
    )

    with open(SUMMARY_FILE, "w", encoding="utf-8") as f:
        f.write(html)

    return SUMMARY_FILE


# ------------------------------------------------------------
# The same page, printed
# ------------------------------------------------------------

FOOTER = """
<div style="width:100%; padding:0 12mm; font:8pt -apple-system,
            'Segoe UI', Arial, sans-serif; color:#878ca0;
            display:flex; justify-content:space-between;">
  <span>Lucy index test</span>
  <span><span class="pageNumber"></span> of <span class="totalPages"></span></span>
</div>
"""


def write_pdf():
    """Print the finished page to PDF.

    Chromium is already here for the Lucy login, so the PDF is the
    same rendering engine reading the same file: whatever the HTML
    shows is what the PDF shows. Landscape, because the two column
    layout collapses on a portrait page and the point of the PDF is
    that it looks like the report.

    A failure here is reported and stepped over. The HTML is the
    report; the PDF is a convenience.
    """

    try:
        from playwright.sync_api import sync_playwright

    except ImportError:

        print(
            "\nNo PDF: playwright is not installed. "
            "The HTML report is unaffected."
        )

        return None

    source = "file:///" + os.path.abspath(REPORT_FILE).replace("\\", "/")

    try:

        with sync_playwright() as engine:

            browser = engine.chromium.launch()

            page = browser.new_page()

            page.goto(source)

            # Paper has no toggles, so the per question detail is
            # opened before printing rather than lost
            page.eval_on_selector_all(
                "details",
                "nodes => nodes.forEach(node => node.open = true)"
            )

            page.wait_for_timeout(250)

            page.pdf(
                path=PDF_FILE,
                format="A4",
                landscape=True,
                print_background=True,
                display_header_footer=True,
                header_template="<div></div>",
                footer_template=FOOTER,
                margin={
                    "top": "10mm",
                    "bottom": "14mm",
                    "left": "8mm",
                    "right": "8mm"
                }
            )

            browser.close()

    except Exception as e:

        print("\nNo PDF:", e)

        print("The HTML report is unaffected.")

        return None

    return PDF_FILE


# ============================================================
# MAIN
# ============================================================

if not os.path.exists(COMBINED_REPORT):

    print("\nERROR: no results to report on.", COMBINED_REPORT, "is missing.")

    print("\nRun 'python run_all.py' first.")

    raise SystemExit(1)

combined = pd.read_csv(COMBINED_REPORT)

if combined.empty:

    print("\nERROR:", COMBINED_REPORT, "has no customers in it.")

    raise SystemExit(1)

# Left in the order the file holds them, which is the order the
# customers were typed at the prompt
customers = [
    build_customer(row)
    for _, row in combined.iterrows()
]

findings = build_findings(customers)

run = build_run(customers)

totals = render(customers, findings, run)

render_summary(customers, run)

print("\n===================================")
print("SHAREABLE REPORT")
print("===================================")

print("Customers:", totals["customers"])

print("Questions:", totals["questions"])

print("Findings raised:", len(findings))

print("\nFull report:   ", os.path.abspath(REPORT_FILE))

print("Summary table: ", os.path.abspath(SUMMARY_FILE))

pdf = write_pdf()

if pdf:
    print("Full report as PDF:", os.path.abspath(pdf))

print(
    "\nAll self-contained. Open any of them, or send them on."
)
