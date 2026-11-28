import asyncio
import os
import threading

from dash import html, dcc, callback, Input, Output, State, MATCH, Patch, no_update
import dash_bootstrap_components as dbc
import httpx
import pandas as pd
import plotly.express as px
from flexreportfinance import FlexreportClient

from src.layout.stream_layout import display_card

PILL_SHOWN = {}
PILL_HIDDEN = {"display": "none"}

PRICE_EVENTS = {"biggest_mover", "biggest_loser"}


def price_chart(client, symbol):
    try:
        data = client.data.get_data("/detect-intraday-outlier-jumps", parameters={"symbol": symbol})
    except httpx.HTTPError:
        return None   # no intraday data (e.g. market closed): card shows without a chart
    if not data.get("series"):
        return None

    df = pd.json_normalize(data["series"])
    fig = px.line(df, x="date", y="close", hover_data=["zscore"])
    fig.add_hline(y=data["prior_close"], line_dash="dot", line_color="gray")
    fig.update_layout(height=200, margin={"l": 0, "r": 0, "t": 0, "b": 0}, xaxis_title=None, yaxis_title=None)
    return fig


@callback(
    Output("card-container", "children"),
    Output("live-pill", "style"),
    Input("event-type", "value"),
    prevent_initial_call=True
)
async def stream_new_events(selected_value):

    # Cleared dropdown: empty the feed instead of streaming every topic
    if not selected_value:
        yield Patch().clear(), PILL_HIDDEN
        return

    queue =  asyncio.Queue()
    loop =  asyncio.get_running_loop()
    stop_event = threading.Event()

    def producer():
        try:
            with FlexreportClient(os.getenv("FLEXREPORT_USER"), os.getenv("FLEXREPORT_PWD")) as client:
                for event_id, event in client.events.stream(topics=selected_value):
                    if stop_event.is_set():
                        break
                    if event.get("event_type") in PRICE_EVENTS:
                        event["fig"] = price_chart(client, event.get("symbol"))
                    asyncio.run_coroutine_threadsafe(queue.put(event), loop)
        except Exception as e:
            asyncio.run_coroutine_threadsafe(
                queue.put({"error" : str(e)}),
                loop
            )
        else:
            # Server ended the stream without an error
            asyncio.run_coroutine_threadsafe(queue.put({"error" : "stream closed"}), loop)
    thread = threading.Thread(target=producer, daemon=True)
    thread.start()

 # Clear the current feed
    yield Patch().clear(), PILL_SHOWN

    try:
        while True:
            event = await queue.get()

            if event.get("error"):
                yield html.Div(
                    f"Stream error: {event['error']}",
                    className="text-danger"
                ), PILL_HIDDEN
                break

            patch = Patch()
            patch.append(
                dbc.Col(
                    display_card(event),
                    xs=12,
                    sm=6,
                    lg=4
                )
            )

            yield patch, no_update

    finally:
        stop_event.set()


REPORT_BTN = {"type": "report-btn", "index": MATCH, "symbol": MATCH}
REPORT_DOWNLOAD = {"type": "report-download", "index": MATCH, "symbol": MATCH}


@callback(
    Output(REPORT_DOWNLOAD, "data"),
    Output(REPORT_BTN, "children"),
    Input(REPORT_BTN, "n_clicks"),
    State(REPORT_BTN, "id"),
    running=[(Output(REPORT_BTN, "disabled"), True, False)],
    prevent_initial_call=True
)
def download_report(n_clicks, button_id):
    symbol = button_id["symbol"]

    # Look up the report at click time: the presigned url expires after ~6 hours,
    # and a report_plan event can arrive before the PDF has finished rendering
    with FlexreportClient(os.getenv("FLEXREPORT_USER"), os.getenv("FLEXREPORT_PWD")) as client:
        report_data = client.reports.get([symbol], max_wait=0, progress=False)

    if not report_data["cached"]:
        return no_update, "Report not ready yet, try again"

    response = httpx.get(report_data["cached"][0]["url"])
    response.raise_for_status()
    return dcc.send_bytes(response.content, f"{symbol}.pdf"), "Download report"
