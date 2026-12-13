"""Tahmin CSV'sini biçimlendirilmiş Excel şablonuna aktarır."""

import csv
from datetime import datetime, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile
from xml.etree import ElementTree as xml
from zipfile import ZIP_DEFLATED, ZipFile


NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
SHEET = "xl/worksheets/sheet1.xml"
TABLE = "xl/tables/table1.xml"
TEXT_FIELDS = {"mmsi", "kaynak_mmsi", "yon", "durum"}
EXCEL_EPOCH = datetime(1899, 12, 30, tzinfo=timezone.utc)
LAST_ROW = 1_048_576


def add_cell(row, address, style, field, value):
    attributes = {"r": address, "s": style}
    if field in TEXT_FIELDS:
        attributes["t"] = "inlineStr"
        cell = xml.SubElement(row, NS + "c", attributes)
        inline = xml.SubElement(cell, NS + "is")
        xml.SubElement(inline, NS + "t").text = value
        return
    if field.endswith("_utc"):
        stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=timezone.utc)
        value = repr((stamp - EXCEL_EPOCH).total_seconds() / 86400)
    cell = xml.SubElement(row, NS + "c", attributes)
    xml.SubElement(cell, NS + "v").text = value


def write_excel(csv_path, output_path):
    with csv_path.open(encoding="utf-8-sig", newline="") as source:
        reader = csv.reader(source)
        fields = next(reader)
        name = "excel_ais.xlsx" if "kalkis_utc" in fields else "excel_ornek.xlsx"
        with ZipFile(Path(__file__).with_name(name)) as template:
            sheet = xml.fromstring(template.read(SHEET))
            table = xml.fromstring(template.read(TABLE))
            body = sheet.find(NS + "sheetData")
            sample = body.find(NS + "row[@r='6']")
            styles = [(cell.get("r")[:-1], cell.get("s", "0")) for cell in sample]
            if len(styles) != len(fields):
                raise ValueError("Tahmin sütunları Excel şablonuyla eşleşmiyor.")
            body.remove(sample)
            last_row = 5
            for last_row, values in enumerate(reader, start=6):
                if last_row > LAST_ROW:
                    raise ValueError("Tahmin sayısı Excel'in satır sınırını aşıyor.")
                row = xml.SubElement(body, NS + "row", {
                    **sample.attrib, "r": str(last_row),
                })
                for (column, style), field, value in zip(styles, fields, values):
                    add_cell(row, f"{column}{last_row}", style, field, value)
            table_range = f"B5:{styles[-1][0]}{last_row}"
            table.set("ref", table_range)
            table.find(NS + "autoFilter").set("ref", table_range)
            dimension = sheet.find(NS + "dimension")
            if dimension is not None:
                dimension.set("ref", f"A1:{styles[-1][0]}{last_row}")

            with NamedTemporaryFile(dir=output_path.parent, suffix=".xlsx", delete=False) as staging:
                temporary = Path(staging.name)
            try:
                with ZipFile(temporary, "w", ZIP_DEFLATED) as workbook:
                    for entry in template.namelist():
                        if entry == SHEET:
                            contents = xml.tostring(sheet, encoding="utf-8", xml_declaration=True)
                        elif entry == TABLE:
                            contents = xml.tostring(table, encoding="utf-8", xml_declaration=True)
                        else:
                            contents = template.read(entry)
                        workbook.writestr(entry, contents)
                temporary.replace(output_path)
            finally:
                temporary.unlink(missing_ok=True)
