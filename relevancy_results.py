import json
import os

import pandas as pd
import requests

import question_filter
import relevancy_metrics
import test_config


# ============================================================
# RELEVANCY RESULT FILE HELPERS
# ============================================================
# When a relevancy test completes, the event carries an
# objectStorageUrl such as:
#
#   [ObjectStoreURL]/relevancy-testing-result/
#   2026-08-14_12-36-40_prod_relevancyTestingResult.xlsx
#
# The "[ObjectStoreURL]" prefix is a placeholder, but the file
# itself can be downloaded by name:
#
#   GET /test/relevancy/results?fileName=<name>.xlsx
#
# The spreadsheet has one row per answer unit with columns:
#   Question, ResponseTimeMs, TotalRelevance, Relevance,
#   MaxRelevancy, AnswerUnitId, Title, CombinedData
#
# The Question column is what lets the performance test run
# exactly the same questions the relevancy test used.


def result_file_name(event):
    """Pull the bare xlsx file name out of an event."""

    storage_url = event.get("objectStorageUrl")

    if not storage_url:
        return None

    return storage_url.rstrip("/").split("/")[-1]


def download_result_file(file_name, dest_dir=None):
    """Download one relevancy result spreadsheet and return its path."""

    dest_dir = dest_dir or test_config.RESULTS_DIR

    os.makedirs(dest_dir, exist_ok=True)

    response = requests.get(
        test_config.RELEVANCY_RESULTS_URL,
        headers=test_config.relevancy_headers(),
        params={"fileName": file_name},
        timeout=180
    )

    if response.status_code != 200:

        print(
            "ERROR: could not download result file.",
            "Status:", response.status_code
        )

        print(response.text[:500])

        return None

    local_path = os.path.join(dest_dir, file_name)

    with open(local_path, "wb") as f:
        f.write(response.content)

    print("Result file saved to:", local_path)

    return local_path


def read_result_file(path):
    """Read the Answers sheet of a result spreadsheet."""

    return pd.read_excel(path, sheet_name=0)


def extract_questions(frame):
    """Distinct questions, in the order the test ran them."""

    if "Question" not in frame.columns:

        print(
            "ERROR: no 'Question' column found. Columns are:",
            list(frame.columns)
        )

        return []

    questions = (
        frame["Question"]
        .dropna()
        .astype(str)
        .str.strip()
    )

    # drop_duplicates keeps the first occurrence, so the original
    # question order is preserved
    return list(questions[questions != ""].drop_duplicates())


def write_questions_csv(questions, company_id=None, path=None):
    """Save the question list in the format the performance test reads."""

    company_id = (
        company_id
        if company_id is not None
        else test_config.require_company_id()
    )

    path = path or test_config.questions_file(company_id)

    os.makedirs(os.path.dirname(path), exist_ok=True)

    rows = [
        {
            "customer_id": company_id,
            "question_id": f"Q{index:03d}",
            "question": question
        }
        for index, question in enumerate(questions, start=1)
    ]

    pd.DataFrame(rows).to_csv(path, index=False)

    print("Questions saved to:", path)

    print("Questions written:", len(rows))

    return path


def write_relevancy_summary(
    summary,
    selected_questions,
    company_id,
    path=None
):
    """Save per-question relevancy metrics next to the raw result file.

    Every sampled question is kept, with a flag marking the ones that
    were selected for the performance test, so a rejected question can
    still be looked up later.
    """

    path = path or os.path.join(
        test_config.RESULTS_DIR,
        f"customer_{company_id}_relevancy_summary.csv"
    )

    os.makedirs(os.path.dirname(path), exist_ok=True)

    selected_keys = {
        question_filter.dedupe_key(q)
        for q in selected_questions
    }

    rows = []

    for entry in summary["per_question"]:

        rows.append({
            "customer_id": company_id,
            "question": entry["question"],
            "selected": (
                question_filter.dedupe_key(entry["question"])
                in selected_keys
            ),
            "answers": entry["answers"],
            "response_time_ms": entry["response_time_ms"],
            "avg_relevance": round(entry["avg_relevance"], 2),
            "max_relevance": entry["max_relevance"],
            "best_answer_rank": entry["best_answer_rank"],
            "best_in_top3": entry["best_in_top3"]
        })

    pd.DataFrame(rows).to_csv(path, index=False)

    print("Relevancy summary saved to:", path)

    return path


def meta_file(company_id):
    return os.path.join(
        test_config.RESULTS_DIR,
        f"customer_{company_id}_relevancy_meta.json"
    )


