import os
import sys

import pandas as pd

import relevancy_metrics
import relevancy_results
import test_config

sys.stdout.reconfigure(encoding="utf-8", errors="replace")


# ============================================================
# COMBINED REPORT
# ============================================================
# Brings the two halves of the test together:
#
#   Relevancy  <- results/customer_<id>_relevancy_summary.csv
#                 results/customer_<id>_relevancy_meta.json
#   Performance <- customer_<id>_raw_results.csv
#
# Prints a table for each. One row per customer is also appended
# to results/final_report.csv as a record of the run, but nothing
# is printed across customers: index quality and question quality
# differ so much between customers that a side by side table
# reads as a league table when it is not one.


COMBINED_REPORT = os.path.join(
    test_config.RESULTS_DIR,
    "final_report.csv"
)

LABEL_WIDTH = 30

VALUE_WIDTH = 14


def print_table(title, rows):
    """Print a two column metric table."""

    width = LABEL_WIDTH + VALUE_WIDTH + 3

    print()
    print("=" * width)
    print(title)
    print("=" * width)

    for label, value in rows:

        if value is None:
            value = "n/a"

        print(
            str(label).ljust(LABEL_WIDTH),
            str(value).rjust(VALUE_WIDTH)
        )

    print("-" * width)


# ============================================================
# 1. RELEVANCY
# ============================================================

def relevancy_section(company_id):
    """Returns (rows_for_table, values_for_combined_row)."""

    path = os.path.join(
        test_config.RESULTS_DIR,
        f"customer_{company_id}_relevancy_summary.csv"
    )

    if not os.path.exists(path):

        print(
            "\nNo relevancy results found at", path,
            "\nRun relevancy_test.py to produce them."
        )

        return None, {}

    frame = pd.read_csv(path)

    meta = relevancy_results.read_relevancy_meta(company_id) or {}

    flag = "selected" if "selected" in frame.columns else "valid_question"

    valid = frame[frame[flag] == True]  # noqa: E712

    def block(subset):

        if subset.empty:
            return {}

        return {
            "runs": len(subset),
            "answers": int(subset["answers"].sum()),
            "avg_relevance": round(subset["avg_relevance"].mean(), 2),
            "avg_max_relevance": round(subset["max_relevance"].mean(), 2),
            "avg_best_rank": round(subset["best_answer_rank"].mean(), 2),
            "pct_top3": round(
                100.0 * subset["best_in_top3"].sum() / len(subset), 1
            )
        }

    everything = block(frame)

    valid_only = block(valid)

    # The relevancy service reports its own ranking-quality scores in
    # the event details. These cover every sampled question and are
    # taken as the service gives them, not recomputed here.
    backend = relevancy_metrics.parse_backend_details(meta.get("details"))

    def ndcg(value):
        return round(value, 3) if value is not None else None

    service_top3 = backend.get("pctBestAnswerInTop3")

    ndcg_at_3 = ndcg(backend.get("ndcgAt3"))

    ndcg_at_12 = ndcg(backend.get("ndcgAt12"))

    shortfall = None

    selected = meta.get("selected_questions")

    target = meta.get("target_questions")

    if selected is not None and target and selected < target:

        shortfall = (
            f"{selected} of {target}, customer history is thin"
        )

    rows = [
        ("Relevancy test id", meta.get("test_id")),
        ("Run date", meta.get("created_date")),
        ("Environment", meta.get("environment")),
        ("", ""),
        ("Questions requested", meta.get("requested_questions")),
        ("Questions returned", meta.get("sampled_questions")),
        ("Passed the filter", meta.get("valid_questions")),
        ("Selected for testing", selected),
    ]

    if shortfall:
        rows.append(("Short of target", shortfall))

    rows += [
        ("", ""),
        ("Question runs scored", everything.get("runs")),
        ("Answer units scored", everything.get("answers")),
        # A question asked twice in the sample window is scored twice,
        # so this can exceed the number of questions selected
        ("Runs of selected questions", valid_only.get("runs")),
        ("", ""),
        ("Avg relevance (all)", everything.get("avg_relevance")),
        ("Avg relevance (selected)", valid_only.get("avg_relevance")),
        ("Avg best-answer relevance", valid_only.get("avg_max_relevance")),
        ("Avg best answer rank", valid_only.get("avg_best_rank")),
        ("Best answer in top 3 %", valid_only.get("pct_top3")),
        ("", ""),
        ("Relevancy service, all sampled:", ""),
        ("  Top 3 %", service_top3),
        ("  NDCG@3", ndcg_at_3),
        ("  NDCG@12", ndcg_at_12),
    ]

    combined = {
        "relevancy_test_id": meta.get("test_id"),
        "relevancy_run_date": meta.get("created_date"),
        "questions_requested": meta.get("requested_questions"),
        "questions_returned": meta.get("sampled_questions"),
        "questions_valid": meta.get("valid_questions"),
        "questions_selected": selected,
        "question_runs": everything.get("runs"),
        "valid_question_runs": valid_only.get("runs"),
        "answer_units": everything.get("answers"),
        "avg_relevance_all": everything.get("avg_relevance"),
        "avg_relevance_valid": valid_only.get("avg_relevance"),
        "avg_best_answer_relevance": valid_only.get("avg_max_relevance"),
        "avg_best_answer_rank": valid_only.get("avg_best_rank"),
        "pct_best_answer_top3": valid_only.get("pct_top3"),
        "service_pct_best_answer_top3": service_top3,
        "service_ndcg_at_3": ndcg_at_3,
        "service_ndcg_at_12": ndcg_at_12,
    }

    return rows, combined


