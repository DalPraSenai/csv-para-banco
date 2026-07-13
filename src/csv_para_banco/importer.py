from __future__ import annotations

import csv
import io
import sqlite3
from collections import Counter
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Sequence


SUPPORTED_ENCODINGS = ("utf-8-sig", "utf-8", "cp1252", "latin-1")
SUPPORTED_DELIMITERS = (",", ";", "\t", "|")
RESERVED_TABLES = {"_csv_imports", "_csv_columns"}


class CsvImportError(Exception):
    """Raised when a CSV cannot be safely imported."""


@dataclass(frozen=True)
class ImportResult:
    csv_path: Path
    table_name: str
    rows_imported: int
    columns: tuple[str, ...]
    encoding: str
    delimiter: str


def quote_identifier(identifier: str) -> str:
    if identifier == "":
        raise CsvImportError("Identificador SQL vazio.")
    return '"' + identifier.replace('"', '""') + '"'


def collect_csv_files(inputs: Iterable[Path], recursive: bool = False) -> list[Path]:
    csv_files: list[Path] = []

    for raw_path in inputs:
        path = raw_path.expanduser()
        if path.is_file():
            if path.suffix.lower() != ".csv":
                raise CsvImportError(f"Arquivo nao e CSV: {path}")
            csv_files.append(path.resolve())
            continue

        if path.is_dir():
            pattern = "**/*.csv" if recursive else "*.csv"
            csv_files.extend(sorted(item.resolve() for item in path.glob(pattern) if item.is_file()))
            continue

        raise CsvImportError(f"Caminho nao encontrado: {path}")

    if not csv_files:
        raise CsvImportError("Nenhum arquivo CSV encontrado.")

    return csv_files


def table_name_for(csv_path: Path, mode: str = "file") -> str:
    if mode == "file":
        table_name = csv_path.name
    elif mode == "stem":
        table_name = csv_path.stem
    else:
        raise CsvImportError(f"Modo de nome de tabela invalido: {mode}")

    if not table_name:
        raise CsvImportError(f"Nome de tabela vazio para {csv_path}")
    if table_name in RESERVED_TABLES:
        raise CsvImportError(
            f"O nome {table_name!r} e reservado para metadados. Use outro nome de arquivo."
        )
    return table_name


def convert_csvs(
    inputs: Iterable[Path],
    db_path: Path,
    *,
    recursive: bool = False,
    if_exists: str = "replace",
    encoding: str = "auto",
    delimiter: str = "auto",
    table_name_mode: str = "file",
) -> list[ImportResult]:
    csv_files = collect_csv_files(inputs, recursive=recursive)
    table_names = [table_name_for(path, table_name_mode) for path in csv_files]
    duplicated_names = sorted(name for name, count in Counter(table_names).items() if count > 1)
    if duplicated_names:
        duplicated = ", ".join(repr(name) for name in duplicated_names)
        raise CsvImportError(
            "Mais de um CSV geraria a mesma tabela: "
            f"{duplicated}. Renomeie os arquivos ou importe separadamente."
        )

    db_path = db_path.expanduser().resolve()
    db_path.parent.mkdir(parents=True, exist_ok=True)

    results: list[ImportResult] = []
    with closing(sqlite3.connect(db_path)) as conn:
        ensure_metadata_tables(conn)
        for csv_path, table_name in zip(csv_files, table_names, strict=True):
            result = import_csv_file(
                conn,
                csv_path,
                table_name=table_name,
                if_exists=if_exists,
                encoding=encoding,
                delimiter=delimiter,
            )
            results.append(result)

    return results


