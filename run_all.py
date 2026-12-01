import glob
import os
import subprocess
import sys
import time

import prompts
import test_config

COMBINED_REPORT = os.path.join(test_config.RESULTS_DIR, "final_report.csv")

# Child processes write straight to the console, so the banners printed
# here have to be unbuffered or they arrive out of order when the
# output is piped to a file
sys.stdout.reconfigure(line_buffering=True)


# ============================================================
# SINGLE ENTRY POINT
# ============================================================
# Asks which environment and which customers to test, then runs
# the whole thing for each of them in the required order:
#
#   1. Relevancy test        (scores answers, exports questions)
#   2. Performance test      (times those same questions)
#   3. Combined report       (relevancy + performance tables)
#
# Each stage is still a standalone script, so any of them can be
# run on its own when debugging. The answers reach them through
# LUCY_ENVIRONMENT and LUCY_COMPANY_ID, which test_config reads
# and checks against the lists it holds.
#
# Usage:
#   python run_all.py                    ask for environment and
#                                        customers
#   python run_all.py --env prod --customers 220,841
#                                        answer both up front, so the
#                                        run needs no one at the keyboard
#   python run_all.py --env prod --customers all
#                                        every customer in test_config.py
#   python run_all.py --retries 2        retry a FAILED relevancy test
#                                        up to twice (a stall is never
#                                        retried, see below)
#   python run_all.py --relevancy-timeout 30
#                                        give up on a customer's
#                                        relevancy test after 30 minutes
#                                        instead of the default
#   python run_all.py --reuse-questions  skip the relevancy test and
#                                        reuse the last completed one
#   python run_all.py --skip-relevancy   performance only, using the
#                                        question list already on disk
#
# Customers are run one at a time, start to finish, because the
# relevancy service processes one test at a time on its side. Starting
# every customer at once only fills its queue, gives no speed-up, and
# makes the customers waiting in that queue time out, so one-by-one is
# the reliable way to run this.
#
# Not waiting on a broken customer:
#   A relevancy test that comes back FAILED stops at once and is
#   retried (cheap, the failure is usually transient). A test that
#   stalls, kept RUNNING by the service and never returned, is given
#   up on after --relevancy-timeout minutes and is NOT retried, since
#   a retry would only waste the same wait again. Either way the run
#   moves straight on to the next customer.


REUSE_FLAG = "--reuse-questions"

SKIP_FLAG = "--skip-relevancy"

CUSTOMERS_FLAG = "--customers"

ENV_FLAG = "--env"

RETRIES_FLAG = "--retries"

RELEVANCY_TIMEOUT_FLAG = "--relevancy-timeout"

reuse_questions = REUSE_FLAG in sys.argv

skip_relevancy = SKIP_FLAG in sys.argv

# One extra go at a relevancy test that fails or stalls. A stall is
# the common case: the service keeps a test RUNNING and never returns
# it, and a second attempt usually completes. Nothing else is retried,
# because a failed performance test or report points at something a
# retry will not fix.
DEFAULT_RELEVANCY_RETRIES = 1


def flag_value(flag):
    """The value given after a flag, or None when it was not used."""

    if flag not in sys.argv:
        return None

    position = sys.argv.index(flag)

    if position + 1 >= len(sys.argv):

        print(f"ERROR: {flag} needs a value")

        raise SystemExit(2)

    return sys.argv[position + 1]


def chosen_retries():
    """How many times to retry a relevancy test, from the flag."""

    given = flag_value(RETRIES_FLAG)

    if given is None:
        return DEFAULT_RELEVANCY_RETRIES

    if not given.isdigit():

        print(f"ERROR: {RETRIES_FLAG} needs a whole number, e.g. {RETRIES_FLAG} 2")

        raise SystemExit(2)

    return int(given)


def chosen_relevancy_timeout():
    """Minutes to wait for a relevancy test, from the flag or None."""

    given = flag_value(RELEVANCY_TIMEOUT_FLAG)

    if given is None:
        return None

    if not given.isdigit() or int(given) <= 0:

        print(
            f"ERROR: {RELEVANCY_TIMEOUT_FLAG} needs a whole number of "
            f"minutes, e.g. {RELEVANCY_TIMEOUT_FLAG} 30"
        )

        raise SystemExit(2)

    return int(given)


