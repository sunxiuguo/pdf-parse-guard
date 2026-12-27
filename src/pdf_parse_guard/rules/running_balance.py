"""Opt-in conservation check for explicitly mapped transaction HTML tables."""
from __future__ import annotations

import re
from datetime import date
from decimal import Decimal, localcontext
from typing import Any

from .base import WARN, Finding, Rule, RuleRegistry
from .context import PageContext
from .html_table import HTML_TABLE_RE, HtmlTableGridParser

RULE_ID = "running_balance"
_AMOUNT = re.compile(r"-?[0-9]{1,18}(?:\.[0-9]{1,2})?")
_GROUPED_AMOUNT = re.compile(r"-?[0-9]{1,3}(?:,[0-9]{3}){1,5}(?:\.[0-9]{1,2})?")
_ISO_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_MONTH_DAY = re.compile(r"[0-9]{2}-[0-9]{2}")


class _FlatTable(HtmlTableGridParser):
    """Reuse the grid only for explicitly closed, unmerged transaction rows."""

    _parents = {
        "table": {None},
        "thead": {"table"},
        "tbody": {"table"},
        "tfoot": {"table"},
        "tr": {"table", "thead", "tbody", "tfoot"},
        "th": {"tr"},
        "td": {"tr"},
    }

    def __init__(self, width: int, preamble_rows: int) -> None:
        super().__init__()
        self.width = width
        self.preamble_rows = preamble_rows
        self.stack: list[str] = []
        self.valid = True
        self.row_count = 0
        self.table_count = 0
        self.cell_count = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        parent = self.stack[-1] if self.stack else None
        if parent not in self._parents.get(tag, set()):
            self.valid = False
        if any(k in {"hidden", "style", "aria-hidden"} for k, _ in attrs):
            self.valid = False
        if tag in {"td", "th"}:
            self.cell_count += 1
            spans = [(k, v) for k, v in attrs if k in {"rowspan", "colspan"}]
            ad = dict(spans)
            expected_colspan = str(self.width) if self.row_count <= self.preamble_rows else "1"
            if (ad.get("rowspan", "1") != "1"
                    or ad.get("colspan", "1") != expected_colspan
                    or len(ad) != len(spans)):
                self.valid = False
        if tag == "table":
            self.table_count += 1
        if tag == "tr":
            self.row_count += 1
            self.cell_count = 0
        self.stack.append(tag)
        super().handle_starttag(tag, attrs)

    def handle_endtag(self, tag: str) -> None:
        if not self.stack or self.stack[-1] != tag:
            self.valid = False
        else:
            self.stack.pop()
        if tag == "tr" and self.row_count <= self.preamble_rows and self.cell_count != 1:
            self.valid = False
        super().handle_endtag(tag)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.valid = False

    def handle_data(self, data: str) -> None:
        if data.strip() and (not self.stack or self.stack[-1] not in {"td", "th"}):
            self.valid = False
        super().handle_data(data)


def _amount(text: str, *, allow_negative: bool, grouped: bool) -> Decimal | None:
    if not _AMOUNT.fullmatch(text) and not (grouped and _GROUPED_AMOUNT.fullmatch(text)):
        return None
    if not allow_negative and text.startswith("-"):
        return None
    return Decimal(text.replace(",", ""))


def _parse_date(text: str, date_format: str, year: int | None) -> date | None:
    if date_format == "mm_dd":
        if not _MONTH_DAY.fullmatch(text):
            return None
        text = f"{year:04d}-{text}"
    if not _ISO_DATE.fullmatch(text):
        return None
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def _parse_row(
    row: list[str], *, width: int, columns: dict[str, int], currency: str,
    blank_is_zero: bool, grouped: bool, day: date | None,
) -> tuple[Decimal, Decimal, Decimal] | None:
    if len(row) != width or day is None:
        return None
    if "currency" in columns and row[columns["currency"]] != currency:
        return None
    debit, credit = row[columns["debit"]], row[columns["credit"]]
    if blank_is_zero and (debit or credit):
        debit = debit or "0"
        credit = credit or "0"
    out = _amount(debit, allow_negative=False, grouped=grouped)
    inc = _amount(credit, allow_negative=False, grouped=grouped)
    balance = _amount(row[columns["balance"]], allow_negative=True, grouped=grouped)
    if out is None or inc is None or balance is None:
        return None
    return out, inc, balance


