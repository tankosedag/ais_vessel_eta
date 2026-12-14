"""Geçmiş AIS seferlerini rota, yön ve kilometreye göre ortalar."""

import argparse
import csv
import json
import math
import sqlite3
from collections import defaultdict
from pathlib import Path
from statistics import mean
from tempfile import TemporaryDirectory

from ais_rota import fit_route, read_tracks
from rota_gpkg import write_route_geopackage


HERE = Path(__file__).resolve().parent
KEY_FIELDS = ("kaynak_mmsi", "yon", "oynatilan_sefer_utc", "km")
MODEL_FIELDS = (
    *KEY_FIELDS, "beklenen_gecis_sn", "beklenen_kalan_sn", "egitim_seferi_sayisi",
)


def csv_rows(path, fields):
    with path.open(encoding="utf-8-sig", newline="") as source:
        reader = csv.DictReader(source)
        missing = set(fields) - set(reader.fieldnames or ())
        if missing:
            raise ValueError(f"{path.name} eksik sütun içeriyor. {', '.join(sorted(missing))}")
        for line, row in enumerate(reader, start=2):
            if any(row[field] is None or not row[field].strip() for field in fields):
                raise ValueError(f"{path.name} satır {line} boş alan içeriyor.")
            yield line, row


def key_for(row):
    km = int(row["km"])
    if km < 1:
        raise ValueError("Kilometre değeri pozitif bir tam sayı olmalı.")
    return (row["kaynak_mmsi"], row["yon"], row["oynatilan_sefer_utc"], km)


def seconds(value):
    number = float(value)
    if not math.isfinite(number) or number < 0:
        raise ValueError(f"Süre sonlu ve sıfır veya daha büyük olmalı. Girilen değer {value}")
    return number


def train(training_path, model_path):
    observations = defaultdict(dict)
    extra_fields = ("egitim_seferi_utc", "gecis_suresi_sn", "toplam_sure_sn")
    for line, row in csv_rows(training_path, (*KEY_FIELDS, *extra_fields)):
        key = key_for(row)
        training_trip = row["egitim_seferi_utc"]
        if training_trip == key[2]:
            raise ValueError(f"Satır {line} oynatılan seferi eğitimde kullanıyor.")
        group = observations[key]
        if training_trip in group:
            raise ValueError(f"Satır {line} aynı eğitim seferini ikinci kez içeriyor.")
        passage = seconds(row["gecis_suresi_sn"])
        total = seconds(row["toplam_sure_sn"])
        if passage > total:
            raise ValueError(f"Satır {line} geçiş süresi toplam sefer süresinden büyük.")
        group[training_trip] = (passage, total - passage)
    if not observations:
        raise ValueError("Eğitim dosyasında geçiş kaydı bulunamadı.")
    with model_path.open("w", encoding="utf-8", newline="") as output:
        writer = csv.writer(output)
        writer.writerow(MODEL_FIELDS)
        for key, group in sorted(observations.items()):
            timings = group.values()
            expected_passage = mean(passage for passage, _ in timings)
            expected_remaining = mean(remaining for _, remaining in timings)
            writer.writerow((*key, round(expected_passage, 3),
                             round(expected_remaining, 3), len(group)))
    return len(observations)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--egitim", type=Path, default=HERE / "egitim_gecisleri.csv")
    parser.add_argument("--ais", type=Path, nargs="+", help="Geçmiş ham AIS CSV dosyaları")
    parser.add_argument("--model", type=Path)
    parser.add_argument("--mmsi", help="Sadece bu geminin kayıtlarını kullan")
    parser.add_argument("--aralik-m", type=float, default=1000)
    parser.add_argument("--liman-yaricapi-m", type=float, default=550)
    parser.add_argument("--maks-bosluk-dk", type=float, default=30)
    parser.add_argument("--liman-a", type=float, nargs=2, metavar=("ENLEM", "BOYLAM"))
    parser.add_argument("--liman-b", type=float, nargs=2, metavar=("ENLEM", "BOYLAM"))
    args = parser.parse_args()
    try:
        if args.ais:
            output = args.model or Path("rota_modeli.json")
            qgis_output = output.with_name(f"{output.stem}_qgis.gpkg")
            inputs = {path.resolve() for path in args.ais}
            outputs = {output.resolve(), qgis_output.resolve()}
            if len(outputs) != 2 or inputs & outputs:
                raise ValueError("Model, GeoPackage ve ham AIS dosyaları için ayrı yollar kullan.")
            limits = (args.aralik_m, args.liman_yaricapi_m, args.maks_bosluk_dk)
            if any(not math.isfinite(value) or value <= 0 for value in limits):
                raise ValueError("Aralık, yarıçap ve kayıt boşluğu pozitif olmalı.")
            if bool(args.liman_a) != bool(args.liman_b):
                raise ValueError("Koordinat giriyorsan iki limanı da belirt.")
            ports = (args.liman_a, args.liman_b) if args.liman_a else None
            if ports and any(not (-90 <= lat <= 90 and -180 <= lon <= 180) for lat, lon in ports):
                raise ValueError("Liman koordinatlarını enlem boylam sırasıyla gir.")
            tracks = read_tracks(args.ais, args.mmsi)
            model = fit_route(tracks, args.aralik_m, args.liman_yaricapi_m,
                              60 * args.maks_bosluk_dk, ports)
            with TemporaryDirectory(dir=output.parent) as staging:
                staged_json = Path(staging) / output.name
                staged_gpkg = Path(staging) / qgis_output.name
                staged_json.write_text(json.dumps(model, ensure_ascii=False, indent=2), encoding="utf-8")
                write_route_geopackage(model, staged_gpkg)
                staged_gpkg.replace(qgis_output)
                staged_json.replace(output)
            for name, (lat, lon) in zip(("A", "B"), model["terminals"]):
                print(f"Liman {name} yaklaşık konum: {lat:.5f}, {lon:.5f}")
            counts = model["trip_counts"]
            print(f"Eğitim seferleri: A → B {counts[0]}, B → A {counts[1]}")
            print(f"Rota modeli yazıldı. {output}")
            print(f"QGIS katmanları yazıldı. {qgis_output}")
        else:
            output = args.model or Path("sure_modeli.csv")
            if args.egitim.resolve() == output.resolve():
                raise ValueError("Eğitim ve model dosyaları için ayrı yollar kullan.")
            count = train(args.egitim, output)
            print(f"{count} geçiş profili yazıldı. {output}")
    except (OSError, ValueError, sqlite3.Error) as error:
        parser.exit(1, f"Hata: {error}\n")


if __name__ == "__main__":
    main()
