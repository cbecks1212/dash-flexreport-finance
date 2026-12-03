import asyncio
import json
import threading
from collections import OrderedDict, deque
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

from dash import html, callback, clientside_callback, ctx, set_props, Input, Output, State, MATCH, ALL, Patch, no_update
from dash.exceptions import PreventUpdate
import dash_bootstrap_components as dbc
from flask import redirect
import httpx
import pandas as pd
import plotly.express as px
from src.auth.auth import current_client
from src.layout.snapshot_details import snapshot_details
from src.layout.stream_layout import display_card, modal_body, REPORT_EVENTS, CREATING_REPORT, OPEN_REPORT, TOPIC_LABELS

PILL_SHOWN = {}
PILL_HIDDEN = {"display": "none"}

MARKET_CLOSED = dbc.Alert(
    "US markets are closed, so real-time updates will be intermittent. "
    "Events are most frequent from 9:30am to 4pm ET.",
    color="warning",
    className="small text-center py-2",
)

CHART_FREQUENCY = "five_minute"  # 78 bars a day: enough shape for a card, ~5x lighter than one_minute
MAX_CARDS = 60  # the feed keeps the newest cards; older ones are dropped from the page

PRICE_EVENTS = {"biggest_mover", "biggest_loser", "company_update", "8k_release", "financials_release", "ir_publication", "eps_release", "eps_update", "transcript_update"}


def price_chart(client, symbol, frequency = "one_minute"):
    try:
        data = client.data.get_data("/detect-intraday-outlier-jumps", parameters={"symbol": symbol, "frequency" : frequency})
    except httpx.HTTPError:
        return None   # no intraday data (e.g. market closed): card shows without a chart
    if not data.get("series"):
        return None

    df = pd.json_normalize(data["series"])
    fig = px.line(df, x="date", y="close", hover_data=["zscore"])
    fig.add_hline(y=data["prior_close"], line_dash="dot", line_color="gray")
    fig.update_layout(height=200, margin={"l": 0, "r": 0, "t": 0, "b": 0}, xaxis_title=None, yaxis_title=None)
    return fig

def company_snapshot(client, symbol):
    try:
        return client.data.get_data("/get-company-snapshot", parameters={"symbol" : symbol})
    except httpx.HTTPError:
        return None


def enrich(client, event, frequency = "one_minute"):
    """Adds the chart a card shows (one API call). The snapshot is fetched when its modal tab is opened."""
    if event.get("event_type") in PRICE_EVENTS:
        event["fig"] = price_chart(client, event.get("symbol"), frequency=frequency)
    return event


# Each card's event, kept on the server so the card sent to the browser is just its face.
# fill_modal reads it back when More Info is opened. Shared by all users (the keys are random
# card ids), so it's capped: past the cap the oldest entries go, and an old card's modal
# says the update is no longer available.
_card_events: "OrderedDict[str, dict]" = OrderedDict()
_card_events_lock = threading.Lock()
CARD_EVENTS_LIMIT = 2000


def remember(index, event):
    with _card_events_lock:
        _card_events[index] = {k: v for k, v in event.items() if k != "fig"}
        while len(_card_events) > CARD_EVENTS_LIMIT:
            _card_events.popitem(last=False)


def recall(index):
    with _card_events_lock:
        return _card_events.get(index)


def forget(index):
    with _card_events_lock:
        _card_events.pop(index, None)


def recent_events(client, topics):
    """The past ~12 hours of each topic (the API's event cache), oldest first.

    The endpoint takes one event type per call and returns flat events; the stream nests
    the fields under "payload", so they're reshaped to match and share display_card.
    """
    events = []
    for topic in topics:
        try:
            result = client.data.get_data("/get-realtime-events", parameters={"event_type": topic}, progress=False)
        except httpx.HTTPError:
            continue  # no history for this topic: its cards just start with the live stream
        for event in result.get("events", []) if isinstance(result, dict) else result or []:
            # The list ends with a cache marker ({"symbol": None, "event_type": None, "is_cached": True}), not an event
            if not event.get("symbol"):
                continue
            events.append({
                "event_type": event.get("event_type") or topic,
                "symbol": event.get("symbol"),
                "timestamp": event.get("timestamp"),
                "payload": event,
                "history": True,  # its report is already written: display_card enables the button
            })
    return sorted(events, key=lambda e: e["timestamp"] or "")



