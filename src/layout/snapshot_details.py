"""Renders /get-company-snapshot for the More Info modal's Company Snapshot tab."""

import re

from dash import html, dcc
import dash_bootstrap_components as dbc

# The summary opens with the rating in bold, e.g. "- **BUY with medium conviction.**"
RATING = re.compile(r"\*\*\s*(STRONG BUY|BUY|HOLD|SELL|STRONG SELL)\b\s*(?:with\s+)?([^*]*?)\.?\s*\*\*", re.I)
RATING_COLORS = {"BUY": "success", "STRONG BUY": "success", "HOLD": "warning", "SELL": "danger", "STRONG SELL": "danger"}
VALUATION_COLORS = {"UNDERVALUED": "success", "OVERVALUED": "danger"}
SIGNAL_COLORS = {"bullish": "text-success", "bearish": "text-danger"}
HORIZONS = ["1M", "3M", "6M", "12M"]


def _section(title, *children):
    return html.Div([html.H6(title, className="fw-bold mt-3"), *children])


def _markdown(text):
    return dcc.Markdown(text, className="small") if text else None


def _num(value, digits=2):
    return f"{value:,.{digits}f}" if isinstance(value, (int, float)) else "–"


def _pct(value):
    if not isinstance(value, (int, float)):
        return html.Span("–")
    return html.Span(f"{value:+.1%}", className="text-success" if value >= 0 else "text-danger")


def _vs_price(close, level):
    if not all(isinstance(v, (int, float)) for v in (close, level)):
        return ""
    return " (price above)" if close >= level else " (price below)"


def _signal(value):
    return html.Span(str(value).capitalize(), className=SIGNAL_COLORS.get(str(value).lower(), "")) if value else "–"


def _table(header, rows):
    return dbc.Table(
        [html.Thead(html.Tr([html.Th(h) for h in header])), html.Tbody([html.Tr([html.Td(c) for c in r]) for r in rows])],
        size="sm", striped=True, className="small mb-0",
    )


def _facts(rows):
    """Label/value pairs as a compact two-column table."""
    return dbc.Table(
        html.Tbody([html.Tr([html.Th(label, className="fw-normal text-muted"), html.Td(value)]) for label, value in rows]),
        size="sm", borderless=True, className="small mb-0 w-auto",
    )


def _empty(message):
    return html.P(message, className="text-muted small mt-3")


def _summary_tab(company):
    if not company.get("summary"):
        return _empty("No summary for this company yet.")

    rating = RATING.search(company["summary"])
    header = []
    if rating:
        call = rating.group(1).upper()
        header = [html.Div(
            [
                html.Span("Flexreport Rating", className="small text-muted me-2"),
                dbc.Badge(call, color=RATING_COLORS.get(call, "secondary"), className="fs-6"),
                html.Span(rating.group(2), className="small text-muted ms-2") if rating.group(2) else None,
            ],
            className="d-flex align-items-center mt-3",
        )]

    return html.Div(header + [
        _section("Summary", _markdown(company["summary"])),
        _section("Investment thesis", _markdown(company.get("core_investment_thesis"))) if company.get("core_investment_thesis") else None,
        dbc.Row([
            dbc.Col(_section("Bull case", _markdown(company.get("bull_case"))), md=6) if company.get("bull_case") else None,
            dbc.Col(_section("Bear case", _markdown(company.get("bear_case"))), md=6) if company.get("bear_case") else None,
        ]),
    ])


