from playwright.sync_api import sync_playwright

import test_config


# ============================================================
# CAPTURE AN AUTH0 ID TOKEN
# ============================================================
# A real browser is opened so the Lucy login can be completed by
# hand. The Auth0 token response is intercepted on the way past,
# and the id_token is what /api/qna/start expects as a Bearer.
#
# The page opened is whichever environment the run is testing,
# so the token belongs to that environment.
#
# A fresh browser is launched every time on purpose: an already
# logged in session does not re-request /oauth/token, so no token
# would be seen.


WAIT_SECONDS = 300


def get_lucy_id_token_details(wait_seconds=WAIT_SECONDS, login_url=None):
    """Capture a login and return {"id_token", "expires_in"}, or None.

    The lifetime is returned alongside the token so the caller can
    cache it and reuse it for other companies instead of asking for
    another login.
    """

    captured_token = None

    expires_in = None

    with sync_playwright() as p:

        browser = p.chromium.launch(
            headless=False
        )

        page = browser.new_page()

        def handle_response(response):

            nonlocal captured_token, expires_in

            if "oauth/token" not in response.url:
                return

            try:

                response.finished()

                data = response.json()

                id_token = data.get("id_token")

                if id_token:

                    captured_token = id_token

                    expires_in = data.get("expires_in")

                    print("\n================================")
                    print("AUTH0 TOKEN CAPTURED")
                    print("================================")
                    print("Fresh id_token received:", True)
                    print("Token type:", data.get("token_type"))
                    print("Expires in:", data.get("expires_in"))

            except Exception as e:

                print("Could not read Auth0 response:", e)

        page.on("response", handle_response)

        target = login_url or test_config.LUCY_BASE

        print("Opening Lucy at", target)

        page.goto(
            target,
            wait_until="domcontentloaded"
        )

        print("\nBrowser opened.")
        print("Login to Lucy in the browser window.")
        print(
            "The token is detected automatically, "
            "so nothing needs to be pressed here."
        )
        print(f"\nWaiting up to {wait_seconds} seconds for login...")

        # Poll rather than waiting on keyboard input, so the script
        # can run as part of an automated sequence
        for elapsed in range(wait_seconds):

            if captured_token:
                break

            if elapsed and elapsed % 15 == 0:
                print(f"  still waiting... {elapsed}s")

            page.wait_for_timeout(1000)

        if captured_token:

            print("\nSUCCESS: Auth0 token captured.")

            # Let Playwright finish processing the response
            page.wait_for_timeout(1000)

        else:

            print("\nERROR: Auth0 token was not captured.")

            print(
                "If Lucy was already logged in, it may not have "
                "requested a new token. Log out and run again."
            )

        browser.close()

    if not captured_token:
        return None

    return {
        "id_token": captured_token,
        "expires_in": expires_in
    }


def get_lucy_id_token(wait_seconds=WAIT_SECONDS, login_url=None):
    """Just the id_token, for callers that do not care how long it lasts."""

    details = get_lucy_id_token_details(wait_seconds, login_url)

    return details["id_token"] if details else None


if __name__ == "__main__":

    token = get_lucy_id_token()

    if token:

        print("\nToken is ready for the main relevancy script.")

    else:

        print("\nNo token was returned.")
