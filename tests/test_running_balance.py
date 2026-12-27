"""Synthetic regression tests for the explicitly enabled candidate."""
from __future__ import annotations

import pytest

from pdf_parse_guard.config import GuardProfile
from pdf_parse_guard.rules import PageContext, build_default_registry

HEADERS = ["Date", "Currency", "Debit", "Credit", "Balance"]
PARAMS = {
    "enabled": True,
    "headers": HEADERS,
    "currency": "USD",
    "order": "ascending",
    "decimal_format": "dot_2",
}
ANCHOR = ["2026-01-01", "USD", "0", "10.00", "100.00"]
HEALTHY = ["2026-01-02", "USD", "20.01", "10.00", "89.99"]
DRIFTED = ["2026-01-02", "USD", "20.01", "10.00", "90.00"]


def _table(rows, headers=HEADERS):
    return "<table>" + "".join(
        "<tr>" + "".join(f"<{t}>{cell}</{t}>" for cell in row) + "</tr>"
        for t, row in [("th", headers)] + [("td", row) for row in rows]
    ) + "</table>"


def _find(raw, params=PARAMS, *, html_tables=False, disabled=()):
    ctx = PageContext(html_tables=[raw]) if html_tables else PageContext(parsed_md=raw, parsed_text=raw)
    profile = GuardProfile({"rules": {"params": {"running_balance": params}}}) if params is not None else None
    return [f for f in build_default_registry().evaluate(ctx, engine="mineru", profile=profile, disabled=set(disabled))
            if f.rule_id == "running_balance"]


@pytest.mark.parametrize("html_tables", [True, False])
def test_detect_exact_cent_drift_and_keep_report_minimal(html_tables):
    hits = _find(_table([ANCHOR, DRIFTED]), html_tables=html_tables)
    assert len(hits) == 1
    assert "table 1, row 3" in hits[0].message
    assert "+0.01" in hits[0].message
    assert all(v not in hits[0].message for v in ["2026-01-01", "100.00", "90.00", "20.01"])
    assert hits[0].snippets == []
    assert hits[0].severity == "warn"


def test_healthy_negative_balance_and_exact_large_decimals():
    assert not _find(_table([ANCHOR, HEALTHY]))
    a = ["2026-01-01", "USD", "0", "0", "999999999999999999.99"]
    b = ["2026-01-02", "USD", "999999999999999999.99", "0.01", "0.01"]
    c = ["2026-01-03", "USD", "0.02", "0", "-0.01"]
    assert not _find(_table([a, b, c]))


@pytest.mark.parametrize("params", [None, {}, {"enabled": True}, {**PARAMS, "enabled": False},
                                      {**PARAMS, "enabled": "true"}, {**PARAMS, "order": "descending"},
                                      {**PARAMS, "decimal_format": "comma_2"},
                                      {**PARAMS, "headers": ["Date", "Currency", "Debit", "Debit", "Balance"]}])
def test_opt_in_and_explicit_semantics_required(params):
    assert not _find(_table([ANCHOR, DRIFTED]), params)


def test_first_row_anchors_not_validates_and_no_cross_table_comparison():
    assert not _find(_table([DRIFTED]))
    assert not _find(_table([ANCHOR]) + _table([DRIFTED]))
    no_header = _table([DRIFTED]).replace("<tr>" + "".join(f"<th>{h}</th>" for h in HEADERS) + "</tr>", "")
    assert not _find(_table([ANCHOR]) + no_header, html_tables=True)
    assert not _find(_table([ANCHOR, DRIFTED]), disabled=["running_balance"])


@pytest.mark.parametrize("bad", [
    ["2026-01-02", "USD", "", "0", "89.99"],
    ["2026-01-02", "USD", "-1", "0", "89.99"],
    ["2026-01-02", "USD", "+1", "0", "89.99"],
    ["2026-01-02", "USD", "1", "-1", "89.99"],
    ["2026-01-02", "USD", "1,00", "0", "89.99"],
    ["2026-01-02", "USD", "1,000.00", "0", "89.99"],
    ["2026-01-02", "USD", "1.001", "0", "89.99"],
    ["2026-01-02", "USD", "1e2", "0", "89.99"],
    ["2026-01-02", "USD", "NaN", "0", "89.99"],
    ["2026-01-02", "EUR", "20.01", "10.00", "90.00"],
    ["2026-02-30", "USD", "20.01", "10.00", "90.00"],
    ["02/01/2026", "USD", "20.01", "10.00", "90.00"],
    ["2026-01-02", "USD", "20.01", "90.00"],
    ["2026-01-02", "USD", "20.01", "10.00", "90.00", "extra"],
    HEADERS,
])
def test_unknown_row_breaks_continuity_then_reanchors(bad):
    anchor2 = ["2026-01-03", "USD", "0", "20", "300.00"]
    drift2 = ["2026-01-04", "USD", "2.00", "0", "298.01"]
    hits = _find(_table([ANCHOR, bad, anchor2, drift2]))
    assert len(hits) == 1
    assert "row 5" in hits[0].message


def test_blank_is_zero_only_when_explicit_never_both_blank():
    row = ["2026-01-02", "USD", "", "1", "100.99"]
    assert not _find(_table([ANCHOR, row]))
    assert len(_find(_table([ANCHOR, row]), {**PARAMS, "blank_is_zero": True})) == 1
    both = ["2026-01-02", "USD", "", "", "101.00"]
    assert not _find(_table([ANCHOR, both]), {**PARAMS, "blank_is_zero": True})