def write_relevancy_meta(
    event,
    company_id,
    result_file,
    summary,
    counts=None
):
    """Record which relevancy test the numbers came from."""

    path = meta_file(company_id)

    os.makedirs(os.path.dirname(path), exist_ok=True)

    meta = {
        "customer_id": company_id,
        "customer_name": test_config.customer_name(company_id),
        "test_id": event.get("id"),
        "created_date": event.get("createdDate"),
        "environment": event.get("environment"),
        "status": event.get("status"),
        "backend_relevancy": event.get("relevancy"),
        "backend_avg_response_time_ms": event.get("avgResponseTimeMs"),
        "backend_question_count": event.get("questions"),
        "result_file": result_file,
        "start_date": event.get("startDate"),
        "end_date": event.get("endDate"),
        "details": event.get("details"),
        "scored_question_runs": summary["questions"] if summary else None
    }

    meta.update(counts or {})

    with open(path, "w", encoding="utf-8") as f:
        json.dump(meta, f, indent=2)

    print("Relevancy metadata saved to:", path)

    return path


def read_relevancy_meta(company_id):
    """Load saved metadata, or None when there is none yet."""

    path = meta_file(company_id)

    if not os.path.exists(path):
        return None

    try:

        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)

    except Exception:
        return None


def export_questions_from_event(event, company_id=None):
    """Download an event's result file, export questions and metrics.

    Only questions that pass the methodology rules are written to the
    question list, so the performance test runs valid questions only.

    Returns (questions_csv_path, result_file_path).
    """

    file_name = result_file_name(event)

    if not file_name:

        print(
            "ERROR: event has no objectStorageUrl, "
            "cannot fetch the question list."
        )

        return None, None

    print("\nResult file:", file_name)

    result_path = download_result_file(file_name)

    if not result_path:
        return None, None

    frame = read_result_file(result_path)

    print("Answer rows in result file:", len(frame))

    all_questions = extract_questions(frame)

    if not all_questions:
        return None, result_path

    company_id = (
        company_id
        if company_id is not None
        else event.get("companyId") or test_config.require_company_id()
    )

    # --------------------------------------------------------
    # Apply the methodology rules
    # --------------------------------------------------------

    valid_questions, rejected = question_filter.filter_questions(
        all_questions
    )

    question_filter.print_filter_report(
        valid_questions,
        rejected,
        target=test_config.TARGET_QUESTIONS
    )

    if not valid_questions:

        print(
            "\nERROR: no questions passed the filter, so there is "
            "nothing for the performance test to run."
        )

        return None, result_path

    # --------------------------------------------------------
    # Take the target number, or everything when there is less
    # --------------------------------------------------------
    # A larger sample is requested than is needed, so trimming the
    # surplus here is the normal case. A customer with a thin
    # history is tested on fewer questions rather than skipped, and
    # the shortfall is recorded so the report can show it.

    target = test_config.TARGET_QUESTIONS

    selected = valid_questions[:target]

    print("\n===================================")
    print("QUESTIONS SELECTED FOR THIS RUN")
    print("===================================")

    print("Sampled from Lucy:      ", len(all_questions))

    print("Passed the filter:      ", len(valid_questions))

    print("Target:                 ", target)

    print("Selected for testing:   ", len(selected))

    if len(selected) < target:

        print(
            f"\nNOTE: only {len(selected)} valid questions were "
            f"available, so the test runs with those rather than "
            f"the full {target}."
        )

    elif len(valid_questions) > target:

        print(
            f"\n{len(valid_questions) - target} surplus valid "
            f"questions were set aside."
        )

    # --------------------------------------------------------
    # Relevancy metrics, before and after filtering
    # --------------------------------------------------------

    everything = relevancy_metrics.summarize(frame)

    relevancy_metrics.print_summary(
        "RELEVANCY, ALL SAMPLED QUESTIONS",
        everything
    )

    relevancy_metrics.compare_with_backend(
        everything,
        event.get("details")
    )

    # Scored against the same questions the performance test will
    # run, so the two halves of the report describe one question set
    valid_only = relevancy_metrics.summarize(frame, selected)

    relevancy_metrics.print_summary(
        "RELEVANCY, SELECTED QUESTIONS ONLY",
        valid_only
    )

    write_relevancy_summary(everything, selected, company_id)

    # How many were asked for is taken from the event rather than the
    # current setting, so reusing an older test reports what that test
    # actually requested
    backend_details = relevancy_metrics.parse_backend_details(
        event.get("details")
    )

    requested = backend_details.get("requestedQuestionSample")

    write_relevancy_meta(
        event,
        company_id,
        result_path,
        everything,
        counts={
            "requested_questions": (
                int(requested)
                if requested is not None
                else test_config.SAMPLE_QUESTIONS
            ),
            "sampled_questions": len(all_questions),
            "valid_questions": len(valid_questions),
            "target_questions": target,
            "selected_questions": len(selected)
        }
    )

    # --------------------------------------------------------
    # Question list for the performance test
    # --------------------------------------------------------

    questions_path = write_questions_csv(selected, company_id)

    return questions_path, result_path
