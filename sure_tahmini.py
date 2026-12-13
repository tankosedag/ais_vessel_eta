"""Kilometre geçişinde erken/geç farkını ve tahmini varış süresini hesaplar."""

import argparse
import csv
import json
from pathlib import Path

from ais_rota import LocalPlane, Point, crossings, observed_trips, read_tracks, split_on_gaps, utc_label
from excel_cikti import write_excel
from model_egit import HERE, KEY_FIELDS, MODEL_FIELDS, csv_rows, key_for, seconds


RESULT_FIELDS = (
    *KEY_FIELDS, "gercek_gecis_sn", "beklenen_gecis_sn", "fark_sn", "durum",
    "tahmini_kalan_sn", "kalkistan_tahmini_varis_sn", "egitim_seferi_sayisi",
)


def prediction(actual, expected, remaining):
    difference = round(actual - expected, 3)
    if abs(difference) < 0.5:
        status = "zamanında"
    else:
        status = "erken" if difference < 0 else "geç"
    return difference, status, round(actual + remaining, 3)


def predict_file(model_path, input_path, output_path):
    model = {}
    for line, row in csv_rows(model_path, MODEL_FIELDS):
        key = key_for(row)
        if key in model:
            raise ValueError(f"Modelde {line}. satır tekrarlı profil içeriyor.")
        count = int(row["egitim_seferi_sayisi"])
        if count < 1:
            raise ValueError(f"Modelde {line}. satır geçerli eğitim seferi sayısı içermiyor.")
        model[key] = (seconds(row["beklenen_gecis_sn"]), seconds(row["beklenen_kalan_sn"]), count)

    results = []
    for line, row in csv_rows(input_path, (*KEY_FIELDS, "gecis_suresi_sn")):
        key = key_for(row)
        if key not in model:
            raise ValueError(f"{line}. satırdaki geçiş için modelde eşleşme yok. {key}")
        actual = seconds(row["gecis_suresi_sn"])
        expected, remaining, count = model[key]
        difference, status, eta = prediction(actual, expected, remaining)
        results.append((*key, actual, expected, difference, status, remaining, eta, count))

    if not results:
        raise ValueError("Tahmin dosyasında geçiş kaydı bulunamadı.")
    with output_path.open("w", encoding="utf-8", newline="") as output:
        writer = csv.writer(output)
        writer.writerow(RESULT_FIELDS)
        writer.writerows(results)
    return len(results)


def predict_ais(model_path, ais_paths, output_path, mmsi):
    model = json.loads(model_path.read_text(encoding="utf-8"))
    if not isinstance(model, dict) or model.get("format") != "ais-gecis-profili-v1":
        raise ValueError("Ham AIS tahmini için --ais ile eğitilmiş bir rota modeli gerekli.")
    plane = LocalPlane(model["origin"])
    terminals = [plane.project(*port) for port in model["terminals"]]
    results = []
    for vessel, track in read_tracks(ais_paths, mmsi).items():
        points = [Point(t, *plane.project(lat, lon), speed) for t, lat, lon, speed in track]
        for chunk in split_on_gaps(points, model["max_gap_s"]):
            for direction, trip in observed_trips(chunk, terminals, model["port_radius_m"]):
                gates = model["directions"][str(direction)]
                for gate, stamp, _ in crossings(gates, trip):
                    actual = round(stamp - trip[0].time, 3)
                    expected = gate["beklenen_gecis_sn"]
                    remaining = gate["beklenen_kalan_sn"]
                    difference, status, eta = prediction(actual, expected, remaining)
                    label = "A → B" if direction == 0 else "B → A"
                    results.append((
                        vessel, label, utc_label(trip[0].time), gate["mesafe_m"] / 1000,
                        utc_label(stamp), actual, expected, difference, status, remaining,
                        eta, utc_label(stamp + remaining), gate["egitim_seferi_sayisi"],
                    ))
    if not results:
        raise ValueError("Modeldeki limanlardan birinden başlayan ve geçiş çizgisine ulaşan kayıt bulunamadı.")
    with output_path.open("w", encoding="utf-8-sig", newline="") as output:
        writer = csv.writer(output)
        writer.writerow((
            "mmsi", "yon", "kalkis_utc", "km", "gecis_utc", "gercek_gecis_sn",
            "beklenen_gecis_sn", "fark_sn", "durum", "tahmini_kalan_sn",
            "kalkistan_tahmini_varis_sn", "tahmini_varis_utc", "egitim_seferi_sayisi",
        ))
        writer.writerows(results)
    return len(results)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", type=Path)
    parser.add_argument("--gozlem", type=Path, default=HERE / "ornek_gozlemler.csv")
    parser.add_argument("--ais", type=Path, nargs="+", help="Tahmin yapılacak ham AIS CSV dosyaları")
    parser.add_argument("--mmsi", help="Sadece bu geminin kayıtlarını kullan")
    parser.add_argument("--cikti", type=Path, default=Path("tahminler.csv"),
                        help="CSV veya XLSX adı. Aynı adla iki çıktı oluşturulur.")
    args = parser.parse_args()
    try:
        model = args.model or Path("rota_modeli.json" if args.ais else "sure_modeli.csv")
        inputs = [model, *(args.ais or [args.gozlem])]
        if args.cikti.suffix.lower() == ".xlsx":
            csv_path, excel_path = args.cikti.with_suffix(".csv"), args.cikti
        else:
            csv_path, excel_path = args.cikti, args.cikti.with_suffix(".xlsx")
        if {csv_path.resolve(), excel_path.resolve()} & {path.resolve() for path in inputs}:
            raise ValueError("Çıktı için giriş dosyalarından farklı bir yol kullan.")
        if args.ais:
            count = predict_ais(model, args.ais, csv_path, args.mmsi)
        else:
            count = predict_file(model, args.gozlem, csv_path)
        write_excel(csv_path, excel_path)
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.exit(1, f"Hata: {error}\n")
    print(f"{count} geçiş tahmini yazıldı. {csv_path} ve {excel_path}")


if __name__ == "__main__":
    main()
