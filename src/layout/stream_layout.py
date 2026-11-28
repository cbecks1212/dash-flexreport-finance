from uuid import uuid4

from dash import html, dcc
import dash_bootstrap_components as dbc

TOPIC_OPTIONS = [
    {"label": "Breaking Company News", "value": "company_update"},
    {"label": "Biggest Gainer", "value": "biggest_mover"},
    {"label": "Biggest Loser", "value": "biggest_loser"},
    {"label" : "New Research Report", "value" : "report_plan"},
    {"label" : "New 8-K", "value" : "8k_release"},
    {"label" : "New 10-Q", "value" : "financials_release"},
    {"label" : "New Transcript", "value" : "transcript_update"},
    {"label" : "Earnings Announcement", "value" : "eps_release"},
    {"label": "New Investor Presentation", "value": "ir_publication"}
]

SIDEBAR = dbc.Col(
    [
        html.H5("Topics", className="text-muted"),
        dcc.Dropdown(
            id="event-type",
            options=TOPIC_OPTIONS,
            value=[],
            multi=True,
            placeholder="Select event types",
        ),
    ],
    width=3,
    className="bg-light border-end vh-100 sticky-top p-3",
)

FEED = dbc.Col(
    [
        html.Div(
            [
                html.H2("Real-time Stock Feed", className="text-muted mb-0"),
                dbc.Badge(
                    [
                        html.Span(className="spinner-grow spinner-grow-sm text-success me-1"),
                        "Live",
                    ],
                    id="live-pill",
                    pill=True,
                    color="light",
                    text_color="dark",
                    className="border ms-2",
                    style={"display": "none"},
                ),
            ],
            className="d-flex align-items-center justify-content-center gap-2 border-bottom pb-2 mb-3",
        ),
        dbc.Row(
            id="card-container",
            children=[],
            className="g-3"
        ),
    ],
    width=9,
    className="p-3",
)

LAYOUT = dbc.Container(dbc.Row([SIDEBAR, FEED], className="g-0"), fluid=True)


def display_card(record: dict):
    payload = record.get("payload", {})
    key = "change_summary" if record.get("event_type") == "company_update" else "summary"

    chart = []
    if record.get("fig") is not None:
        chart = [dcc.Graph(figure=record["fig"], config={"displayModeBar": False})]

    download = []
    if record.get("event_type") == "report_plan":
        # index keeps ids unique when the same symbol gets more than one report card
        report_id = {"index": uuid4().hex, "symbol": record.get("symbol")}
        download = [
            dbc.Button("Download report", id={"type": "report-btn", **report_id}, size="sm", color="primary", outline=True),
            dcc.Download(id={"type": "report-download", **report_id}),
        ]

    return dbc.Card(
        dbc.CardBody(chart + [
            html.H6(record.get("symbol"), className="fw-bold text-center"),
            html.P(
                payload.get(key, "No summary available."),
                className="text-muted fst-italic"
            )
        ] + download),
        className="mb-3 h-100"
    )
