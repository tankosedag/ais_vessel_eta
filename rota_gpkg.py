"""AIS geçiş profillerini ek paket gerektirmeden GeoPackage olarak yazar."""

import sqlite3
import struct
from contextlib import closing

from ais_rota import LocalPlane


WGS84 = (
    'GEOGCS["WGS 84",DATUM["WGS_1984",SPHEROID["WGS 84",6378137,298.257223563]],'
    'PRIMEM["Greenwich",0],UNIT["degree",0.0174532925199433],AUTHORITY["EPSG","4326"]]'
)

SCHEMA = """
PRAGMA application_id = 1196444487;
PRAGMA user_version = 10200;
PRAGMA foreign_keys = ON;

CREATE TABLE gpkg_spatial_ref_sys (
    srs_name TEXT NOT NULL, srs_id INTEGER PRIMARY KEY NOT NULL,
    organization TEXT NOT NULL, organization_coordsys_id INTEGER NOT NULL,
    definition TEXT NOT NULL, description TEXT
);
CREATE TABLE gpkg_contents (
    table_name TEXT PRIMARY KEY NOT NULL, data_type TEXT NOT NULL,
    identifier TEXT UNIQUE, description TEXT DEFAULT '',
    last_change DATETIME NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    min_x DOUBLE, min_y DOUBLE, max_x DOUBLE, max_y DOUBLE,
    srs_id INTEGER REFERENCES gpkg_spatial_ref_sys(srs_id)
);
CREATE TABLE gpkg_geometry_columns (
    table_name TEXT NOT NULL UNIQUE REFERENCES gpkg_contents(table_name),
    column_name TEXT NOT NULL, geometry_type_name TEXT NOT NULL,
    srs_id INTEGER NOT NULL REFERENCES gpkg_spatial_ref_sys(srs_id),
    z TINYINT NOT NULL, m TINYINT NOT NULL,
    PRIMARY KEY (table_name, column_name)
);
"""


def point_xy(plane, x, y):
    lat, lon = plane.inverse(x, y)
    return lon, lat


def geometry_blob(geometry_type, coordinates):
    header = struct.pack("<2sBBi", b"GP", 0, 1, 4326)
    if geometry_type == "POINT":
        return header + struct.pack("<BIdd", 1, 1, *coordinates[0])
    points = b"".join(struct.pack("<dd", x, y) for x, y in coordinates)
    return header + struct.pack("<BII", 1, 2, len(coordinates)) + points


def write_layer(db, name, geometry_type, fields, rows):
    columns = ", ".join(f"{field} {data_type}" for field, data_type in fields)
    db.execute(f"CREATE TABLE {name} (fid INTEGER PRIMARY KEY AUTOINCREMENT, geom {geometry_type}, {columns})")
    points = [point for coordinates, _ in rows for point in coordinates]
    bounds = (None, None, None, None)
    if points:
        x, y = zip(*points)
        bounds = (min(x), min(y), max(x), max(y))
    db.execute(
        "INSERT INTO gpkg_contents (table_name, data_type, identifier, min_x, min_y, max_x, max_y, srs_id) "
        "VALUES (?, 'features', ?, ?, ?, ?, ?, 4326)", (name, name, *bounds),
    )
    db.execute("INSERT INTO gpkg_geometry_columns VALUES (?, 'geom', ?, 4326, 0, 0)", (name, geometry_type))
    names = ", ".join(field for field, _ in fields)
    parameters = ", ".join("?" for _ in range(len(fields) + 1))
    db.executemany(
        f"INSERT INTO {name} (geom, {names}) VALUES ({parameters})",
        ((geometry_blob(geometry_type, coordinates), *values) for coordinates, values in rows),
    )


def write_route_geopackage(model, path):
    plane = LocalPlane(model["origin"])
    gates = []
    routes = []
    for direction, label in (("0", "A → B"), ("1", "B → A")):
        profile = sorted(model["directions"][direction], key=lambda row: row["mesafe_m"])
        centers = []
        for row in profile:
            x, y, ux, uy = row["geometry"]
            width = row["half_width_m"]
            offset_x, offset_y = -uy * width, ux * width
            coordinates = [
                point_xy(plane, x - offset_x, y - offset_y),
                point_xy(plane, x + offset_x, y + offset_y),
            ]
            gates.append((coordinates, (label, row["mesafe_m"], width, row["beklenen_gecis_sn"],
                                        row["beklenen_kalan_sn"], row["egitim_seferi_sayisi"])))
            centers.append(point_xy(plane, x, y))
        if len(centers) >= 2:
            routes.append((centers, (label, profile[0]["mesafe_m"], profile[-1]["mesafe_m"],
                                     model["trip_counts"][int(direction)])))
    ports = [
        ([(lon, lat)], (label, model["port_radius_m"]))
        for label, (lat, lon) in zip(("A", "B"), model["terminals"])
    ]

    with closing(sqlite3.connect(path)) as db, db:
        db.executescript(SCHEMA)
        db.executemany("INSERT INTO gpkg_spatial_ref_sys VALUES (?, ?, ?, ?, ?, ?)", (
            ("Undefined Cartesian SRS", -1, "NONE", -1, "undefined", None),
            ("Undefined Geographic SRS", 0, "NONE", 0, "undefined", None),
            ("WGS 84", 4326, "EPSG", 4326, WGS84, None),
        ))
        write_layer(db, "gecis_cizgileri", "LINESTRING", (
            ("yon", "TEXT"), ("mesafe_m", "REAL"), ("yari_genislik_m", "REAL"),
            ("beklenen_gecis_sn", "REAL"), ("beklenen_kalan_sn", "REAL"),
            ("egitim_seferi_sayisi", "INTEGER"),
        ), gates)
        write_layer(db, "yaklasik_rotalar", "LINESTRING", (
            ("yon", "TEXT"), ("baslangic_m", "REAL"), ("bitis_m", "REAL"),
            ("egitim_seferi_sayisi", "INTEGER"),
        ), routes)
        write_layer(db, "liman_noktalari", "POINT", (
            ("liman", "TEXT"), ("yaricap_m", "REAL"),
        ), ports)
