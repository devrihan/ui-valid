"""Login through the real form, then prove the session is live."""

from __future__ import annotations

import time
from urllib.parse import parse_qs, urlparse

from playwright.sync_api import Page
from playwright.sync_api import TimeoutError as PwTimeout

from loam_validator.config import UiSettings
from loam_validator.errors import LoginError
from loam_validator.ui import selectors as S


def _path(page: Page) -> str:
    return urlparse(page.url).path


def login(page: Page, settings: UiSettings, attempts: int = 3) -> dict:
    """Log in through the form. Retries only when the form demonstrably sent
    something other than the configured credentials (a hydration race); a
    rejection of the real credentials fails at once."""
    if not settings.username or not settings.password:
        raise LoginError("LOAM_USERNAME / LOAM_PASSWORD are not set (use .env or environment variables).")

    sent: list[dict[str, str]] = []

    def on_request(req) -> None:
        if req.method == "POST" and "/api/auth/token" in req.url:
            q = parse_qs(req.post_data or "")
            sent.append({k: q.get(k, [""])[0] for k in ("grant_type", "username", "password")})

    page.on("request", on_request)
    try:
        for attempt in range(1, attempts + 1):
            sent.clear()
            try:
                return _login_once(page, settings)
            except LoginError as exc:
                pw_sent = [s for s in sent if s["grant_type"] == "password"]
                garbled = bool(pw_sent) and all(s["password"] != settings.password or not s["username"]
                                                for s in pw_sent)
                if attempt < attempts and garbled:
                    page.wait_for_timeout(1000 * attempt)
                    continue
                raise exc
        raise LoginError("unreachable")
    finally:
        page.remove_listener("request", on_request)


def _login_once(page: Page, settings: UiSettings) -> dict:
    try:
        page.goto(S.LOGIN_PATH, wait_until="domcontentloaded")
    except Exception as exc:  # connection refused, DNS, ...
        raise LoginError(f"Could not open {settings.base_url}{S.LOGIN_PATH}: {exc}") from exc

    user_box = page.get_by_placeholder(S.LOGIN_USER_PLACEHOLDER, exact=True)
    try:
        user_box.wait_for(state="visible")
    except PwTimeout as exc:
        raise LoginError(f"Login form not found at {page.url} (no '{S.LOGIN_USER_PLACEHOLDER}' input).") from exc

    # The form is server-rendered; React's state stays '' until hydration. Typing
    # before then fills the DOM only, and the submit sends empty credentials.
    # Hydrated = React has attached its props to the input element.
    try:
        page.wait_for_function(
            """(ph) => {
                const el = document.querySelector(`input[placeholder="${ph}"]`);
                return !!el && Object.keys(el).some((k) => k.startsWith('__reactProps'));
            }""",
            arg=S.LOGIN_USER_PLACEHOLDER,
        )
    except PwTimeout as exc:
        raise LoginError("Login page never finished loading (React did not hydrate the form).") from exc

    pass_box = page.get_by_placeholder(S.LOGIN_PASSWORD_PLACEHOLDER, exact=True)
    user_box.fill(settings.username)
    pass_box.fill(settings.password)
    # A late re-render can still swap the inputs out; re-fill until both hold.
    for _ in range(10):
        page.wait_for_timeout(200)
        if user_box.input_value() == settings.username and pass_box.input_value() == settings.password:
            break
        user_box.fill(settings.username)
        pass_box.fill(settings.password)
    page.get_by_role("button", name=S.LOGIN_SUBMIT, exact=True).click()

    # The page does a full document load on success; on failure it stays on
    # /login and renders an inline field error or a banner.
    deadline = time.monotonic() + settings.timeout_ms / 1000
    while time.monotonic() < deadline:
        if _path(page) != S.LOGIN_PATH:
            break
        if page.get_by_text(S.LOGIN_FIELD_ERROR).is_visible():
            raise LoginError(f"Login rejected: '{S.LOGIN_FIELD_ERROR}'.")
        banner = page.get_by_text(S.LOGIN_BANNER_ERROR, exact=False)
        if banner.count() and banner.first.is_visible():
            detail = banner.first.locator("xpath=..").inner_text()
            raise LoginError(f"Login failed: {' '.join(detail.split())}")
        page.wait_for_timeout(250)
    else:
        raise LoginError(f"Still on {S.LOGIN_PATH} after {settings.timeout_ms} ms; login did not complete.")

    page.wait_for_load_state("domcontentloaded")
    if _path(page) == S.EMAIL_PROMPT_PATH:
        page.get_by_text(S.EMAIL_PROMPT_SKIP, exact=True).click()
        page.wait_for_url(lambda u: urlparse(u).path != S.EMAIL_PROMPT_PATH)

    return verify_session(page)


def verify_session(page: Page) -> dict:
    """Signed in = token cookie present, off /login, and the app shell rendered."""
    cookies = {c["name"]: c for c in page.context.cookies()}
    if S.TOKEN_COOKIE not in cookies or not cookies[S.TOKEN_COOKIE].get("value"):
        raise LoginError("Login appeared to finish but no 'token' cookie was set.")
    if _path(page) == S.LOGIN_PATH:
        raise LoginError("Redirected back to /login — the session token was not accepted.")
    try:
        page.locator(S.SIDEBAR_EXAMS_LINK).first.wait_for(state="attached")
    except PwTimeout as exc:
        raise LoginError(f"Signed in but the dashboard shell did not render at {page.url}.") from exc
    return {"landing_url": page.url, "token_cookie": True}
