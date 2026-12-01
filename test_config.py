import os
import sys


# ============================================================
# SHARED CONFIGURATION
# ============================================================
# Both the relevancy test and the performance test read from
# here, so they always run against the same customer and the
# same question list.
#
# The environment and the customers to test are answered at the
# prompt in run_all.py and arrive here as environment variables.
# Everything else is a setting.


# ------------------------------------------------------------
# Environments
# ------------------------------------------------------------
# run_all.py asks which environment to test and passes the answer
# down to every stage. The name is what the relevancy service is
# told in lucyEnvironment, and the URL is where the login and the
# Lucy API calls go.
#
# Add an environment here to have it offered at the prompt. Any
# environment not listed can still be used by typing its name and
# base URL when asked.

ENVIRONMENTS = {
    "prod": "https://ask.lucy.ai",
    "qa": "https://qa.lucy.ai",
    "staging": "https://staging.lucy.ai",
}

DEFAULT_ENVIRONMENT = "prod"

LUCY_ENVIRONMENT = os.environ.get(
    "LUCY_ENVIRONMENT",
    DEFAULT_ENVIRONMENT
).lower()

# Nothing outside the table runs. The environment decides which
# index is measured, so a typo would quietly test somewhere other
# than the release being checked.
if LUCY_ENVIRONMENT not in ENVIRONMENTS:

    print(f"\nERROR: '{LUCY_ENVIRONMENT}' is not a known environment.")

    print("\nThese can be tested:", ", ".join(ENVIRONMENTS))

    print("\nTo add one, edit ENVIRONMENTS in test_config.py.")

    raise SystemExit(2)

# The URL always comes from the table, so the name in the report
# and the host actually called cannot drift apart
LUCY_BASE = ENVIRONMENTS[LUCY_ENVIRONMENT].rstrip("/")


# ------------------------------------------------------------
# Customer names
# ------------------------------------------------------------
# Which customers to test is answered at the prompt, never here.
# This is only a lookup so the reports can say "Kraft Heinz"
# rather than 880. An id that is not listed still runs, it just
# reports under its number.

# CUSTOMER_NAMES = {
    # 1394: "Maryville University",
    # 1413: "Mason-McDuffie",
    # 1414: "DNAnexus",
    # 1434: "Cornerstone",
    # 1139: "Johnsonville",
    # 1428: "Ancestry.com",
    # 313: "Church and Dwight",
    # 1389: "Atlantic Bay Mortgage Group",
    # 1393: "PRMG",
    # 1411: "Stockton Mortgage",
    # 1400: "BankSouth",
    # 1420: "YMCA in Central Maryland",  
    # 1440: "Capacity Platform Support",
#   }


CUSTOMER_NAMES = {
    # 880: "Kraft Heinz",
    # 841: "84.51",
    # 1404: "West Community Credit Union",
    # 1431: "Resideo",
    # 1396: "Kerry",
    # 1423: "VIP",
    # 1368: "American Express",
    # 1424: "Honolulu Board of Water Supply",
    1379: "Capacity",
    1439: "DSW",
    220: "Dev_Test",
    # 1382: "Revolution",
 }


def customer_name(company_id):

    return CUSTOMER_NAMES.get(int(company_id), f"Customer {company_id}")


# ------------------------------------------------------------
# Customer under test
# ------------------------------------------------------------
# run_all.py sets LUCY_COMPANY_ID for each stage it launches, so
# every script in one pass works on the same customer. There is
# deliberately no default: a test should never quietly run
# against a customer nobody asked for.

_company_id = os.environ.get("LUCY_COMPANY_ID")

COMPANY_ID = int(_company_id) if _company_id else None


def require_company_id():
    """The customer for this run, or a clear stop if none was given."""

    if COMPANY_ID is None:

        print("\nERROR: no customer id was given.")

        print(
            "\nRun 'python run_all.py' and answer the prompts, or set "
            "the customer for a single script:"
        )

        print("\n  $env:LUCY_COMPANY_ID = 841")

        print("  python " + os.path.basename(sys.argv[0]))

        raise SystemExit(2)

    # Only a listed customer runs, however the id arrived. A test
    # is long, and one against an id nobody meant to enter wastes
    # it and reports under a number no one recognises.
    if COMPANY_ID not in CUSTOMER_NAMES:

        print(f"\nERROR: {COMPANY_ID} is not a customer in test_config.py.")

        print("\nThese can be tested:")

        for company_id, name in sorted(CUSTOMER_NAMES.items()):

            print(f"  {company_id:>6}  {name}")

        print("\nTo add a customer, edit CUSTOMER_NAMES above.")

        raise SystemExit(2)

    return COMPANY_ID


