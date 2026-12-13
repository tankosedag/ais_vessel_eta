"""Bölgeden bağımsız AIS sefer ayrımı ve kilometre bazlı süre profili."""

import csv
import math
from bisect import bisect_right
from collections import Counter, defaultdict
from datetime import datetime, timezone
from statistics import mean, median
from typing import NamedTuple


EARTH_M = 6_371_008.8
ALIASES = {
    "time": ("timestamp", "received_at_utc", "base_datetime", "basedatetime", "datetime", "time", "zaman"),
    "mmsi": ("mmsi", "ship_id"),
    "lat": ("latitude", "lat", "enlem"),
    "lon": ("longitude", "lon", "lng", "boylam"),
    "speed": ("sog", "speed", "hiz"),
}


class Point(NamedTuple):
    time: float
    x: float
    y: float
    speed: float | None


def utc_time(text):
    text = text.strip()
    try:
        value = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        day, month, rest = text.replace("-", "/", 2).split("/", 2)
        value = datetime.fromisoformat(f"{rest[:4]}-{int(month):02}-{int(day):02}{rest[4:]}")
    return (value if value.tzinfo else value.replace(tzinfo=timezone.utc)).timestamp()


def utc_label(seconds):
    return datetime.fromtimestamp(seconds, timezone.utc).isoformat(timespec="seconds")


def number(text):
    value = float(text.strip().replace(",", "."))
    if not math.isfinite(value):
        raise ValueError("Koordinat veya hız değeri geçersiz.")
    return value


def header_columns(fields):
    cleaned = {field.strip().lstrip("#").strip().lower(): field for field in fields}
    return {
        name: next((cleaned[alias] for alias in choices if alias in cleaned), None)
        for name, choices in ALIASES.items()
    }


def read_tracks(paths, mmsi=None):
    tracks = defaultdict(dict)
    for path in paths:
        with path.open(encoding="utf-8-sig", newline="") as source:
            first_line = source.readline()
            source.seek(0)
            delimiter = max((",", ";", "\t"), key=first_line.count)
            reader = csv.DictReader(source, delimiter=delimiter)
            columns = header_columns(reader.fieldnames or ())
            if any(columns[name] is None for name in ("time", "lat", "lon")):
                raise ValueError(f"{path.name} için zaman, enlem ve boylam sütunları gerekli.")
            for row in reader:
                vessel = (row.get(columns["mmsi"]) or mmsi or "gemi").strip()
                if mmsi and vessel != mmsi:
                    continue
                timestamp, lat, lon = (row.get(columns[n]) for n in ("time", "lat", "lon"))
                if not timestamp or not lat or not lon:
                    continue
                try:
                    y, x = number(lat), number(lon)
                    if not (-90 <= y <= 90 and -180 <= x <= 180):
                        continue
                    stamp = utc_time(timestamp)
                except (ValueError, OverflowError, OSError):
                    continue
                speed = row.get(columns["speed"]) or ""
                try:
                    knots = number(speed)
                    if not 0 <= knots < 102.3:
                        knots = None
                except ValueError:
                    knots = None
                tracks[vessel][stamp] = (y, x, knots)
    ordered = {vessel: sorted((stamp, *p) for stamp, p in points.items())
               for vessel, points in tracks.items() if len(points) >= 2}
    if not ordered:
        raise ValueError("En az iki geçerli ve farklı zaman damgalı AIS konumu gerekli.")
    return ordered


class LocalPlane:
    """Azimutal eşuzaklıklı yerel metre koordinatları."""

    def __init__(self, origin):
        self.lat, self.lon = map(math.radians, origin)
        self.sin_lat = math.sin(self.lat)
        self.cos_lat = math.cos(self.lat)

    def project(self, lat, lon):
        lat, lon = map(math.radians, (lat, lon))
        delta = lon - self.lon
        cos_lat, sin_lat = math.cos(lat), math.sin(lat)
        east = cos_lat * math.sin(delta)
        north = self.cos_lat * sin_lat - self.sin_lat * cos_lat * math.cos(delta)
        dot = self.sin_lat * sin_lat + self.cos_lat * cos_lat * math.cos(delta)
        tangent = math.hypot(east, north)
        factor = EARTH_M * math.atan2(tangent, dot) / tangent if tangent > 1e-14 else EARTH_M
        return (east * factor, north * factor)

    def inverse(self, x, y):
        distance = math.hypot(x, y)
        if distance == 0:
            return [math.degrees(self.lat), math.degrees(self.lon)]
        angular = distance / EARTH_M
        s, c = math.sin(angular), math.cos(angular)
        lat = math.asin(max(-1, min(1, c * self.sin_lat + y * s * self.cos_lat / distance)))
        lon = self.lon + math.atan2(x * s, distance * self.cos_lat * c - y * self.sin_lat * s)
        return [math.degrees(lat), (math.degrees(lon) + 180) % 360 - 180]


