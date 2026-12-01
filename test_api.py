import os
import time

import pandas as pd
import requests

import lucy_auth
import test_config

# ==========================================
# 1. READ QUESTIONS FROM CSV
# ==========================================
# This is the same list the relevancy test used. It is written by
# relevancy_test.py from the relevancy result file, so both tests
# measure the same questions.

company_id = test_config.require_company_id()

questions_file = test_config.questions_file(company_id)

if not os.path.exists(questions_file):

    print("\nERROR: question list not found:", questions_file)

    print(
        "\nRun relevancy_test.py first. It exports the questions "
        "that the relevancy test used."
    )

    raise SystemExit(1)

questions = pd.read_csv(questions_file)

print(
    "Customer:",
    company_id,
    "-",
    test_config.customer_name(company_id)
)
print("Environment:", test_config.LUCY_ENVIRONMENT)
print("Question list:", questions_file)
print("Total questions:", len(questions))


# ==========================================
# 2. LUCY API DETAILS
# ==========================================

url = test_config.QNA_ANSWERS_URL

auth_token = lucy_auth.get_lucy_auth_token(company_id)

if not auth_token:

    print("\nERROR: could not obtain a Lucy auth token.")

    raise SystemExit(1)

headers = {
    "x-auth-token": auth_token
}


# ==========================================
# 3. STORE RESULTS
# ==========================================

results = []


# ==========================================
# 4. RUN ALL QUESTIONS
# ==========================================

for _, row in questions.iterrows():

    question_id = row["question_id"]
    question = row["question"]

    print("\nRunning:", question_id, "-", question)

    params = {
        "q": question,
        "source": "lucy",
        "selected_answers_limit": 12,
        "resultsize": "small",
        "debugmode": "true",
        "researchType": "QnA",
        "time_from": "2026-4",
        "time_to": "2026-8",
        "selectedLanguage": "en",
        "view": "answer",
        "isdocview": "false",
        "saveHistory": "true",
        "lucy-version": "4",
        "companyId": str(company_id),
        "synopsis": "false",
        "tempQuestionId": question_id,
        "workdayToggle": "false",
        "skiptraining": "false",
        "mode": "regular",
        "researchTypeMode": "0",
        "damExperiment": "false"
    }

    # Start timer
    start_time = time.time()

    response_time_s = None

    status_code = None

    answers = []

    try:

        response = requests.get(
            url,
            headers=headers,
            params=params
        )

        # Seconds, to three places. Answers take seconds, so that is
        # the unit the whole report speaks in.
        response_time_s = round(time.time() - start_time, 3)

        status_code = response.status_code

        print("Response Time:", response_time_s, "s")
        print("Status Code:", status_code)

        # An error page is not JSON, but the status code and the
        # timing are still real measurements worth recording
        try:

            answers = response.json().get("answers", [])

            print("Number of answers:", len(answers))

        except ValueError:

            print(
                "ERROR: response body was not JSON "
                f"(HTTP {status_code})"
            )

    except Exception as e:

        # The request itself failed, so there is no status or timing
        print("ERROR:", e)

    if answers:

        for answer in answers:

            results.append({
                "customer_id": row["customer_id"],
                "question_id": question_id,
                "question": question,
                "response_time_s": response_time_s,
                "status_code": status_code,
                "position": answer.get("Position"),
                "answer_id": answer.get("AnswerID"),
                "confidence": answer.get("Confidence"),
                "title": answer.get("Title")
            })

    else:

        # One row so the failure is still counted and its status kept
        results.append({
            "customer_id": row["customer_id"],
            "question_id": question_id,
            "question": question,
            "response_time_s": response_time_s,
            "status_code": status_code,
            "position": None,
            "answer_id": None,
            "confidence": None,
            "title": None
        })


# ==========================================
# 5. SAVE RESULTS
# ==========================================

results_df = pd.DataFrame(results)

output_file = test_config.raw_results_file(company_id)

results_df.to_csv(
    output_file,
    index=False
)

print("\n===================================")
print("TEST COMPLETE")
print("===================================")

print("Questions tested:", len(questions))
print("Answer rows saved:", len(results_df))
print("Output file:", output_file)