# ============================================================
# 2. PERFORMANCE
# ============================================================

def performance_section(company_id):
    """Returns (rows_for_table, values_for_combined_row)."""

    path = test_config.raw_results_file(company_id)

    if not os.path.exists(path):

        print(
            "\nNo performance results found at", path,
            "\nRun test_api.py to produce them."
        )

        return None, {}

    frame = pd.read_csv(path)

    # One timing per question, not one per answer unit
    per_question = (
        frame[["question_id", "response_time_s", "status_code"]]
        .drop_duplicates(subset=["question_id"])
    )

    total = len(per_question)

    successful = int((per_question["status_code"] == 200).sum())

    failed = total - successful

    error_rate = round(100.0 * failed / total, 2) if total else 0.0

    # Latency is measured over successful requests only. A gateway
    # timeout tells you about reliability, not about how long a
    # working answer takes, and mixing the two distorts the
    # percentiles.
    timings = (
        per_question.loc[
            per_question["status_code"] == 200,
            "response_time_s"
        ]
        .dropna()
    )

    if timings.empty:

        print(
            "\nWARNING: no successful questions, "
            "so there are no response times to report."
        )

        return [
            ("Questions tested", total),
            ("Successful", successful),
            ("Failed", failed),
            ("Error rate %", error_rate),
        ], {
            "questions_tested": total,
            "successful": successful,
            "failed": failed,
            "error_rate_pct": error_rate,
        }

    rows = [
        ("Questions tested", total),
        ("Successful", successful),
        ("Failed", failed),
        ("Error rate %", error_rate),
        ("", ""),
        ("Timings from", f"{len(timings)} successful"),
        ("Average (s)", round(timings.mean(), 2)),
        ("Minimum (s)", round(timings.min(), 2)),
        ("Maximum (s)", round(timings.max(), 2)),
        ("Median (s)", round(timings.median(), 2)),
    ]

    combined = {
        "questions_tested": total,
        "successful": successful,
        "failed": failed,
        "error_rate_pct": error_rate,
        "avg_response_s": round(timings.mean(), 2),
        "min_response_s": round(timings.min(), 2),
        "max_response_s": round(timings.max(), 2),
        "median_response_s": round(timings.median(), 2),
    }

    return rows, combined


# ============================================================
# 3. SAVE ONE ROW PER CUSTOMER
# ============================================================

def save_combined_row(company_id, relevancy, performance):
    """Add or replace this customer's row in the combined report."""

    # The environment answered at the prompt is stored with the
    # numbers rather than left in the process. A report rebuilt
    # afterwards then labels the run correctly instead of falling
    # back to whatever the default environment happens to be.
    row = {
        "customer_id": company_id,
        "customer_name": test_config.customer_name(company_id),
        "environment": test_config.LUCY_ENVIRONMENT,
        "lucy_url": test_config.LUCY_BASE
    }

    row.update(performance)

    row.update(relevancy)

    frame = pd.DataFrame([row])

    if os.path.exists(COMBINED_REPORT):

        existing = pd.read_csv(COMBINED_REPORT)

        # Replace any previous row for this customer
        existing = existing[existing["customer_id"] != company_id]

        frame = pd.concat([existing, frame], ignore_index=True)

    # Rows are left in the order they were appended, which is the
    # order the customers were typed at the prompt. Sorting by id
    # would reorder the report into something nobody asked for.

    os.makedirs(os.path.dirname(COMBINED_REPORT), exist_ok=True)

    frame.to_csv(COMBINED_REPORT, index=False)

    return frame


# ============================================================
# MAIN
# ============================================================

company_id = test_config.require_company_id()

width = LABEL_WIDTH + VALUE_WIDTH + 3

print("=" * width)
print(
    f"LUCY INDEX TEST REPORT - "
    f"{test_config.customer_name(company_id)} ({company_id})"
)
print("=" * width)

relevancy_rows, relevancy_values = relevancy_section(company_id)

performance_rows, performance_values = performance_section(company_id)


# ------------------------------------------------------------
# Warn when the two halves are not from the same test run
# ------------------------------------------------------------

raw_path = test_config.raw_results_file(company_id)

relevancy_run_date = relevancy_values.get("relevancy_run_date")

if relevancy_run_date and os.path.exists(raw_path):

    try:

        # The backend timestamp is the real age of the relevancy data.
        # File modification times are not, because re-exporting the
        # question list rewrites them without rerunning the test.
        scored_at = pd.to_datetime(relevancy_run_date, utc=True)

        measured_at = pd.to_datetime(
            os.path.getmtime(raw_path),
            unit="s",
            utc=True
        )

        gap_hours = abs(
            (measured_at - scored_at).total_seconds()
        ) / 3600

        if gap_hours > 2:

            print(
                f"\nNOTE: the relevancy scores were produced "
                f"{gap_hours:.1f} hours before these response times, "
                f"so the two halves are from different test runs."
            )

            print(
                "      Run 'python run_all.py' for a report where both "
                "halves come from one run."
            )

    except Exception:
        pass

if relevancy_rows:
    print_table("RELEVANCY TEST RESULTS", relevancy_rows)

if performance_rows:
    print_table("PERFORMANCE TEST RESULTS", performance_rows)

if not relevancy_rows and not performance_rows:

    print("\nNothing to report. Run the test first: python run_all.py")

    raise SystemExit(1)


# ------------------------------------------------------------
# Keep a row per customer on disk as the record of the run
# ------------------------------------------------------------

save_combined_row(
    company_id,
    relevancy_values,
    performance_values
)

print("\nThis customer's row saved to:", COMBINED_REPORT)