def _price_tab(price, targets):
    performance = price.get("price_performance") or {}
    technicals = price.get("technical_indicators") or {}
    if not (price.get("summary") or performance or technicals):
        return _empty("No price data for this company yet.")

    children = [_section("Overview", _markdown(price.get("summary")))] if price.get("summary") else []

    if performance:
        children.append(_section("Performance", _table(HORIZONS, [[_pct(performance.get(h)) for h in HORIZONS]])))

    if technicals:
        t = technicals
        close = t.get("close")
        rsi_note = " · overbought" if t.get("overbought") else " · oversold" if t.get("oversold") else ""
        children.append(_section(
            f"Technical indicators{' · ' + t['date'] if t.get('date') else ''}",
            _facts([
                ("Close", _num(close)),
                ("50-day SMA", _num(t.get("50_sma")) + _vs_price(close, t.get("50_sma"))),
                ("200-day SMA", _num(t.get("200_sma")) + _vs_price(close, t.get("200_sma"))),
                ("RSI", _num(t.get("rsi"), 1) + rsi_note),
                ("MACD / signal", f"{_num(t.get('macd'), 3)} / {_num(t.get('macd_signal'), 3)}"),
                ("Bollinger bands", f"{_num(t.get('bb_lower'))} – {_num(t.get('bb_upper'))}"),
                ("Short-term signal", _signal(t.get("signal_type_short"))),
                ("Long-term signal", _signal(t.get("signal_type_long"))),
                ("Bollinger signal", _signal(t.get("bb_signal"))),
            ]),
        ))

    # Flexreport's own targets, only for covered companies
    target_rows = [[h, _num((v or {}).get("value"))] for h, v in (targets.get("targets") or {}).items() if (v or {}).get("value") is not None]
    if target_rows:
        children.append(_section("Flexreport price targets", _table(["Horizon", "Target"], target_rows), _markdown(targets.get("summary"))))

    return html.Div(children)


def _financial_tab(financial):
    if not financial:
        return _empty("No financial overview for this company yet.")

    children = []
    score = financial.get("piotroski_score")
    if isinstance(score, (int, float)):
        children.append(_section(
            f"Piotroski F-score: {score} / 9",
            dbc.Progress(value=score, max=9, color="success" if score >= 7 else "warning" if score >= 4 else "danger", style={"height": "8px"}),
        ))
    signal = financial.get("valuation_signal")
    if signal:
        children.append(_section(
            "Valuation",
            dbc.Badge(signal.replace("_", " ").capitalize(), color=VALUATION_COLORS.get(signal.upper(), "secondary")),
        ))
    if financial.get("variant_perception"):
        children.append(_section("Variant perception", _markdown(financial["variant_perception"])))
    return html.Div(children) if children else _empty("No financial overview for this company yet.")


def _consensus_tab(grades):
    ratings = grades.get("analyst_ratings") or []
    if not (grades.get("consensus_rating") or grades.get("summary") or ratings):
        return _empty("No analyst coverage for this company yet.")

    children = []
    if grades.get("consensus_rating"):
        children.append(html.Div(
            [html.Span("Consensus", className="small text-muted me-2"), dbc.Badge(grades["consensus_rating"], color="primary", className="fs-6")],
            className="d-flex align-items-center mt-3",
        ))
    if grades.get("summary"):
        children.append(_section("What changed", _markdown(grades["summary"])))
    if ratings:
        rows = [[r.get("Date", ""), r.get("Institution", ""), r.get("Rating", ""), r.get("Last Rating") or "Initiated"] for r in ratings]
        children.append(_section("Analyst ratings", _table(["Date", "Institution", "Rating", "Previous"], rows)))
    return html.Div(children)


def snapshot_details(snapshot: dict | None):
    """Four tabs: summary and rating, price, financials, Wall Street consensus."""
    if not snapshot:
        return _empty("The company snapshot isn't available for this ticker.")
    tabs = [
        ("Summary & Rating", _summary_tab(snapshot.get("company_summary") or {})),
        ("Price", _price_tab(snapshot.get("price_overview") or {}, snapshot.get("price_targets") or {})),
        ("Financials", _financial_tab(snapshot.get("financial_overview") or {})),
        ("Wall Street Consensus", _consensus_tab(snapshot.get("stock_grades_overview") or {})),
    ]
    return dbc.Tabs([dbc.Tab(body, label=label) for label, body in tabs], className="mt-3")
