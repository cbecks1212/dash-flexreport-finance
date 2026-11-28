from dash import Dash, LocalSharedStorage
import dash_bootstrap_components as dbc

from src.layout.stream_layout import LAYOUT
import src.data_handlers.stream_callbacks  # noqa: F401  registers the callbacks

app = Dash(external_stylesheets=[dbc.themes.BOOTSTRAP], shared_storage=LocalSharedStorage())
app.layout = LAYOUT

if __name__ == "__main__":
    app.run(debug=True)
