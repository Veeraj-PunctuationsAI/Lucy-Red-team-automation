import re


# ============================================================
# QUESTION FILTERING
# ============================================================
# The relevancy service samples questions from real usage logs,
# which include partial keystrokes, file names and concatenated
# text. The test methodology calls for:
#
#   "100 deduped, >2 word natural language questions per client"
#
# These rules implement that. Every rejection is reported with a
# reason so nothing disappears silently.


MIN_WORDS = 3

# Trailing extensions such as .aspx, .pdf, .xlsx
FILE_EXTENSION = re.compile(r"\.[a-z0-9]{2,5}$", re.IGNORECASE)


def normalize(text):
    """Collapse whitespace so comparisons are reliable."""

    return re.sub(r"\s+", " ", str(text)).strip()


def dedupe_key(text):
    """Key used to spot the same question written slightly differently."""

    lowered = normalize(text).lower()

    return re.sub(r"[^a-z0-9 ]", "", lowered)


def word_count(text):
    return len(normalize(text).split())


def looks_like_filename(text):
    return bool(FILE_EXTENSION.search(normalize(text)))


def has_embedded_question(text):
    """True when text continues after a question mark.

    Catches rows such as
    "...VS Code?Who manages creation of social media assets?"
    which are two questions stuck together.
    """

    cleaned = normalize(text)

    position = cleaned.find("?")

    if position == -1:
        return False

    remainder = cleaned[position + 1:].strip()

    return len(remainder) > 0


def filter_questions(questions, min_words=MIN_WORDS):
    """Apply the methodology rules.

    Returns (kept, rejected) where rejected is a list of
    (question, reason) pairs. Original order is preserved.
    """

    cleaned = [normalize(q) for q in questions]

    cleaned = [q for q in cleaned if q]

    # Longest first so shorter typing fragments are seen as prefixes
    by_length = sorted(cleaned, key=len, reverse=True)

    kept = []
    kept_keys = set()
    rejected = []

    for question in by_length:

        if word_count(question) < min_words:

            rejected.append(
                (question, f"fewer than {min_words} words")
            )

            continue

        if looks_like_filename(question):

            rejected.append((question, "looks like a file name"))

            continue

        if has_embedded_question(question):

            rejected.append(
                (question, "two questions concatenated")
            )

            continue

        key = dedupe_key(question)

        if key in kept_keys:

            rejected.append((question, "duplicate"))

            continue

        # A question that is the start of one we already kept is
        # almost always a partial keystroke capture
        lowered = question.lower()

        prefix_of = next(
            (
                existing
                for existing in kept
                if existing.lower().startswith(lowered)
                and existing.lower() != lowered
            ),
            None
        )

        if prefix_of:

            rejected.append(
                (question, f"partial text of: {prefix_of[:60]}")
            )

            continue

        kept.append(question)

        kept_keys.add(key)

    # Restore the order the questions arrived in
    original_order = {q: i for i, q in enumerate(cleaned)}

    kept.sort(key=lambda q: original_order.get(q, 0))

    return kept, rejected


def print_filter_report(kept, rejected, target=None):
    """Show what survived and what did not."""

    print("\n===================================")
    print("QUESTION FILTER REPORT")
    print("===================================")

    print("Kept:", len(kept))

    print("Rejected:", len(rejected))

    if rejected:

        print("\nRejected questions:")

        for question, reason in rejected:

            preview = question[:70]

            print(f"  - [{reason}] {preview}")

    if target and len(kept) < target:

        print(
            f"\nWARNING: only {len(kept)} valid questions, "
            f"target is {target}."
        )

        print(
            "Raise SAMPLE_QUESTIONS in test_config.py or widen the "
            "date range so more questions are sampled. A customer "
            "with little history may not be able to reach the target."
        )
