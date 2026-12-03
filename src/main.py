import os

from dash import Dash, LocalSharedStorage
import dash_bootstrap_components as dbc
from werkzeug.middleware.proxy_fix import ProxyFix

from src.layout.stream_layout import serve_layout
# Importing these also registers their callbacks
from src.data_handlers.stream_callbacks import open_report
from src.data_handlers.auth_callbacks import logout, google_login, google_callback

app = Dash(external_stylesheets=[dbc.themes.BOOTSTRAP], shared_storage=LocalSharedStorage())
app.server.secret_key = os.environ["DASH_SECRET_KEY"]  # signs the session cookie; flask.session won't work without it
app.layout = serve_layout  # the function, not its result: rebuilt per page load for that browser's session
app.server.add_url_rule("/report/<symbol>", view_func=open_report)
app.server.add_url_rule("/logout", view_func=logout)
# Google sign-in needs this app's origin in the backend's GOOGLE_SIGNIN_RETURN_ORIGINS:
# otherwise the backend sends the user to its own web app instead of back here.
app.server.add_url_rule("/login/google", view_func=google_login)
app.server.add_url_rule("/login/google/callback", view_func=google_callback)
# Behind the load balancer, which terminates HTTPS: trust its X-Forwarded-Proto, so the
# callback URL sent to the backend is https (the backend only returns to an exact origin).
# Run without a proxy, the header is absent and nothing changes.
app.server.wsgi_app = ProxyFix(app.server.wsgi_app, x_proto=1)

if __name__ == "__main__":
    app.run(debug=True)
