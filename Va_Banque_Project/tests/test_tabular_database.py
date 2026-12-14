import csv
import sqlite3

from openpyxl import Workbook

from shared.tabular_database import import_csv, import_workbook


def test_csv_import_preserves_legacy_encoding_and_large_fields(tmp_path):
    source_path = tmp_path / "source.csv"
    database_path = tmp_path / "source.sqlite3"
    with source_path.open("w", encoding="cp1250", newline="") as source_file:
        writer = csv.writer(source_file)
        writer.writerow(("name", "geometry"))
        writer.writerow(("Zażółć", "P" * 140_000))

    import_csv(source_path, database_path)

    with sqlite3.connect(database_path) as connection:
        row = connection.execute(
            'SELECT "name", "geometry" FROM "records"'
        ).fetchone()
    assert row == ("Zażółć", "P" * 140_000)


def test_workbook_import_creates_a_table_for_each_sheet(tmp_path):
    source_path = tmp_path / "source.xlsx"
    database_path = tmp_path / "source.sqlite3"
    workbook = Workbook()
    first_sheet = workbook.active
    first_sheet.title = "Element facts"
    first_sheet.append(("number", "name"))
    first_sheet.append((1, "Hydrogen"))
    second_sheet = workbook.create_sheet("Examples")
    second_sheet.append(("value",))
    second_sheet.append(("sample",))
    workbook.save(source_path)
    workbook.close()

    import_workbook(source_path, database_path)

    with sqlite3.connect(database_path) as connection:
        assert connection.execute(
            'SELECT "name" FROM "Element_facts" WHERE "number" = "1"'
        ).fetchone() == ("Hydrogen",)
        assert connection.execute(
            'SELECT "value" FROM "Examples"'
        ).fetchone() == ("sample",)