def import_csv_file(
    conn: sqlite3.Connection,
    csv_path: Path,
    *,
    table_name: str | None = None,
    if_exists: str = "replace",
    encoding: str = "auto",
    delimiter: str = "auto",
) -> ImportResult:
    if if_exists not in {"replace", "append", "fail"}:
        raise CsvImportError(f"Valor invalido para if_exists: {if_exists}")

    csv_path = csv_path.expanduser().resolve()
    if not csv_path.is_file():
        raise CsvImportError(f"CSV nao encontrado: {csv_path}")

    table_name = table_name or table_name_for(csv_path, "file")
    detected_encoding = detect_encoding(csv_path, encoding)
    raw_text = csv_path.read_text(encoding=detected_encoding)
    detected_delimiter = detect_delimiter(raw_text, delimiter)
    original_headers, db_columns, rows = parse_csv(raw_text, detected_delimiter, csv_path)

    with conn:
        ensure_metadata_tables(conn)
        prepare_user_table(conn, table_name, db_columns, if_exists)
        insert_rows(conn, table_name, db_columns, rows)

        if if_exists == "replace":
            conn.execute('DELETE FROM "_csv_columns" WHERE table_name = ?', (table_name,))
            conn.execute('DELETE FROM "_csv_imports" WHERE table_name = ?', (table_name,))

        import_id = insert_import_metadata(
            conn,
            table_name=table_name,
            csv_path=csv_path,
            encoding=detected_encoding,
            delimiter=detected_delimiter,
            row_count=len(rows),
        )
        insert_column_metadata(conn, import_id, table_name, db_columns, original_headers)

    return ImportResult(
        csv_path=csv_path,
        table_name=table_name,
        rows_imported=len(rows),
        columns=tuple(db_columns),
        encoding=detected_encoding,
        delimiter=visible_delimiter(detected_delimiter),
    )


def detect_encoding(csv_path: Path, requested: str) -> str:
    if requested.lower() != "auto":
        return requested

    data = csv_path.read_bytes()
    for encoding in SUPPORTED_ENCODINGS:
        try:
            data.decode(encoding)
        except UnicodeDecodeError:
            continue
        return encoding

    return "latin-1"


def detect_delimiter(raw_text: str, requested: str) -> str:
    requested = normalize_requested_delimiter(requested)
    if requested != "auto":
        return requested

    sample = raw_text[:8192]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters="".join(SUPPORTED_DELIMITERS))
        return dialect.delimiter
    except csv.Error:
        pass

    first_line = sample.splitlines()[0] if sample.splitlines() else ""
    counts = {delimiter: first_line.count(delimiter) for delimiter in SUPPORTED_DELIMITERS}
    delimiter, count = max(counts.items(), key=lambda item: item[1])
    return delimiter if count > 0 else ","


def normalize_requested_delimiter(value: str) -> str:
    if value == r"\t":
        return "\t"
    return value


def parse_csv(
    raw_text: str,
    delimiter: str,
    csv_path: Path,
) -> tuple[list[str], list[str], list[tuple[str, ...]]]:
    reader = csv.reader(io.StringIO(raw_text), delimiter=delimiter)
    csv_rows = list(reader)

    if not csv_rows:
        raise CsvImportError(f"CSV sem cabecalho: {csv_path}")

    header = list(csv_rows[0])
    data_rows = [list(row) for row in csv_rows[1:]]
    max_columns = max([len(header), *(len(row) for row in data_rows)], default=0)
    if max_columns == 0:
        raise CsvImportError(f"CSV sem colunas: {csv_path}")

    original_headers = header + [""] * (max_columns - len(header))
    db_columns = make_unique_column_names(header, max_columns)

    normalized_rows: list[tuple[str, ...]] = []
    for row in data_rows:
        normalized = row[:max_columns] + [""] * max(0, max_columns - len(row))
        normalized_rows.append(tuple(normalized))

    return original_headers, db_columns, normalized_rows


def make_unique_column_names(header: Sequence[str], max_columns: int) -> list[str]:
    columns: list[str] = []
    used: set[str] = set()

    for index in range(max_columns):
        if index < len(header):
            original = header[index]
            candidate = original if original.strip() else f"_blank_{index + 1}"
        else:
            candidate = f"_extra_{index - len(header) + 1}"

        unique = candidate
        suffix = 2
        while unique.casefold() in used:
            unique = f"{candidate}_{suffix}"
            suffix += 1

        used.add(unique.casefold())
        columns.append(unique)

    return columns


