from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .importer import CsvImportError, convert_csvs


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="csv-para-banco",
        description="Converte CSVs exportados do Excel em um banco SQLite.",
    )
    parser.add_argument(
        "inputs",
        nargs="+",
        help="Arquivo(s) CSV ou pasta(s) contendo CSVs.",
    )
    parser.add_argument(
        "-o",
        "--output",
        required=True,
        help="Caminho do banco SQLite que sera criado ou atualizado.",
    )
    parser.add_argument(
        "--recursive",
        action="store_true",
        help="Procura arquivos CSV dentro de subpastas.",
    )
    parser.add_argument(
        "--if-exists",
        choices=["replace", "append", "fail"],
        default="replace",
        help="O que fazer se a tabela ja existir. Padrao: replace.",
    )
    parser.add_argument(
        "--encoding",
        default="auto",
        help="Encoding do CSV. Use auto, utf-8-sig, utf-8, cp1252 ou latin-1.",
    )
    parser.add_argument(
        "--delimiter",
        default="auto",
        help=r"Separador do CSV. Use auto, ',', ';', '|', '\\t'.",
    )
    parser.add_argument(
        "--table-name-mode",
        choices=["file", "stem"],
        default="file",
        help="file usa clientes.csv; stem usa clientes. Padrao: file.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        results = convert_csvs(
            inputs=[Path(item) for item in args.inputs],
            db_path=Path(args.output),
            recursive=args.recursive,
            if_exists=args.if_exists,
            encoding=args.encoding,
            delimiter=args.delimiter,
            table_name_mode=args.table_name_mode,
        )
    except CsvImportError as exc:
        print(f"Erro: {exc}", file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"Erro de arquivo: {exc}", file=sys.stderr)
        return 1

    print(f"Banco SQLite: {Path(args.output).resolve()}")
    for result in results:
        print(
            f"- {result.csv_path.name} -> tabela "
            f'"{result.table_name}" ({result.rows_imported} linhas, '
            f"{len(result.columns)} colunas, encoding {result.encoding})"
        )
    return 0