def chosen_environment():
    """The environment to test, from the flag or from the prompt."""

    given = flag_value(ENV_FLAG)

    if given is None:
        return prompts.choose_environment()

    url = test_config.ENVIRONMENTS.get(given.lower())

    if not url:

        print(f"ERROR: unknown environment '{given}'.")

        print(
            "       Known:",
            ", ".join(test_config.ENVIRONMENTS) or "none"
        )

        print(
            "       Only these can be tested. To add one, edit "
            "ENVIRONMENTS in test_config.py."
        )

        raise SystemExit(2)

    return given.lower(), url


def chosen_customers():
    """The customers to test, from the flag or from the prompt."""

    given = flag_value(CUSTOMERS_FLAG)

    if given is None:
        return prompts.choose_customers()

    if given.strip().lower() == prompts.ALL_CHOICE:
        return prompts.all_customers()

    ids, bad = prompts.parse_customer_ids(given)

    if bad:

        print("ERROR: not a customer id:", ", ".join(bad))

        raise SystemExit(2)

    if not ids:

        print(f"ERROR: {CUSTOMERS_FLAG} needs at least one id")

        raise SystemExit(2)

    unlisted = prompts.unlisted_customer_ids(ids)

    if unlisted:

        print(
            "ERROR: not a customer in test_config.py:",
            ", ".join(str(company_id) for company_id in unlisted)
        )

        print("       Can be tested:", prompts.known_customer_ids())

        print(
            "       To add a customer, edit CUSTOMER_NAMES in "
            "test_config.py."
        )

        raise SystemExit(2)

    return [
        {"id": company_id, "name": test_config.customer_name(company_id)}
        for company_id in ids
    ]


STAGES = []

if skip_relevancy:

    # Use whatever question list is already on disk. Handy when the
    # relevancy service is unreachable but performance is still wanted.
    pass

elif reuse_questions:

    STAGES.append((
        "Reuse questions from last relevancy test",
        "export_last_questions.py"
    ))

else:

    STAGES.append(("Relevancy test", "relevancy_test.py"))


STAGES += [
    ("Performance test", "test_api.py"),
    ("Combined report", "final_report.py"),
]


# The one stage that is retried; see relevancy_retries below.
RELEVANCY_SCRIPT = "relevancy_test.py"

# How many extra goes a FAILED relevancy test gets. A stall (timeout)
# is never retried; see run_stage's stop_codes.
relevancy_retries = chosen_retries()

# Minutes to wait for a relevancy test before giving up, for this run
# only. None means use the default in test_config.
relevancy_timeout = chosen_relevancy_timeout()


def delete_file(path):
    """Delete one output file, reporting what happened."""

    if not os.path.exists(path):
        return False

    try:

        os.remove(path)

        print("  removed:", path)

        return True

    except OSError as e:

        print(
            "  COULD NOT REMOVE:", path,
            "-", e.strerror,
            "(is it open in Excel?)"
        )

        return False


def reset_outputs(keep_questions):
    """Delete every output from previous runs before this one starts.

    Everything goes, not just the customers being tested now. A report
    left holding four customers when only one was tested would be read
    as the result of this run, so the whole set is cleared and rebuilt
    from what this run actually measures.

    With keep_questions the question lists and relevancy results
    survive, because that mode deliberately reuses them and only the
    performance side is re-measured.
    """

    print("\n" + "-" * 60)
    print("CLEARING PREVIOUS RESULTS")
    print("-" * 60)

    # The combined report goes first. If it cannot be removed there is
    # no point running: the old customers would still be in it.
    if os.path.exists(COMBINED_REPORT) and not delete_file(COMBINED_REPORT):

        print(
            "\nThe combined report could not be deleted, so results "
            "from previous runs would still appear in it."
        )

        print("Close it and run again.")

        raise SystemExit(1)

    patterns = [
        "customer_*_raw_results.csv",
        os.path.join(test_config.RESULTS_DIR, "*.html"),
        os.path.join(test_config.RESULTS_DIR, "*.pdf"),
        # Per-customer logs from a parallel run
        os.path.join(test_config.RESULTS_DIR, "customer_*_run.log"),
    ]

    if not keep_questions:

        patterns += [
            os.path.join(
                test_config.QUESTIONS_DIR,
                "customer_*_questions.csv"
            ),
            os.path.join(
                test_config.RESULTS_DIR,
                "customer_*_relevancy_summary.csv"
            ),
            os.path.join(
                test_config.RESULTS_DIR,
                "customer_*_relevancy_meta.json"
            ),
            # Downloaded from the relevancy service, and downloaded
            # again by the next run that needs them
            os.path.join(
                test_config.RESULTS_DIR,
                "*relevancyTestingResult.xlsx"
            ),
        ]

    else:

        print(
            "  keeping the existing question lists and relevancy results"
        )

    removed = 0

    for pattern in patterns:

        for path in sorted(glob.glob(pattern)):

            removed += delete_file(path)

    if not removed:
        print("  nothing to remove, starting clean")

    else:
        print(f"  {removed} file(s) removed")


