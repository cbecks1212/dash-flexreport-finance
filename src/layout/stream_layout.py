import flask
from dash import html, dcc
import dash_bootstrap_components as dbc

from src.auth.auth import current_email
from src.layout.event_details import event_details
from src.layout.signin_details import signin_modal, account_bar

TOPIC_OPTIONS = [
    {"label": "Breaking Company News", "value": "company_update"},
    {"label": "Biggest Gainer", "value": "biggest_mover"},
    {"label": "Biggest Loser", "value": "biggest_loser"},
    {"label" : "New 8-K", "value" : "8k_release"},
    {"label" : "New 10-Q", "value" : "financials_release"},
    {"label" : "New Transcript", "value" : "transcript_update"},
    {"label" : "Earnings Announcement", "value" : "eps_release"},
    {"label": "New Investor Presentation", "value": "ir_publication"}
]
TOPIC_LABELS = {option["value"]: option["label"] for option in TOPIC_OPTIONS}

# Events a research report is written from: their cards get a report button.
# On live cards it's enabled once a report_plan event arrives for the ticker;
# on cards from the past 12 hours the report is already written, so it starts enabled.
REPORT_EVENTS = {"8k_release", "financials_release", "transcript_update", "eps_release", "ir_publication"}
CREATING_REPORT = "Creating new report…"
OPEN_REPORT = "Open report"


def topic_modal(is_open: bool):
    """Picks the topics the feed streams. Opens after sign-in (and on load when already signed in)
    and from the Edit feed button; Apply closes it (the topic modal callback in stream_callbacks.py)."""
    return dbc.Modal(
        [
            dbc.ModalHeader(dbc.ModalTitle("Live Event Menu"), close_button=True),
            dbc.ModalBody(
                [
                    html.P("Choose the events to stream into your feed.", className="small text-muted"),
                    dbc.Switch(id="past-event-switch", label="Include prior events", value=False),
                    dbc.Checklist(id="event-type", options=TOPIC_OPTIONS, value=[]),
                ]
            ),
            dbc.ModalFooter(
                # The stream only restarts on Apply, not on every pick; enabled while the picks differ from the feed
                dbc.Button("Apply", id="apply-topics", color="primary", className="w-100", disabled=True),
            ),
        ],
        id="topic-modal",
        is_open=is_open,
        centered=True,
    )


def _filter_button(id_, label, checklist_id):
    """A toolbar button whose popover holds a checklist. Options are built in the browser from
    the cards in the feed (the toolbar filters callback in stream_callbacks.py); disabled until cards arrive."""
    return html.Div(
        [
            dbc.Button(label, id=id_, size="sm", color="secondary", outline=True, disabled=True),
            dbc.Popover(
                dbc.PopoverBody(
                    dbc.Checklist(id=checklist_id, options=[], value=[]),
                    style={"maxHeight": "320px", "overflowY": "auto"},
                ),
                target=id_,
                trigger="legacy",  # opens on click, closes on a click outside, stays open while picking
                placement="bottom-start",
            ),
        ]
    )


FEED_TOOLBAR = html.Div(
    [
        _filter_button("symbols-btn", "Symbols", "ticker-filter"),
        _filter_button("topics-btn", "Topics", "event-filter"),
        dbc.Button("Edit feed", id="edit-feed", size="sm", color="primary", className="ms-auto"),
    ],
    className="d-flex align-items-center gap-2 mb-3",
)


def serve_layout():
    """Built on every page load (app.layout = serve_layout), so it reflects this browser's session.

    The app is always rendered; the sign-in modal covers it while signed out and is closed
    by the sign-in callback, so signing in needs no reload. Dash also calls this once at
    startup without a request, to check callback ids: current_email() is None then, and
    the full layout comes back.
    """
    email = current_email()
    # A failed Google sign-in comes back here with its message (shown once)
    error = flask.session.pop("auth_error", None) if flask.has_request_context() else None
    header = html.Div(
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
                className="d-flex align-items-center gap-2",
            ),
            html.Div(account_bar(email), id="account-bar"),
        ],
        className="d-flex align-items-center justify-content-between border-bottom pb-2 mb-3",
    )
    return dbc.Container(
        [
            header,
            html.Div(id="market-banner"),  # filled by the stream when US markets are closed
            FEED_TOOLBAR,
            dbc.Row(id="card-container", children=[], className="g-3"),
            html.P(
                "No cards match the current filters.",
                id="filter-empty",
                className="text-muted text-center mt-4",
                style={"display": "none"},
            ),
            dcc.Store(id="applied-topics", data=[]),  # the topics the feed is streaming
            dcc.Store(id="applied-history", data=True),  # whether the feed loaded the past 12 hours; matches the switch's default
            dcc.Store(id="report-ready", data=[]),  # tickers whose report plan has arrived
            dcc.Store(id="feed-index", data=[]),  # {symbol, event} per card, drives the toolbar filters
            signin_modal(is_open=email is None, error=error),
            # Signed in already: ask for topics straight away. Signed out: opened once sign-in closes its modal.
            topic_modal(is_open=email is not None),
        ],
        fluid=True,
        className="p-3",
    )


