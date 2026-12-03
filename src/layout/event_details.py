"""Renders the complete body of one event for the More Info modal."""

from dash import html, dcc
import dash_bootstrap_components as dbc

# Scalar fields shown as a small "key facts" table at the top
FACT_FIELDS = ["doc_type", "document_date", "date", "page_count", "piotroski_score", "valuation_signal"]

# Prose fields in reading order; any other string field is still shown, after these
PROSE_ORDER = [
    "summary", "change_summary", "significant_changes", "investment_thesis_impact",
    "guidance_commentary", "market_context_alignment",
    "variant_perception", "narrative_vs_numbers", "revenue_quality", "margin_structure",
    "earnings_quality", "return_on_capital", "balance_sheet_health", "capital_allocation",
    "peer_relative_positioning", "fundamental_risks",
]
PROSE_LAST = ["recommendation"]

# Lists of strings in reading order; any other list of strings is still shown, after these
LIST_ORDER = ["key_takeaways", "reported_metrics", "flags", "key_financials", "key_ratios"]

DOC_LINKS = [("document_url", "Document"), ("source_url", "Investor relations page"), ("sec_link", "SEC filing")]

# Numeric fields sent as strings, shown as percentages by _marketdata
MARKET_DATA = ["intraday_return"]

SKIP = {
    "symbol", "event_type", "timestamp", "report_inputs_key", "market_data", "report", "fig",
    "title", "source_urls", "news_sources", "image", "company_snapshot",
    *FACT_FIELDS, *MARKET_DATA, *(key for key, _ in DOC_LINKS),
}


def _label(key: str) -> str:
    return key.replace("_", " ").capitalize()


def _link(text, url):
    return html.A(text, href=url, target="_blank", rel="noopener noreferrer")


def _section(title, *children):
    return html.Div([html.H6(title, className="fw-bold mt-3"), *children])


def _facts(payload):
    rows = [
        html.Tr([html.Th(_label(key), className="fw-normal text-muted"), html.Td(str(payload[key]))])
        for key in FACT_FIELDS
        if payload.get(key) not in (None, "")
    ]
    if not rows:
        return []
    return [dbc.Table(html.Tbody(rows), size="sm", borderless=True, className="mb-0 w-auto")]


def _prose(payload):
    strings = [k for k, v in payload.items() if isinstance(v, str) and v.strip() and k not in SKIP]
    known = [k for k in PROSE_ORDER if k in strings]
    last = [k for k in PROSE_LAST if k in strings]
    other = [k for k in strings if k not in known and k not in last]
    return [_section(_label(k), dcc.Markdown(payload[k], className="small")) for k in known + other + last]

def _marketdata(payload):
    sections = []
    for key in MARKET_DATA:
        try:
            value = float(payload[key])  # sent as a long decimal string
        except (KeyError, TypeError, ValueError):
            continue
        sections.append(_section(_label(key), html.P(f"{value:.2%}", className="small mb-0")))
    return sections


def _lists(payload):
    lists = [
        k for k, v in payload.items()
        if isinstance(v, list) and v and all(isinstance(i, str) for i in v) and k not in SKIP
    ]
    ordered = [k for k in LIST_ORDER if k in lists] + [k for k in lists if k not in LIST_ORDER]
    return [
        _section(_label(k), html.Ul([html.Li(item) for item in payload[k]], className="small mb-0"))
        for k in ordered
    ]


def _citations(payload):
    sources = [s for s in payload.get("source_urls") or [] if isinstance(s, dict) and s.get("url")]
    if not sources:
        return []
    items = [
        html.Li([f"[{s.get('n', i + 1)}] ", _link(s.get("title") or s["url"], s["url"])])
        for i, s in enumerate(sources)
    ]
    return [_section("Sources", html.Ul(items, className="list-unstyled small mb-0"))]


def _news(payload):
    news = payload.get("news_sources")
    if isinstance(news, dict):  # eps_release wraps the list: {"sources": [...]}
        news = news.get("sources")
    news = [n for n in news or [] if isinstance(n, dict) and n.get("url")]
    if not news:
        return []

    items = []
    for n in news:
        meta = " · ".join(str(x) for x in (n.get("publisher"), n.get("published_date")) if x)
        text = n.get("article_text") or n.get("text")
        items.append(html.Li([
            _link(n.get("title") or n["url"], n["url"]),
            html.Div(meta, className="text-muted") if meta else None,
            html.Div(text, className="text-muted fst-italic") if text else None,
        ], className="mb-2"))
    return [_section("News sources", html.Ul(items, className="list-unstyled small mb-0"))]


def _documents(payload):
    title = payload.get("title")
    links = []
    for key, label in DOC_LINKS:
        if not payload.get(key):
            continue
        # ir_publication carries the document's title, which is sometimes just its url
        if key == "document_url" and title and not title.startswith("http"):
            label = f"Document: {title}"
        links.append(html.Li(_link(label, payload[key])))
    if not links:
        return []
    return [_section("Source documents", html.Ul(links, className="list-unstyled small mb-0"))]


def event_details(record: dict):
    # The stream nests fields under "payload"; the REST endpoint returns them flat
    payload = record.get("payload") or record
    children = (
        _facts(payload) + _prose(payload) + _lists(payload) + _marketdata(payload)
        + _citations(payload) + _news(payload) + _documents(payload)
    )
    return children or [html.P("No further details for this update.", className="text-muted")]