def ensure_metadata_tables(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS "_csv_imports" (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            table_name TEXT NOT NULL,
            original_file_name TEXT NOT NULL,
            original_path TEXT NOT NULL,
            encoding TEXT NOT NULL,
            delimiter TEXT NOT NULL,
            rows_imported INTEGER NOT NULL,
            imported_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS "_csv_columns" (
            import_id INTEGER NOT NULL,
            table_name TEXT NOT NULL,
            column_position INTEGER NOT NULL,
            column_name TEXT NOT NULL,
            original_header TEXT NOT NULL,
            header_was_changed INTEGER NOT NULL,
            PRIMARY KEY (import_id, column_position),
            FOREIGN KEY (import_id) REFERENCES "_csv_imports" (id)
        )
        """
    )


def prepare_user_table(
    conn: sqlite3.Connection,
    table_name: str,
    columns: Sequence[str],
    if_exists: str,
) -> None:
    exists = table_exists(conn, table_name)

    if exists and if_exists == "fail":
        raise CsvImportError(f'Tabela "{table_name}" ja existe.')

    if exists and if_exists == "replace":
        conn.execute(f"DROP TABLE {quote_identifier(table_name)}")
        exists = False

    if exists and if_exists == "append":
        current_columns = get_table_columns(conn, table_name)
        if list(columns) != current_columns:
            raise CsvImportError(
                f'Tabela "{table_name}" ja existe, mas as colunas sao diferentes. '
                "Use --if-exists replace ou ajuste o CSV."
            )
        return

    column_sql = ", ".join(f"{quote_identifier(column)} TEXT" for column in columns)
    conn.execute(f"CREATE TABLE {quote_identifier(table_name)} ({column_sql})")


def table_exists(conn: sqlite3.Connection, table_name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
        (table_name,),
    ).fetchone()
    return row is not None


def get_table_columns(conn: sqlite3.Connection, table_name: str) -> list[str]:
    rows = conn.execute(f"PRAGMA table_info({quote_identifier(table_name)})").fetchall()
    return [row[1] for row in rows]


def insert_rows(
    conn: sqlite3.Connection,
    table_name: str,
    columns: Sequence[str],
    rows: Sequence[Sequence[str]],
) -> None:
    if not rows:
        return

    column_sql = ", ".join(quote_identifier(column) for column in columns)
    placeholders = ", ".join("?" for _ in columns)
    conn.executemany(
        f"INSERT INTO {quote_identifier(table_name)} ({column_sql}) VALUES ({placeholders})",
        rows,
    )


def insert_import_metadata(
    conn: sqlite3.Connection,
    *,
    table_name: str,
    csv_path: Path,
    encoding: str,
    delimiter: str,
    row_count: int,
) -> int:
    cursor = conn.execute(
        """
        INSERT INTO "_csv_imports" (
            table_name,
            original_file_name,
            original_path,
            encoding,
            delimiter,
            rows_imported,
            imported_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            table_name,
            csv_path.name,
            str(csv_path),
            encoding,
            visible_delimiter(delimiter),
            row_count,
            datetime.now(timezone.utc).isoformat(timespec="seconds"),
        ),
    )
    return int(cursor.lastrowid)


def insert_column_metadata(
    conn: sqlite3.Connection,
    import_id: int,
    table_name: str,
    db_columns: Sequence[str],
    original_headers: Sequence[str],
) -> None:
    rows = [
        (
            import_id,
            table_name,
            position + 1,
            column_name,
            original_headers[position],
            int(column_name != original_headers[position]),
        )
        for position, column_name in enumerate(db_columns)
    ]
    conn.executemany(
        """
        INSERT INTO "_csv_columns" (
            import_id,
            table_name,
            column_position,
            column_name,
            original_header,
            header_was_changed
        )
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        rows,
    )


def visible_delimiter(delimiter: str) -> str:
    if delimiter == "\t":
        return r"\t"
    return delimiter