def _loading(text):
    return html.Div([dbc.Spinner(size="sm", color="secondary", spinner_class_name="me-2"), text], className="text-muted small py-4 text-center")


def modal_body(record: dict, index: str):
    """The modal's tabs, built when More Info is first opened (fill_modal), not with the card.

    The snapshot tab starts as a placeholder: fill_snapshot fetches it when the tab is
    first clicked, so cards whose snapshot nobody opens cost no API call.
    """
    return dbc.Tabs(
        [
            dbc.Tab(event_details(record), label="Current", tab_id="current", class_name="pt-2"),
            dbc.Tab(
                html.Div(_loading("Loading company snapshot…"), id={"type": "snapshot-body", "index": index}, className="snapshot-pending"),
                label="Company Snapshot",
                tab_id="snapshot",
            ),
        ],
        id={"type": "info-tabs", "index": index},
        active_tab="current",
    )


def display_card(record: dict, index: str, live_report = True):
    """The card face only. index keeps ids unique when a symbol gets more than one card,
    and is the key fill_modal uses to find the event when More Info is opened."""
    payload = record.get("payload", {})
    event_type = record.get("event_type")
    symbol = record.get("symbol")
    label = TOPIC_LABELS.get(event_type, event_type)
    #key = "change_summary" if event_type == "company_update" else "summary"
    if event_type == "company_update":
        key = "change_summary"
    elif event_type == "financials_release":
        key = "variant_perception"
    else:
        key = "summary"

    chart = []
    if record.get("fig") is not None:
        chart = [dcc.Graph(figure=record["fig"], config={"displayModeBar": False})]

    buttons = [
        dbc.Button("More Info", id={"type": "info-btn", "index": index}, size="sm", color="secondary", outline=True),
    ]
    if event_type in REPORT_EVENTS and symbol and live_report:  # a report is per ticker: no ticker, no button
        buttons.append(dbc.Button(
            CREATING_REPORT, id={"type": "report-btn", "index": index, "symbol": symbol},
            href=f"/report/{symbol}", target="_blank", external_link=True,
            size="sm", color="primary", outline=True, disabled=True,
        ))
    elif event_type in REPORT_EVENTS and symbol and not live_report:
        # Its own id type: sync_report_buttons only manages live "report-btn"s, so it can't disable this one
        buttons.append(dbc.Button(
            "Download Report", id={"type": "history-report-btn", "index": index},
            href=f"/report/{symbol}", target="_blank", external_link=True,
            size="sm", color="primary", outline=False, disabled=False,
        ))

    timestamp = (payload.get("timestamp") or record.get("timestamp") or "")[:16].replace("T", " ")
    modal = dbc.Modal(
        [
            dbc.ModalHeader(dbc.ModalTitle(
                [html.Span(symbol, className="fw-bold"), html.Small(f" · {label}" + (f" · {timestamp}" if timestamp else ""), className="text-muted")]
            )),
            # Empty until opened: the full update isn't sent to the browser with every card
            dbc.ModalBody(html.Div(_loading("Loading…"), id={"type": "info-body", "index": index})),
        ],
        id={"type": "info-modal", "index": index},
        size="lg",
        scrollable=True,
        is_open=False,
    )

    return dbc.Card(
        [
            dbc.CardBody(chart + [
                html.Div(label, className="small text-uppercase text-muted text-center"),
                html.H6(symbol, className="fw-bold text-center"),
                dcc.Markdown(payload.get(key, "No summary available."), className="text-muted fst-italic"),
            ]),
            dbc.CardFooter(buttons + [modal], className="d-flex gap-2 bg-transparent"),
        ],
        className="mb-3 h-100"
    )