def stage_environment(company_id=None):
    """Environment for a child process.

    The answers to the prompts travel this way, so every stage of a
    pass works on the same environment and the same customer.
    """

    # Only the name is passed. The URL comes from the table in
    # test_config, so a stage cannot end up calling one host while
    # reporting another.
    env = dict(
        os.environ,
        LUCY_ENVIRONMENT=environment_name
    )

    if company_id is not None:
        env["LUCY_COMPANY_ID"] = str(company_id)

    # The relevancy test reads this to shorten its wait for this run;
    # harmless for the other stages, which ignore it.
    if relevancy_timeout is not None:
        env["LUCY_RELEVANCY_TIMEOUT_MIN"] = str(relevancy_timeout)

    return env


def make_outcome(customer, ok, failed_stage, elapsed):
    """The per-customer result the summary is built from."""

    return {
        "customer": customer,
        "ok": ok,
        "failed_stage": failed_stage,
        "elapsed": elapsed
    }


def run_stage(number, total, title, script, company_id,
              retries=0, stop_codes=()):
    """Run one stage for one customer. Returns (ok, seconds).

    With retries the stage is attempted again when it exits non-zero,
    which is how a FAILED relevancy test is given another go without
    losing the rest of the customer.

    An exit code in stop_codes means "do not retry this": it is used
    for a relevancy test that gave up waiting (a stall), where a retry
    would only waste the same long wait a second time.
    """

    print("\n" + "#" * 60)
    print(f"# STAGE {number}/{total}: {title}")
    print(f"# {script}")
    print("#" * 60)

    env = stage_environment(company_id)

    started = time.time()

    attempts = retries + 1

    for attempt in range(1, attempts + 1):

        if attempt > 1:
            print(f"\n[retry {attempt - 1} of {retries}] {title}")

        # Output is not captured so progress is visible while it runs
        result = subprocess.run([sys.executable, script], env=env)

        if result.returncode == 0:

            elapsed = time.time() - started

            print(f"\n[STAGE {number} OK] {title} ({elapsed:.1f}s)")

            return True, elapsed

        if result.returncode in stop_codes:

            elapsed = time.time() - started

            print(
                f"\n[STAGE {number} GAVE UP] {title} timed out, "
                f"moving on without retrying ({elapsed:.1f}s)"
            )

            return False, elapsed

        print(
            f"\n[attempt {attempt} of {attempts} FAILED] {title} "
            f"(exit code {result.returncode})"
        )

    elapsed = time.time() - started

    print(
        f"\n[STAGE {number} FAILED] {title} "
        f"after {attempts} attempt(s) ({elapsed:.1f}s)"
    )

    return False, elapsed


def run_customer(customer):
    """Run every stage for one customer. Returns a result summary."""

    company_id = customer["id"]

    print("\n\n" + "=" * 60)
    print(f"CUSTOMER {company_id}: {customer['name']}")
    print("=" * 60)

    started = time.time()

    for index, (title, script) in enumerate(STAGES, start=1):

        # Only the relevancy test is retried, and only when it FAILED,
        # not when it stalled: a stall exits with the timeout code, so
        # it is listed as a stop code and skipped straight past.
        if script == RELEVANCY_SCRIPT:
            retries = relevancy_retries
            stop_codes = (test_config.RELEVANCY_TIMEOUT_EXIT_CODE,)

        else:
            retries = 0
            stop_codes = ()

        ok, _ = run_stage(
            index,
            len(STAGES),
            title,
            script,
            company_id,
            retries=retries,
            stop_codes=stop_codes
        )

        if not ok:

            print(
                f"\n'{title}' failed for {customer['name']}, "
                "so the rest of this customer was skipped."
            )

            return make_outcome(
                customer, False, title, time.time() - started
            )

    return make_outcome(customer, True, None, time.time() - started)