@callback(
    Output("card-container", "children"),
    Output("live-pill", "style"),
    # Apply writes both stores in one update, so the stream (re)starts once either way
    Input("applied-topics", "data"),
    Input("applied-history", "data"),
    prevent_initial_call=True
)
async def stream_new_events(selected_value, include_history):
    # report-ready and feed-index are updated with set_props, not declared as Outputs:
    # Dash holds back any callback whose input is an output of a still-running callback,
    # and this one runs for as long as the stream is open.

    # Cleared dropdown: empty the feed instead of streaming every topic
    if not selected_value:
        set_props("market-banner", {"children": None})
        set_props("report-ready", {"data": []})
        set_props("feed-index", {"data": []})
        yield Patch().clear(), PILL_HIDDEN
        return

    # Read the session here, during the request: the producer thread has no request context
    client = current_client()
    if client is None:
        # Signed out (e.g. the server restarted): bring the sign-in modal back
        set_props("signin-modal", {"is_open": True})
        set_props("apply-topics", {"disabled": False})  # lets the user retry after signing in
        yield html.Div("Please sign in to stream events.", className="text-danger"), PILL_HIDDEN
        return

    # The banner sits outside card-container, so clearing the feed doesn't wipe it.
    # The endpoint answers a bare bool (True = open); a failed check just skips the banner.
    try:
        closed = not await asyncio.to_thread(client.data.get_data, "/is-market-open", progress=False)
    except httpx.HTTPError:
        closed = False
    set_props("market-banner", {"children": MARKET_CLOSED if closed else None})

    topics = selected_value + ["report_plan"]  # report_plan is always on: it enables the report buttons
    loop = asyncio.get_running_loop()
    stop_event = threading.Event()
    # Two queues so the feed stays in time order: the past 12 hours first, then live events.
    # The live stream connects right away and buffers, so nothing is missed while history loads.
    history_queue = asyncio.Queue()
    live_queue = asyncio.Queue()
    HISTORY_DONE = {"history_done": True}

    def put(queue, item):
        asyncio.run_coroutine_threadsafe(queue.put(item), loop)

    def load_history():
        # No past report plans needed: history cards' reports are already written.
        # Only the newest MAX_CARDS would stay on the page: skip the rest before fetching their charts.
        events = recent_events(client, selected_value)[-MAX_CARDS:]
        # Charts are fetched 4 at a time; cards still go out oldest first
        pool = ThreadPoolExecutor(max_workers=4)
        try:
            futures = [pool.submit(enrich, client, event, CHART_FREQUENCY) for event in events]
            for future in futures:
                if stop_event.is_set():
                    break
                try:
                    put(history_queue, future.result())
                except Exception:
                    continue  # one bad event shouldn't stop the rest of the history
        finally:
            pool.shutdown(wait=False, cancel_futures=True)  # topics changed: drop the fetches not yet started
            put(history_queue, HISTORY_DONE)

    def stream_live():
        # No `with`: the client belongs to the user's session and outlives this stream
        try:
            for event_id, event in client.events.stream(topics=topics):
                if stop_event.is_set():
                    break
                put(live_queue, enrich(client, event, CHART_FREQUENCY))
        except Exception as e:
            put(live_queue, {"error": str(e)})
        else:
            # Server ended the stream without an error
            put(live_queue, {"error": "stream closed"})

    if include_history:
        threading.Thread(target=load_history, daemon=True).start()
    threading.Thread(target=stream_live, daemon=True).start()

    # Clear the current feed
    set_props("report-ready", {"data": []})
    set_props("feed-index", {"data": []})
    yield Patch().clear(), PILL_SHOWN

    ready = set()  # tickers whose report plan has arrived
    seen = set()  # an event published while history loaded can come from both sources
    shown = deque()  # card indexes on the page, newest first
    # Without history nothing sends HISTORY_DONE, so read the live queue from the start
    queue = history_queue if include_history else live_queue

    try:
        while True:
            event = await queue.get()

            if event is HISTORY_DONE:
                queue = live_queue
                continue

            if event.get("error"):
                set_props("apply-topics", {"disabled": False})  # lets the user retry the same topics
                yield html.Div(
                    f"Stream error: {event['error']}",
                    className="text-danger"
                ), PILL_HIDDEN
                break

            symbol = event.get("symbol")

            timestamp = event.get("timestamp") or (event.get("payload") or {}).get("timestamp")
            if timestamp:
                key = (event.get("event_type"), symbol, timestamp)
                if key in seen:
                    continue
                seen.add(key)

            if event.get("event_type") == "report_plan":
                if symbol not in ready:
                    ready.add(symbol)
                    ready_patch = Patch()
                    ready_patch.append(symbol)
                    set_props("report-ready", {"data": ready_patch})
                    yield no_update, no_update
                continue

            if event.get("event_type") in REPORT_EVENTS and symbol in ready:
                # A new filing means a new report is being written for this ticker
                ready.discard(symbol)
                ready_patch = Patch()
                ready_patch.remove(symbol)
                set_props("report-ready", {"data": ready_patch})

            index = uuid4().hex
            remember(index, event)
            shown.append(index)  # bookkeeping for the cap, oldest first; the page order is set by the Patch below

            # Newest first: history arrives oldest first, so prepending leaves the newest on top
            patch = Patch()
            patch.prepend(
                dbc.Col(
                    display_card(event, index, live_report=not event.get("history")),
                    # symbol and event in the id let the toolbar filters show/hide the card
                    id={"type": "card-col", "index": index, "symbol": symbol or "", "event": event.get("event_type") or ""},
                    xs=12,
                    sm=6,
                    lg=4
                )
            )

            # Tells the toolbar filters a card arrived
            index_patch = Patch()
            index_patch.prepend({"symbol": symbol, "event": event.get("event_type")})

            # Past the cap, the oldest card (now last, at position MAX_CARDS) leaves in the same update
            if len(shown) > MAX_CARDS:
                del patch[MAX_CARDS]
                del index_patch[MAX_CARDS]
                forget(shown.popleft())

            set_props("feed-index", {"data": index_patch})

            yield patch, no_update

    finally:
        stop_event.set()


