"""Read a statement CSV into raw rows plus the metadata Bronze needs.

Values are never changed here: every cell is kept as the exact text in the file.
Turning text into dates and amounts is the format's job (formats.py).

Usage:
    python -m ingestion.extractors.statement path/to/statement.csv
"""
from __future__ import annotations

import csv
import hashlib
import io
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from ingestion.extractors.formats import ParseError, StatementFormat, detect_format

FIELD_SEPARATOR = "\x1f"  # ASCII unit separator: never appears in a CSV cell by accident


@dataclass(frozen=True)
class RawRow:
    row_number: int  # 1-based, header excluded; file line = row_number + 1
    values: dict[str, str]  # canonical column name -> exact text from the file
    row_sha256: str


@dataclass(frozen=True)
class MalformedLine:
    row_number: int
    cells: tuple[str, ...]
    reason: str


@dataclass(frozen=True)
class ExtractedStatement:
    path: Path
    statement_format: StatementFormat
    header: tuple[str, ...]  # exactly as written in the file
    encoding: str
    content_sha256: str
    size_bytes: int
    rows: tuple[RawRow, ...]
    malformed: tuple[MalformedLine, ...]
    blank_lines: int


def row_hash(format_name: str, cells: list[str]) -> str:
    joined = FIELD_SEPARATOR.join([format_name, *(c.strip() for c in cells)])
    return hashlib.sha256(joined.encode("utf-8")).hexdigest()


def decode(data: bytes) -> tuple[str, str]:
    """UTF-8 first (dropping Excel's BOM), then Windows-1252, which older exports use."""
    try:
        return data.decode("utf-8-sig"), "utf-8"
    except UnicodeDecodeError:
        pass
    try:
        return data.decode("cp1252"), "cp1252"
    except UnicodeDecodeError:
        raise ParseError("invalid_encoding", "file is neither UTF-8 nor Windows-1252") from None


def extract_statement(path: Path) -> ExtractedStatement:
    data = path.read_bytes()
    text, encoding = decode(data)
    reader = csv.reader(io.StringIO(text, newline=""))

    header = next(reader, None)
    if not header:
        raise ParseError("empty_file", f"{path.name} has no header row")
    fmt = detect_format(header)

    rows: list[RawRow] = []
    malformed: list[MalformedLine] = []
    blank_lines = 0
    for row_number, cells in enumerate(reader, start=1):
        if not cells or all(not c.strip() for c in cells):
            blank_lines += 1
            continue
        if len(cells) != len(fmt.columns):
            reason = f"expected {len(fmt.columns)} columns, got {len(cells)}"
            malformed.append(MalformedLine(row_number, tuple(cells), reason))
            continue
        rows.append(RawRow(row_number, dict(zip(fmt.columns, cells)), row_hash(fmt.name, cells)))

    return ExtractedStatement(
        path=path,
        statement_format=fmt,
        header=tuple(header),
        encoding=encoding,
        content_sha256=hashlib.sha256(data).hexdigest(),
        size_bytes=len(data),
        rows=tuple(rows),
        malformed=tuple(malformed),
        blank_lines=blank_lines,
    )


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__)
        return 2
    try:
        st = extract_statement(Path(argv[1]))
    except ParseError as err:
        print(f"REJECTED   {err}")
        return 1

    print(f"format     {st.statement_format.schema_version}")
    print(f"encoding   {st.encoding}")
    print(f"sha256     {st.content_sha256}")
    print(f"rows       {len(st.rows)}  (malformed {len(st.malformed)}, blank {st.blank_lines})")

    errors: Counter[str] = Counter()
    parsed = []
    for row in st.rows:
        try:
            parsed.append((row.row_number, st.statement_format.parse(row.values)))
        except ParseError as err:
            errors[err.rule] += 1
    print(f"parsed     {len(parsed)}")
    for rule, count in sorted(errors.items()):
        print(f"  {rule:<17}{count}")

    print("\nfirst rows, standardised:")
    for n, t in parsed[:3]:
        print(f"  {n:>3}  {t.posting_date}  {t.amount_cents / 100:>11,.2f}  {t.balance_cents / 100:>11,.2f}  {t.description}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))