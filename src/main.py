import os

from dash import Dash, LocalSharedStorage
import dash_bootstrap_components as dbc

from src.layout.stream_layout import serve_layout
# Importing these also registers their callbacks
from src.data_handlers.stream_callbacks import open_report
from src.data_handlers.auth_callbacks import logout
# from src.data_handlers.auth_callbacks import google_login, google_callback

app = Dash(external_stylesheets=[dbc.themes.BOOTSTRAP], shared_storage=LocalSharedStorage())
app.server.secret_key = os.environ["DASH_SECRET_KEY"]  # signs the session cookie; flask.session won't work without it
app.layout = serve_layout  # the function, not its result: rebuilt per page load for that browser's session
app.server.add_url_rule("/report/<symbol>", view_func=open_report)
app.server.add_url_rule("/logout", view_func=logout)
# Google sign-in is off until the backend's safe_next allows this app's origin. Uncomment to enable.
# app.server.add_url_rule("/login/google", view_func=google_login)
# app.server.add_url_rule("/login/google/callback", view_func=google_callback)

if __name__ == "__main__":
    app.run(debug=True)
