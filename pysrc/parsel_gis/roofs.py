"""Parsel-Bina GIS: cati yuzeyleri (mahya / kirma / dere) - yapay zeka YOK.

Her bina blogu icin yuzey yuksekligi (Valonya: SPW MNS 2021-2022, 50 cm LiDAR)
taban izinin icinde bir izgarada okunur; sonra klasik model uydurma ile cati
bicimi secilir:

  duz | tek egim (bina eksenlerine paralel) | ikili egim (mahya bir eksene
  paralel, mahya yeri taranir, iki egim) | serbest duzlemler (RANSAC; alt
  zarf = mahya/kirma, ust zarf = dere)

Secim, agac/baca/duvar pikselleri atildiktan sonra (en kotu %15) BIC ile
yapilir. Yuzeyler yari-duzlem kesimiyle kurulur: mahya ve kirmalar duz
cizgidir. Her yuzey: `vertices_ft`, `downhill_deg` (cizim cercevesinde inis
yonu, derece) ve `slope_deg`.

Ayni girdiyle her zaman ayni sonuc cikar (RANSAC sabit tohumla calisir).
Okunan yukseklikler `output/mns_cache.json`'a yazilir; ayni proje ikinci kez
servise gitmeden hazirlanir.
"""

from __future__ import annotations

import json
import math
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import shapely
from shapely import affinity
from shapely.geometry import Polygon

from gis_http import UpstreamError, get_json

SPW = "https://geoservices.wallonie.be/arcgis/rest/services/"
MNS_WAL = SPW + "RELIEF/WALLONIE_MNS_2021_2022/MapServer"
ORTHO_WAL = SPW + "IMAGERIE/ORTHO_LAST/MapServer"
FT = 0.3048

STEP_M = 0.7              # izgara araligi
EDGE_INSET_M = 0.35       # duvar / sacak pikselleri: taban izinin bu kadar icinden okunur
MIN_REGION_M2 = 8.0       # daha kucuk bloklar duz kalir (kulube, baca)
MIN_SAMPLES = 12
MIN_SLOPE_DEG = 8.0       # daha az egimli tek duzlem = duz cati
MIN_GABLE_DEG = 3.0       # sig ikili egim (garaj) duz catiyi yenerse sayilir
TRIM = 0.85               # en iyi %85 nokta ile puanlanir (agac, baca, duvar atilir)
WORKERS = 16
CACHE_NAME = "mns_cache.json"


# --- Yukseklik okuma --------------------------------------------------------------

def _identify(x, y):
    res = get_json(MNS_WAL + "/identify", {
        "geometry": "{:.2f},{:.2f}".format(x, y), "geometryType": "esriGeometryPoint", "sr": 31370,
        "layers": "all", "tolerance": 0, "returnGeometry": "false",
        "mapExtent": "{:.2f},{:.2f},{:.2f},{:.2f}".format(x - 10, y - 10, x + 10, y + 10),
        "imageDisplay": "400,400,96"}, timeout=20, retries=2)
    for r in res.get("results") or []:
        v = (r.get("attributes") or {}).get("Stretch.Pixel Value")
        try:
            z = float(v)
        except (TypeError, ValueError):
            continue
        if -100.0 < z < 1000.0:
            return z
    return None


def _key(x, y):
    return "{:.1f},{:.1f}".format(x, y)


