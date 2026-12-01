import math

import test_config


# ============================================================
# TERMINAL PROMPTS
# ============================================================
# What to test is asked for at the start of a run rather than
# edited into a file, so the same checkout can be pointed at any
# environment and any set of customers.
#
# Both answers can also be given as command line flags, which is
# what makes an unattended or repeated run possible.
#
# Only what is listed in test_config.py is accepted. A mistyped id
# would otherwise start a long run against a customer nobody meant
# to test, and report it under a number no one recognises. Adding
# a customer or an environment is a deliberate edit to that file.


def ask(question, default=None):
    """Read one answer, falling back to a default on empty input."""

    suffix = f" [{default}]" if default else ""

    try:
        answer = input(f"{question}{suffix}: ").strip()

    except EOFError:

        # Nothing on stdin, which means this is not an interactive
        # terminal. Better to stop than to guess.
        print("\nERROR: no input available. Use the command line flags")

        print("       --env and --customers instead.")

        raise SystemExit(2)

    return answer or (default or "")


# ------------------------------------------------------------
# 1. Environment
# ------------------------------------------------------------

def choose_environment():
    """Ask which environment to test.

    Returns (name, base_url). The name is what the relevancy
    service is told, the URL is where the login and the Lucy API
    calls go.
    """

    known = list(test_config.ENVIRONMENTS.items())

    print("\n" + "=" * 60)
    print("ENVIRONMENT TO RUN THE TEST")
    print("=" * 60)

    for number, (name, url) in enumerate(known, start=1):

        print(f"  {number}. {name:<8} {url}")

    print("\nOnly these can be tested. To add one, edit ENVIRONMENTS")
    print("in test_config.py.")

    while True:

        answer = ask("\nChoose an environment", default="1")

        # Accept the number, or the name typed out
        if answer.isdigit():

            index = int(answer)

            if 1 <= index <= len(known):
                return known[index - 1]

        else:

            match = test_config.ENVIRONMENTS.get(answer.lower())

            if match:
                return answer.lower(), match

        print(
            "That is not one of the choices. Enter 1 to",
            f"{len(known)}, or one of:",
            ", ".join(test_config.ENVIRONMENTS)
        )


# ------------------------------------------------------------
# 2. Customers
# ------------------------------------------------------------

def parse_customer_ids(text):
    """Read customer ids from text such as [220, 841] or 220 841.

    Returns (ids, bad_entries) with duplicates removed and the
    order typed in preserved.
    """

    cleaned = (
        str(text)
        .replace("[", " ")
        .replace("]", " ")
        .replace("(", " ")
        .replace(")", " ")
        .replace(",", " ")
        .replace('"', " ")
        .replace("'", " ")
    )

    ids = []

    bad = []

    for part in cleaned.split():

        try:
            value = int(part)

        except ValueError:

            bad.append(part)

            continue

        if value not in ids:
            ids.append(value)

    return ids, bad


def unlisted_customer_ids(ids):
    """The ids that are not customers in test_config.py."""

    return [
        company_id
        for company_id in ids
        if company_id not in test_config.CUSTOMER_NAMES
    ]


def known_customer_ids():
    """The ids that can be tested, as text for a message."""

    return ", ".join(
        str(company_id)
        for company_id in sorted(test_config.CUSTOMER_NAMES)
    )


# The word that means every customer, at the prompt or after
# --customers, so the whole book can be run without listing ids
ALL_CHOICE = "all"


def all_customers():
    """Every listed customer, in id order."""

    return [
        {"id": company_id, "name": test_config.customer_name(company_id)}
        for company_id in sorted(test_config.CUSTOMER_NAMES)
    ]


def print_customer_table(columns=2):
    """List the customers in columns.

    One per line grew past a screen once the list reached two dozen,
    and a list taller than the window makes the terminal repaint as
    it scrolls, which is what looked like duplicated rows. Columns
    keep the whole list on one screen, so it is printed once and
    stays put.
    """

    entries = sorted(test_config.CUSTOMER_NAMES.items())

    # Wide enough for the longest name, so the columns line up
    name_width = max(
        (len(name) for _, name in entries),
        default=0
    )

    rows = math.ceil(len(entries) / columns)

    for row in range(rows):

        cells = []

        for column in range(columns):

            index = row + column * rows

            if index >= len(entries):
                continue

            company_id, name = entries[index]

            cells.append(f"{company_id:>4}  {name:<{name_width}}")

        print("  " + "   ".join(cells).rstrip())


def choose_customers():
    """Ask which customers to test. Returns a list of dicts."""

    print("\n" + "=" * 60)
    print("CUSTOMER IDS TO TEST")
    print("=" * 60)

    print(
        f"Enter customer ids, e.g. [220, 841], "
        f"or '{ALL_CHOICE}' for every customer."
    )

    print("\nThe customers that can be tested:")

    print_customer_table()

    print("\nNo other id is accepted. To add a customer, edit")
    print("CUSTOMER_NAMES in test_config.py.")

    while True:

        answer = ask(f"\nCustomer ids (or '{ALL_CHOICE}')")

        if answer.strip().lower() == ALL_CHOICE:
            return all_customers()

        ids, bad = parse_customer_ids(answer)

        if bad:

            print("Not a customer id:", ", ".join(bad))

            continue

        if not ids:

            print(
                f"At least one customer id is needed, "
                f"or '{ALL_CHOICE}' for every customer."
            )

            continue

        unlisted = unlisted_customer_ids(ids)

        if unlisted:

            print(
                "Not a customer in test_config.py:",
                ", ".join(str(company_id) for company_id in unlisted)
            )

            print("Choose from:", known_customer_ids())

            continue

        return [
            {"id": company_id, "name": test_config.customer_name(company_id)}
            for company_id in ids
        ]


def confirm_customers(customers):
    """Show what the ids resolved to before a long run starts."""

    print("\nTesting:")

    for customer in customers:

        print(f"  {customer['id']:>6}  {customer['name']}")