def build_shareable_report():
    """One HTML page covering every customer that finished.

    Runs after the loop rather than per customer, because it covers
    the whole run.
    """

    print("\n\n" + "#" * 60)
    print("# SHAREABLE HTML REPORT")
    print("# html_report.py")
    print("#" * 60)

    result = subprocess.run(
        [sys.executable, "html_report.py"],
        env=stage_environment()
    )

    if result.returncode != 0:

        print(
            "\nThe HTML report could not be built. The per-customer "
            "tables above and the CSV are unaffected."
        )

        return False

    return True


# ============================================================
# MAIN
# ============================================================

print("\n" + "=" * 60)
print("LUCY INDEX TEST: PERFORMANCE + RELEVANCE")
print("=" * 60)

environment_name, environment_url = chosen_environment()

customers = chosen_customers()

print("\n" + "=" * 60)
print("THIS RUN")
print("=" * 60)

print("Environment:", environment_name)

print("Lucy URL:   ", environment_url)

prompts.confirm_customers(customers)

print("\nQuestions sampled per customer:", test_config.SAMPLE_QUESTIONS)
print("Questions tested per customer:  up to", test_config.TARGET_QUESTIONS)
print("Date range:", test_config.START_DATE, "to", test_config.END_DATE)

timeout_minutes = (
    relevancy_timeout
    if relevancy_timeout is not None
    else test_config.RELEVANCY_TIMEOUT_MINUTES
)

print(
    "\nRelevancy wait per customer: up to",
    timeout_minutes,
    "minutes, then it gives up and moves on."
)

if relevancy_retries:
    print(
        "Relevancy retries:",
        relevancy_retries,
        "(only a FAILED test is retried; a stall is not, to avoid "
        "waiting twice)"
    )

print("Customers are run one at a time, start to finish.")

if skip_relevancy:

    print(
        "\nSkipping the relevancy test. Using the question list "
        "already on disk for each customer."
    )

elif reuse_questions:

    print(
        "\nReusing each customer's question list from their most "
        "recent completed relevancy test."
    )

else:

    print(
        "\nA browser window will open for the Lucy login. The token "
        "is detected automatically, and it is reused for every "
        "customer in this run, so one login covers all of them."
    )

reset_outputs(keep_questions=skip_relevancy)

overall_start = time.time()

# One customer failing does not stop the others: a whole release
# should not go unmeasured because one index was unavailable.
outcomes = [run_customer(customer) for customer in customers]


succeeded = [o for o in outcomes if o["ok"]]

failed = [o for o in outcomes if not o["ok"]]

report_built = build_shareable_report() if succeeded else False


# ============================================================
# SUMMARY
# ============================================================

total_elapsed = time.time() - overall_start

print("\n\n" + "=" * 60)
print("TEST RUN COMPLETE")
print("=" * 60)

print("Environment:", environment_name, "-", environment_url)

print()

for outcome in outcomes:

    customer = outcome["customer"]

    status = "OK  " if outcome["ok"] else "FAIL"

    line = (
        f"  {status}  {customer['id']:>6}  "
        f"{customer['name']:<20} ({outcome['elapsed']:.1f}s)"
    )

    if not outcome["ok"]:
        line += f"  <- {outcome['failed_stage']}"

    print(line)

print(
    f"\n{len(succeeded)} of {len(outcomes)} customers completed "
    f"in {total_elapsed / 60:.1f} minutes."
)

print("\nOutput files")

if report_built:

    shareable = [
        ("Full report", "lucy_index_test_report.html"),
        ("Summary table", "lucy_index_test_summary.html"),
        ("Full report, PDF", "lucy_index_test_report.pdf"),
    ]

    for label, name in shareable:

        path = os.path.join(test_config.RESULTS_DIR, name)

        if os.path.exists(path):
            print(f"  {label + ':':<19}{os.path.abspath(path)}")

print(
    f"  Questions:         {test_config.QUESTIONS_DIR}/"
    "customer_<id>_questions.csv"
)

print("  Raw performance:   customer_<id>_raw_results.csv")

print(
    f"  Relevancy summary: {test_config.RESULTS_DIR}/"
    "customer_<id>_relevancy_summary.csv"
)

print(
    f"  One row per customer: {test_config.RESULTS_DIR}/final_report.csv"
)

if failed:
    raise SystemExit(1)