def load_cache(output_dir):
    p = Path(output_dir) / CACHE_NAME
    try:
        with open(p, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def save_cache(output_dir, cache):
    p = Path(output_dir) / CACHE_NAME
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(cache, f)


def sample_heights(points, cache, on_progress=None, workers=WORKERS):
    """[(x, y)] Lambert 72 m -> [z | None]; okunanlar `cache`'e yazilir."""
    todo = [p for p in points if _key(*p) not in cache]
    done = [0]

    def one(p):
        try:
            z = _identify(p[0], p[1])
        except UpstreamError:
            z = None
        done[0] += 1
        if on_progress and done[0] % 200 == 0:
            on_progress(done[0], len(todo))
        return p, z

    if todo:
        with ThreadPoolExecutor(max(1, workers)) as ex:
            for p, z in ex.map(one, todo):
                if z is not None:
                    cache[_key(*p)] = round(z, 3)
    return [cache.get(_key(*p)) for p in points]


def grid_points(poly, step=STEP_M, inset=EDGE_INSET_M):
    inner = poly.buffer(-inset)
    if inner.is_empty or inner.area < 1.0:
        inner = poly
    x0, y0, x1, y1 = inner.bounds
    xs = np.arange(x0 + step / 2, x1, step)
    ys = np.arange(y0 + step / 2, y1, step)
    if not len(xs) or not len(ys):
        return []
    gx, gy = np.meshgrid(xs, ys)
    pts = shapely.points(gx.ravel(), gy.ravel())
    keep = shapely.contains(inner, pts)
    return [(round(float(x), 2), round(float(y), 2)) for x, y in zip(gx.ravel()[keep], gy.ravel()[keep])]


# --- Model uydurma ---------------------------------------------------------------

def _axes(poly):
    c = list(poly.minimum_rotated_rectangle.exterior.coords)
    e1 = (c[1][0] - c[0][0], c[1][1] - c[0][1])
    e2 = (c[2][0] - c[1][0], c[2][1] - c[1][1])
    if math.hypot(*e1) < math.hypot(*e2):
        e1 = e2
    n = math.hypot(*e1) or 1.0
    u = (e1[0] / n, e1[1] / n)
    return u, (-u[1], u[0])


def _trimmed_fit(A, z):
    c, *_ = np.linalg.lstsq(A, z, rcond=None)
    r = np.abs(A @ c - z)
    m = r <= np.quantile(r, TRIM)
    c, *_ = np.linalg.lstsq(A[m], z[m], rcond=None)
    r = np.sort(np.abs(A @ c - z))[: max(1, int(len(z) * TRIM))]
    return c, float(r @ r)


def _bic(rss, n, k):
    n = max(2, int(n * TRIM))
    return n * math.log(max(rss, 1e-6) / n) + k * math.log(n)


def _halfplane(poly, a, b, d):
    """poly'nin a*x + b*y + d <= 0 olan kismi (x, y m)."""
    L = math.hypot(a, b)
    if L < 1e-12:
        return poly if d <= 0 else Polygon()
    nx, ny, off = a / L, b / L, -d / L
    cx, cy, tx, ty, R = nx * off, ny * off, -ny, nx, 1e5
    hp = Polygon([(cx + tx * R, cy + ty * R), (cx - tx * R, cy - ty * R),
                  (cx - tx * R - nx * R, cy - ty * R - ny * R), (cx + tx * R - nx * R, cy + ty * R - ny * R)])
    return poly.intersection(hp)


def _ransac(P, rng, thr=0.18, tries=300, max_planes=5):
    planes, rest, n = [], P, len(P)
    need = max(10, int(0.1 * n))
    for _ in range(max_planes):
        if len(rest) < need:
            break
        best = None
        for _ in range(tries):
            i = rng.choice(len(rest), 3, replace=False)
            A = np.c_[rest[i, 0], rest[i, 1], np.ones(3)]
            try:
                c = np.linalg.solve(A, rest[i, 2])
            except np.linalg.LinAlgError:
                continue
            m = np.abs(rest[:, 0] * c[0] + rest[:, 1] * c[1] + c[2] - rest[:, 2]) < thr
            if best is None or m.sum() > best.sum():
                best = m
        if best is None or best.sum() < need:
            break
        A = np.c_[rest[best, 0], rest[best, 1], np.ones(int(best.sum()))]
        c, *_ = np.linalg.lstsq(A, rest[best, 2], rcond=None)
        planes.append(c)
        rest = rest[~best]
    return planes


def _deg(s):
    return math.degrees(math.atan(abs(s)))


def fit_roof(poly, samples, seed=7):
    """poly: taban izi (shapely, m, cercevenin YEREL koordinatinda); samples:
    [(x, y, z)] ayni koordinatta. -> (tur, [(yuzey poligonu, gx, gy)]) ;
    gx, gy = dz/dx, dz/dy. Bos liste = duz cati."""
    P = np.asarray(samples, dtype=float)
    if len(P) < MIN_SAMPLES:
        return "flat", []
    P = P[P[:, 2] <= np.percentile(P[:, 2], 97) + 0.3]          # baca, anten
    n, z = len(P), P[:, 2]
    # sayisal kararlilik: yerel orijin
    ox, oy = float(P[:, 0].mean()), float(P[:, 1].mean())
    X, Y = P[:, 0] - ox, P[:, 1] - oy
    (ux, uy), (vx, vy) = _axes(poly)
    U, V = X * ux + Y * uy, X * vx + Y * vy
    cands = []
    _, rss = _trimmed_fit(np.c_[np.ones(n)], z)
    flat_bic = _bic(rss, n, 1)
    cands.append((flat_bic, "flat", None))
    for name, W, d in (("mono_u", U, (ux, uy)), ("mono_v", V, (vx, vy))):
        c, rss = _trimmed_fit(np.c_[W, np.ones(n)], z)
        cands.append((_bic(rss, n, 2), name, (c[0] * d[0], c[0] * d[1])))
    c, rss = _trimmed_fit(np.c_[X, Y, np.ones(n)], z)
    cands.append((_bic(rss, n, 3) + 15.0, "plane", (c[0], c[1])))     # serbest yon: ancak acikca iyiyse
    for name, W, d in (("gable_u", V, (vx, vy)), ("gable_v", U, (ux, uy))):
        best = None
        for r in np.linspace(np.quantile(W, 0.12), np.quantile(W, 0.88), 25):
            A = np.c_[np.ones(n), np.where(W < r, W - r, 0.0), np.where(W >= r, r - W, 0.0)]
            c, rss = _trimmed_fit(A, z)
            if c[1] > 0 and c[2] > 0 and (best is None or rss < best[0]):
                best = (rss, r, c[1], c[2])
        if best:
            cands.append((_bic(best[0], n, 4), name, (best[1], best[2], best[3], d)))
    planes = _ransac(np.c_[X, Y, z], np.random.default_rng(seed))
    if len(planes) >= 2:
        Z = np.array([X * c[0] + Y * c[1] + c[2] for c in planes])
        for sign, name in ((1, "hip"), (-1, "valley")):
            zz = Z.min(axis=0) if sign == 1 else Z.max(axis=0)
            r = np.sort(np.abs(zz - z))[: int(n * TRIM)]
            cands.append((_bic(float(r @ r), n, 3 * len(planes)) + 4.0, name, (planes, sign)))
    cands.sort(key=lambda t: t[0])

    local = affinity.translate(poly, -ox, -oy)

    def build(kind, prm):
        if kind in ("mono_u", "mono_v", "plane"):
            gx, gy = prm
            return [(local, gx, gy)] if _deg(math.hypot(gx, gy)) >= MIN_SLOPE_DEG else []
        if kind in ("gable_u", "gable_v"):
            r, s1, s2, (dx, dy) = prm
            if max(_deg(s1), _deg(s2)) < MIN_GABLE_DEG:
                return []
            return [(_halfplane(local, dx, dy, -r), s1 * dx, s1 * dy),
                    (_halfplane(local, -dx, -dy, r), -s2 * dx, -s2 * dy)]
        if kind in ("hip", "valley"):
            planes_, sign = prm
            out = []
            for i, ci in enumerate(planes_):
                if _deg(math.hypot(ci[0], ci[1])) < MIN_SLOPE_DEG:
                    continue
                g = local
                for j, cj in enumerate(planes_):
                    if i != j:
                        g = _halfplane(g, *((ci[k] - cj[k]) * sign for k in range(3)))
                out.append((g, ci[0], ci[1]))
            return out
        return []

    kind, faces = cands[0][1], build(cands[0][1], cands[0][2])
    if not faces:      # en iyi model duz kaldi: duz catiyi yenen sig ikili egim varsa o
        for score, k2, p2 in cands:
            if k2.startswith("gable") and score < flat_bic - 6:
                faces = build(k2, p2)
                if faces:
                    kind = k2
                    break
    faces = [(affinity.translate(g, ox, oy), gx, gy) for g, gx, gy in faces]
    return (kind if faces else "flat"), faces


# --- revit_input.json kayitlari -------------------------------------------------

def _face_records(faces, box):
    out = []
    for g, gx, gy in faces:
        for q in shapely.get_parts(g):
            if q.is_empty or q.geom_type != "Polygon" or q.area < 1.0:
                continue
            q = q.simplify(0.05)
            pts = list(q.exterior.coords)[:-1]
            if len(pts) < 3:
                continue
            out.append({
                "vertices_ft": [[round(x / FT, 3), round(y / FT, 3)] for x, y in pts],
                "downhill_deg": round((math.degrees(math.atan2(-gy, -gx)) + 360.0) % 360.0, 1),
                "slope_deg": round(_deg(math.hypot(gx, gy)), 1),
            })
    return out


def add_roofs(regions, box, output_dir, on_progress=None, step=STEP_M):
    """`layout.building_regions` kayitlarina `roof` ekler (yerinde); ozet dondurur.
    Koordinatlar: region `vertices_ft` cercevenin sol-alt kosesinden ft; yukseklik
    okumak icin Lambert 72'ye cevrilir."""
    cache = load_cache(output_dir)
    polys, jobs = [], []
    for r in regions:
        local = Polygon([(x * FT, y * FT) for x, y in r["vertices_ft"]]).buffer(0)
        polys.append(local)
        jobs.append(grid_points(local, step) if local.area >= MIN_REGION_M2 else [])
    flat_pts = [(x + box[0], y + box[1]) for pts in jobs for x, y in pts]
    if on_progress:
        on_progress(0, len(flat_pts))
    zs = sample_heights(flat_pts, cache, on_progress)
    save_cache(output_dir, cache)
    i = 0
    kinds = {}
    for r, poly, pts in zip(regions, polys, jobs):
        zz = zs[i:i + len(pts)]
        i += len(pts)
        samples = [(x, y, z) for (x, y), z in zip(pts, zz) if z is not None]
        kind, faces = fit_roof(poly, samples) if len(samples) >= MIN_SAMPLES else ("flat", [])
        recs = _face_records(faces, box)
        r["roof"] = {"kind": kind if recs else "flat", "faces": recs}
        kinds[r["roof"]["kind"]] = kinds.get(r["roof"]["kind"], 0) + 1
    return {"samples": len(flat_pts), "kinds": kinds,
            "pitched": sum(1 for r in regions if r["roof"]["faces"]), "flat": sum(1 for r in regions if not r["roof"]["faces"])}


# --- Kontrol gorseli: renkli ortofoto + yuzeyler -------------------------------------

def write_check(data, path, max_side_px=3000):
    """SPW ORTHO_LAST uzerine yuzey sinirlari (kirmizi), egim yonu (sari), duz cati
    (mavi). Ortofoto alinamazsa False (hazirlik durmaz)."""
    import urllib.parse
    import urllib.request

    import cv2

    import gis_http
    if gis_http._transport is not gis_http._urllib_transport:      # testler: aga cikma
        return False

    box = data["box_lambert72"]
    w_m, h_m = box[2] - box[0], box[3] - box[1]
    s = max_side_px / max(w_m, h_m)
    W, H = int(w_m * s), int(h_m * s)
    url = ORTHO_WAL + "/export?" + urllib.parse.urlencode({
        "bbox": ",".join("{:.2f}".format(v) for v in box), "bboxSR": 31370, "imageSR": 31370,
        "size": "{},{}".format(W, H), "format": "jpg", "f": "image"})
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "pyKalfa"})
        with urllib.request.urlopen(req, timeout=120) as resp:
            buf = np.frombuffer(resp.read(), dtype=np.uint8)
        img = cv2.imdecode(buf, cv2.IMREAD_COLOR)
    except Exception:
        return False
    if img is None:
        return False
    k = s * FT

    def px(p):
        return int(round(p[0] * k)), int(round(H - 1 - p[1] * k))

    for b in data.get("buildings") or []:
        faces = (b.get("roof") or {}).get("faces") or []
        if not faces:
            c = np.array([px(v) for v in b["vertices_ft"]], np.int32).reshape(-1, 1, 2)
            cv2.polylines(img, [c], True, (255, 160, 0), 2, cv2.LINE_AA)
        for f in faces:
            c = np.array([px(v) for v in f["vertices_ft"]], np.int32).reshape(-1, 1, 2)
            cv2.polylines(img, [c], True, (30, 30, 255), 3, cv2.LINE_AA)
            cx = sum(v[0] for v in f["vertices_ft"]) / len(f["vertices_ft"])
            cy = sum(v[1] for v in f["vertices_ft"]) / len(f["vertices_ft"])
            a = math.radians(f["downhill_deg"])
            L = 3.0 / FT
            cv2.arrowedLine(img, px((cx - math.cos(a) * L / 2, cy - math.sin(a) * L / 2)),
                            px((cx + math.cos(a) * L / 2, cy + math.sin(a) * L / 2)), (0, 230, 255), 2, cv2.LINE_AA,
                            tipLength=0.3)
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    return bool(cv2.imwrite(str(path), img, [int(cv2.IMWRITE_JPEG_QUALITY), 88]))
