"""Sign in, sign up and forgot password (one callback), plus the Google sign-in and /logout routes."""

import secrets
from urllib.parse import urlencode

import flask
import httpx
from dash import callback, ctx, no_update, Input, Output, State
from flask import redirect
from flexreportfinance import register, request_reset_password
from flexreportfinance._client import BASE_URL

from src.auth.auth import sign_in, sign_in_with_google, sign_out
from src.layout.signin_details import account_bar

UNREACHABLE = "Couldn't reach Flexreport Finance. Try again in a moment."

# The backend's error codes (?fr_auth_error=…, see its routers/google_auth.py), as shown to the user
GOOGLE_ERRORS = {
    "access_denied": "Google sign-in was cancelled.",
    "expired": "Google sign-in took too long. Try again.",
    "account_conflict": "This Google account can't be linked to an existing Flexreport account. Sign in with your password instead.",
    "account_disabled": "This account isn't active yet. Check your email to confirm it.",
    "google_unavailable": "Couldn't reach Google. Try again in a moment.",
    "invalid_state": "Google sign-in has to finish in the browser it started in. Try again.",
    "verification_failed": "Google couldn't confirm this sign-in. Try again.",
    "server_error": "Sign-in failed on our side. Try again in a moment.",
}
GOOGLE_ERROR_FALLBACK = "Google sign-in failed. Try again."

OUTPUTS = dict(
    modal=Output("signin-modal", "is_open"),
    alert=Output("auth-alert", "children"),
    alert_color=Output("auth-alert", "color"),
    alert_open=Output("auth-alert", "is_open"),
    tab=Output("auth-tabs", "active_tab"),
    signin_password=Output("signin-password", "value"),
    signup_password=Output("signup-password", "value"),
    account=Output("account-bar", "children"),
)


def _api_error(error: httpx.HTTPStatusError, fallback: str) -> str:
    """The API's own message for a rejected request (e.g. email already registered), else fallback."""
    try:
        detail = error.response.json().get("detail")
    except Exception:
        detail = None
    return detail if isinstance(detail, str) else fallback


# One callback for every button, so the modal and the alert each have a single writer
@callback(
    output=OUTPUTS,
    inputs=dict(
        _signin=Input("signin-submit", "n_clicks"),
        _signin_enter=Input("signin-password", "n_submit"),
        _signup=Input("signup-submit", "n_clicks"),
        _signup_enter=Input("signup-password", "n_submit"),
        _forgot=Input("forgot-password", "n_clicks"),
    ),
    # State, not Input: typing doesn't fire the callback, only submitting does
    state=dict(
        signin_email=State("signin-email", "value"),
        signin_password=State("signin-password", "value"),
        signup_email=State("signup-email", "value"),
        signup_password=State("signup-password", "value"),
    ),
    # Blocks double submits while the API answers
    running=[
        (Output("signin-submit", "disabled"), True, False),
        (Output("signup-submit", "disabled"), True, False),
    ],
    prevent_initial_call=True,
)
def authenticate(signin_email, signin_password, signup_email, signup_password, **_clicks):
    trigger = ctx.triggered_id
    out = {key: no_update for key in OUTPUTS}

    def alert(message, color="danger", **changes):
        out.update(alert=message, alert_color=color, alert_open=True, **changes)
        return out

    if trigger == "forgot-password":
        email = (signin_email or "").strip()
        if not email:
            return alert("Enter your email above, then click Forgot password.", "warning")
        try:
            request_reset_password(email)
        except httpx.HTTPStatusError:
            pass  # same answer either way, so the form doesn't reveal which emails have accounts
        except httpx.HTTPError:
            return alert(UNREACHABLE)
        return alert(f"If an account exists for {email}, a reset link is on its way.", "info")

    signing_up = trigger in ("signup-submit", "signup-password")
    email = ((signup_email if signing_up else signin_email) or "").strip()
    password = (signup_password if signing_up else signin_password) or ""
    if not email or not password:
        return alert("Enter your email and password.", "warning")

    if signing_up:
        try:
            register(email, password)
        except httpx.HTTPStatusError as error:
            return alert(_api_error(error, "Couldn't create the account."))
        except httpx.HTTPError:
            return alert(UNREACHABLE)

    try:
        sign_in(email, password)
    except httpx.HTTPStatusError as error:
        if signing_up:
            # Account exists but can't sign in yet (e.g. the email needs confirming first)
            return alert("Account created. Check your email, then sign in.", "success", tab="signin", signup_password="")
        if error.response.status_code in (400, 401):
            return alert("Invalid email or password.", signin_password="")
        return alert(_api_error(error, "Sign-in failed. Try again."))
    except httpx.HTTPError:
        return alert(UNREACHABLE)

    out.update(modal=False, alert_open=False, signin_password="", signup_password="", account=account_bar(email))
    return out


# Google sign-in is two plain Flask routes, not a callback: the browser has to leave
# the page for Google and come back. Registered in main.py.
#   1. google_login: the Google buttons link here; it sends the browser to the backend's
#      /auth/google/login with the URL to come back to.
#   2. The backend signs in with Google, finds or creates the account, and redirects to
#      google_callback with a one-time code (?fr_auth=…).
#   3. google_callback trades the code for a Flexreport token and starts the session.
def google_login():
    # Marks this browser as mid-sign-in, so a link that drops someone straight onto the
    # callback with another person's code can't sign them into that account
    flask.session["google_state"] = secrets.token_urlsafe(16)
    come_back = flask.url_for("google_callback", _external=True)
    # product_type="web": recorded if this sign-in creates a new account, as the web app does
    params = urlencode({"next": come_back, "product_type": "web"})
    return redirect(f"{BASE_URL}/auth/google/login?{params}")


def google_callback():
    code = flask.request.args.get("fr_auth")
    started = flask.session.pop("google_state", None)
    error = flask.request.args.get("fr_auth_error")
    if error:
        return _back_with_error(GOOGLE_ERRORS.get(error, GOOGLE_ERROR_FALLBACK))
    if not code or not started:
        return _back_with_error("Google sign-in didn't complete. Try again.")
    try:
        sign_in_with_google(code)
    except httpx.HTTPStatusError:
        return _back_with_error("This sign-in link has expired. Try again.")
    except httpx.HTTPError:
        return _back_with_error(UNREACHABLE)
    return redirect("/")


def _back_with_error(message):
    # serve_layout shows it in the sign-in modal on the next page load
    flask.session["auth_error"] = message
    return redirect("/")


# Flask route, registered in main.py. The page reload also cancels the running stream.
def logout():
    sign_out()
    return redirect("/")