# ------------------------------------------------------------
# Relevancy test settings
# ------------------------------------------------------------
# More questions are sampled than are needed, because the sample
# comes from real usage logs and some of it is partial keystrokes
# and file names. Whatever survives the filter is capped at
# TARGET_QUESTIONS. When a customer's history is too thin to
# reach the target, the test runs with what there is and the
# report says so.

SAMPLE_QUESTIONS = 120

TARGET_QUESTIONS = 100

# How long to wait for a customer's relevancy test before giving up
# and moving on to the next customer. The test runs on the service's
# side; if it stalls in a RUNNING state and never returns a result,
# this is the ceiling on the wasted wait. Lower it to fail faster,
# raise it if genuine tests are being cut off. A single run can
# override this with --relevancy-timeout on run_all.py.
RELEVANCY_TIMEOUT_MINUTES = 60

# relevancy_test.py exits with this code when it gives up waiting, so
# the orchestrator can tell a stall (not worth retrying, it just
# wastes another full wait) from a real FAILED result (a cheap, often
# transient failure that is worth one more go).
RELEVANCY_TIMEOUT_EXIT_CODE = 3

INCLUDE_INTERNAL_TEAM = False

RELEVANCY_PIPELINE = "QNA"

START_DATE = "2025-08-01"

END_DATE = "2026-10-05"


# ------------------------------------------------------------
# Response time goals
# ------------------------------------------------------------
# Printed in the header of the summary table, and anything over
# them is marked. Nothing fails a release on them yet, they are
# there to say what good looks like.

GOAL_AVG_RESPONSE_SECONDS = 2.0

GOAL_MAX_RESPONSE_SECONDS = 6.0


# ------------------------------------------------------------
# Endpoints
# ------------------------------------------------------------
# The Lucy endpoints follow whichever environment was chosen.
# The relevancy service is a single test service that reaches
# into the environment it is told about, so it does not move.

QNA_START_URL = f"{LUCY_BASE}/api/qna/start"

QNA_ANSWERS_URL = f"{LUCY_BASE}/api/qna/answers"

RELEVANCY_BASE = "https://blueskyqa.lucy.ai"

RELEVANCY_URL = f"{RELEVANCY_BASE}/test/relevancy"

RELEVANCY_EVENTS_URL = f"{RELEVANCY_BASE}/test/relevancy/events"

RELEVANCY_RESULTS_URL = f"{RELEVANCY_BASE}/test/relevancy/results"


# ------------------------------------------------------------
# Relevancy service credentials
# ------------------------------------------------------------
# The credential is read from the RELEVANCY_BASIC_AUTH environment
# variable and is deliberately NOT stored in source control. Set it
# before running, e.g. in PowerShell:
#   $env:RELEVANCY_BASIC_AUTH = 'Basic <credential>'

RELEVANCY_BASIC_AUTH = os.environ.get("RELEVANCY_BASIC_AUTH", "")


def relevancy_headers():
    if not RELEVANCY_BASIC_AUTH:

        print(
            "\nERROR: RELEVANCY_BASIC_AUTH is not set.\n"
            "Set it before running, e.g. in PowerShell:\n"
            "  $env:RELEVANCY_BASIC_AUTH = 'Basic <credential>'"
        )

        raise SystemExit(2)

    return {
        "Content-Type": "application/json",
        "Authorization": RELEVANCY_BASIC_AUTH
    }


# ------------------------------------------------------------
# Lucy user used to open the QnA session
# ------------------------------------------------------------

LUCY_USER = "veeraj.shetty@capacity.com"

LUCY_CONNECTION = "lucy-sso-bridge"


# ------------------------------------------------------------
# File locations
# ------------------------------------------------------------

QUESTIONS_DIR = "questions"

RESULTS_DIR = "results"


def questions_file(company_id=None):
    """Question list shared by the relevancy and performance tests."""

    company_id = company_id or require_company_id()

    return os.path.join(
        QUESTIONS_DIR,
        f"customer_{company_id}_questions.csv"
    )


def raw_results_file(company_id=None):
    """Per-answer output of the performance test."""

    company_id = company_id or require_company_id()

    return f"customer_{company_id}_raw_results.csv"
