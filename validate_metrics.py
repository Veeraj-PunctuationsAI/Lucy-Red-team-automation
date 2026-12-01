import sys

import requests

import question_filter
import relevancy_metrics
import relevancy_results
import test_config

sys.stdout.reconfigure(encoding="utf-8", errors="replace")


# ============================================================
# PURPOSE
# ============================================================
# Prove that our relevancy calculation reproduces the backend's
# published figures when run over the same questions. If it does,
# the filtered figures can be trusted too.
#
# Run this whenever the metric code changes, or if the backend
# ever changes how it calculates relevancy.


response = requests.get(
    test_config.RELEVANCY_EVENTS_URL,
    headers=test_config.relevancy_headers(),
    params={"limit": 50},
    timeout=60
)

if response.status_code != 200:

    print("Could not read the events feed:", response.status_code)

    raise SystemExit(1)

events = response.json()

event = max(
    (
        e for e in events
        if e.get("status") == "COMPLETED"
        and e.get("objectStorageUrl")
    ),
    key=lambda e: e.get("id", 0)
)

print("Validating against test id:", event.get("id"))
print("Company:", event.get("companyId"))
print("\nBackend details:")
print(event.get("details"))


# ============================================================
# LOAD THE RESULT FILE
# ============================================================

file_name = relevancy_results.result_file_name(event)

path = relevancy_results.download_result_file(file_name)

frame = relevancy_results.read_result_file(path)

print("\nRows:", len(frame))


# ============================================================
# 1. ALL QUESTIONS - SHOULD MATCH THE BACKEND
# ============================================================

everything = relevancy_metrics.summarize(frame)

relevancy_metrics.print_summary(
    "OUR METRICS, ALL SAMPLED QUESTIONS",
    everything
)

matched = relevancy_metrics.compare_with_backend(
    everything,
    event.get("details")
)

print(
    "\nCalculation verified:" if matched
    else "\nCalculation does NOT match:",
    matched
)


# ============================================================
# 2. VALID QUESTIONS ONLY
# ============================================================

all_questions = relevancy_results.extract_questions(frame)

kept, rejected = question_filter.filter_questions(all_questions)

question_filter.print_filter_report(kept, rejected)

valid_only = relevancy_metrics.summarize(frame, kept)

relevancy_metrics.print_summary(
    "OUR METRICS, VALID QUESTIONS ONLY",
    valid_only
)

if everything and valid_only:

    print("\n===================================")
    print("EFFECT OF FILTERING")
    print("===================================")

    print(
        "Avg Relevance:",
        round(everything["avg_relevance"], 2),
        "->",
        round(valid_only["avg_relevance"], 2)
    )

    print(
        "Questions:",
        everything["questions"],
        "->",
        valid_only["questions"]
    )
