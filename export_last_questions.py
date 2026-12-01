import sys

import requests

import relevancy_results
import test_config

sys.stdout.reconfigure(encoding="utf-8", errors="replace")


# ============================================================
# PURPOSE
# ============================================================
# Export the question list from the most recent COMPLETED
# relevancy test for this customer, without starting a new one.
#
# Useful when a relevancy test has already run and you just want
# the performance test to use the same questions.


company_id = test_config.require_company_id()

print("Customer:", company_id, "-", test_config.customer_name(company_id))

print("Environment:", test_config.LUCY_ENVIRONMENT)


# ============================================================
# 1. READ THE EVENTS FEED
# ============================================================

try:

    response = requests.get(
        test_config.RELEVANCY_EVENTS_URL,
        headers=test_config.relevancy_headers(),
        params={"limit": 50},
        timeout=60
    )

except requests.RequestException as e:

    print("\nERROR: could not reach the relevancy service at")

    print(" ", test_config.RELEVANCY_BASE)

    print("\nCheck that you are connected to the VPN and that the")

    print("service is up. Details:", type(e).__name__)

    raise SystemExit(1)

print("Events Status Code:", response.status_code)

if response.status_code != 200:

    print(response.text[:500])

    raise SystemExit(1)

events = response.json()


# ============================================================
# 2. FIND THE NEWEST COMPLETED TEST FOR THIS CUSTOMER
# ============================================================

completed = [
    event
    for event in events
    if event.get("companyId") == company_id
    and event.get("status") == "COMPLETED"
    and event.get("objectStorageUrl")
]

if not completed:

    print(
        "\nNo completed relevancy test with a result file found "
        "for customer", company_id
    )

    raise SystemExit(1)

newest = max(completed, key=lambda e: e.get("id", 0))

print("\n===================================")
print("USING RELEVANCY TEST")
print("===================================")

print("Test ID:", newest.get("id"))
print("Created:", newest.get("createdDate"))
print("Questions:", newest.get("questions"))
print("Relevancy:", newest.get("relevancy"))
print("Avg Response Time (ms):", newest.get("avgResponseTimeMs"))


# ============================================================
# 3. EXPORT THE QUESTION LIST
# ============================================================

questions_path, result_path = relevancy_results.export_questions_from_event(
    newest,
    company_id
)

if not questions_path:

    print("\nERROR: could not export the question list.")

    raise SystemExit(1)

print("\n===================================")
print("READY FOR THE PERFORMANCE TEST")
print("===================================")

print("Question list:", questions_path)
print("Relevancy results:", result_path)
print("\nNext step: run test_api.py")