# Apply copies the modal's picks (topics and the prior-events switch) into applied-topics and
# applied-history, which (re)starts the stream.
# Both run in the browser, so picking topics sends nothing to the server.
clientside_callback(
    "function(n_clicks, topics, history) { return [topics || [], history]; }",
    Output("applied-topics", "data"),
    Output("applied-history", "data"),
    Input("apply-topics", "n_clicks"),
    State("event-type", "value"),
    State("past-event-switch", "value"),
    prevent_initial_call=True
)

# Apply is only enabled while the picks (topics or the switch) differ from what the feed is streaming
clientside_callback(
    """
    function(topics, history, applied, appliedHistory) {
        const key = (t) => JSON.stringify([...(t || [])].sort());
        return key(topics) === key(applied) && Boolean(history) === Boolean(appliedHistory);
    }
    """,
    Output("apply-topics", "disabled"),
    Input("event-type", "value"),
    Input("past-event-switch", "value"),
    Input("applied-topics", "data"),
    Input("applied-history", "data"),
)

# The topic modal, run in the browser. It opens when the sign-in modal closes (a fresh sign-in
# brings up the initial picks) and from Edit feed; Apply closes it. If the sign-in modal comes
# back (signed out mid-stream), it closes so the two don't stack.
# dbc.Modal sets is_open back to False itself when dismissed with the X or the backdrop.
clientside_callback(
    """
    function(edit_clicks, apply_clicks, signin_open) {
        const trigger = window.dash_clientside.callback_context.triggered_id;
        if (trigger === "apply-topics" || signin_open) {
            return false;
        }
        return true;
    }
    """,
    Output("topic-modal", "is_open"),
    Input("edit-feed", "n_clicks"),
    Input("apply-topics", "n_clicks"),
    Input("signin-modal", "is_open"),
    prevent_initial_call=True
)


ALL_CARD_COLS = {"type": "card-col", "index": ALL, "symbol": ALL, "event": ALL}

