# Flexreport Live Feed

A real-time stock event dashboard built with [Dash](https://dash.plotly.com/) and the [`flexreportfinance`](https://pypi.org/project/flexreportfinance/) Python client.

## 1. What this is

Sign in, pick one or more event types in the topic menu, and the app opens a live stream from the Flexreport Finance API and adds a card to the feed as each event arrives.

## 2. How to run

You need Docker and a Flexreport Finance account. If you don't have one, register for free at https://app.flexreportfinapi.com/register-api.

1. Create a `.env` file in the project root with a secret key for the session cookie:

   ```
   DASH_SECRET_KEY=<output of: python -c "import secrets; print(secrets.token_hex(32))">
   ```

   `.env` is git-ignored. Don't commit it. Flexreport credentials don't go here: each user signs in in the app.

2. Build and start the app:

   ```bash
   docker compose up --build
   ```

3. Open http://localhost:8000, sign in (or sign up) with your Flexreport Finance account or with Google, and pick one or more topics in the **Live Event Menu** that opens.

Cards only arrive while there are events to stream, so most topics are quiet outside US market hours. The intraday charts also need a trading day: on weekends and holidays, gainer and loser cards show without a chart.

## 3. How to understand the app

```
src/
├── main.py                        # creates the Dash app, sets the layout, registers the callbacks and routes
├── auth/
│   └── auth.py                    # who is signed in: one FlexreportClient per browser session
├── layout/
│   ├── stream_layout.py           # serve_layout(), topic modal, toolbar, feed, Live pill, and display_card()
│   ├── signin_details.py          # sign-in / sign-up modal and the header's account line
│   ├── event_details.py           # the full update: the More Info modal's Current tab
│   └── snapshot_details.py        # the company snapshot: the More Info modal's Company Snapshot tab
└── data_handlers/
    ├── stream_callbacks.py        # the streaming callback, intraday charts, report buttons, modals
    └── auth_callbacks.py          # sign in, sign up, forgot password, and the /logout route
```

### `main.py`

Creates the app, sets `app.server.secret_key` (from `DASH_SECRET_KEY`), sets `app.layout = serve_layout`, registers the `/report/<symbol>` (`open_report`), `/logout`, `/login/google` and `/login/google/callback` routes on `app.server`, wraps `app.server.wsgi_app` in Werkzeug's `ProxyFix` (see Google sign-in below), and imports `stream_callbacks` and `auth_callbacks`. That import runs the `@callback` decorators, which add the callbacks to Dash's global callback list. The app picks them up when it starts. `shared_storage=LocalSharedStorage()` is required for streaming callbacks over HTTP.

`app.layout` is the function `serve_layout`, not its result, so Dash builds the layout on every page load for that browser's session.

### `auth/auth.py`

Each signed-in browser gets a `FlexreportClient` kept in server memory (`CLIENTS`), keyed by a random id (`sid`). The browser's Flask session cookie carries only that id and the email. The password never goes back to the browser, and the client renews its own bearer token. `sign_in` checks the credentials right away (the client is otherwise lazy), `sign_out` closes the client and clears the session, and `current_client()` returns this browser's client or `None`.

Google sign-in ends with a Flexreport token, not a password, so `sign_in_with_google(code)` trades the code at `/auth/google/exchange` and keeps a `GoogleClient`: a `FlexreportClient` that holds that token instead of fetching one. It can't renew the token, so when it expires (`exp` in the token) `current_client()` returns `None` and the sign-in modal comes back. The email shown in the header comes from the exchange response or the token's claims. Because the clients live in one process's memory, this needs the single gunicorn worker, and a restart signs everyone out.

### `layout/stream_layout.py`

- `TOPIC_OPTIONS`: the event types in the topic modal's checklist (label shown, topic sent to the API). `report_plan` is not one of them: the app always subscribes to it in the background.
- `REPORT_EVENTS`: the filing and earnings events a research report is written from (8-K, 10-Q, transcript, earnings announcement, investor presentation).
- `serve_layout()`: a full-width Bootstrap layout plus two modals, built per page load. The app is always rendered; the sign-in modal covers it while signed out, and the sign-in callback closes it, so signing in needs no reload. Dash also calls it once at startup without a request (to check callback ids); it returns the full layout then.
  - The header holds the title, the Live pill (`live-pill`) and, on the right, `account-bar`: the signed-in email and a **Sign out** link.
  - Below it, the toolbar (`FEED_TOOLBAR`) has three buttons. **Symbols** (`symbols-btn`) and **Topics** (`topics-btn`) each open a popover with a checklist of what has arrived (`ticker-filter`, `event-filter`); they're disabled until the first card arrives. **Edit feed** (`edit-feed`) reopens the topic modal.
  - Then the card grid (`card-container`).
  - `topic_modal(is_open)` (**Live Event Menu**): the **Include prior events** switch (`past-event-switch`), the topic checklist (`event-type`) and **Apply** (`apply-topics`). It starts open when the user is already signed in; otherwise it opens once the sign-in modal closes.
  - Four `dcc.Store`s back the feed: `applied-topics` holds the topics being streamed, `applied-history` whether the past 12 hours were loaded, `report-ready` the tickers whose report plan has arrived, and `feed-index` one `{symbol, event}` entry per card.
- `display_card(record, index)`: turns one event into a card face. It adds a chart if the event carries one. The footer always has a **More Info** button, and for `REPORT_EVENTS` a report button, which starts disabled as "Creating new report…". The card's modal is sent empty: the browser only gets each event's full content when someone opens it.
- `modal_body(record, index)`: the modal's two tabs, **Current** (the event) and **Company Snapshot** (a placeholder until the tab is opened). Built by `fill_modal` on first open.

### `layout/signin_details.py`

`signin_modal(is_open, error)`: a modal with **Sign in** and **Sign up** tabs, an alert for errors (`error` shows a message from the last page load, such as a failed Google sign-in), a **Forgot password?** button, and a **Sign in / Sign up with Google** button on each tab. Both Google buttons are links to `/login/google`: the backend finds or creates the account, so it's one flow. It has a static backdrop and no close button, so only signing in closes it. `account_bar(email)` is the header's account line.

### `layout/snapshot_details.py`

`snapshot_details(snapshot)` renders `/get-company-snapshot` as four tabs. `fill_snapshot` fetches it the first time someone opens a card's Company Snapshot tab:

- **Summary & Rating:** the Flexreport rating badge (read from the bold call that opens the summary, e.g. "**BUY with medium conviction.**"), the summary, the investment thesis, and the bull and bear cases side by side.
- **Price:** the price overview, 1M/3M/6M/12M performance, the technical indicators, and Flexreport's price targets when the company is covered.
- **Financials:** the Piotroski F-score (out of 9), the valuation signal, and the variant perception.
- **Wall Street Consensus:** the consensus rating, what changed, and the recent analyst ratings.

A tab with no data says so. If the snapshot couldn't be fetched, the whole tab says it isn't available.

### `layout/event_details.py`

`event_details(record)` builds the body of the More Info modal: key facts, every prose section (rendered as Markdown), every list (takeaways, metrics, flags), the numbered `source_urls` that the `[n]` citations refer to, the news articles, and links to the source documents (SEC filing, IR document, IR page). Fields it doesn't know are still shown, so new event types appear in full.

### `data_handlers/stream_callbacks.py`

**`stream_new_events`: the live feed.** An `async` generator callback (a Dash streaming callback) that runs each time the applied topics change:

1. If nothing is selected, it clears the feed and hides the pill. This guard matters: the client streams *every* topic when `topics` is empty.
2. It looks up `current_client()` before starting anything: the session is only readable during the request, not from the producer thread. If the user is signed out (for example, the server restarted), it reopens the sign-in modal and stops.
3. It checks `/is-market-open` and, when US markets are closed, shows a warning banner (`market-banner`) above the feed: cards will be sparse. The banner sits outside the card grid, so clearing the feed doesn't remove it. If the check fails, there's no banner.
4. It then starts two background threads, because the client's calls are blocking:
   - `load_history` (only when **Include prior events** is on) fetches the past ~12 hours (the API's event cache) with `/get-realtime-events`, one call per topic. It reshapes those flat events to match the stream's `payload` nesting, sorts them oldest first, keeps only the newest `MAX_CARDS`, tags them `history`, and fetches each card's chart (`enrich`, one call per card, four at a time).
   - `stream_live` opens `client.events.stream(topics=selected + ["report_plan"])` right away, so nothing published while history loads is missed. One connection carries both the cards and the report plans.

   Each thread fills its own `asyncio.Queue`. The callback drains the history queue first, then switches to the live one, so the feed stays in time order. With prior events off, it reads the live queue from the start. An event that arrives from both (published while history loaded) is shown once. A past filing's report is already written, so its card gets an enabled **Download Report** button straight away (`display_card(..., live_report=False)`). That button has its own id type (`history-report-btn`), so `sync_report_buttons` never disables it.
5. The callback clears the feed and both stores, shows the Live pill, then waits on the queues and yields a `Patch()` that appends one card per event. A `Patch` sends only the new card to the browser instead of re-sending the whole feed.
   - The feed holds at most `MAX_CARDS` (60). Past that, the same `Patch` deletes the oldest card, and its `feed-index` entry goes too.
   - The event behind each card is kept on the server (`remember`, keyed by the card's index) for its modal. Dropped cards are forgotten, and the store is capped at 2,000 events across all users.
   - A `report_plan` event doesn't get a card: its ticker is appended to `report-ready`.
   - A new `REPORT_EVENTS` card for a ticker that was already ready removes it from `report-ready`, because a new report is now being written.
   - Each card's `dbc.Col` gets an id carrying its symbol and event type, and an entry is appended to `feed-index`.
   - The two stores are updated with `set_props`, not declared as `Output`s. Dash holds back any callback whose input is an output of a callback that is still running, and this callback runs for as long as the stream is open, so callbacks listening to a declared output would never fire.
6. Applying new topics or closing the tab cancels the callback. The `finally` block sets `stop_event` so the thread exits at its next event.

**`price_chart`: intraday charts.** For `biggest_mover` and `biggest_loser` events, the producer calls `/detect-intraday-outlier-jumps` and builds a Plotly line of the 1-minute closes, with the z-score on hover. If there's no intraday data (the endpoint returns 404), the card shows without a chart.

**`sync_report_buttons`: report readiness.** Runs whenever `report-ready` changes and sets every report button (`ALL`) at once: "Open report" if its ticker is in the store, otherwise disabled with "Creating new report…". A button's state depends only on its ticker.

**Toolbar filters.** A `clientside_callback` runs in the browser whenever `feed-index` or either filter changes. It builds the Ticker and Event type options (with card counts) from the card ids, hides the cards that don't match (`ALL` card styles), and shows "No cards match the current filters" when none do. Because it reruns on every new card, cards that arrive while a filter is set obey it. It also disables the **Symbols** and **Topics** buttons while the feed is empty and labels them with the number of active picks (e.g. "Symbols (2)"). When the feed is emptied (new topics), it resets the filters.

**More Info modals.** Cards don't carry their modal's content, which keeps each card at about 3 KB plus its chart.

- A `clientside_callback` (`MATCH`) opens the modal straight away with a spinner, without a server thread. `dbc.Modal` closes itself.
- `fill_modal` runs on the same click (first open only). It reads the event back from the server-side store and returns `modal_body`. If the event has been dropped (e.g. after a restart), it says the update is no longer available.
- `fill_snapshot` runs the first time the Company Snapshot tab is opened, and calls `/get-company-snapshot` with the user's client. Cards whose snapshot nobody opens cost no API call.

**`open_report`: report PDFs.** A plain Flask route that answers 401 when signed out, not a Dash callback: a Dash callback can't redirect the browser. Each report button is a link to `/report/<symbol>` that opens in a new tab. The route calls `client.reports.get([symbol])` and redirects to the presigned URL, which serves `application/pdf` with no attachment header, so the browser shows the PDF inline instead of downloading it. Because the tab opens straight from the click, popup blockers don't stop it. The route looks the report up at click time, not when the card arrives, for two reasons: the URL expires after about 6 hours, and a `report_plan` event can arrive before the PDF has finished rendering. In that case the tab shows "Report not ready yet, try again".

**Topic modal and Apply.** Picking topics doesn't touch the server: these `clientside_callback`s run in the browser.

- The topic modal opens when the sign-in modal closes (so a new sign-in is asked for its first topics) and from **Edit feed**, and closes on **Apply**. If the sign-in modal comes back (signed out mid-stream), it closes so the two don't stack.
- **Apply** copies the checklist into `applied-topics` and the switch into `applied-history`, which starts (or restarts) the stream once.
- **Apply** is disabled while both the topics and the switch match what the feed is already streaming. Applying an empty selection clears the feed.

### `data_handlers/auth_callbacks.py`

**`authenticate`: one callback for all three buttons** (sign in, create account, forgot password), so the modal and the alert each have a single writer. Emails and passwords are `State`, so typing doesn't fire it, and Enter in a password field submits. While it runs, the submit buttons are disabled.

- **Sign in:** `auth.sign_in`. On success it closes the modal, clears the password fields, and fills the account line. A 400/401 shows "Invalid email or password".
- **Sign up:** `flexreportfinance.register`, then signs the new account in. If the API rejects the registration (e.g. email taken), its message is shown. If the account can't sign in yet (e.g. the email must be confirmed first), it says so and switches to the Sign in tab.
- **Forgot password:** `request_reset_password` with the Sign in email. It shows the same message whether or not the account exists, so the form doesn't reveal which emails are registered.

**Google sign-in: two Flask routes.** The **Sign in / Sign up with Google** buttons link to `/login/google`. The browser has to leave the page for Google and come back, which a Dash callback can't do.

1. `google_login` (`/login/google`): sends the browser to the backend's `/auth/google/login`, with `next` (the URL to come back to) and `product_type=web`. It also marks the session as mid-sign-in.
2. The backend signs in with Google, finds or creates the account, and redirects to `/login/google/callback?fr_auth=<one-time code>`.
3. `google_callback`: trades the code for a token (`sign_in_with_google`) and redirects to `/`, where `serve_layout` sees the session and leaves the modal closed. If the backend sent back an error (`?fr_auth_error=…`, e.g. cancelled at Google), the code is invalid or expired, or the browser never started a sign-in (a link carrying someone else's code), it redirects with an error that the modal shows once.

The backend only sends the browser back to a `next` URL whose origin it allows (`safe_next`); anything else goes to its own web app (`WEB_ROOT_URL`) instead. This app's origin (e.g. `http://localhost:8000` locally, and the public URL in production) has to be in the backend's `GOOGLE_SIGNIN_RETURN_ORIGINS` (a comma-separated list of origins, set on the API service). Behind the load balancer, which terminates HTTPS, `ProxyFix` trusts its `X-Forwarded-Proto`, so the callback URL is built with `https`.

**`logout`:** a Flask route that signs out and redirects to `/`. The reload also cancels the running stream.

The modal only hides the app: the server is what enforces sign-in, in the stream callback and in `open_report`.

### Serving

The `Dockerfile` runs gunicorn with **one worker and 8 threads**:

- **One worker:** the streams, `LocalSharedStorage`, and the signed-in clients (`auth.CLIENTS`) live in a single process. To scale past one worker or container, switch to the Redis shared storage (`DASH_SHARED_STORAGE=redis://...`), move the signed-in sessions to a shared store (a client object can't be shared, so that means encrypted credentials or API tokens), and give every worker the same `DASH_SECRET_KEY`.
- **8 threads:** with the Flask backend, the browser polls for streamed frames, and each poll, page load, and report download needs a free thread.