def test_out_of_order_table_is_not_checked_even_if_first_pair_drifts():
    reverse = ["2025-01-01", "USD", "0", "0", "20"]
    assert not _find(_table([ANCHOR, DRIFTED, reverse]))


@pytest.mark.parametrize("raw", [
    _table([ANCHOR, DRIFTED], ["Date", "Currency", "Debit", "Debit", "Balance"]),
    _table([ANCHOR, DRIFTED], ["Date", "Currency", "Credit", "Debit", "Balance"]),
    _table([ANCHOR, DRIFTED], ["Date", "Currency", "Sales", "Tax", "Total"]),
    _table([ANCHOR, DRIFTED]).replace("<td>20.01", "<td rowspan='2'>20.01"),
    _table([ANCHOR, DRIFTED]).replace("<td>20.01", "<td colspan='2'>20.01"),
    _table([ANCHOR, DRIFTED]).replace("<td>20.01", "<td colspan='0'>20.01"),
    _table([ANCHOR, DRIFTED]).replace("<td>20.01", "<td><table><tr><td>20.01</td></tr></table>"),
    _table([ANCHOR, DRIFTED]).replace("</td>", "", 1),
    _table([ANCHOR, DRIFTED]).replace("<td>20.01</td>", "<td><b>20.01</b></td>"),
])
def test_unmapped_or_structurally_uncertain_tables_do_not_report(raw):
    assert not _find(raw)


WIDE_HEADERS = ["Day", "Ref", "Description", "Withdraw", "Deposit", "Running", "Channel", "Note", "Region", "Type"]
WIDE_PARAMS = {
    "enabled": True, "headers": WIDE_HEADERS, "currency": "USD", "declared_currency_only": True,
    "order": "ascending", "decimal_format": "dot_2_grouped", "date_format": "mm_dd", "year": 2026,
    "preamble_rows": 1, "blank_is_zero": True,
    "columns": {"date": "Day", "debit": "Withdraw", "credit": "Deposit", "balance": "Running"},
}
WIDE_ANCHOR = ["02-06", "fake-ref", "fictional", "0", "", "53,638.13", "a", "b", "c", "d"]
WIDE_HEALTHY = ["02-07", "fake-ref-2", "fictional", "1,234.56", "500.50", "52,904.07", "a", "b", "c", "d"]
WIDE_DRIFTED = [*WIDE_HEALTHY[:5], "52,904.08", *WIDE_HEALTHY[6:]]


def _wide_table(rows):
    return _table(rows, WIDE_HEADERS).replace(
        "<table>", '<table><tr><th colspan="10">Synthetic statement heading</th></tr>', 1
    )


def test_wide_explicit_mapping_and_merged_leading_preamble():
    assert not _find(_wide_table([WIDE_ANCHOR, WIDE_HEALTHY]), WIDE_PARAMS)
    hits = _find(_wide_table([WIDE_ANCHOR, WIDE_DRIFTED]), WIDE_PARAMS)
    assert len(hits) == 1
    assert "table 1, row 4" in hits[0].message
    assert "+0.01" in hits[0].message
    assert "fake-ref" not in hits[0].message and "52,904.08" not in hits[0].message


@pytest.mark.parametrize("override", [
    {"columns": None}, {"year": None}, {"preamble_rows": 0}, {"declared_currency_only": False},
    {"columns": {"date": "Day", "debit": "Withdraw", "credit": "Withdraw", "balance": "Running"}},
    {"columns": {"date": "Day", "debit": "Withdraw", "credit": "Deposit", "balance": "Unknown"}},
    {"decimal_format": "dot_2"}, {"date_format": "iso"}, {"preamble_rows": True},
])
def test_wide_requires_all_declared_semantics(override):
    assert not _find(_wide_table([WIDE_ANCHOR, WIDE_DRIFTED]), {**WIDE_PARAMS, **override})


@pytest.mark.parametrize("raw_change", [
    ('colspan="10"', 'colspan="9"'), ('colspan="10"', 'colspan="10" rowspan="2"'),
    ('<td>500.50', '<td colspan="2">500.50'),
    ('<tr><td>02-07', '<tr hidden><td>02-07'),
    ('<td>500.50', '<td style="display:none">500.50'),
    ('<td>500.50', '<td aria-hidden="true">500.50'),
    ('52,904.08', '5,29,04.08'), ('52,904.08', '52.904,08'), ('02-07', '02-30'),
])
def test_wide_unsupported_or_ambiguous_format_skips(raw_change):
    raw = _wide_table([WIDE_ANCHOR, WIDE_DRIFTED]).replace(*raw_change)
    assert not _find(raw, WIDE_PARAMS)


def test_backwards_date_in_otherwise_invalid_row_rejects_table():
    invalid = ["2025-01-01", "EUR", "not an amount", "", "xx"]
    assert not _find(_table([ANCHOR, DRIFTED, invalid]))
    invalid_wide = ["01-01", *WIDE_HEALTHY[1:3], "bad", *WIDE_HEALTHY[4:]]
    assert not _find(_wide_table([WIDE_ANCHOR, WIDE_DRIFTED, invalid_wide]), WIDE_PARAMS)
