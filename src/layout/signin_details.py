"""Sign-in / sign-up modal and the sidebar's account line. Layout only: the logic is in auth_callbacks.py."""

from dash import html
import dash_bootstrap_components as dbc


def _field(id_, label, type_, autocomplete):
    return html.Div(
        [
            dbc.Label(label, html_for=id_, className="small text-muted mb-1"),
            dbc.Input(id=id_, type=type_, autocomplete=autocomplete),
        ],
        className="mb-3",
    )


_OR = html.Div("or", className="text-center text-muted small my-2")


def _google_button(text):
    # A link, not a callback: /login/google leaves the page for Google (see auth_callbacks.py).
    # Sign in and sign up are the same flow: the backend finds or creates the account.
    return dbc.Button(text, href="/login/google", external_link=True, color="secondary", outline=True, className="w-100")


SIGN_IN_TAB = dbc.Tab(
    html.Div(
        [
            _field("signin-email", "Email", "email", "username"),
            _field("signin-password", "Password", "password", "current-password"),
            dbc.Button("Sign in", id="signin-submit", color="primary", className="w-100"),
            dbc.Button("Forgot password?", id="forgot-password", color="link", size="sm", className="w-100 mt-2"),
            # Google sign-in is off until the backend allows this app's origin (see main.py)
            # _OR,
            # _google_button("Sign in with Google"),
        ],
        className="pt-3",
    ),
    label="Sign in",
    tab_id="signin",
)

SIGN_UP_TAB = dbc.Tab(
    html.Div(
        [
            _field("signup-email", "Email", "email", "username"),
            _field("signup-password", "Password", "password", "new-password"),
            dbc.Button("Create account", id="signup-submit", color="primary", className="w-100"),
            html.P(
                "A free Flexreport Finance account gives this dashboard its live feed.",
                className="small text-muted text-center mt-2 mb-0",
            ),
            # _OR,
            # _google_button("Sign up with Google"),
        ],
        className="pt-3",
    ),
    label="Sign up",
    tab_id="signup",
)


def signin_modal(is_open: bool, error: str | None = None):
    """error: a message from the last page load, e.g. a failed Google sign-in."""
    # backdrop="static" and keyboard=False: it can only be closed by signing in
    return dbc.Modal(
        [
            dbc.ModalHeader(dbc.ModalTitle("Flexreport Live Feed"), close_button=False),
            dbc.ModalBody(
                [
                    dbc.Alert(error, id="auth-alert", is_open=bool(error), color="danger", className="small py-2"),
                    dbc.Tabs([SIGN_IN_TAB, SIGN_UP_TAB], id="auth-tabs", active_tab="signin"),
                ]
            ),
        ],
        id="signin-modal",
        is_open=is_open,
        backdrop="static",
        keyboard=False,
        centered=True,
    )


def account_bar(email: str | None):
    """Sidebar line for the signed-in user. Sign out is a plain link: the /logout route reloads the page."""
    if not email:
        return []
    return html.Div(
        [
            html.Div("Signed in as", className="small text-muted"),
            html.Div(email, className="small fw-bold text-truncate", title=email),
            html.A("Sign out", href="/logout", className="small"),
        ],
        className="border-top pt-2 mt-3",
    )