def choose_origin(tracks):
    samples = [point for track in tracks.values() for point in track[::max(1, len(track) // 500)]]
    sine = sum(math.sin(math.radians(p[2])) for p in samples)
    cosine = sum(math.cos(math.radians(p[2])) for p in samples)
    return [median(p[1] for p in samples), math.degrees(math.atan2(sine, cosine))]


def project_tracks(tracks, plane):
    return {
        vessel: [Point(t, *plane.project(y, x), speed) for t, y, x, speed in points]
        for vessel, points in tracks.items()
    }


def distance(a, b):
    return math.hypot(a[0] - b[0], a[1] - b[1])


def stopped(points, i):
    point = points[i]
    if point.speed is not None:
        return point.speed <= 3.5
    neighbors = points[max(0, i - 1):i] + points[i + 1:i + 2]
    speeds = [
        distance(point[1:3], other[1:3]) / abs(point.time - other.time)
        for other in neighbors if 0 < abs(point.time - other.time) <= 900
    ]
    return bool(speeds) and max(speeds) <= 1.8


def terminal_candidates(tracks, radius):
    size = radius / 2
    cells = defaultdict(list)
    for points in tracks.values():
        for index, point in enumerate(points):
            if stopped(points, index):
                cells[(math.floor(point.x / size), math.floor(point.y / size))].append(point[1:3])
    candidates = []
    for cell in sorted(cells, key=lambda cell: len(cells[cell]), reverse=True):
        center = tuple(map(median, zip(*cells[cell])))
        if all(distance(center, other) >= 2.2 * radius for other in candidates):
            candidates.append(center)
        if len(candidates) == 12:
            break
    return candidates


def visits(points, centers, radius, require_slow):
    result = []
    for index, point in enumerate(points):
        if require_slow and not stopped(points, index):
            continue
        nearby = [(distance(point[1:3], center), port) for port, center in enumerate(centers)]
        meters, port = min(nearby)
        if meters > radius:
            continue
        if result and result[-1][0] == port:
            result[-1][2] = index
        else:
            result.append([port, index, index])
    return result


def split_on_gaps(points, max_gap):
    start = 0
    for index, (p, q) in enumerate(zip(points, points[1:]), start=1):
        seconds = q.time - p.time
        meters = distance(p[1:3], q[1:3])
        if seconds > max_gap or meters > max(400, 42 * seconds):
            if index - start >= 2:
                yield points[start:index]
            start = index
    if len(points) - start >= 2:
        yield points[start:]


def completed_segments(points, calls):
    for start, end in zip(calls, calls[1:]):
        trip = points[start[2]:end[1] + 1]
        if len(trip) >= 2 and trip[-1].time > trip[0].time:
            yield start[0], trip


def infer_terminals(chunks, radius):
    centers = terminal_candidates(chunks, radius)
    if len(centers) < 2:
        raise ValueError("İki liman bölgesi bulunamadı. Liman kaydı içeren AIS kullan veya liman koordinatlarını gir.")
    totals = Counter()
    directed_counts = Counter()
    for segment in chunks.values():
        calls = visits(segment, centers, radius, require_slow=True)
        for start, end in zip(calls, calls[1:]):
            pair = tuple(sorted((start[0], end[0])))
            totals[pair] += 1
            directed_counts[start[0], end[0]] += 1
    if not totals:
        raise ValueError("Otomatik bulunan limanlar arasında kesintisiz sefer görülmedi.")
    a, b = max(totals, key=lambda pair: (
        totals[pair], min(directed_counts[pair], directed_counts[pair[::-1]]),
        distance(centers[pair[0]], centers[pair[1]]),
    ))
    return [centers[a], centers[b]]


def cumulative(points):
    lengths = [0.0]
    for p, q in zip(points, points[1:]):
        lengths.append(lengths[-1] + distance(p[1:3], q[1:3]))
    return lengths


def at_distance(points, lengths, position):
    if position >= lengths[-1]:
        return points[-1][1:3]
    index = bisect_right(lengths, position) - 1
    a, b = points[index:index + 2]
    ratio = (position - lengths[index]) / (lengths[index + 1] - lengths[index])
    return (a.x + ratio * (b.x - a.x), a.y + ratio * (b.y - a.y))


def reference_gates(trips, spacing):
    samples = [(trip, cumulative(trip)) for trip in trips]
    typical_length = median(lengths[-1] for _, lengths in samples)
    points, lengths = min(samples, key=lambda entry: (abs(entry[1][-1] - typical_length), -len(entry[0])))
    step = min(350, spacing * 0.35)
    for km_index in range(1, math.floor(lengths[-1] / spacing) + 1):
        along = km_index * spacing
        center = at_distance(points, lengths, along)
        a = at_distance(points, lengths, max(0, along - step))
        b = at_distance(points, lengths, min(lengths[-1], along + step))
        length = distance(a, b)
        if length > 0:
            yield along, (*center, (b[0] - a[0]) / length, (b[1] - a[1]) / length)


def crossings(gates, trip):
    """Her çizgi için sefer yönündeki ilk uygun konum ve zamanı verir."""
    index = 0
    last_time = trip[0].time
    for gate in gates:
        x, y, ux, uy = gate["geometry"]
        width = gate["half_width_m"]
        for i in range(index, len(trip) - 1):
            p, q = trip[i:i + 2]
            a = (p.x - x) * ux + (p.y - y) * uy
            b = (q.x - x) * ux + (q.y - y) * uy
            if not a <= 0 < b:
                continue
            r = -a / (b - a)
            overlap = -(p.x - x + r * (q.x - p.x)) * uy + (p.y - y + r * (q.y - p.y)) * ux
            stamp = p.time + r * (q.time - p.time)
            if abs(overlap) <= width and stamp > last_time:
                last_time, index = stamp, i
                yield gate, stamp, overlap
                break


def fit_direction(trips, spacing, search_width):
    proposals = [{"mesafe_m": along, "geometry": geometry, "half_width_m": search_width}
                 for along, geometry in reference_gates(trips, spacing)]
    groups = defaultdict(list)
    for trip in trips:
        for gate, stamp, across in crossings(proposals, trip):
            groups[gate["mesafe_m"]].append((stamp - trip[0].time, trip[-1].time - stamp, abs(across)))
    gates = []
    for gate in proposals:
        group = groups.get(gate["mesafe_m"])
        if group:
            gate.update(
                half_width_m=min(search_width, max(250, max(row[2] for row in group) + 150)),
                beklenen_gecis_sn=round(mean(row[0] for row in group), 3),
                beklenen_kalan_sn=round(mean(row[1] for row in group), 3),
                egitim_seferi_sayisi=len(group),
            )
            gates.append(gate)
    return gates


def fit_route(tracks, spacing, radius, max_gap, manual_ports=None):
    origin = choose_origin(tracks)
    plane = LocalPlane(origin)
    projected = project_tracks(tracks, plane)
    chunks = {(vessel, number): chunk for vessel, points in projected.items()
              for number, chunk in enumerate(split_on_gaps(points, max_gap))}
    if not chunks:
        raise ValueError("Kayıt aralığına uyan bir sefer parçası bulunamadı.")
    centers = [plane.project(*port) for port in manual_ports] if manual_ports else infer_terminals(chunks, radius)
    port_distance = distance(*centers)
    if port_distance <= 2 * radius:
        raise ValueError("Liman bölgeleri çakışıyor. Liman yarıçapını küçült veya iki ayrı liman gir.")
    directions = {0: [], 1: []}
    for chunk in chunks.values():
        calls = visits(chunk, centers, radius, require_slow=True)
        if manual_ports and len(calls) < 2:
            calls = visits(chunk, centers, radius, require_slow=False)
        for direction, trip in completed_segments(chunk, calls):
            directions[direction].append(trip)
    search_width = max(1000, min(12_000, port_distance * 0.06))
    profiles = {
        str(direction): fit_direction(trips, spacing, search_width) if trips else []
        for direction, trips in directions.items()
    }
    if not any(profiles.values()):
        raise ValueError("Sefer eğitilemedi. Kayıtlarda iki liman ve en az bir geçiş çizgisi olmalı.")
    return {
        "format": "ais-gecis-profili-v1",
        "origin": origin,
        "terminals": [plane.inverse(*center) for center in centers],
        "port_radius_m": radius,
        "max_gap_s": max_gap,
        "directions": profiles,
        "trip_counts": [len(directions[i]) for i in range(2)],
    }


def observed_trips(points, centers, radius):
    calls = visits(points, centers, radius, require_slow=True)
    if not calls or calls[0][1] > 0:
        nearby = [(distance(points[0][1:3], center), i) for i, center in enumerate(centers)]
        meters, port = min(nearby)
        if meters <= radius and (not calls or calls[0][0] != port):
            calls.insert(0, [port, 0, 0])
    yield from completed_segments(points, calls)
    if calls:
        port, _, departure = calls[-1]
        ongoing_trip = points[departure:]
        if len(ongoing_trip) >= 2:
            yield port, ongoing_trip
