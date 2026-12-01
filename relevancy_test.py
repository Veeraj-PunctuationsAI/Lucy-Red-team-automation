import os
import time

import requests

import lucy_auth
import relevancy_results
import test_config


# ============================================================
# CONFIGURATION
# ============================================================
# All settings live in test_config.py so that the performance
# test runs against the same customer and question list.

COMPANY_ID = test_config.require_company_id()
SAMPLE_QUESTIONS = test_config.SAMPLE_QUESTIONS
INCLUDE_INTERNAL_TEAM = test_config.INCLUDE_INTERNAL_TEAM
RELEVANCY_PIPELINE = test_config.RELEVANCY_PIPELINE

START_DATE = test_config.START_DATE
END_DATE = test_config.END_DATE

LUCY_ENVIRONMENT = test_config.LUCY_ENVIRONMENT


# ============================================================
# CREATE HTTP SESSION
# ============================================================

session = requests.Session()

relevancy_headers = test_config.relevancy_headers()


# ============================================================
# EVENTS HELPER
# ============================================================

def fetch_events(limit=50):
    """Read the relevancy events feed. Returns a list or None."""

    try:

        response = session.get(
            test_config.RELEVANCY_EVENTS_URL,
            headers=relevancy_headers,
            params={"limit": limit},
            timeout=60
        )

    except requests.RequestException as e:

        print("Events request failed:", e)

        return None

    if response.status_code != 200:

        print("Events Status Code:", response.status_code)

        print(response.text[:300])

        return None

    try:

        return response.json()

    except Exception as e:

        print("Could not read events JSON:", e)

        return None


# ============================================================
# 1. GET A LUCY TOKEN
# ============================================================
# Shared with the performance test, so one browser login covers
# both runs.

fresh_token = lucy_auth.get_lucy_auth_token(COMPANY_ID)

if not fresh_token:

    print("\nERROR: Could not obtain a Lucy auth token.")

    raise SystemExit(1)


# ============================================================
# 2. NOTE THE NEWEST EXISTING EVENT
# ============================================================
# The events feed contains every past test. Without a baseline
# we could read a previous run's result and report it as ours.

print("\n================================")
print("CHECKING EXISTING EVENTS")
print("================================")

existing_events = fetch_events()

if existing_events is None:

    print("\nERROR: could not read the events feed at")

    print(" ", test_config.RELEVANCY_BASE)

    print(
        "\nCheck that you are connected to the VPN and that the "
        "relevancy service is up."
    )

    raise SystemExit(1)

latest_id_before = max(
    (event.get("id", 0) for event in existing_events),
    default=0
)

print("Newest event id before this run:", latest_id_before)


# ============================================================
# 3. START RELEVANCY TEST
# ============================================================

print("\n================================")
print("STARTING RELEVANCY TEST")
print("================================")

relevancy_payload = {
    "companyId": COMPANY_ID,
    "totalQuestions": SAMPLE_QUESTIONS,
    "includeInternalTeam": INCLUDE_INTERNAL_TEAM,
    "relevancyPipeline": RELEVANCY_PIPELINE,
    "startDate": START_DATE,
    "endDate": END_DATE,
    "lucyEnvironment": LUCY_ENVIRONMENT,
    "lucyToken": fresh_token
}

try:

    relevancy_response = session.post(
        test_config.RELEVANCY_URL,
        json=relevancy_payload,
        headers=relevancy_headers,
        timeout=120
    )

except requests.RequestException as e:

    print("\nERROR starting relevancy test:")

    print(e)

    raise SystemExit(1)


print("\nStart Status Code:", relevancy_response.status_code)

print("\nStart Response:")

print(relevancy_response.text)


if relevancy_response.status_code not in (200, 201, 202):

    print("\nERROR: Relevancy test did not start.")

    raise SystemExit(1)


print("\n================================")
print("RELEVANCY TEST STARTED SUCCESSFULLY")
print("================================")

print("Company:", COMPANY_ID, "-", test_config.customer_name(COMPANY_ID))
print("Questions sampled:", SAMPLE_QUESTIONS)
print("Questions to test:", test_config.TARGET_QUESTIONS, "at most")
print("Pipeline:", RELEVANCY_PIPELINE)
print("Start Date:", START_DATE)
print("End Date:", END_DATE)


# ============================================================
# 4. WAIT FOR COMPLETION
# ============================================================