# Toolbar filters (Symbols / Topics), run in the browser: no server thread, and the stream isn't restarted.
# Re-runs on every new card (feed-index) so the options stay current and new cards respect the filters.
clientside_callback(
    """
    function(feed, tickers, events, ids) {
        const nu = window.dash_clientside.no_update;
        const labels = %s;
        ids = ids || [];
        tickers = tickers || [];
        events = events || [];

        // A button's label counts its active picks, e.g. "Symbols (2)"
        const label = (name, picks) => picks.length ? `${name} (${picks.length})` : name;

        if (!ids.length) {
            // Empty feed (new topics or cleared): disable the filters and reset them
            return [true, true, "Symbols", "Topics", [], [], tickers.length ? [] : nu, events.length ? [] : nu, [], {display: "none"}];
        }

        const count = (key) => ids.reduce((acc, id) => (acc[id[key]] = (acc[id[key]] || 0) + 1, acc), {});
        const tickerCounts = count("symbol");
        const eventCounts = count("event");
        const tickerOptions = Object.keys(tickerCounts).filter(Boolean).sort()
            .map(t => ({label: `${t} (${tickerCounts[t]})`, value: t}));
        const eventOptions = Object.keys(eventCounts).filter(Boolean)
            .sort((a, b) => (labels[a] || a).localeCompare(labels[b] || b))
            .map(e => ({label: `${labels[e] || e} (${eventCounts[e]})`, value: e}));

        const shown = ids.map(id =>
            (!tickers.length || tickers.includes(id.symbol)) && (!events.length || events.includes(id.event))
        );
        const cardStyles = shown.map(s => (s ? {} : {display: "none"}));
        const emptyStyle = shown.some(Boolean) ? {display: "none"} : {};

        return [
            false, false, label("Symbols", tickers), label("Topics", events),
            tickerOptions, eventOptions, nu, nu, cardStyles, emptyStyle,
        ];
    }
    """ % json.dumps(TOPIC_LABELS),
    Output("symbols-btn", "disabled"),
    Output("topics-btn", "disabled"),
    Output("symbols-btn", "children"),
    Output("topics-btn", "children"),
    Output("ticker-filter", "options"),
    Output("event-filter", "options"),
    Output("ticker-filter", "value"),
    Output("event-filter", "value"),
    Output(ALL_CARD_COLS, "style"),
    Output("filter-empty", "style"),
    Input("feed-index", "data"),
    Input("ticker-filter", "value"),
    Input("event-filter", "value"),
    State(ALL_CARD_COLS, "id"),
)


ALL_REPORT_BTNS = {"type": "report-btn", "index": ALL, "symbol": ALL}


@callback(
    Output(ALL_REPORT_BTNS, "disabled"),
    Output(ALL_REPORT_BTNS, "children"),
    Input("report-ready", "data"),
    State(ALL_REPORT_BTNS, "id"),
    prevent_initial_call=True
)
def sync_report_buttons(ready, button_ids):
    # A button's state depends only on its ticker: enabled once that ticker's report plan arrives
    ready = set(ready or [])
    is_ready = [button_id["symbol"] in ready for button_id in button_ids]
    return (
        [not r for r in is_ready],
        [OPEN_REPORT if r else CREATING_REPORT for r in is_ready],
    )


# Runs in the browser, so opening a modal doesn't take one of the server's threads.
# dbc.Modal sets is_open back to False itself when closed.
clientside_callback(
    "function(n_clicks) { return true; }",
    Output({"type": "info-modal", "index": MATCH}, "is_open"),
    Input({"type": "info-btn", "index": MATCH}, "n_clicks"),
    prevent_initial_call=True
)


@callback(
    Output({"type": "info-body", "index": MATCH}, "children"),
    Input({"type": "info-btn", "index": MATCH}, "n_clicks"),
    prevent_initial_call=True
)
def fill_modal(n_clicks):
    # Built on the first open only; the modal keeps it after that
    if n_clicks and n_clicks > 1:
        raise PreventUpdate
    index = ctx.triggered_id["index"]
    record = recall(index)
    if record is None:
        return html.P("This update is no longer available. Apply your topics again to reload the feed.", className="text-muted")
    return modal_body(record, index)


@callback(
    Output({"type": "snapshot-body", "index": MATCH}, "children"),
    Output({"type": "snapshot-body", "index": MATCH}, "className"),
    Input({"type": "info-tabs", "index": MATCH}, "active_tab"),
    State({"type": "snapshot-body", "index": MATCH}, "className"),
    prevent_initial_call=True
)
def fill_snapshot(active_tab, status):
    # Fetched the first time the tab is opened; "snapshot-pending" marks it as not loaded yet
    if active_tab != "snapshot" or status != "snapshot-pending":
        raise PreventUpdate
    client = current_client()
    if client is None:
        return html.P("Sign in to see the company snapshot.", className="text-muted"), status
    record = recall(ctx.triggered_id["index"]) or {}
    symbol = record.get("symbol")
    return snapshot_details(company_snapshot(client, symbol) if symbol else None), ""


# Flask route, registered on app.server in main.py: a card's report button links here
# (new tab), and the redirect lets the browser show the PDF inline
def open_report(symbol):

    client = current_client()
    if client is None:
        return "Sign in to open reports", 401

    # Look up the report at click time: the presigned url expires after ~6 hours,
    # and a report_plan event can arrive before the PDF has finished rendering
    report_data = client.reports.get([symbol], max_wait=0, progress=False)

    if not report_data["cached"]:
        return "Report not ready yet, try again", 202

    return redirect(report_data["cached"][0]["url"])