def _rule_running_balance(ctx: PageContext, params: dict[str, Any]) -> list[Finding]:
    # Candidate status does not disable registry evaluation by itself.
    headers = params.get("headers")
    currency = params.get("currency")
    blank_is_zero = params.get("blank_is_zero", False)
    decimal_format = params.get("decimal_format")
    date_format = params.get("date_format", "iso")
    year = params.get("year")
    preamble_rows = params.get("preamble_rows", 0)
    declared_currency = params.get("declared_currency_only", False)
    if (
        params.get("enabled") is not True
        or params.get("order") != "ascending"
        or decimal_format not in ("dot_2", "dot_2_grouped")
        or date_format not in ("iso", "mm_dd")
        or (date_format == "mm_dd" and (type(year) is not int or not 1 <= year <= 9999))
        or (date_format == "iso" and year is not None)
        or not isinstance(headers, list)
        or not 4 <= len(headers) <= 50
        or not all(isinstance(h, str) and h.strip() == h and h for h in headers)
        or len({h.casefold() for h in headers}) != len(headers)
        or not isinstance(currency, str)
        or not re.fullmatch(r"[A-Z]{3}", currency)
        or not isinstance(blank_is_zero, bool)
        or not isinstance(declared_currency, bool)
        or type(preamble_rows) is not int
        or not 0 <= preamble_rows <= 5
    ):
        return []

    roles = ("date", "debit", "credit", "balance") if declared_currency else (
        "date", "currency", "debit", "credit", "balance"
    )
    mapping = params.get("columns")
    if mapping is None:
        if len(headers) != 5 or declared_currency:
            return []
        mapping = dict(zip(("date", "currency", "debit", "credit", "balance"), headers))
    if (not isinstance(mapping, dict) or set(mapping) != set(roles)
            or not all(isinstance(v, str) and v in headers for v in mapping.values())
            or len(set(mapping.values())) != len(roles)):
        return []
    columns = {role: headers.index(name) for role, name in mapping.items()}

    findings: list[Finding] = []
    for table_no, raw in enumerate(ctx.html_tables or HTML_TABLE_RE.findall(ctx.parsed_md), 1):
        parser = _FlatTable(len(headers), preamble_rows)
        try:
            parser.feed(raw)
            parser.close()
        except Exception:
            continue
        if (not parser.valid or parser.stack or parser.table_count != 1
                or parser.row_count != len(parser.rows) or len(parser.rows) <= preamble_rows):
            continue
        if parser.rows[preamble_rows] != headers:
            continue
        rows = parser.rows[preamble_rows + 1:]
        dates = [
            _parse_date(row[columns["date"]], date_format, year)
            if len(row) > columns["date"] else None for row in rows
        ]
        # Visible backwards dates contradict the declared order even when other cells are invalid.
        visible_dates = [day for day in dates if day is not None]
        if any(a > b for a, b in zip(visible_dates, visible_dates[1:])):
            continue
        previous: Decimal | None = None
        with localcontext() as arithmetic:
            # 18 integer + 2 fractional digits, plus carry/sign in three-term sums.
            arithmetic.prec = 64
            for row_no, (row, day) in enumerate(zip(rows, dates), preamble_rows + 2):
                transaction = _parse_row(
                    row, width=len(headers), columns=columns, currency=currency,
                    blank_is_zero=blank_is_zero, grouped=decimal_format == "dot_2_grouped", day=day,
                )
                if transaction is None:
                    previous = None
                    continue
                debit, credit, balance = transaction
                if previous is not None:
                    difference = balance - (previous + credit - debit)
                    if difference:
                        findings.append(Finding(
                            RULE_ID, "Running balance mismatch", WARN,
                            f"HTML table {table_no}, row {row_no}: balance discrepancy {difference:+.2f}. "
                            "Verify against the source document.",
                        ))
                previous = balance
    return findings


def register_running_balance_rule(registry: RuleRegistry) -> None:
    registry.register(Rule(
        RULE_ID, "table", WARN,
        "Opt-in same-currency running balance conservation for explicitly mapped unmerged transaction rows.",
        _rule_running_balance, layer="table_grid", status="candidate",
    ))