print("\n================================")
print("WAITING FOR RELEVANCY TEST")
print("================================")

POLL_SECONDS = 10


def _wait_minutes():
    """Minutes to wait before giving up, from the run or the config.

    --relevancy-timeout on run_all.py arrives as an environment
    variable and wins for this run; otherwise the shared default in
    test_config is used. Either way it is the ceiling on how long a
    stalled test can waste before this customer is abandoned.
    """

    override = os.environ.get("LUCY_RELEVANCY_TIMEOUT_MIN")

    if override:

        try:
            minutes = int(override)

            if minutes > 0:
                return minutes

        except ValueError:
            pass

    return test_config.RELEVANCY_TIMEOUT_MINUTES


MAX_WAIT_MINUTES = _wait_minutes()

MAX_ATTEMPTS = int((MAX_WAIT_MINUTES * 60) / POLL_SECONDS)

print(f"Polling every {POLL_SECONDS}s "
      f"for up to {MAX_WAIT_MINUTES} minutes.")

our_event = None

for attempt in range(MAX_ATTEMPTS):

    print(
        f"\nChecking test status... "
        f"Attempt {attempt + 1}/{MAX_ATTEMPTS}"
    )

    events = fetch_events()

    if events is None:

        print("Retrying in", POLL_SECONDS, "seconds...")

        time.sleep(POLL_SECONDS)

        continue

    # --------------------------------------------------------
    # Only events created after our baseline belong to this run
    # --------------------------------------------------------

    new_events = [
        event
        for event in events
        if event.get("companyId") == COMPANY_ID
        and event.get("id", 0) > latest_id_before
    ]

    if not new_events:

        print("Our test has not appeared in the feed yet.")

        time.sleep(POLL_SECONDS)

        continue

    # Oldest of the new events is the one we started
    current_event = min(new_events, key=lambda e: e.get("id", 0))

    test_id = current_event.get("id")

    status = current_event.get("status")

    print("Test ID:", test_id)

    print("Status:", status)

    print("Questions:", current_event.get("questions"))

    print("Relevancy:", current_event.get("relevancy"))

    # ========================================================
    # COMPLETED
    # ========================================================

    if status == "COMPLETED":

        our_event = current_event

        break

    # ========================================================
    # FAILED
    # ========================================================

    if status == "FAILED":

        print("\n================================")
        print("TEST FAILED!")
        print("================================")

        print("Test ID:", test_id)

        print("Details:", current_event.get("details"))

        raise SystemExit(1)

    # ========================================================
    # STILL RUNNING
    # ========================================================

    print("Test still running...")

    print("Waiting", POLL_SECONDS, "seconds...")

    time.sleep(POLL_SECONDS)


if our_event is None:

    print("\n================================")
    print("TIMEOUT")
    print("================================")

    print(
        "The relevancy test did not complete within "
        f"{MAX_WAIT_MINUTES} minutes, so this customer is being given "
        "up on rather than waiting any longer."
    )

    # A distinct code so the orchestrator knows this was a stall, not a
    # real FAILED result, and does not waste another full wait retrying
    raise SystemExit(test_config.RELEVANCY_TIMEOUT_EXIT_CODE)


# ============================================================
# 5. RESULT SUMMARY
# ============================================================

print("\n================================")
print("TEST COMPLETED!")
print("================================")

print("Test ID:", our_event.get("id"))

print("Questions:", our_event.get("questions"))

print("System Relevancy:", our_event.get("relevancy"))

print("Avg Response Time (ms):", our_event.get("avgResponseTimeMs"))

print("\nDetails:")

print(our_event.get("details"))


# ============================================================
# 6. EXPORT THE QUESTIONS THAT WERE TESTED
# ============================================================
# The result spreadsheet lists every question the relevancy test
# used. Saving them here lets the performance test run exactly
# the same questions.

print("\n================================")
print("EXPORTING QUESTION LIST")
print("================================")

questions_path, result_path = relevancy_results.export_questions_from_event(
    our_event,
    COMPANY_ID
)

if questions_path:

    print("\n================================")
    print("READY FOR THE PERFORMANCE TEST")
    print("================================")

    print("Question list:", questions_path)

    print("Detailed relevancy results:", result_path)

    print("\nNext step: run test_api.py")

else:

    print(
        "\nWARNING: the question list could not be exported, "
        "so the performance test cannot reuse these questions."
    )
