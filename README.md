# Flexreport Live Feed

A real-time stock event dashboard built with [Dash](https://dash.plotly.com/) and the [`flexreportfinance`](https://pypi.org/project/flexreportfinance/) Python client.

## 1. What this is

Pick one or more event types in the sidebar, and the app opens a live stream from the Flexreport Finance API and adds a card to the feed as each event arrives.

## 2. How to run

You need Docker and a Flexreport Finance account. If you don't have one, register for free at https://app.flexreportfinapi.com/register-api.

1. Create a `.env` file in the project root with your credentials:

   ```
   FLEXREPORT_USER=you@example.com
   FLEXREPORT_PWD=your-password
   ```

   `.env` is git-ignored. Don't commit it.

2. Build and start the app:

   ```bash
   docker compose up --build
   ```

3. Open http://localhost:8000 and pick one or more topics in the sidebar.

Cards only arrive while there are events to stream, so most topics are quiet outside US market hours. The intraday charts also need a trading day: on weekends and holidays, gainer and loser cards show without a chart.

## 3. How to understand the app

```
src/
├── main.py                        # creates the Dash app, sets the layout, registers the callbacks
├── layout/
│   └── stream_layout.py           # sidebar, feed, Live pill, and display_card()
└── data_handlers/
    └── stream_callbacks.py        # the streaming callback, intraday charts, report downloads
```

### `main.py`

Creates the app, sets `app.layout`, and imports `stream_callbacks`. That import runs the `@callback` decorators, which add the callbacks to Dash's global callback list. The app picks them up when it starts. `shared_storage=LocalSharedStorage()` is required for streaming callbacks over HTTP.

### `layout/stream_layout.py`

- `TOPIC_OPTIONS`: the event types in the sidebar dropdown (label shown, topic sent to the API).
- `LAYOUT`: a two-column Bootstrap layout. The sidebar holds the multi-select dropdown (`event-type`); the feed holds the title, the Live pill (`live-pill`), and the card grid (`card-container`).
- `display_card(record)`: turns one event into a card. It adds a chart if the event carries one, and a download button for `report_plan` events.

### `data_handlers/stream_callbacks.py`

**`stream_new_events`: the live feed.** An `async` generator callback (a Dash streaming callback) that runs each time the dropdown value changes:

1. If nothing is selected, it clears the feed and hides the pill. This guard matters: the client streams *every* topic when `topics` is empty.
2. Otherwise it starts a background thread (`producer`) that opens `client.events.stream(topics=...)` and puts each event on an `asyncio.Queue`. The thread is needed because the client's stream is blocking.
3. The callback clears the feed, shows the Live pill, then waits on the queue and yields a `Patch()` that appends one card per event. A `Patch` sends only the new card to the browser instead of re-sending the whole feed.
4. Changing the selection or closing the tab cancels the callback. The `finally` block sets `stop_event` so the thread exits at its next event.

**`price_chart`: intraday charts.** For `biggest_mover` and `biggest_loser` events, the producer calls `/detect-intraday-outlier-jumps` and builds a Plotly line of the 1-minute closes, with the z-score on hover. If there's no intraday data (the endpoint returns 404), the card shows without a chart.

**`download_report`: report PDFs.** A pattern-matching callback (`MATCH`), so each card's button drives only its own `dcc.Download`. On click it calls `client.reports.get([symbol])`, fetches the PDF from the presigned URL, and sends it to the browser with `dcc.send_bytes`. It looks the report up at click time, not when the card arrives, for two reasons: the URL expires after about 6 hours, and a `report_plan` event can arrive before the PDF has finished rendering. In that case the button says "Report not ready yet, try again".

### Serving

The `dockerfile` runs gunicorn with **one worker and 8 threads**:

- **One worker:** the streams and `LocalSharedStorage` live in a single process. To scale past one worker or container, switch to the Redis shared storage (`DASH_SHARED_STORAGE=redis://...`) and set a shared `secret_key`.
- **8 threads:** with the Flask backend, the browser polls for streamed frames, and each poll, page load, and report download needs a free thread.
