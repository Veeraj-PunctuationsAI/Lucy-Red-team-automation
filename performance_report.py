import os

import pandas as pd

import test_config


# ==========================================
# 1. READ RAW RESULTS
# ==========================================

company_id = test_config.require_company_id()

input_file = test_config.raw_results_file(company_id)

if not os.path.exists(input_file):

    print("\nERROR: results file not found:", input_file)

    print("\nRun test_api.py first.")

    raise SystemExit(1)

df = pd.read_csv(input_file)


# ==========================================
# 2. GET RESPONSE TIMES
# ==========================================

response_times = df["response_time_s"].dropna()

# Because the response time is repeated for every
# answer belonging to the same question, we need
# only one response time per question.

question_times = (
    df[["question_id", "response_time_s"]]
    .drop_duplicates(subset=["question_id"])
    .dropna(subset=["response_time_s"])
)


# ==========================================
# 3. PERFORMANCE METRICS
# ==========================================

average_response_time = question_times["response_time_s"].mean()

minimum_response_time = question_times["response_time_s"].min()

maximum_response_time = question_times["response_time_s"].max()

median_response_time = question_times["response_time_s"].median()


# ==========================================
# 4. STATUS CODE / ERROR RATE
# ==========================================

# One status code per question
question_status = (
    df[["question_id", "status_code"]]
    .drop_duplicates(subset=["question_id"])
)

total_questions = len(question_status)

successful_questions = len(
    question_status[question_status["status_code"] == 200]
)

failed_questions = total_questions - successful_questions

error_rate = (
    (failed_questions / total_questions) * 100
    if total_questions
    else 0
)


# ==========================================
# 5. PRINT REPORT
# ==========================================

print("\n===================================")
print(
    f"{test_config.customer_name(company_id).upper()} "
    f"({company_id}) PERFORMANCE REPORT"
)
print("===================================")

print("Source file:", input_file)

print("Total Questions:", total_questions)

print("Successful Questions:", successful_questions)

print("Failed Questions:", failed_questions)

print("Error Rate:", round(error_rate, 2), "%")

print(
    f"\nResponse Time Metrics "
    f"(across {len(question_times)} questions)"
)

print(
    "Average:",
    round(average_response_time, 2),
    "s"
)

print(
    "Minimum:",
    round(minimum_response_time, 2),
    "s"
)

print(
    "Maximum:",
    round(maximum_response_time, 2),
    "s"
)

print(
    "Median:",
    round(median_response_time, 2),
    "s"
)