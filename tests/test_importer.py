from __future__ import annotations

import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from csv_para_banco.importer import convert_csvs, quote_identifier


class CsvParaBancoTests(unittest.TestCase):
    def test_imports_semicolon_csv_using_file_name_as_table_name(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            csv_path = tmp_path / "clientes.csv"
            db_path = tmp_path / "banco.sqlite"
            csv_path.write_text(
                "Nome;Idade;Cidade\nAna;30;Sao Paulo\nBia;25;Rio\n",
                encoding="utf-8",
            )

            results = convert_csvs([csv_path], db_path)

            self.assertEqual(results[0].table_name, "clientes.csv")
            self.assertEqual(results[0].rows_imported, 2)

            with closing(sqlite3.connect(db_path)) as conn:
                rows = conn.execute(
                    'SELECT "Nome", "Idade", "Cidade" FROM "clientes.csv" ORDER BY rowid'
                ).fetchall()
                meta = conn.execute(
                    'SELECT table_name, original_file_name, rows_imported FROM "_csv_imports"'
                ).fetchone()

            self.assertEqual(rows, [("Ana", "30", "Sao Paulo"), ("Bia", "25", "Rio")])
            self.assertEqual(meta, ("clientes.csv", "clientes.csv", 2))

    def test_keeps_all_cells_when_header_has_duplicate_blank_and_extra_cells(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            csv_path = tmp_path / "duplicadas.csv"
            db_path = tmp_path / "banco.sqlite"
            csv_path.write_text("Nome,Nome,,Valor\nA,B,C,10,extra\n", encoding="utf-8")

            convert_csvs([csv_path], db_path)

            with closing(sqlite3.connect(db_path)) as conn:
                columns = [
                    row[1]
                    for row in conn.execute(
                        f"PRAGMA table_info({quote_identifier('duplicadas.csv')})"
                    ).fetchall()
                ]
                row = conn.execute(
                    'SELECT "Nome", "Nome_2", "_blank_3", "Valor", "_extra_1" '
                    'FROM "duplicadas.csv"'
                ).fetchone()
                column_meta = conn.execute(
                    'SELECT column_name, original_header, header_was_changed '
                    'FROM "_csv_columns" ORDER BY column_position'
                ).fetchall()

            self.assertEqual(columns, ["Nome", "Nome_2", "_blank_3", "Valor", "_extra_1"])
            self.assertEqual(row, ("A", "B", "C", "10", "extra"))
            self.assertEqual(
                column_meta,
                [
                    ("Nome", "Nome", 0),
                    ("Nome_2", "Nome", 1),
                    ("_blank_3", "", 1),
                    ("Valor", "Valor", 0),
                    ("_extra_1", "", 1),
                ],
            )

    def test_imports_directory_with_multiple_csv_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            db_path = tmp_path / "banco.sqlite"
            (tmp_path / "clientes.csv").write_text("Nome\nAna\n", encoding="utf-8")
            (tmp_path / "produtos.csv").write_text("Produto\nPneu\n", encoding="utf-8")

            results = convert_csvs([tmp_path], db_path)

            self.assertEqual([result.table_name for result in results], ["clientes.csv", "produtos.csv"])
            with closing(sqlite3.connect(db_path)) as conn:
                tables = {
                    row[0]
                    for row in conn.execute(
                        "SELECT name FROM sqlite_master WHERE type = 'table'"
                    ).fetchall()
                }

            self.assertIn("clientes.csv", tables)
            self.assertIn("produtos.csv", tables)


if __name__ == "__main__":
    unittest.main()
