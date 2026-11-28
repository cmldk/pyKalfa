"""
pyKalfa / Rolove - kat doseme / tavan kotu olcumu

Her katin KENDI mesh'inden (GLB `Story` grubu) olculur: yukari bakan
yatay ucgenlerin alan agirlikli Z dagiliminda en buyuk tepe = doseme;
dosemenin en az `LEVEL_MIN_HEIGHT_M` ustundeki asagi bakan ucgenlerin en
buyuk tepesi = tavan. Masa/raf/basamak gibi yuzeyler kucuk alanlidir ve
secilmez. Kat sayisi veriden gelir; "3 kat" gibi bir beklenti dayatilmaz.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

import config


@dataclass
class LevelMeasure:
    floor: int
    story: int
    floor_z: float
    ceiling_z: float | None
    confidence: float
    evidence: dict = field(default_factory=dict)


def _peak(z, area, lo, hi):
    """(z, alan) — [lo, hi] araliginda alan agirlikli en buyuk tepe."""
    if len(z) == 0 or hi <= lo:
        return None, 0.0
    step = config.LEVEL_BIN_M
    edges = np.arange(lo, hi + step, step)
    hist, edges = np.histogram(z, bins=edges, weights=area)
    if not len(hist) or hist.max() <= 0:
        return None, 0.0
    k = int(np.argmax(hist))
    sel = (z >= edges[max(k - 1, 0)]) & (z <= edges[min(k + 2, len(edges) - 1)])
    zpk = float(np.average(z[sel], weights=area[sel]))
    return zpk, float(hist[max(k - 1, 0):k + 2].sum())


MERGED_MIN_STOREY_M = 2.0   # birlesik GLB grubunda iki kat dosemesi arasi en az
CLOSE_FLOOR_M = 1.5         # bundan yakin iki kat: merdiven ara gecisi olabilir (uyari)


def _peaks(z, area, lo, hi, count, min_gap):
    """`count` doseme kotu, [lo, hi] icinde alan agirlikli en buyuk tepeler (aralari en az `min_gap`),
    alttan yukari. Bulunamayan icin None."""
    if len(z) == 0 or hi <= lo:
        return []
    step = config.LEVEL_BIN_M
    edges = np.arange(lo, hi + step, step)
    hist, edges = np.histogram(z, bins=edges, weights=area)
    if not len(hist):
        return []
    smooth = np.convolve(hist, np.ones(3), mode="same")
    picked = []
    for k in np.argsort(smooth)[::-1]:
        if smooth[k] <= 0 or len(picked) >= count:
            break
        zc = (edges[k] + edges[k + 1]) / 2.0
        if all(abs(zc - q) >= min_gap for q in picked):
            picked.append(zc)
    out = []
    for zc in sorted(picked):
        zp, _a = _peak(z, area, zc - 2 * step, zc + 2 * step)
        out.append(zp if zp is not None else zc)
    return out


def _measure_grouped(tris, bands, floors):
    """DXF katlari GLB gruplarindan fazla: Polycam bazi katlari tek `Story` grubunda birlestirir (grup
    numaralarinda bosluk: 0, 1, 2, 5 -> 3 ve 4, 5'in icinde). Kat f, numarasi >= f-1 olan ilk gruba duser;
    bir grupta birden cok kat varsa dosemeleri grubun yatay yuzeylerinden (aralari en az MERGED_MIN_STOREY_M,
    alttaki kattan da o kadar yukarida) ayrilir. Kendi grubunda doseme bulunamayan katin dosemesi, alttaki
    katin 0,4 m ustunden grubun ustune kadar butun gruplarin yatay yuzeylerinde aranir."""
    groups = {}
    for f in floors:
        b = next((b for b in bands if b.index >= f - 1), None)
        if b is None:
            raise ValueError("DXF'te {} kat, GLB'de {} kat grubu var; Kat {} hicbir gruba dusmuyor."
                             .format(len(floors), len(bands), f))
        groups.setdefault(b.index, (b, []))[1].append(f)
    allz = [tris.get(b.index, (np.zeros(0), np.zeros(0), np.zeros(0))) for b in bands]
    az = np.concatenate([t[0] for t in allz]) if allz else np.zeros(0)
    aa = np.concatenate([t[1] for t in allz]) if allz else np.zeros(0)
    an = np.concatenate([t[2] for t in allz]) if allz else np.zeros(0)
    out, prev = [], None
    for idx in sorted(groups):
        band, fl = groups[idx]
        z, area, nz = tris.get(band.index, (np.zeros(0), np.zeros(0), np.zeros(0)))
        up = nz > config.LEVEL_NORMAL_MIN
        down = nz < -config.LEVEL_NORMAL_MIN
        if len(fl) == 1:
            zs = [_peak(z[up], area[up], band.zmin, band.zmax)[0]]
            how = "grup"
            if zs[0] is None:
                lo = (prev + 0.4) if prev is not None else band.zmin
                u2 = an > config.LEVEL_NORMAL_MIN
                zs = [_peak(az[u2], aa[u2], lo, band.zmax)[0]]
                how = "butun gruplar"
        else:
            lo = (prev + MERGED_MIN_STOREY_M) if prev is not None else band.zmin
            zs = _peaks(z[up], area[up], lo, band.zmax, len(fl), MERGED_MIN_STOREY_M)
            how = "birlesik grup {}".format(band.index)
        if len(zs) < len(fl) or any(v is None for v in zs):
            raise ValueError("Kat {} icin doseme yuzeyi bulunamadi.".format(fl[len([v for v in zs if v is not None])]))
        for i, f in enumerate(fl):
            fz = zs[i]
            cz, ca = None, 0.0
            if len(fl) == 1 and how == "grup":       # a merged story's undersides are landings, not ceilings
                sel = down & (z > fz + config.LEVEL_MIN_HEIGHT_M)
                cz, ca = _peak(z[sel], area[sel], fz + config.LEVEL_MIN_HEIGHT_M, band.zmax)
            out.append(LevelMeasure(floor=f, story=band.index, floor_z=float(fz), ceiling_z=cz, confidence=0.5,
                                    evidence={"found_by": how, "ceiling_area_m2": round(ca, 2)}))
            prev = float(fz)
    return out


def close_floors(measures, limit_m=CLOSE_FLOOR_M):
    """[(alt kat, ust kat, aralik m)]: aralari limit_m'den az olan ardisik katlar."""
    ms = sorted(measures, key=lambda m: m.floor_z)
    return [(a.floor, b.floor, round(b.floor_z - a.floor_z, 2)) for a, b in zip(ms, ms[1:])
            if b.floor_z - a.floor_z < limit_m]


def measure_levels(tris: dict, bands: list, floors: list) -> list:
    bands = sorted(bands, key=lambda b: b.index)
    floors = sorted(floors)
    if len(bands) < len(floors):
        return _measure_grouped(tris, bands, floors)
    if len(bands) != len(floors):
        raise ValueError("DXF'te {} kat, GLB'de {} kat grubu var; eslestirilemedi."
                         .format(len(floors), len(bands)))
    out = []
    for floor, band in zip(floors, bands):
        z, area, nz = tris.get(band.index, (np.zeros(0), np.zeros(0), np.zeros(0)))
        up = nz > config.LEVEL_NORMAL_MIN
        down = nz < -config.LEVEL_NORMAL_MIN
        floor_z, floor_area = _peak(z[up], area[up], band.zmin, band.zmax)
        if floor_z is None:
            raise ValueError("Kat {} icin doseme yuzeyi bulunamadi.".format(floor))
        sel = down & (z > floor_z + config.LEVEL_MIN_HEIGHT_M)
        ceiling_z, ceiling_area = _peak(z[sel], area[sel], floor_z + config.LEVEL_MIN_HEIGHT_M,
                                        band.zmax)
        footprint = max((band.xmax - band.xmin) * (band.ymax - band.ymin), 1e-9)
        out.append(LevelMeasure(
            floor=floor, story=band.index, floor_z=floor_z, ceiling_z=ceiling_z,
            confidence=float(min(1.0, floor_area / footprint)),
            evidence={"floor_area_m2": round(floor_area, 2),
                      "ceiling_area_m2": round(ceiling_area, 2),
                      "triangles": int(len(z))},
        ))
    return out
