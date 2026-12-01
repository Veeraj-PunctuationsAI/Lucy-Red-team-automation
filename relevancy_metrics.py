import re

import question_filter


# ============================================================
# RELEVANCY METRICS
# ============================================================
# The relevancy result spreadsheet has one row per answer unit:
#
#   Question, ResponseTimeMs, TotalRelevance, Relevance,
#   MaxRelevancy, AnswerUnitId, Title, CombinedData
#
# The backend reports metrics over every question it sampled,
# including partial keystrokes and file names. Recomputing here
# lets us report the same metrics over valid questions only.
#
# Rows are in answer order within each question, so the row
# number inside a question group is that answer's rank.
#
# The same question text can appear more than once when it was
# asked twice during the sample window. Those runs have their own
# ResponseTimeMs and TotalRelevance, and the backend counts them
# separately, so metrics are grouped per run rather than per text.
# Grouping by text instead makes the figures disagree with the
# backend's.

INSTANCE_KEYS = ["Question", "ResponseTimeMs", "TotalRelevance"]


def add_instance_ids(frame):
    """Number each question run and rank the answers inside it."""

    frame = frame.copy()

    signature = (
        frame[INSTANCE_KEYS]
        .astype(str)
        .agg("|".join, axis=1)
    )

    frame["instance_id"] = (
        signature != signature.shift()
    ).cumsum()

    frame["position"] = (
        frame.groupby("instance_id").cumcount() + 1
    )

    return frame


def per_question_metrics(frame):
    """One row per question run: mean, max and rank of the best answer."""

    frame = add_instance_ids(frame)

    rows = []

    for _, group in frame.groupby("instance_id", sort=True):

        relevance = group["Relevance"].astype(float)

        best_index = relevance.idxmax()

        best_rank = int(frame.loc[best_index, "position"])

        rows.append({
            "question": group["Question"].iloc[0],
            "answers": len(group),
            "response_time_ms": group["ResponseTimeMs"].iloc[0],
            "avg_relevance": relevance.mean(),
            "max_relevance": relevance.max(),
            "best_answer_rank": best_rank,
            "best_in_top3": best_rank <= 3
        })

    return rows


def summarize(frame, questions=None):
    """Aggregate metrics, optionally limited to specific questions."""

    if questions is not None:

        wanted = {
            question_filter.dedupe_key(q)
            for q in questions
        }

        keys = frame["Question"].map(question_filter.dedupe_key)

        frame = frame[keys.isin(wanted)]

    if frame.empty:
        return None

    per_question = per_question_metrics(frame)

    count = len(per_question)

    return {
        "questions": count,
        "distinct_question_texts": len(
            {r["question"] for r in per_question}
        ),
        "total_answers": int(sum(r["answers"] for r in per_question)),
        "avg_relevance": sum(
            r["avg_relevance"] for r in per_question
        ) / count,
        "avg_max_relevance": sum(
            r["max_relevance"] for r in per_question
        ) / count,
        "avg_best_answer_rank": sum(
            r["best_answer_rank"] for r in per_question
        ) / count,
        "pct_best_in_top3": 100.0 * sum(
            1 for r in per_question if r["best_in_top3"]
        ) / count,
        "per_question": per_question
    }


def print_summary(title, summary):

    print("\n===================================")
    print(title)
    print("===================================")

    if not summary:

        print("No data.")

        return

    print("Question runs:", summary["questions"])

    print("Distinct question texts:", summary["distinct_question_texts"])

    print("Answer units:", summary["total_answers"])

    print("Avg Relevance:", round(summary["avg_relevance"], 2))

    print("Avg Max Relevance:", round(summary["avg_max_relevance"], 2))

    print(
        "Avg Best Answer Rank:",
        round(summary["avg_best_answer_rank"], 2)
    )

    print(
        "Best Answer in Top 3:",
        f"{round(summary['pct_best_in_top3'], 1)}%"
    )


# ============================================================
# CROSS-CHECK AGAINST THE BACKEND
# ============================================================
# The event's details string ends with the backend's own figures:
#
#   avgRelevance=51.77, avgMaxRelevance=82.00,
#   avgBestAnswerRank=4.30, pctBestAnswerInTop3=50.0
#
# Comparing our recomputation against those proves we are
# calculating relevancy the same way the service does.


DETAIL_FIELDS = [
    "requestedQuestionSample",
    "avgRelevance",
    "avgMaxRelevance",
    "avgBestAnswerRank",
    "pctBestAnswerInTop3",
    "totalAnswers",
    "distinctQuestionsReturned",
    # Ranking-quality scores the service reports over all sampled
    # questions. NDCG rewards putting the most relevant answers near
    # the top, at cut-offs of 3 and 12 results.
    "ndcgAt3",
    "ndcgAt12"
]


def parse_backend_details(details):
    """Pull the backend's reported numbers out of the details text."""

    if not details:
        return {}

    values = {}

    for field in DETAIL_FIELDS:

        match = re.search(rf"{field}=([0-9.]+)", str(details))

        if match:
            values[field] = float(match.group(1))

    return values


def compare_with_backend(summary, details, tolerance=0.51):
    """Report whether our numbers match the backend's."""

    backend = parse_backend_details(details)

    if not backend:

        print("\nNo backend figures available to compare against.")

        return None

    pairs = [
        ("Avg Relevance", summary["avg_relevance"],
         backend.get("avgRelevance")),
        ("Avg Max Relevance", summary["avg_max_relevance"],
         backend.get("avgMaxRelevance")),
        ("Avg Best Answer Rank", summary["avg_best_answer_rank"],
         backend.get("avgBestAnswerRank")),
        ("Best in Top 3 %", summary["pct_best_in_top3"],
         backend.get("pctBestAnswerInTop3")),
    ]

    print("\n===================================")
    print("OUR NUMBERS vs THE BACKEND")
    print("===================================")

    all_match = True

    for label, ours, theirs in pairs:

        if theirs is None:

            print(f"{label}: backend value missing")

            continue

        matches = abs(ours - theirs) <= tolerance

        if not matches:
            all_match = False

        print(
            f"{label}:".ljust(24),
            "ours", str(round(ours, 2)).ljust(8),
            "backend", str(round(theirs, 2)).ljust(8),
            "MATCH" if matches else "DIFFERENT"
        )

    return all_match
