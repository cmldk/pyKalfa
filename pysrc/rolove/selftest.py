"""
pyKalfa / Rolove - modul bazli oz-test (Revit gerekmez)

Sentetik Polycam ciktilari (DXF/CSV/GLB/LAZ) uretip `pysrc/rolove`
zincirini parca parca dogrular. Gercek bir tarama veya Revit olmadan
"hala calisiyor mu?" sorusunu cevaplar.

Kullanim:
    C:\\pyKalfa\\env\\Scripts\\python.exe pysrc\\rolove\\selftest.py
    ... selftest.py --only dxf,csv
"""

from __future__ import annotations

import argparse
import math
import sys
import tempfile
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
for extra in (HERE, HERE.parent / "duvar"):
    if str(extra) not in sys.path:
        sys.path.insert(0, str(extra))

import fixtures  # noqa: E402

TESTS = []


def test(group):
    def deco(fn):
        TESTS.append((group, fn))
        return fn
    return deco


def check(condition, detail=""):
    if not condition:
        raise AssertionError(detail)


def approx(value, expected, tol):
    return value is not None and abs(value - expected) <= tol


def raises(exc_type, fn, *args, **kwargs):
    try:
        fn(*args, **kwargs)
    except exc_type:
        return True
    return False


def seg_len(seg):
    (x1, y1), (x2, y2) = seg
    return math.hypot(x2 - x1, y2 - y1)


# --------------------------------------------------------------------------
# dxf
# --------------------------------------------------------------------------

def _two_floor_dxf(path):
    fixtures.write_polycam_dxf(path, {
        2: {"walls": [((0, 0), (5, 0), 0.10), ((5, 0), (5, 4), 0.10)],
            "doors": [((2.5, 0), 0.90, (1, 0))], "windows": [], "openings": [],
            "rooms": [("Living Room 1", [(0, 0), (5, 0), (5, 4), (0, 4)])]},
        3: {"walls": [((0, 0), (3, 0), 0.10)], "doors": [],
            "windows": [((1.5, 0), 1.20, (1, 0))], "openings": [], "rooms": []},
    })


@test("dxf")
def test_dxf_layers_by_floor(tmp):
    import polycam_dxf
    _two_floor_dxf(tmp / "p.dxf")
    fp = polycam_dxf.read_floorplan(tmp / "p.dxf")
    check(sorted(fp.floors) == [2, 3], sorted(fp.floors))
    check(len(fp.floors[2].walls) == 2, len(fp.floors[2].walls))
    w = min(fp.floors[2].walls, key=lambda w: w.center[0][1] + w.center[1][1])
    check(approx(w.thickness, 0.10, 0.002), w.thickness)
    check(approx(seg_len(w.center), 5.0, 0.11), seg_len(w.center))
    d = fp.floors[2].openings[0]
    check(d.kind == "door" and approx(d.width, 0.90, 0.005)
          and approx(d.center[0], 2.5, 0.01), d)
    check(fp.floors[3].openings[0].kind == "window", fp.floors[3].openings)
    check(fp.floors[2].rooms and fp.floors[2].rooms[0].name == "Living Room 1",
          fp.floors[2].rooms)


@test("dxf")
def test_dxf_faces_offset_by_half_thickness(tmp):
    import polycam_dxf
    _two_floor_dxf(tmp / "p.dxf")
    fp = polycam_dxf.read_floorplan(tmp / "p.dxf")
    w = fp.floors[3].walls[0]
    a, b = w.faces()
    ys = sorted([a[0][1], b[0][1]])
    check(approx(ys[0], -0.05, 0.002) and approx(ys[1], 0.05, 0.002), (a, b))


@test("dxf")
def test_dxf_ignores_non_semantic_layers(tmp):
    import polycam_dxf
    fixtures.write_polycam_dxf(tmp / "p.dxf", {
        2: {"walls": [], "doors": [], "windows": [], "openings": [], "rooms": [],
            "junk": True},
    })
    fp = polycam_dxf.read_floorplan(tmp / "p.dxf")
    layers = fp.floors.get(2)
    check(layers is None or (not layers.walls and not layers.openings and not layers.rooms),
          layers)


# --------------------------------------------------------------------------
# csv
# --------------------------------------------------------------------------

@test("csv")
def test_csv_parses_rooms(tmp):
    import polycam_csv
    fixtures.write_polycam_csv(tmp / "r.csv", [
        ("Floor 2", "Entire Floor", "Total livable floor area [m^2]", "89.4"),
        ("Floor 2", "Living Room 1", "Ceiling height [m]", "2.5 "),
        ("Floor 4", "Bedroom 2", "Ceiling height [m]", "0.7 - 2.4 "),
        ("Floor 3", "Other 2", "Ceiling height [m] (approx)", "1.9 - 2.3 "),
        ("Floor 2", "Living Room 1", "Door dimensions [m]", "0.8 x 2.1"),
        ("Floor 2", "Living Room 1", "Window dimensions [m]", "2.6 x 0.9"),
        ("Floor 2", "Living Room 1", "Floor area [m^2]", "35.2"),
        ("Floor 2", "Living Room 1", "Sofa double dimensions (w x h x d) [m]", "3.6 x 0.8 x 1.1"),
        ("All", "Settings", "Wall thickness [m] (total wall length: 158.878)", "0.100"),
    ])
    r = polycam_csv.read_report(tmp / "r.csv")
    lr = r.rooms[(2, "Living Room 1")]
    check(lr.ceiling_min == lr.ceiling_max == 2.5, lr)
    check(lr.doors == [(0.8, 2.1)] and lr.windows == [(2.6, 0.9)], lr)
    check(lr.area == 35.2, lr.area)
    b = r.rooms[(4, "Bedroom 2")]
    check((b.ceiling_min, b.ceiling_max) == (0.7, 2.4), b)
    check((r.rooms[(3, "Other 2")].ceiling_min, r.rooms[(3, "Other 2")].ceiling_max) == (1.9, 2.3))
    check(r.livable_area_by_floor == {2: 89.4}, r.livable_area_by_floor)
    check(r.wall_thickness_setting == 0.100, r.wall_thickness_setting)


# --------------------------------------------------------------------------
# cloud (GLB kat bantlari, LAZ, kat kotlari)
# --------------------------------------------------------------------------

@test("cloud")
def test_story_bands_axis_swap(tmp):
    import numpy as np
    import glb_stories
    # glTF (x, y, z) -> LAZ (x, -z, y)
    verts = np.array([[-1, -8.8, -4], [2, -6.8, 5], [0, -7, 0]], dtype=np.float32)
    fixtures.write_story_glb(tmp / "s.glb", [("Story 0", verts, np.array([[0, 1, 2]]))])
    b = glb_stories.read_story_bands(tmp / "s.glb")[0]
    check(b.index == 0 and b.name == "Story 0", b)
    check(approx(b.zmin, -8.8, 1e-5) and approx(b.zmax, -6.8, 1e-5), b)
    check(approx(b.ymin, -5, 1e-5) and approx(b.ymax, 4, 1e-5), b)
    check(approx(b.xmin, -1, 1e-5) and approx(b.xmax, 2, 1e-5), b)


@test("cloud")
def test_load_laz_reads_points(tmp):
    import numpy as np
    import cloud
    pts = np.array([[1.0, 2.0, 3.0], [-4.5, 0.25, -8.8]] * 50)
    fixtures.write_laz(tmp / "p.laz", pts)
    got = cloud.load_laz(tmp / "p.laz")
    check(got.shape == (100, 3) and got.dtype == np.float32, (got.shape, got.dtype))
    check(np.allclose(got[:2], pts[:2], atol=1e-4), got[:2])


@test("cloud")
def test_load_laz_rejects_georef(tmp):
    import numpy as np
    import cloud
    pts = np.array([[5.406, 51.028, 70.0], [5.4061, 51.0281, 71.0]] * 50)
    fixtures.write_laz(tmp / "g.laz", pts, georef=True)
    check(raises(cloud.GeorefError, cloud.load_laz, tmp / "g.laz"))


@test("cloud")
def test_levels_ignore_table_and_step(tmp):
    import glb_stories
    import levels
    s = fixtures.synthetic_building(tmp, write_files=True)
    bands = glb_stories.read_story_bands(s["paths"]["glb"])
    tris = glb_stories.read_story_triangles(s["paths"]["glb"])
    lv = levels.measure_levels(tris, bands, [1, 2])
    check([m.floor for m in lv] == [1, 2] and [m.story for m in lv] == [0, 1], lv)
    check(approx(lv[0].floor_z, 0.00, 0.02) and approx(lv[1].floor_z, 2.80, 0.02),
          [m.floor_z for m in lv])
    check(approx(lv[0].ceiling_z, 2.50, 0.03) and approx(lv[1].ceiling_z, 5.30, 0.03),
          [m.ceiling_z for m in lv])
    check(0.0 < lv[0].confidence <= 1.0, lv[0].confidence)


@test("cloud")
def test_levels_floor_count_mismatch(tmp):
    import glb_stories
    import levels
    s = fixtures.synthetic_building(tmp, write_files=True)
    bands = glb_stories.read_story_bands(s["paths"]["glb"])
    tris = glb_stories.read_story_triangles(s["paths"]["glb"])
    check(raises(ValueError, levels.measure_levels, tris, bands, [1, 2, 3]))


@test("cloud")
def test_levels_merged_glb_story(tmp):
    # Polycam put floors 2 and 3 in one GLB story (indices 0, 2: story 1 missing): split by their slabs
    import numpy as np
    import glb_stories
    import levels

    def slab(z, a=8.0, n=40):
        return np.full(n, z), np.full(n, a / n), np.ones(n)

    def band(i, lo, hi):
        return glb_stories.StoryBand(i, "Story %d" % i, lo, hi, 0.0, 5.0, 0.0, 5.0)

    z0, a0, n0 = slab(0.0)
    z2 = np.concatenate([slab(2.9)[0], slab(5.9)[0], slab(4.4, 2.0)[0]])
    a2 = np.concatenate([slab(2.9)[1], slab(5.9)[1], slab(4.4, 2.0)[1]])
    n2 = np.ones(len(z2))
    tris = {0: (z0, a0, n0), 2: (z2, a2, n2)}
    lv = levels.measure_levels(tris, [band(0, -0.1, 2.8), band(2, 2.8, 8.5)], [1, 2, 3])
    check([m.floor for m in lv] == [1, 2, 3], lv)
    check(approx(lv[1].floor_z, 2.9, 0.03) and approx(lv[2].floor_z, 5.9, 0.03), [m.floor_z for m in lv])
    check(lv[2].evidence.get("found_by", "").startswith("birlesik"), lv[2].evidence)
    check(levels.close_floors(lv) == [], levels.close_floors(lv))
    near = [levels.LevelMeasure(1, 0, 0.0, None, 1.0), levels.LevelMeasure(2, 1, 0.7, None, 1.0)]
    check(levels.close_floors(near) == [(1, 2, 0.7)], levels.close_floors(near))


@test("refine")
def test_height_ignores_a_stairwell_ceiling(tmp):
    # Polycam calls the open stair hall of the top floor a room with a 13.4 - 15.8 m ceiling (P26-051)
    import types
    import levels
    import refine
    hall = types.SimpleNamespace(name="Other 5", ceiling_min=13.4, ceiling_max=15.8)
    lv = levels.LevelMeasure(6, 5, 12.15, None, 0.5)
    warn = []
    h, st = refine._height({"Other 5"}, {"Other 5": hall}, lv, warn)
    check(approx(h, 2.50, 1e-9) and st == "varsayildi", (h, st))
    check(warn and "kullanilmadi" in warn[0], warn)
    room = types.SimpleNamespace(name="Salon", ceiling_min=2.4, ceiling_max=3.1)
    h2, st2 = refine._height({"Salon"}, {"Salon": room}, lv, [])
    check(approx(h2, 3.1, 0.01) and st2 == "varsayildi", (h2, st2))


# --------------------------------------------------------------------------
# align
# --------------------------------------------------------------------------

@test("align")
def test_align_recovers_rot_and_shift(tmp):
    import align
    faces, pts = fixtures.floor_faces_and_slice(rot_deg=90, mirror=False, shift=(10.3, -1.4),
                                                noise=0.005)
    a = align.align_floor(2, faces, pts)
    check(a.ok, a)
    check(round(a.transform.rot_deg) % 360 == 90 and not a.transform.mirror, a.transform)
    check(approx(a.transform.tx, 10.3, 0.01) and approx(a.transform.ty, -1.4, 0.01), a.transform)
    check(a.rms_m < 0.01, a.rms_m)


@test("align")
def test_align_detects_mirror(tmp):
    import align
    faces, pts = fixtures.floor_faces_and_slice(rot_deg=0, mirror=True, shift=(0, 0), noise=0.005)
    a = align.align_floor(2, faces, pts)
    check(a.ok and a.transform.mirror, a)


@test("align")
def test_align_small_rotation_refined(tmp):
    import align
    faces, pts = fixtures.floor_faces_and_slice(rot_deg=181.5, mirror=False, shift=(-3, 2),
                                                noise=0.005)
    a = align.align_floor(2, faces, pts)
    check(a.ok and approx(a.transform.rot_deg % 360, 181.5, 0.1), a.transform)


@test("align")
def test_align_ok_with_deduped_slice_and_clutter(tmp):
    # Gercek veride dilim 5 cm hucrelere tekillesir (duvar boyunca ~1 nokta /
    # 5 cm) ve duvar dibinde mobilya olur; dogru hizalama yine ok olmali.
    import numpy as np
    import align
    faces, pts = fixtures.floor_faces_and_slice(rot_deg=0, mirror=False, shift=(3, 1),
                                                noise=0.004)
    rng = np.random.default_rng(2)
    clutter = np.column_stack([rng.uniform(4, 7.5, 600), rng.uniform(1.10, 1.25, 600)])
    pts = np.vstack([pts, clutter])
    z = np.full((len(pts), 1), 1.3)
    sl = align.slice_xy(np.hstack([pts, z]).astype(np.float32), 0.0)
    a = align.align_floor(2, faces, sl)
    check(a.ok, a)
    check(approx(a.transform.tx, 3, 0.01) and approx(a.transform.ty, 1, 0.01), a.transform)


@test("align")
def test_support_counts_one_point_per_cell(tmp):
    import numpy as np
    import align
    import polycam_dxf
    wall = [polycam_dxf.DxfWall(2, ((0.0, 0.0), (2.0, 0.0)), 0.10)]
    pts = np.column_stack([np.arange(0, 2.0, 0.05) + 0.025, np.full(40, 0.06)])
    rms, support, _i = align._quality(wall, pts, align.Transform2D(0, False, 0, 0))
    check(support > 0.9 and rms < 0.02, (rms, support))


@test("align")
def test_support_one_visible_face_is_enough(tmp):
    # Dis duvarin dis yuzu iceriden gorunmez: tek yuzu taranmis duvar destekli.
    import numpy as np
    import align
    import polycam_dxf
    wall = [polycam_dxf.DxfWall(2, ((0.0, 0.0), (2.0, 0.0)), 0.10)]
    pts = np.column_stack([np.arange(0, 2.0, 0.05), np.full(40, -0.08)])  # 3 cm iceride
    _rms, support, _i = align._quality(wall, pts, align.Transform2D(0, False, 0, 0))
    check(support > 0.9, support)


@test("align")
def test_align_prefer_resolves_symmetric_floor(tmp):
    # Dikdortgen kat 0/180 derece ve aynaya gore simetrik; Polycam paftasinda
    # butun katlar ayni yonde oldugundan diger katlarin yonu tercih edilir.
    import numpy as np
    import align
    import polycam_dxf
    rect = [((0, 0), (4, 0)), ((4, 0), (4, 2.5)), ((4, 2.5), (0, 2.5)), ((0, 2.5), (0, 0))]
    walls = [polycam_dxf.DxfWall(1, s, 0.10) for s in rect]
    faces = [f for w in walls for f in w.faces()]
    pts = np.vstack([np.linspace(a, b, 200) for a, b in faces]) + np.array([5.0, -2.0])
    a = align.align_floor(1, walls, pts, prefer=(0, False))
    check(a.ok and round(a.transform.rot_deg) % 360 == 0 and not a.transform.mirror, a)
    check(approx(a.transform.tx, 5.0, 0.01) and approx(a.transform.ty, -2.0, 0.01), a)


@test("align")
def test_align_auto_uses_low_slice_for_knee_walls(tmp):
    # Cati kati: duvarlar yalniz 0.8 m (diz duvari); 1.0-1.6 m'de egik cati
    # yuzeyi duvarlardan 0.6 m iceride. Alcak dilim secilmeli.
    import numpy as np
    import align
    walls, xy = fixtures.floor_faces_and_slice(rot_deg=0, mirror=False, shift=(2, 3),
                                               noise=0.004)
    low = np.column_stack([np.repeat(xy, 4, axis=0),
                           np.tile([0.2, 0.45, 0.55, 0.75], len(xy))])
    xs = np.arange(0.0, 8.0, 0.02)
    roof_xy = np.vstack([np.column_stack([xs, np.full_like(xs, 1.2)]),
                         np.column_stack([xs, np.full_like(xs, 4.8)])]) + np.array([2.0, 3.0])
    high = np.column_stack([np.repeat(roof_xy, 3, axis=0),
                            np.tile([1.1, 1.3, 1.5], len(roof_xy))])
    pts = np.vstack([low, high]).astype(np.float32)
    a = align.align_floor_auto(4, walls, pts, 0.0, prefer=(0, False))
    check(a.ok and tuple(a.slice_band) == (0.4, 0.65), a)
    check(approx(a.transform.tx, 2, 0.01) and approx(a.transform.ty, 3, 0.01), a.transform)


@test("align")
def test_align_rejects_unrelated_cloud(tmp):
    import numpy as np
    import align
    faces, _ = fixtures.floor_faces_and_slice(rot_deg=0, mirror=False, shift=(0, 0), noise=0)
    a = align.align_floor(2, faces, np.random.default_rng(1).uniform(-5, 5, (5000, 2)))
    check(not a.ok and a.reason, a)


@test("align")
def test_transform_apply_roundtrip(tmp):
    import numpy as np
    import align
    t = align.Transform2D(rot_deg=90, mirror=True, tx=1.0, ty=2.0)
    got = t.apply(np.array([[1.0, 0.0], [0.0, 1.0]]))
    # ayna (x, -y) -> 90 derece (-y', x') -> oteleme
    check(np.allclose(got, [[1.0, 3.0], [2.0, 2.0]]), got)
    check(np.allclose(t.apply((1.0, 0.0)), (1.0, 3.0)), t.apply((1.0, 0.0)))
    check(np.allclose(t.apply_dir((0.0, 1.0)), (1.0, 0.0)), t.apply_dir((0.0, 1.0)))


@test("align")
def test_slice_xy_band_and_dedupe(tmp):
    import numpy as np
    import align
    pts = np.array([[0.01, 0.01, 1.2], [0.02, 0.02, 1.3], [5, 5, 0.2], [1, 1, 2.0]],
                   dtype=np.float32)
    sl = align.slice_xy(pts, 0.0)
    check(sl.shape == (1, 2), sl)


# --------------------------------------------------------------------------
# refine
# --------------------------------------------------------------------------
# Sentetik binada duvar sirasi fixtures.SYN_WALLS ile ayni:
#   0 alt dis (dogru), 1 sag dis (ic yuz 3 cm kayik), 2 ust dis (dogru),
#   3 sol dis (ic yuz 25 cm kayik), 4 ic duvar (DXF 0.10 / 3.04; gercek 0.20 / 3.00)

_REFINED = {}


def _refined(tmp, floor):
    if floor not in _REFINED:
        import polycam_csv
        import polycam_dxf
        import levels
        import refine
        from align import Transform2D
        s = fixtures.synthetic_building(tmp)
        ox, oy = s["dxf_offset"]
        walls = [polycam_dxf.DxfWall(floor, ((x1 + ox, y1 + oy), (x2 + ox, y2 + oy)), t)
                 for (x1, y1), (x2, y2), t in fixtures.SYN_WALLS]
        rooms = [polycam_dxf.DxfRoom(floor, n, poly) for n, poly in s["rooms_scan"][floor]]
        fz, cz = s["floors"][floor]
        level = levels.LevelMeasure(floor, floor - 1, fz, cz, 1.0)
        report = [polycam_csv.RoomReport(2, "Bedroom 2", 0.7, 2.4),
                  polycam_csv.RoomReport(2, "Room B2", 2.5, 2.5)]
        report = [r for r in report if r.floor == floor]
        tf = Transform2D(0.0, False, -ox, -oy)
        _REFINED[floor] = refine.refine_floor(walls, rooms, tf, s["points"], level, report)
    return _REFINED[floor]


def _room_side_ok(w, rooms):
    import geom2d
    (x1, y1), (x2, y2) = w.line
    mx, my = (x1 + x2) / 2.0, (y1 + y2) / 2.0
    inside = (mx - w.outward[0] * 0.2, my - w.outward[1] * 0.2)
    outside = (mx + w.outward[0] * 0.2, my + w.outward[1] * 0.2)
    in_room = any(geom2d.point_in_polygon(inside, p) for _, p in rooms)
    out_room = any(geom2d.point_in_polygon(outside, p) for _, p in rooms)
    return in_room and not out_room


def _rw(line, side="interior"):
    import refine
    return refine.RefinedWall(
        floor=2, dxf_center=line, side=side, location="center", line=line, outward=None,
        thickness_dxf=0.10, measured_thickness=None, thickness_group_m=None, height=2.5,
        height_status="olculdu", status="duzeltildi", deviation_cm=0.0, support=0,
        warnings=[])


@test("refine")
def test_interior_wall_measured(tmp):
    w = _refined(tmp, 1)[4]
    check(w.side == "interior" and w.status == "olculdu", (w.side, w.status, w.warnings))
    check(w.location == "center" and w.outward is None, (w.location, w.outward))
    check(approx(w.measured_thickness, 0.20, 0.01) and w.thickness_group_m == 0.20,
          (w.measured_thickness, w.thickness_group_m))
    check(approx(w.deviation_cm, 4.0, 1.0), w.deviation_cm)
    check(approx(w.line[0][0], 3.00, 0.01) and approx(w.line[1][0], 3.00, 0.01), w.line)


@test("refine")
def test_exterior_wall_face_corrected(tmp):
    w = _refined(tmp, 1)[1]
    check(w.side == "exterior" and w.location == "interior_face", (w.side, w.location))
    check(w.status == "duzeltildi" and w.outward is not None, (w.status, w.warnings))
    check(w.measured_thickness is None, w.measured_thickness)
    check(approx(w.line[0][0], 6.00, 0.01) and approx(w.line[1][0], 6.00, 0.01), w.line)
    check(approx(w.deviation_cm, 3.0, 1.0), w.deviation_cm)
    check(_room_side_ok(w, fixtures.SYN_ROOMS[1]), (w.line, w.outward))


@test("refine")
def test_correct_exterior_walls_unchanged(tmp):
    ws = _refined(tmp, 1)
    for i, y in ((0, 0.0), (2, 4.0)):
        w = ws[i]
        check(w.side == "exterior" and w.status == "duzeltildi", (i, w.side, w.status))
        check(approx(w.line[0][1], y, 0.01) and approx(w.line[1][1], y, 0.01), (i, w.line))
        check(w.deviation_cm < 1.0, (i, w.deviation_cm))
        check(_room_side_ok(w, fixtures.SYN_ROOMS[1]), (i, w.outward))


@test("refine")
def test_large_shift_not_applied(tmp):
    w = _refined(tmp, 1)[3]
    check(w.side == "exterior" and w.status == "varsayildi" and w.warnings,
          (w.side, w.status, w.warnings))
    check(approx(w.line[0][0], -0.25, 0.005), w.line)       # DXF ic yuzu korunur
    check(w.outward is not None and w.outward[0] < -0.99, w.outward)   # disari = -x
    # Sapma, uygulanmasa da taramanin gosterdigi kaymadir (0 degil).
    check(approx(w.deviation_cm, 25.0, 1.0), w.deviation_cm)


@test("refine")
def test_heights(tmp):
    w1 = _refined(tmp, 1)[4]
    check(w1.height == 2.50 and w1.height_status == "olculdu", (w1.height, w1.height_status))
    w2 = _refined(tmp, 2)[4]                                 # Bedroom 2 | Room B2
    check(w2.height == 2.40 and w2.height_status == "varsayildi",
          (w2.height, w2.height_status))


@test("refine")
def test_join_corners_closes_gap(tmp):
    import refine
    a = _rw(((0.0, 0.0), (5.0, 0.0)))
    b = _rw(((5.0, 0.08), (5.0, 4.0)))
    n = refine.join_corners([a, b], 0.15)
    check(n == 2, n)
    check(seg_len((a.line[1], b.line[0])) < 1e-6 and seg_len((a.line[1], (5.0, 0.0))) < 1e-6,
          (a.line, b.line))


@test("refine")
def test_join_corners_t_junction_and_far(tmp):
    import refine
    a = _rw(((0.0, 0.0), (6.0, 0.0)))
    b = _rw(((3.0, 0.10), (3.0, 4.0)))                       # T: a'nin ortasina 10 cm
    c = _rw(((10.0, 0.0), (12.0, 0.0)))                      # uzak: dokunulmaz
    n = refine.join_corners([a, b, c], 0.15)
    check(n == 1, n)
    check(seg_len((b.line[0], (3.0, 0.0))) < 1e-6, b.line)
    check(a.line == ((0.0, 0.0), (6.0, 0.0)) and c.line == ((10.0, 0.0), (12.0, 0.0)),
          (a.line, c.line))


# --------------------------------------------------------------------------
# openings
# --------------------------------------------------------------------------
# Tek dis duvar: DXF ekseni y=-0.05 (x 0..6, t 0.10) -> taramada ic yuzu y=0.02
# (7 cm duzeltilmis); oda y>0 tarafinda. DXF->tarama donusumu: +10/+5 oteleme.

_OP_TF = (0.0, False, -10.0, -5.0)
L_SHAPE = [(0, 0), (4, 0), (4, 1), (1, 1), (1, 4), (0, 4)]


def _op_wall(height=2.50):
    w = _rw(((0.0, 0.02), (6.0, 0.02)), side="exterior")
    w.dxf_center = ((10.0, 4.95), (16.0, 4.95))
    w.location, w.outward, w.height = "interior_face", (0.0, -1.0), height
    return w


def _op(kind, width, center=(13.0, 4.95)):
    import polycam_dxf
    return polycam_dxf.DxfOpening(2, kind, center, width, (1.0, 0.0))


def _place(ops, csv_doors=(), csv_windows=(), wall_height=2.50):
    import openings
    import polycam_csv
    import polycam_dxf
    from align import Transform2D
    rooms = [polycam_dxf.DxfRoom(2, "Room", [(0, 0), (6, 0), (6, 4), (0, 4)])]
    report = [polycam_csv.RoomReport(2, "Room", doors=list(csv_doors),
                                     windows=list(csv_windows))]
    return openings.place_openings(ops, [_op_wall(wall_height)], Transform2D(*_OP_TF),
                                   rooms, report)


@test("openings")
def test_door_height_from_csv(tmp):
    out, rejected = _place([_op("door", 0.80)], csv_doors=[(0.8, 2.1), (2.9, 2.4)])
    o = out[0]
    check(rejected == [] and o.host == 0, rejected)
    check(o.height == 2.10 and o.status["height"] == "olculdu" and o.status["width"] == "olculdu",
          (o.height, o.status))
    check(o.width == 0.80 and o.sill == 0.0 and o.status["sill"] == "olculdu", (o.width, o.sill))
    check(approx(o.offset, 3.0, 1e-6), o.offset)


@test("openings")
def test_window_ambiguous_csv_defaults(tmp):
    out, _ = _place([_op("window", 1.50)], csv_windows=[(1.5, 1.5), (1.45, 1.3)])
    o = out[0]
    check(o.height == 1.20 and o.status["height"] == "varsayildi", (o.height, o.status))
    check(o.sill == 0.90 and o.status["sill"] == "varsayildi", (o.sill, o.status))


@test("openings")
def test_identical_csv_records_not_ambiguous(tmp):
    out, _ = _place([_op("door", 0.83)], csv_doors=[(0.8, 2.0), (0.8, 2.0)])
    check(out[0].height == 2.00 and out[0].status["height"] == "olculdu", out[0])
    check(out[0].width == 0.85, out[0].width)                 # round_dim(0.83)


@test("openings")
def test_opening_without_host_rejected(tmp):
    out, rejected = _place([_op("door", 0.9, center=(50.0, 50.0))])
    check(out == [] and len(rejected) == 1 and rejected[0]["reason"], rejected)
    check(rejected[0]["kind"] == "door" and rejected[0]["floor"] == 2, rejected)


@test("openings")
def test_opening_wider_than_host_rejected(tmp):
    out, rejected = _place([_op("opening", 7.0)])
    check(out == [] and "genis" in rejected[0]["reason"], rejected)


@test("openings")
def test_opening_height_clipped_to_wall(tmp):
    out, _ = _place([_op("door", 0.9)], csv_doors=[(0.9, 2.3)], wall_height=2.20)
    o = out[0]
    check(o.height == 2.20 and o.warnings, (o.height, o.warnings))


@test("openings")
def test_label_point_inside_concave(tmp):
    import geom2d
    import openings
    p = openings.label_point(L_SHAPE)
    check(geom2d.point_in_polygon(p, L_SHAPE), p)
    sq = [(0, 0), (2, 0), (2, 2), (0, 2)]
    check(geom2d.point_in_polygon(openings.label_point(sq), sq))


# --------------------------------------------------------------------------
# prepare (CLI uctan uca)
# --------------------------------------------------------------------------

def run_cli(args):
    import subprocess
    proc = subprocess.run([sys.executable, str(HERE / "prepare_rolove_input.py")] + list(args),
                          capture_output=True, text=True, encoding="utf-8", errors="replace")
    run_cli.last = proc
    return proc.returncode


def _load_json(path):
    import json
    return json.loads(Path(path).read_text("utf-8"))


def _ids(j):
    return {k: sorted(x["id"] for x in j[k]) for k in ("levels", "walls", "openings", "rooms")}


@test("prepare")
def test_prepare_end_to_end_synthetic(tmp):
    s = fixtures.synthetic_building(tmp, write_files=True)
    code = run_cli(["--input", str(tmp / "p.dxf"), "--output-dir", str(tmp / "out")])
    check(code == 0, (code, run_cli.last.stderr[-800:]))
    check("PROGRESS|100|" in run_cli.last.stdout, run_cli.last.stdout[-300:])
    j = _load_json(tmp / "out" / "rolove_input.json")
    check(j["schema_version"] == 1 and len(j["levels"]) == 2, j.get("levels"))
    check(all(a["ok"] for a in j["alignment"]), j["alignment"])
    check(j["walls"] and j["openings"] and j["rooms"], j["stats"]["counts"])
    check(j["z_datum"]["floor"] == s["main_floor"], j["z_datum"])
    lv = {x["floor"]: x for x in j["levels"]}
    check(lv[2]["elevation_m"] == 0.0 and lv[1]["elevation_m"] == -2.80, lv)
    check(approx(lv[1]["elevation_ft"], -2.80 / 0.3048, 1e-6), lv[1])
    check(len({w["id"] for w in j["walls"]}) == len(j["walls"]) == 10, len(j["walls"]))
    ids = {w["id"] for w in j["walls"]}
    check(all(o["host_id"] in ids for o in j["openings"]), j["openings"])
    kinds = sorted(o["kind"] for o in j["openings"])
    check(kinds == ["door", "door", "window", "window"], kinds)
    inner = [w for w in j["walls"] if w["floor"] == 1 and w["side"] == "interior"]
    check(len(inner) == 1 and inner[0]["thickness_group_cm"] == 20, inner)
    check(any(g["cm"] == 20 for g in j["thickness_groups"]), j["thickness_groups"])
    check(j["missing"] == [] and all(Path(p).exists() for p in j["previews"]), j["previews"])
    check(set(j["source"]["files"]) == {"dxf", "csv", "laz", "glb"}, j["source"])


@test("prepare")
def test_stable_ids_repeatable(tmp):
    fixtures.synthetic_building(tmp, write_files=True)
    check(run_cli(["--input", str(tmp / "p.dxf"), "--output-dir", str(tmp / "o1")]) == 0)
    check(run_cli(["--input", str(tmp / "p.dxf"), "--output-dir", str(tmp / "o2")]) == 0)
    a, b = _load_json(tmp / "o1" / "rolove_input.json"), _load_json(tmp / "o2" / "rolove_input.json")
    check(_ids(a) == _ids(b), (_ids(a), _ids(b)))


@test("prepare")
def test_stable_id_uses_rounded_dxf_coords(tmp):
    import prepare_rolove_input as pri
    a = pri.stable_id("wall", 2, [(10.001, 5.0), (16.0, 5.0)])
    b = pri.stable_id("wall", 2, [(16.0, 5.0), (10.004, 5.0)])
    check(a == b and len(a) == 12, (a, b))
    check(a != pri.stable_id("wall", 3, [(10.0, 5.0), (16.0, 5.0)]))


@test("prepare")
def test_unmeasured_interior_walls_take_most_common_measured_group(tmp):
    import prepare_rolove_input as pri

    def iw(line, measured=None, status="olculdu", face_side=None):
        w = _rw(line)
        w.measured_thickness = measured
        w.thickness_group_m = None if measured is None else 0.15
        w.status, w.face_side = status, face_side
        return w

    measured = [iw(((0, y), (4, y)), 0.15) for y in (0.0, 1.0)]
    one_face = iw(((0, 5.0), (4, 5.0)), status="duzeltildi", face_side=1.0)  # yuz y=5.05
    unseen = iw(((0, 7.0), (4, 7.0)), status="varsayildi")
    ext = _rw(((0, 9.0), (4, 9.0)), side="exterior")
    ext.location = "interior_face"
    g = pri.assign_interior_groups([measured + [one_face, unseen, ext]])
    check(g == 0.15, g)
    check(one_face.thickness_group_m == 0.15 and unseen.thickness_group_m == 0.15,
          (one_face.thickness_group_m, unseen.thickness_group_m))
    # gorulen yuz (y = 5.0 + 0.10/2 = 5.05) yerinde kalir: yeni eksen 5.05 - 0.15/2
    check(approx(one_face.line[0][1], 4.975, 1e-9) and approx(one_face.line[1][1], 4.975, 1e-9),
          one_face.line)
    check(unseen.line == ((0, 7.0), (4, 7.0)), unseen.line)              # DXF ekseni kalir
    check(ext.thickness_group_m is None, ext.thickness_group_m)
    check(pri.assign_interior_groups([[one_face]]) is None)             # olculen yoksa dokunma


@test("prepare")
def test_prepare_missing_inputs(tmp):
    s = fixtures.synthetic_building(tmp, write_files=True)
    s["paths"]["glb"].unlink()
    code = run_cli(["--input", str(tmp / "p.dxf"), "--output-dir", str(tmp / "out")])
    check(code == 2, (code, run_cli.last.stderr[-500:]))
    j = _load_json(tmp / "out" / "rolove_input.json")
    check(len(j["missing"]) == 1 and j["missing"][0]["file"] == "glb", j["missing"])
    check(j["missing"][0]["polycam_export"], j["missing"])
    check(j["walls"] == [] and j["levels"] == [], j["stats"])


@test("prepare")
def test_prepare_skips_unaligned_floor(tmp):
    s = fixtures.synthetic_building(tmp, write_files=True)
    pts = s["points"][s["points"][:, 2] < 2.7]                # Kat 2 taranmamis
    fixtures.write_laz(s["paths"]["laz"], pts)
    code = run_cli(["--input", str(tmp / "p.dxf"), "--output-dir", str(tmp / "out")])
    check(code == 0, (code, run_cli.last.stderr[-800:]))
    j = _load_json(tmp / "out" / "rolove_input.json")
    al = {a["floor"]: a for a in j["alignment"]}
    check(al[1]["ok"] and not al[2]["ok"] and al[2]["reason"], al)
    check({w["floor"] for w in j["walls"]} == {1}, {w["floor"] for w in j["walls"]})
    check({r["floor"] for r in j["rooms"]} == {1} and {o["floor"] for o in j["openings"]} == {1})
    check(any(r["kind"] == "floor" and r["floor"] == 2 for r in j["rejected"]), j["rejected"])


@test("prepare")
def test_find_inputs_from_zip_ignores_georef(tmp):
    import zipfile
    import prepare_rolove_input as pri
    s = fixtures.synthetic_building(tmp, write_files=True)
    src = tmp / "src"
    src.mkdir()
    with zipfile.ZipFile(src / "p (1).zip", "w") as z:
        z.write(s["paths"]["dxf"], "p.dxf")
        z.write(s["paths"]["csv"], "p.csv")
    s["paths"]["glb"].rename(src / "p.glb")
    s["paths"]["laz"].rename(src / "p georef.laz")
    found, missing = pri.find_inputs(src / "p (1).zip", tmp / "out")
    check(set(found) == {"dxf", "csv", "glb"}, found)
    check(found["dxf"].parent == tmp / "out" / "rolove_src", found["dxf"])
    check(found["glb"] == src / "p.glb", found["glb"])
    check([m["file"] for m in missing] == ["laz"] and "georef" in missing[0]["polycam_export"],
          missing)


@test("prepare")
def test_find_inputs_zip_without_dxf_says_so(tmp):
    """Polycam'in OBJ (mesh) zip'i secilirse: 'bu zip'te DXF yok' denmeli."""
    import zipfile
    import prepare_rolove_input as pri
    with zipfile.ZipFile(tmp / "p.zip", "w") as z:
        z.writestr("p.obj", "o mesh\n")
        z.writestr("p_mtl.mtl", "\n")
    found, missing = pri.find_inputs(tmp / "p.zip", tmp / "out")
    dxf = [m for m in missing if m["file"] == "dxf"]
    check(dxf and "p.zip" in dxf[0].get("note", "") and "DXF" in dxf[0]["note"], missing)


# --------------------------------------------------------------------------
# ledger (Revit tarafi defteri; saf Python, Revit import'u yok)
# --------------------------------------------------------------------------

def _ledger():
    lib = HERE.parent.parent / "lib" / "pykalfa" / "rolove"
    if str(lib) not in sys.path:
        sys.path.insert(0, str(lib))
    import ledger
    return ledger


@test("ledger")
def test_plan_actions_respects_deleted(tmp):
    ledger = _ledger()
    r = ledger.plan_actions(["a", "b", "c"], {"a": "u1", "b": "u2"}, {"u1"})
    check(r == {"create": ["c"], "keep": ["a"], "deleted": ["b"]}, r)


@test("ledger")
def test_foreign_items(tmp):
    ledger = _ledger()
    items = {"p-a": "u1", "abc": "u2", "p-b": "u3", "def": "u4"}
    check(ledger.foreign_items(items, "p-") == ["abc", "def"], ledger.foreign_items(items, "p-"))
    check(ledger.foreign_items({}, "p-") == [])


@test("ledger")
def test_insert_point_on_wall_axis(tmp):
    # Dis duvarin JSON hatti IC YUZ: kapi/pencere noktasi yuzeyde kalirsa
    # Revit host'a oturtamiyor (duvar kesilmiyor). Nokta eksene alinmali.
    _ledger()
    import inserts
    ext = {"location": "interior_face", "start_ft": [0.0, 0.0], "end_ft": [10.0, 0.0],
           "outward": [0.0, -1.0]}
    x, y = inserts.insert_point_ft(ext, 4.0, 1.0)
    check(approx(x, 4.0, 1e-9) and approx(y, -0.5, 1e-9), (x, y))
    inner = {"location": "center", "start_ft": [0.0, 0.0], "end_ft": [0.0, 10.0],
             "outward": None}
    x, y = inserts.insert_point_ft(inner, 3.0, 0.5)
    check(approx(x, 0.0, 1e-9) and approx(y, 3.0, 1e-9), (x, y))


@test("ledger")
def test_count_prefixed(tmp):
    ledger = _ledger()
    items = {"p-floor-2-0": "u1", "p-floor-3-0": "u2", "p-w1": "u3", "abc": "u4"}
    check(ledger.count_prefixed(items, "p-floor-", {"u1", "u3", "u4"}) ==
          {"alive": 1, "deleted": 1}, ledger.count_prefixed(items, "p-floor-", {"u1"}))


def _inputs():
    _ledger()                                   # lib/pykalfa/rolove sys.path'e
    import inputs
    return inputs


@test("inputs")
def test_inputs_guess_siblings_and_skip_georef(tmp):
    inputs = _inputs()
    for name in ("Ev (1).dxf", "Ev.csv", "Ev georef.laz", "Ev.las", "Ev.glb", "baska.glb"):
        (tmp / name).write_bytes(b"x")
    g = inputs.guess(str(tmp / "Ev (1).dxf"))
    check(g == {"dxf": str(tmp / "Ev (1).dxf"), "csv": str(tmp / "Ev.csv"),
                "laz": str(tmp / "Ev.las"), "glb": str(tmp / "Ev.glb")}, g)
    (tmp / "Ev.las").unlink()
    g = inputs.guess(str(tmp / "Ev (1).dxf"))
    check("laz" not in g, g)                    # yalniz georef'li var: onerilmez
    check([k for k, _ in inputs.problems(g)] == ["laz"], inputs.problems(g))
    g["laz"] = str(tmp / "Ev georef.laz")
    check([k for k, _ in inputs.problems(g)] == ["laz"], inputs.problems(g))
    check(inputs.label("laz").startswith("Input 3 - Nokta bulutu"), inputs.label("laz"))


@test("inputs")
def test_inputs_zip_csv_and_obj_zip(tmp):
    import zipfile
    inputs = _inputs()
    with zipfile.ZipFile(tmp / "Plan.zip", "w") as z:
        z.writestr("Plan.dxf", "0\nEOF\n")
        z.writestr("Plan.csv", "a\n")
    (tmp / "Plan.laz").write_bytes(b"x")
    (tmp / "Plan.glb").write_bytes(b"x")
    g = inputs.guess(str(tmp / "Plan.zip"))
    check(g["csv"] == inputs.FROM_ZIP and not inputs.problems(g), (g, inputs.problems(g)))
    check(inputs.cli_args(g) == ["--input", str(tmp / "Plan.zip"), "--laz", str(tmp / "Plan.laz"),
                                 "--glb", str(tmp / "Plan.glb")], inputs.cli_args(g))
    with zipfile.ZipFile(tmp / "Mesh.zip", "w") as z:
        z.writestr("Mesh.obj", "o\n")
    bad = inputs.problems({"dxf": str(tmp / "Mesh.zip"), "csv": str(tmp / "Plan.laz"),
                           "laz": str(tmp / "Plan.laz"), "glb": str(tmp / "Plan.glb")})
    check(sorted(k for k, _ in bad) == ["csv", "dxf"], bad)     # yanlis uzanti + OBJ zip


@test("ledger")
def test_ledger_roundtrip_and_corrupt(tmp):
    ledger = _ledger()
    d = {"version": 1, "sources": ["k"], "items": {"a": "u"}}
    check(ledger.loads(ledger.dumps(d))["items"] == {"a": "u"})
    check(ledger.loads("not json") == ledger.empty())
    check(ledger.loads("") == ledger.empty() and ledger.loads(None) == ledger.empty())
    check(ledger.loads('{"version": 1}') == ledger.empty(), ledger.loads('{"version": 1}'))
    check(ledger.empty() is not ledger.empty())                 # paylasilan sozluk yok


# --------------------------------------------------------------------------
# Prototip (toparlama)
# --------------------------------------------------------------------------

M2FT = 1.0 / 0.3048


def _pw(floor, a, b, side="exterior", status="olculdu", wid=None, height_m=2.45):
    """Metre cinsinden uclarla prototip test duvari (JSON bicimi, feet)."""
    _pw.n = getattr(_pw, "n", 0) + 1
    return {"id": wid or "w{}".format(_pw.n), "floor": floor, "side": side,
            "location": "interior_face" if side == "exterior" else "center",
            "start_ft": [a[0] * M2FT, a[1] * M2FT], "end_ft": [b[0] * M2FT, b[1] * M2FT],
            "outward": None, "status": status, "deviation_cm": 0.0,
            "height_m": height_m, "height_ft": height_m * M2FT, "warnings": []}


def _rot(p, deg, about=(0.0, 0.0)):
    a = math.radians(deg)
    x, y = p[0] - about[0], p[1] - about[1]
    return (about[0] + x * math.cos(a) - y * math.sin(a),
            about[1] + x * math.sin(a) + y * math.cos(a))


def _wall_deg(w):
    (x1, y1), (x2, y2) = w["start_ft"], w["end_ft"]
    return math.degrees(math.atan2(y2 - y1, x2 - x1))


def _mid(w):
    (x1, y1), (x2, y2) = w["start_ft"], w["end_ft"]
    return ((x1 + x2) / 2.0, (y1 + y2) / 2.0)


def _rect_walls(floor, x0, y0, x1, y1, **kw):
    return [_pw(floor, (x0, y0), (x1, y0), **kw), _pw(floor, (x1, y0), (x1, y1), **kw),
            _pw(floor, (x1, y1), (x0, y1), **kw), _pw(floor, (x0, y1), (x0, y0), **kw)]


def _proto_doc(walls, floors_elev, openings=(), rooms=(), main_floor=2):
    return {"z_datum": {"floor": main_floor, "offset_m": 0.0},
            "levels": [{"id": "lv{}".format(f), "floor": f, "name": "Kat {} (Scan)".format(f),
                        "elevation_m": e, "elevation_ft": e * M2FT}
                       for f, e in floors_elev.items()],
            "walls": list(walls), "openings": list(openings), "rooms": list(rooms),
            "rejected": [], "warnings": [], "previews": [], "params": {}}


@test("proto")
def test_dominant_angle_ignores_minority_skew(tmp):
    import prototype as P
    ws = [_pw(2, (0, 0), (10, 0)), _pw(2, (0, 0), (0, 8)),
          _pw(2, (0, 0), _rot((6, 0), 3.0))]
    check(approx(math.degrees(P.dominant_angle(ws, 2)), 0.0, 0.05),
          math.degrees(P.dominant_angle(ws, 2)))
    tilted = [_pw(2, _rot((0, 0), 20), _rot((10, 0), 20)), _pw(2, (0, 0), _rot((0, 8), 20))]
    check(approx(math.degrees(P.dominant_angle(tilted, 2)), 20.0, 0.05))


@test("proto")
def test_dominant_angle_wraps_mod90(tmp):
    import prototype as P
    ws = [_pw(2, (0, 0), _rot((10, 0), 89.8)), _pw(2, (0, 0), _rot((10, 0), 0.2))]
    deg = math.degrees(P.dominant_angle(ws, 2))
    check(min(abs(deg), abs(deg - 90.0)) < 0.25, deg)


@test("proto")
def test_square_up_corner_stays_on_both_lines(tmp):
    import prototype as P
    # a corner rejoined at the midpoint of two ends left one wall 0.6 deg off; square_up turns it back and the
    # corner is the intersection of the exact lines
    a = _pw(2, (0, 0), (10, 0))
    b = _pw(2, (10.0, 0.0), (10.0 - 8 * math.sin(math.radians(0.6)), 8 * math.cos(math.radians(0.6))))
    n = P.square_up([a, b], 0.0)
    check(n == 1, n)
    check(approx(abs(_wall_deg(b)), 90.0, 1e-6), _wall_deg(b))
    check(approx(a["end_ft"][0], b["start_ft"][0], 1e-6) and approx(a["end_ft"][1], b["start_ft"][1], 1e-6),
          (a["end_ft"], b["start_ft"]))
    check(approx(_wall_deg(a), 0.0, 1e-9))


@test("proto")
def test_align_axes_turns_the_plan(tmp):
    import prototype as P
    doc = {"prototype": {"theta_deg": 0.24},
           "walls": [{"floor": 2, "start_ft": list(_rot((0, 0), 0.24)), "end_ft": list(_rot((10, 0), 0.24)),
                      "outward": list(_rot((0, -1), 0.24))}],
           "rooms": [{"polygon_ft": [list(_rot(q, 0.24)) for q in ((0, 0), (10, 0), (10, 8))],
                      "label_point_ft": list(_rot((5, 4), 0.24))}],
           "stairs": [{"start_ft": list(_rot((2, 2), 0.24)), "end_ft": list(_rot((2, 6), 0.24))}]}
    got = P.align_axes(doc)
    check(approx(got, -0.24, 1e-9), got)
    w = doc["walls"][0]
    check(approx(w["end_ft"][1], 0.0, 1e-9) and approx(w["outward"][0], 0.0, 1e-9), w)
    check(approx(doc["stairs"][0]["end_ft"][0], 2.0, 1e-9), doc["stairs"][0])
    check(approx(doc["rooms"][0]["polygon_ft"][2][0], 10.0, 1e-9), doc["rooms"][0])
    check(doc["prototype"]["axis_rotation_deg"] == -0.24 and approx(doc["prototype"]["theta_deg"], 0.0, 1e-6))
    far = {"prototype": {"theta_deg": 17.0}, "walls": []}
    check(P.align_axes(far) == 0.0 and far["prototype"]["axis_rotation_deg"] == 0.0)


@test("proto")
def test_orthogonalize_small_angle(tmp):
    import prototype as P
    w = _pw(2, (0, 0), _rot((10, 0), 4.0))
    mid = _mid(w)
    n = P.orthogonalize([w], 0.0)
    check(n == 1 and approx(_wall_deg(w), 0.0, 1e-6), (n, _wall_deg(w)))
    check(approx(_mid(w)[0], mid[0], 1e-9) and approx(_mid(w)[1], mid[1], 1e-9))
    v = _pw(2, (0, 0), _rot((0, 8), -3.0))
    check(P.orthogonalize([v], 0.0) == 1 and approx(abs(_wall_deg(v)), 90.0, 1e-6))


@test("proto")
def test_orthogonalize_skips_large_angle(tmp):
    import prototype as P
    ws = [_pw(2, (0, 0), _rot((10, 0), 8.0)), _pw(2, (0, 0), _rot((4, 0), 30.0))]
    before = [list(w["end_ft"]) for w in ws]
    check(P.orthogonalize(ws, 0.0) == 0)
    check([w["end_ft"] for w in ws] == before)


@test("proto")
def test_stack_exterior_snaps_close_parallel(tmp):
    import prototype as P
    k2 = _pw(2, (0, 0), (10, 0))
    k3 = _pw(3, (2, 0.10), (8, 0.10))
    n = P.stack_exterior([k2, k3], 2)
    check(n == 1, n)
    check(approx(k3["start_ft"][1], 0.0, 1e-6) and approx(k3["end_ft"][1], 0.0, 1e-6), k3)
    check(approx(k3["start_ft"][0], 2 * M2FT, 1e-6), k3)          # uzunluk/konum korunur
    check(k2["start_ft"] == [0.0, 0.0] and k2["end_ft"] == [10 * M2FT, 0.0], k2)


@test("proto")
def test_stack_exterior_keeps_far_and_interior(tmp):
    import prototype as P
    k2 = _pw(2, (0, 0), (10, 0))
    far = _pw(3, (2, 0.30), (8, 0.30))
    inner = _pw(3, (2, 0.05), (8, 0.05), side="interior")
    beside = _pw(3, (12, 0.05), (15, 0.05))                       # planda ortusmuyor
    check(P.stack_exterior([k2, far, inner, beside], 2) == 0)
    check(approx(far["start_ft"][1], 0.30 * M2FT, 1e-9) and
          approx(inner["start_ft"][1], 0.05 * M2FT, 1e-9) and
          approx(beside["start_ft"][1], 0.05 * M2FT, 1e-9))


@test("proto")
def test_tidy_labels_moved_walls(tmp):
    import prototype as P
    ws = _rect_walls(2, 0, 0, 10, 8)
    ws[0] = _pw(2, _rot((0, 0), 4.0, (5, 0)), _rot((10, 0), 4.0, (5, 0)), wid="skew")
    ws[2]["status"] = "varsayildi"
    doc = P.tidy(_proto_doc(ws, {2: 0.0}))
    by = {w["id"]: w for w in doc["walls"]}
    skew = by["p-skew"]
    check(skew["status"] == "duzeltildi" and skew["deviation_cm"] > 5.0, skew)
    check(any("diklestirildi" in x for x in skew["warnings"]), skew["warnings"])
    check(by[doc["walls"][2]["id"]]["status"] == "varsayildi")
    still = [w for w in doc["walls"] if w["id"] != "p-skew" and w["status"] == "olculdu"]
    check(len(still) == 2, [(w["id"], w["status"], w["deviation_cm"]) for w in doc["walls"]])
    check(doc["prototype"]["orthogonalized"] == 1, doc["prototype"])


def _open_scan_joints(doc):
    """Taramada (scan_*) birlesik olup toparlamadan sonra acilan uc ciftleri (cm)."""
    out = []
    walls = doc["walls"]
    for i, a in enumerate(walls):
        for b in walls[i + 1:]:
            if a["floor"] != b["floor"]:
                continue
            for ka, kb in (("start", "start"), ("start", "end"), ("end", "start"), ("end", "end")):
                if math.dist(a["scan_" + ka + "_ft"], b["scan_" + kb + "_ft"]) < 0.001 * M2FT:
                    gap = math.dist(a[ka + "_ft"], b[kb + "_ft"]) * 30.48
                    if gap > 0.2:
                        out.append((a["id"], b["id"], round(gap, 1)))
    return out


@test("proto")
def test_tidy_keeps_scan_corners_closed_long_wall(tmp):
    # 10 m duvar 2 derece egik: orta noktasi etrafinda donunce uclari ~17 cm
    # yana kayar (> kose yakalama 15 cm). Taramada kapali kose acik kalmamali.
    import prototype as P
    c = (10.0, 10.0 * math.tan(math.radians(2.0)))
    walls = [_pw(2, (0, 0), c), _pw(2, c, (10, 8)), _pw(2, (10, 8), (0, 8)),
             _pw(2, (0, 8), (0, 0))]
    doc = P.tidy(_proto_doc(walls, {2: 0.0}))
    check(doc["prototype"]["orthogonalized"] == 1, doc["prototype"])
    check(_open_scan_joints(doc) == [], _open_scan_joints(doc))
    check(approx(_wall_deg(doc["walls"][0]), 0.0, 1e-6), _wall_deg(doc["walls"][0]))


@test("proto")
def test_tidy_keeps_scan_corners_closed_stack_and_rotation(tmp):
    import prototype as P
    lower = _rect_walls(2, 0, 0, 10, 8)
    x = 0.14                                     # Kat 3 sol duvari 14 cm iceride
    c = (10.0, 10.0 * math.tan(math.radians(1.5)) + 0.0)
    upper = [_pw(3, (x, 0), c), _pw(3, c, (10, 8)), _pw(3, (10, 8), (x, 8)),
             _pw(3, (x, 8), (x, 0))]
    doc = P.tidy(_proto_doc(lower + upper, {2: 0.0, 3: 3.0}))
    check(doc["prototype"]["stacked"] >= 1, doc["prototype"])
    check(_open_scan_joints(doc) == [], _open_scan_joints(doc))


@test("proto")
def test_tidy_keeps_triple_junction_closed(tmp):
    # Ornek taramanin Kat 3'u: uc duvar ucu ayni noktada (kose + ic duvar).
    import prototype as P
    c = (10.0, 10.0 * math.tan(math.radians(2.0)))
    walls = [_pw(2, (0, 0), c), _pw(2, c, (10, 8)), _pw(2, (10, 8), (0, 8)),
             _pw(2, (0, 8), (0, 0)),
             _pw(2, c, (5, c[1] + 4), side="interior")]           # koseden cikan ic duvar
    doc = P.tidy(_proto_doc(walls, {2: 0.0}))
    check(_open_scan_joints(doc) == [], _open_scan_joints(doc))


@test("proto")
def test_tidy_does_not_pull_open_end_to_corner(tmp):
    # Taramada koseden 10 cm acik duran kisa duvar ucu koseye CEKILMEMELI
    # (cekilirse 0.2 m duvar ~15 derece doner).
    import prototype as P
    walls = _rect_walls(2, 0, 0, 10, 8)
    short = _pw(2, (-0.07, -0.07), (-0.07, -0.27), wid="short")
    doc = P.tidy(_proto_doc(walls + [short], {2: 0.0}))
    s = [w for w in doc["walls"] if w["id"] == "p-short"][0]
    check(approx(abs(_wall_deg(s)), 90.0, 0.01), _wall_deg(s))


@test("proto")
def test_tidy_keeps_t_junction_on_wall(tmp):
    # Ic duvar ucu dis duvarin govdesine degiyor (T); dis duvar donunce ic
    # duvar ucu yeni hatta uzamali / kisalmali.
    import prototype as P
    c = (10.0, 10.0 * math.tan(math.radians(2.0)))
    walls = [_pw(2, (0, 0), c), _pw(2, c, (10, 8)), _pw(2, (10, 8), (0, 8)),
             _pw(2, (0, 8), (0, 0))]
    y0 = 1.0 * math.tan(math.radians(2.0))
    inner = _pw(2, (1.0, y0), (1.0, 8), side="interior")
    doc = P.tidy(_proto_doc(walls + [inner], {2: 0.0}))
    bottom, t = doc["walls"][0], doc["walls"][4]
    check(approx(t["start_ft"][1], bottom["start_ft"][1], 1e-6), (t["start_ft"], bottom))


def _seg_len_m(s):
    return math.dist(s["start_ft"], s["end_ft"]) / M2FT


@test("proto")
def test_room_separation_on_open_shared_edge(tmp):
    # Acik plan: 10x8 dikdortgen, x=5'te duvarsiz iki oda (Polycam boyle
    # cizer). Revit tek alan sayip birini "Redundant Room" yapiyordu.
    import prototype as P
    rooms = [_room(2, 0, 0, 5, 8, "Kitchen 1"), _room(2, 5, 0, 10, 8, "Living Room 1")]
    doc = P.tidy(_proto_doc(_rect_walls(2, 0, 0, 10, 8), {2: 0.0}, rooms=rooms))
    seps = doc["room_separations"]
    check(len(seps) == 1, seps)
    s = seps[0]
    check(s["floor"] == 2 and s["id"].startswith("p-sep-2-"), s)
    check(approx(s["start_ft"][0], 5 * M2FT, 1e-6) and approx(s["end_ft"][0], 5 * M2FT, 1e-6), s)
    ys = sorted([s["start_ft"][1] / M2FT, s["end_ft"][1] / M2FT])
    check(ys[0] <= 0.0 + 1e-6 and ys[1] >= 8.0 - 1e-6, ys)          # duvarlara kadar uzar


@test("proto")
def test_room_separation_not_where_wall_exists(tmp):
    import prototype as P
    rooms = [_room(2, 0, 0, 5, 8, "A"), _room(2, 5, 0, 10, 8, "B")]
    walls = _rect_walls(2, 0, 0, 10, 8) + [_pw(2, (5, 0), (5, 8), side="interior")]
    doc = P.tidy(_proto_doc(walls, {2: 0.0}, rooms=rooms))
    check(doc["room_separations"] == [], doc["room_separations"])


@test("proto")
def test_room_separation_partial_wall_and_other_floors(tmp):
    # Ortak kenarin yalniz 3 m'si duvarli: kalan 5 m icin ayirici; baska
    # kattaki duvar sayilmaz.
    import prototype as P
    rooms = [_room(2, 0, 0, 5, 8, "A"), _room(2, 5, 0, 10, 8, "B")]
    walls = _rect_walls(2, 0, 0, 10, 8) + [_pw(2, (5, 0), (5, 3), side="interior"),
                                           _pw(3, (5, 3), (5, 8), side="interior")]
    doc = P.tidy(_proto_doc(walls, {2: 0.0, 3: 3.0}, rooms=rooms))
    seps = doc["room_separations"]
    check(len(seps) == 1 and 5.0 <= _seg_len_m(seps[0]) <= 5.0 + 2 * 0.35, seps)


@test("proto")
def test_room_separation_none_for_walled_rooms(tmp):
    import prototype as P
    doc = P.tidy(_proto_doc(_rect_walls(2, 0, 0, 10, 8), {2: 0.0}, rooms=[_room(2, 0, 0, 10, 8)]))
    check(doc["room_separations"] == [], doc["room_separations"])


@test("proto")
def test_tidy_rooms_get_top_floor(tmp):
    import prototype as P
    doc = P.tidy(_proto_doc(_rect_walls(2, 0, 0, 10, 8), {2: 0.0, 3: 3.0},
                            rooms=[_room(2, 0, 0, 10, 8), _room(3, 0, 0, 10, 8)]))
    tops = {r["floor"]: r["top_floor"] for r in doc["rooms"]}
    check(tops == {2: 3, 3: None}, tops)


def _iw(floor, a, b, wid, cm=15, status="olculdu"):
    w = _pw(floor, a, b, side="interior", status=status, wid=wid)
    w["thickness_group_cm"] = cm
    return w


@test("proto")
def test_tidy_merges_collinear_wall_pieces(tmp):
    # Ornek tarama Kat 3: ayni hatta ic duvar 2 parca (0.54 m + 2.32 m), uclari
    # 7 mm ust uste -> Revit "walls overlap". Tek duvar olmali; kisa parcadaki
    # kapi birlesik duvara gecer.
    import prototype as P
    long_w = _iw(3, (0, 0.53), (0, 2.85), "long", status="olculdu")
    short_w = _iw(3, (0, 0.0), (0, 0.537), "short", status="varsayildi")
    door = {"id": "d1", "floor": 3, "kind": "door", "host_id": "short",
            "offset_ft": 0.27 * M2FT, "width_ft": 0.2 * M2FT}
    doc = P.tidy(_proto_doc([long_w, short_w], {3: 0.0}, openings=[door], main_floor=3))
    check([w["id"] for w in doc["walls"]] == ["p-long"], [w["id"] for w in doc["walls"]])
    w = doc["walls"][0]
    ys = sorted([w["start_ft"][1] / M2FT, w["end_ft"][1] / M2FT])
    check(approx(ys[0], 0.0, 1e-6) and approx(ys[1], 2.85, 1e-6), ys)
    check(w["status"] == "varsayildi" and any("birlestirildi" in x for x in w["warnings"]), w)
    o = doc["openings"][0]
    check(o["host_id"] == "p-long", o)
    start_y = w["start_ft"][1] / M2FT
    check(approx(start_y + (o["offset_ft"] / M2FT) * (1 if w["end_ft"][1] > w["start_ft"][1] else -1),
                 0.27, 1e-6), (o, w))


@test("proto")
def test_tidy_keeps_separate_walls(tmp):
    import prototype as P
    walls = [_iw(3, (0, 0), (0, 2), "a"),
             _iw(3, (0, 2.3), (0, 4), "gap"),                    # 30 cm bosluk: kapi gecisi
             _iw(3, (0.15, 4.0), (0.15, 6), "offset"),          # 15 cm yana kayik
             _iw(3, (0, 6.0), (0, 8), "thick", cm=25),          # baska kalinlik
             _iw(4, (0, 8.0), (0, 9), "other_floor")]
    doc = P.tidy(_proto_doc(walls, {3: 0.0, 4: 3.0}, main_floor=3))
    check(len(doc["walls"]) == 5, [w["id"] for w in doc["walls"]])


@test("proto")
def test_openings_follow_and_clamp(tmp):
    import prototype as P
    w = _pw(2, _rot((0, 0), 3.0, (2, 0)), _rot((4, 0), 3.0, (2, 0)), wid="h")
    ops = [{"id": "o1", "floor": 2, "kind": "window", "host_id": "h",
            "offset_ft": 2.0 * M2FT, "width_ft": 1.0 * M2FT},
           {"id": "o2", "floor": 2, "kind": "door", "host_id": "h",
            "offset_ft": 3.8 * M2FT, "width_ft": 1.0 * M2FT}]
    doc = P.tidy(_proto_doc([w], {2: 0.0}, openings=ops))
    o = {x["id"]: x for x in doc["openings"]}
    check(o["p-o1"]["host_id"] == "p-h", o["p-o1"])
    check(approx(o["p-o1"]["offset_ft"], 2.0 * M2FT, 1e-6), o["p-o1"])
    check(approx(o["p-o2"]["offset_ft"], 3.5 * M2FT, 1e-6), o["p-o2"])


@test("proto")
def test_top_floor_single_floor(tmp):
    import prototype as P
    check(P.top_floors([{"floor": 1, "elevation_m": 0.0}]) == {1: None})


@test("proto")
def test_top_floor_uses_levels_not_walls(tmp):
    import prototype as P
    levels = [{"floor": f, "elevation_m": e} for f, e in
              ((3, 3.0), (1, -2.04), (4, 5.54), (2, 0.0))]
    check(P.top_floors(levels) == {1: 2, 2: 3, 3: 4, 4: None}, P.top_floors(levels))
    doc = P.tidy(_proto_doc(_rect_walls(2, 0, 0, 10, 8) + _rect_walls(4, 0, 0, 5, 8),
                            {1: -2.04, 2: 0.0, 3: 3.0, 4: 5.54}))
    check(all(w["top_floor"] == 3 for w in doc["walls"] if w["floor"] == 2))
    check(all(w["top_floor"] is None for w in doc["walls"] if w["floor"] == 4))


@test("proto")
def test_tidy_prefixes_ids_and_names(tmp):
    import prototype as P
    ws = _rect_walls(1, 0, 0, 4, 4) + _rect_walls(2, 0, 0, 10, 8)
    ops = [{"id": "o1", "floor": 2, "kind": "door", "host_id": ws[4]["id"],
            "offset_ft": 5.0 * M2FT, "width_ft": 0.9 * M2FT}]
    rooms = [{"id": "r1", "floor": 2, "name": "Salon",
              "polygon_ft": [[0, 0], [10 * M2FT, 0], [10 * M2FT, 8 * M2FT], [0, 8 * M2FT]],
              "label_point_ft": [5 * M2FT, 4 * M2FT]}]
    doc = P.tidy(_proto_doc(ws, {1: -2.04, 2: 0.0}, openings=ops, rooms=rooms))
    ids = [x["id"] for k in ("levels", "walls", "openings", "rooms") for x in doc[k]]
    check(all(i.startswith("p-") for i in ids), ids)
    wall_ids = {w["id"] for w in doc["walls"]}
    check(doc["openings"][0]["host_id"] in wall_ids)
    check({lv["name"] for lv in doc["levels"]} == {"Kat 1 (Prototip)", "Kat 2 (Prototip)"})
    low = [w for w in doc["walls"] if w["floor"] == 1]
    check(all(w["top_floor"] == 2 and "scan_start_ft" in w for w in low), low[0])
    check(all(any("yukseklik: taranan 2.45 m" in x for x in w["warnings"]) for w in low),
          low[0]["warnings"])
    check(all(not any("yukseklik" in x for x in w["warnings"])
              for w in doc["walls"] if w["floor"] == 2))
    check(doc["prototype"]["params"]["angle_max_deg"] == 5.0, doc["prototype"])


def _room(floor, x0, y0, x1, y1, name="Oda"):
    return {"id": "r{}{}{}".format(floor, x0, y0), "floor": floor, "name": name,
            "polygon_ft": [[x0 * M2FT, y0 * M2FT], [x1 * M2FT, y0 * M2FT],
                           [x1 * M2FT, y1 * M2FT], [x0 * M2FT, y1 * M2FT]],
            "label_point_ft": [(x0 + x1) / 2 * M2FT, (y0 + y1) / 2 * M2FT]}


def _by_floor(loops):
    out = {}
    for x in loops:
        out.setdefault(x["floor"], []).append(x)
    return out


@test("proto")
def test_floor_loops_rectangle_to_outer_face(tmp):
    import prototype as P
    doc = P.tidy(_proto_doc(_rect_walls(2, 0, 0, 10, 8), {2: 0.0}))
    fl = P.floor_loops(doc, 0.30)
    check(len(fl) == 1 and len(fl[0]["loops_ft"]) == 1, fl)
    check(approx(fl[0]["area_m2"], 10.6 * 8.6, 0.05), fl[0]["area_m2"])
    check(fl[0]["id"] == "p-floor-2-0" and fl[0]["floor"] == 2, fl[0]["id"])
    xs = [p[0] for p in fl[0]["loops_ft"][0]]
    check(approx(min(xs), -0.30 * M2FT, 1e-3) and approx(max(xs), 10.30 * M2FT, 1e-3), xs)


@test("proto")
def test_floor_loops_union_with_floor_below(tmp):
    import prototype as P
    doc = P.tidy(_proto_doc(_rect_walls(2, 0, 0, 12, 8) + _rect_walls(3, 0, 0, 6, 8),
                            {2: 0.0, 3: 3.0}))
    fl = _by_floor(P.floor_loops(doc, 0.30))
    check(approx(fl[2][0]["area_m2"], 12.6 * 8.6, 0.05), fl[2][0]["area_m2"])
    check(len(fl[3]) == 1 and approx(fl[3][0]["area_m2"], 12.6 * 8.6, 0.05), fl[3])


@test("proto")
def test_floor_loops_closes_corner_gaps_from_walls(tmp):
    # Gercek taramadaki gibi: dis duvar ic yuz hatlari koselerde 0.2 m kisa
    # kalir. Doseme yine DUVARLARDAN cikmali, kaymis odadan degil.
    import prototype as P
    g = 0.2
    walls = [_pw(2, (g, 0), (10 - g, 0)), _pw(2, (10, g), (10, 8 - g)),
             _pw(2, (10 - g, 8), (g, 8)), _pw(2, (0, 8 - g), (0, g))]
    room = _room(2, -0.15, -0.15, 10.15, 8.15)                   # 15 cm kaymis oda
    doc = P.tidy(_proto_doc(walls, {2: 0.0}, rooms=[room]))
    fl = P.floor_loops(doc, 0.30)
    check(len(fl) == 1 and approx(fl[0]["area_m2"], 10.6 * 8.6, 0.05), fl and fl[0]["area_m2"])


@test("proto")
def test_floor_loops_perimeter_wall_marked_interior(tmp):
    # Ornek taramanin Kat 2'si: cevre duvarlarindan biri 'interior' sinifinda.
    import prototype as P
    walls = _rect_walls(2, 0, 0, 10, 8)
    walls[1]["side"], walls[1]["location"] = "interior", "center"
    room = _room(2, -0.15, -0.15, 10.15, 8.15)
    doc = P.tidy(_proto_doc(walls, {2: 0.0}, rooms=[room]))
    fl = P.floor_loops(doc, 0.0)
    check(len(fl) == 1 and approx(fl[0]["area_m2"], 80.0, 0.05), fl and fl[0]["area_m2"])


@test("proto")
def test_floor_loops_open_chain_uses_rooms(tmp):
    import prototype as P
    walls = _rect_walls(2, 0, 0, 10, 8)[:3]                       # bir dis duvar eksik
    doc = P.tidy(_proto_doc(walls, {2: 0.0}, rooms=[_room(2, 0, 0, 10, 8)]))
    fl = P.floor_loops(doc, 0.30)
    check(len(fl) == 1 and approx(fl[0]["area_m2"], 10.6 * 8.6, 0.1), fl)


@test("proto")
def test_floor_loops_closes_gaps_between_rooms(tmp):
    import prototype as P
    rooms = [_room(2, 0, 0, 4.9, 8, "A"), _room(2, 5.1, 0, 10, 8, "B")]   # 20 cm ic duvar
    doc = P.tidy(_proto_doc([], {2: 0.0}, rooms=rooms))
    fl = P.floor_loops(doc, 0.0)
    check(len(fl) == 1 and approx(fl[0]["area_m2"], 80.0, 0.1), fl)


@test("proto")
def test_floor_loops_level_without_walls(tmp):
    import prototype as P
    doc = P.tidy(_proto_doc(_rect_walls(2, 0, 0, 10, 8), {2: 0.0, 3: 3.0}))
    warnings = []
    fl = _by_floor(P.floor_loops(doc, 0.30, warnings))
    check(set(fl) == {2, 3}, fl.keys())
    check(approx(fl[3][0]["area_m2"], fl[2][0]["area_m2"], 1e-6))
    one = P.tidy(_proto_doc([], {2: 0.0}))
    check(P.floor_loops(one, 0.30, warnings) == [] and any("Kat 2" in w for w in warnings),
          warnings)


@test("proto")
def test_floor_loops_cli(tmp):
    import json
    import subprocess
    import prototype as P
    doc = P.tidy(_proto_doc(_rect_walls(2, 0, 0, 10, 8), {2: 0.0}))
    src, out = tmp / "p.json", tmp / "f.json"
    src.write_text(json.dumps(doc), "utf-8")
    proc = subprocess.run([sys.executable, str(HERE / "prototype_floors.py"), "--json", str(src),
                           "--exterior-thickness-m", "0.3", "--output", str(out)],
                          capture_output=True, text=True)
    check(proc.returncode == 0, proc.stderr[-500:])
    j = json.loads(out.read_text("utf-8"))
    check(len(j["floors"]) == 1 and j["warnings"] == [], j)
    bad = subprocess.run([sys.executable, str(HERE / "prototype_floors.py"), "--json",
                          str(tmp / "yok.json"), "--exterior-thickness-m", "0.3",
                          "--output", str(out)], capture_output=True, text=True)
    check(bad.returncode == 1 and "HATA:" in bad.stderr, bad.stderr[-300:])


def run_proto_cli(args):
    import subprocess
    proc = subprocess.run([sys.executable, str(HERE / "prepare_prototype_input.py")] + list(args),
                          capture_output=True, text=True, encoding="utf-8", errors="replace")
    run_proto_cli.last = proc
    return proc.returncode


@test("proto")
def test_prepare_prototype_end_to_end_synthetic(tmp):
    fixtures.synthetic_building(tmp, write_files=True)
    code = run_proto_cli(["--input", str(tmp / "p.dxf"), "--output-dir", str(tmp / "out")])
    check(code == 0, (code, run_proto_cli.last.stderr[-800:]))
    check("PROGRESS|100|" in run_proto_cli.last.stdout, run_proto_cli.last.stdout[-300:])
    j = _load_json(tmp / "out" / "prototip_input.json")
    ids = [x["id"] for k in ("levels", "walls", "openings", "rooms") for x in j[k]]
    check(ids and all(i.startswith("p-") for i in ids), ids[:5])
    check(all(lv["name"].endswith("(Prototip)") for lv in j["levels"]), j["levels"])
    check(all(w["top_floor"] == 2 for w in j["walls"] if w["floor"] == 1))
    check(all(w["top_floor"] is None for w in j["walls"] if w["floor"] == 2))
    check("theta_deg" in j["prototype"], j.get("prototype"))
    check(j["previews"] and all("prototip_preview_kat" in p and Path(p).exists()
                                for p in j["previews"]), j["previews"])
    check(not (tmp / "out" / "rolove_input.json").exists())


@test("proto")
def test_prepare_prototype_missing_inputs(tmp):
    fixtures.synthetic_building(tmp, write_files=True)
    for ext in ("csv", "laz", "glb"):
        (tmp / "p.{}".format(ext)).unlink()
    code = run_proto_cli(["--input", str(tmp / "p.dxf"), "--output-dir", str(tmp / "out")])
    check(code == 2, (code, run_proto_cli.last.stderr[-500:]))
    j = _load_json(tmp / "out" / "prototip_input.json")
    check({m["file"] for m in j["missing"]} == {"csv", "laz", "glb"}, j["missing"])
    check("prototype" not in j)


# --------------------------------------------------------------------------
# Merdivenler (Polycam DXF Objects-Fixtures: iki noktali cizgiler)
# --------------------------------------------------------------------------

def _stair_lines(x0=2.0, y0=1.0, width=1.0, depth=0.25, n_lines=8, along_x=True):
    """Merdiven: `n_lines` paralel, esit aralikli basamak kenari (dis cerceve
    kisa kenarlari dahil) + iki uzun yan kenar. Kos yonu +y (along_x: basamak
    cizgileri x'e paralel)."""
    segs = []
    for i in range(n_lines):
        y = y0 + i * depth
        segs.append(((x0, y), (x0 + width, y)) if along_x else ((y, x0), (y, x0 + width)))
    y1 = y0 + (n_lines - 1) * depth
    side = [((x0, y0), (x0, y1)), ((x0 + width, y0), (x0 + width, y1))]
    if not along_x:
        side = [((a[1], a[0]), (b[1], b[0])) for a, b in side]
    return segs + side


@test("stairs")
def test_find_strips_detects_stair(tmp):
    import stairs as S
    noise = [((0, 0), (0.6, 0)), ((0, 0.4), (0.6, 0.4)), ((5, 5), (5.4, 5.3))]
    strips = S.find_strips(_stair_lines() + noise)
    check(len(strips) == 1, strips)
    s = strips[0]
    check(s["treads"] == 7 and approx(s["width_m"], 1.0, 1e-6) and approx(s["depth_m"], 0.25, 1e-6), s)
    check(approx(s["start"][0], 2.5, 1e-6) and approx(s["start"][1], 1.0, 1e-6), s)
    check(approx(s["end"][0], 2.5, 1e-6) and approx(s["end"][1], 2.75, 1e-6), s)


@test("stairs")
def test_find_strips_rejects_short_and_uneven(tmp):
    import stairs as S
    check(S.find_strips(_stair_lines(n_lines=3)) == [])                  # 2 basamak
    uneven = [((0, y), (1, y)) for y in (0.0, 0.25, 0.50, 0.90, 1.05)]
    check(S.find_strips(uneven) == [], S.find_strips(uneven))
    wide = [((0, y), (1, y)) for y in (0.0, 0.8, 1.6, 2.4, 3.2)]          # 80 cm "basamak"
    check(S.find_strips(wide) == [])


@test("stairs")
def test_find_strips_rotated(tmp):
    import stairs as S
    rot = [(_rot(a, 30.0), _rot(b, 30.0)) for a, b in _stair_lines(n_lines=6)]
    strips = S.find_strips(rot)
    check(len(strips) == 1 and strips[0]["treads"] == 5, strips)


def _stair_points(strip, floor_z, rise_per_tread, up=True, n=60, seed=0):
    import numpy as np
    rng = np.random.default_rng(seed)
    (sx, sy), (ex, ey) = strip["start"], strip["end"]
    L = math.dist((sx, sy), (ex, ey))
    ux, uy = (ex - sx) / L, (ey - sy) / L
    nx, ny = -uy, ux
    pts = []
    for i in range(strip["treads"]):
        k = i if up else strip["treads"] - 1 - i
        t = rng.uniform(i * strip["depth_m"] + 0.02, (i + 1) * strip["depth_m"] - 0.02, n)
        s = rng.uniform(-0.4, 0.4, n)
        z = floor_z + (k + 1) * rise_per_tread + rng.normal(0, 0.005, n)
        pts.append(np.stack([sx + ux * t + nx * s, sy + uy * t + ny * s, z], axis=1))
    return np.vstack(pts).astype(np.float32)


@test("stairs")
def test_direction_from_points(tmp):
    import stairs as S
    strip = S.find_strips(_stair_lines())[0]
    up = S.orient(strip, _stair_points(strip, 0.0, 0.18, up=True), 0.0, 3.0)
    check(up["direction_status"] == "olculdu" and approx(up["start"][1], 1.0, 1e-6), up)
    check(approx(up["rise_m"], 0.18 * 8, 0.05), up)                     # 8 riht x 18 cm
    down = S.orient(strip, _stair_points(strip, 0.0, 0.18, up=False), 0.0, 3.0)
    check(down["direction_status"] == "olculdu" and approx(down["start"][1], 2.75, 1e-6), down)
    none = S.orient(strip, _stair_points(strip, 0.0, 0.18)[:0], 0.0, 3.0)
    check(none["direction_status"] == "varsayildi" and approx(none["start"][1], 1.0, 1e-6), none)


@test("stairs")
def test_stairs_records_need_upper_level(tmp):
    import stairs as S
    strip = S.orient(S.find_strips(_stair_lines())[0], None, 0.0, 3.0)
    levels = [{"floor": 1, "elevation_m": 0.0}, {"floor": 2, "elevation_m": 2.0}]   # riht 0.25
    recs = S.records({1: [strip], 2: [strip]}, levels)
    check(len(recs) == 1 and recs[0]["floor"] == 1 and recs[0]["top_floor"] == 2, recs)
    r = recs[0]
    check(r["id"] == "p-stairs-1-0" and r["treads"] == 7, r)
    check(approx(r["width_ft"], 1.0 * M2FT, 1e-6) and approx(r["start_ft"][1], 1.0 * M2FT, 1e-6), r)


@test("stairs")
def test_every_stair_reaches_upper_level(tmp):
    # Kullanici: merdiven yarida kesilmesin, ust kata ulassin. Ornek tarama
    # Kat 2'deki 3 ve 7 basamakli merdivenler de tam kat yuksekliginde kayit.
    import stairs as S
    short = S.orient(S.find_strips(_stair_lines(n_lines=4))[0], None, 0.0, 3.0)
    full = S.orient(S.find_strips(_stair_lines(n_lines=15))[0], None, 0.0, 3.0)
    levels = [{"floor": 2, "elevation_m": 0.0}, {"floor": 3, "elevation_m": 3.0}]
    warnings = []
    recs = S.records({2: [short, full]}, levels, warnings)
    check(sorted(r["treads"] for r in recs) == [3, 14] and warnings == [], (recs, warnings))
    for r in recs:
        check(approx(r["height_ft"], 3.0 * M2FT, 1e-6) and r["top_floor"] == 3, r)
        check(approx(r["depth_ft"], 0.25 * M2FT, 1e-6), r)


def _stairs_calc():
    _ledger()                                   # lib/pykalfa/rolove sys.path'e
    import stairs_calc
    return stairs_calc


@test("stairs")
def test_free_space_along_stair(tmp):
    # 10 x 8 m kat izi; merdiven x=5'te y=1'den y=3'e cikiyor: ust uctan
    # ileri 5 m, alt uctan geri 1 m bos yer var; seridin tamami icerde.
    import stairs as S
    from shapely.geometry import box
    strip = {"start": (5.0, 1.0), "end": (5.0, 3.0), "width_m": 1.0, "depth_m": 0.25, "treads": 8}
    info = S.free_space(strip, box(0, 0, 10, 8))
    check(approx(info["fwd_free_m"], 5.0, 1e-6) and approx(info["back_free_m"], 1.0, 1e-6), info)
    check(approx(info["inside_frac"], 1.0, 1e-6), info)
    out = {"start": (5.0, 7.0), "end": (5.0, 9.0), "width_m": 1.0, "depth_m": 0.25, "treads": 8}
    info = S.free_space(out, box(0, 0, 10, 8))
    check(approx(info["inside_frac"], 0.5, 1e-6) and info["fwd_free_m"] == 0.0, info)


@test("stairs")
def test_stair_outside_footprint_not_built(tmp):
    # Ornek tarama Kat 2: 3 basamakli "merdiven"in ust ucu bina izinin
    # disinda (giris basamaklari) -> Kat 3'e merdiven olarak kurulmaz.
    import stairs as S
    from shapely.geometry import box
    levels = [{"floor": 2, "elevation_m": 0.0}, {"floor": 3, "elevation_m": 3.0}]
    inside = {"start": (5.0, 1.0), "end": (5.0, 3.0), "width_m": 1.0, "depth_m": 0.25, "treads": 8}
    outside = {"start": (5.0, 7.5), "end": (5.0, 9.5), "width_m": 1.0, "depth_m": 0.25, "treads": 8}
    warnings = []
    recs = S.records({2: [inside, outside]}, levels, warnings, {2: box(0, 0, 10, 8)})
    check(len(recs) == 1 and approx(recs[0]["fwd_free_ft"], 5.0 * M2FT, 1e-6)
          and approx(recs[0]["back_free_ft"], 1.0 * M2FT, 1e-6), recs)
    check(len(warnings) == 1 and "bina" in warnings[0], warnings)


@test("stairs")
def test_place_run_prefers_inside(tmp):
    C = _stairs_calc()
    # 2 m eksik: ust uctan 1.5 m bos -> 1.5 ileri, 0.5 geri
    check(C.place_run(2.0, 4.0, 1.5, 3.0) == (0.5, 1.5), C.place_run(2.0, 4.0, 1.5, 3.0))
    # ust uc duvarda (0), geride 0.3 m -> 0.3 geri, kalan 1.7 yine ileri
    b, f = C.place_run(2.0, 4.0, 0.0, 0.3)
    check(approx(b, 0.3, 1e-9) and approx(f, 1.7, 1e-9), (b, f))
    check(C.place_run(3.0, 2.5, 5.0, 5.0) == (0.0, 0.0))                 # uzatma gerekmiyor


def _pt_on_chain(pt, chain, tol=1e-6):
    for a, b in zip(chain, chain[1:]):
        ab = math.dist(a, b)
        if abs(math.dist(a, pt) + math.dist(pt, b) - ab) <= tol:
            return True
    return False


@test("stairs")
def test_winder_layout_quarter_turn(tmp):
    # Kos +y (u1), donus sola, -x yonune (u2); kose merkezi (0, 0), genislik
    # 1 m, 4 duz basamak + 3 yelpaze + 2 duz, basamak 0.25 m.
    C = _stairs_calc()
    lay = C.winder_layout((0.0, 0.0), (0.0, 1.0), (-1.0, 0.0), 1.0, 4, 3, 2, 0.25)
    inner, outer, risers, path = lay["inner"], lay["outer"], lay["risers"], lay["path"]
    check(len(risers) == 4 + 3 + 2 + 1, len(risers))               # basamak + 1
    pivot = (-0.5, -0.5)                                             # ic kose
    check(approx(math.dist(inner[1], pivot), 0.0, 1e-9), inner)
    fan = [r for r in risers if approx(math.dist(r[0], pivot), 0.0, 1e-9)]
    check(len(fan) == 3 + 1, fan)                                    # giris + 2 ara + cikis
    for a, b in risers:                                              # her riht iki sinir arasinda
        check(_pt_on_chain(a, inner) and _pt_on_chain(b, outer), (a, b))
    check(not any(approx(math.dist(x, y), 0.0, 1e-9) for x in inner for y in outer))
    check(approx(math.dist(path[0], (0.0, -0.5 - 4 * 0.25)), 0.0, 1e-9), path[0])
    check(any(approx(math.dist(q, (0.0, 0.0)), 0.0, 1e-9) for q in path), path)
    check(approx(math.dist(path[-1], (-0.5 - 2 * 0.25, 0.0)), 0.0, 1e-9), path[-1])


@test("stairs")
def test_winder_layout_right_turn_and_no_second_run(tmp):
    C = _stairs_calc()
    lay = C.winder_layout((0.0, 0.0), (0.0, 1.0), (1.0, 0.0), 1.0, 5, 3, 0, 0.25)
    check(len(lay["risers"]) == 5 + 3 + 1, len(lay["risers"]))
    check(approx(math.dist(lay["inner"][1], (0.5, -0.5)), 0.0, 1e-9), lay["inner"])
    check(approx(math.dist(lay["path"][-1], (0.5, 0.0)), 0.0, 1e-9), lay["path"])
    for a, b in lay["risers"]:
        check(_pt_on_chain(a, lay["inner"]) and _pt_on_chain(b, lay["outer"]), (a, b))


@test("stairs")
def test_split_treads_prefers_space(tmp):
    C = _stairs_calc()
    # 18 riht = 17 basamak; 3 yelpaze, 7 taranan duz -> 7 eksik. Altta 1.0 m
    # (4 basamak), donusten sonra 0.5 m (2) bos -> alt 7+4=11, sonra 2, kalan 1 alta
    check(C.split_treads(17, 3, 7, 0, 0.25, 1.0, 0.5) == (12, 2),
          C.split_treads(17, 3, 7, 0, 0.25, 1.0, 0.5))
    check(C.split_treads(9, 3, 7, 0, 0.25, 9.0, 9.0) == (6, 0))       # fazla: duz kol kisalir
    check(C.split_treads(17, 3, 7, 0, 0.25, None, None) == (14, 0))
    # donus altta (ornek tarama Kat 2): ana kol donusten SONRA; once onun
    # ucuna (1.0 m -> 4), sonra donusten once (0.5 m -> 2), kalan 1 ana kola
    check(C.split_treads(17, 3, 0, 7, 0.25, 0.5, 1.0) == (2, 12),
          C.split_treads(17, 3, 0, 7, 0.25, 0.5, 1.0))


@test("stairs")
def test_fit_run_keeps_scanned_length(tmp):
    # Kullanici: merdiven ust kattaki acikliga tam denk gelsin -> kol taranan
    # uzunlukta kalir, basamak derinligi ona gore. 3.00 m kat, en fazla 19 cm
    # riht -> 16 riht; 3 yelpaze -> 12 duz basamak 1.95 m'ye: 16.25 cm.
    C = _stairs_calc()
    r = C.fit_run(3.0 * M2FT, 1.95 * M2FT, 0.19 * M2FT, winders=3)
    check(r["risers"] == 16 and r["straight_treads"] == 12, r)
    check(approx(r["tread_ft"], 1.95 / 12 * M2FT, 1e-9) and approx(r["run_ft"], 1.95 * M2FT, 1e-9), r)
    # duz merdiven: 2.04 m kat -> 11 riht, 10 basamak 1.62 m'ye
    r = C.fit_run(2.04 * M2FT, 1.62 * M2FT, 0.19 * M2FT)
    check(r["risers"] == 11 and approx(r["tread_ft"], 0.162 * M2FT, 1e-9), r)
    # tip siniri okunamadi -> 19 cm
    check(C.fit_run(3.0 * M2FT, 3.0 * M2FT, 0.0)["risers"] == 16)
    # en az bir duz basamak kalir
    check(C.fit_run(0.3 * M2FT, 1.0 * M2FT, 0.19 * M2FT, winders=3)["straight_treads"] >= 1)


@test("stairs")
def test_fit_run_uses_scanned_riser_count(tmp):
    # Taramaya sadik: riht sayisi taranan basamaktan (+ yelpaze + 1); riht
    # 26 cm'yi asarsa (tarama eksik) tipin en yuksek rihtine gore.
    C = _stairs_calc()
    r = C.fit_run(2.04 * M2FT, 1.62 * M2FT, 0.17 * M2FT, scanned_treads=7)    # ornek Kat 1
    check(r["risers"] == 8 and r["source"] == "scan", r)
    check(approx(r["tread_ft"], 1.62 / 7 * M2FT, 1e-9), r)
    r = C.fit_run(2.54 * M2FT, 2.23 * M2FT, 0.17 * M2FT, scanned_treads=13)   # ornek Kat 3
    check(r["risers"] == 14 and r["source"] == "scan", r)
    r = C.fit_run(3.0 * M2FT, 1.95 * M2FT, 0.17 * M2FT, winders=3, scanned_treads=7)  # Kat 2
    check(r["risers"] == 18 and r["source"] == "type" and r["straight_treads"] == 14, r)
    check(approx(r["scan_riser_ft"], 3.0 / 11 * M2FT, 1e-9), r)
    check(C.fit_run(3.0 * M2FT, 1.95 * M2FT, 0.17 * M2FT)["source"] == "type")


@test("stairs")
def test_split_fitted_treads_by_scanned_length(tmp):
    C = _stairs_calc()
    check(C.split_fitted(12, 0, 7) == (0, 12))                       # donus altta
    check(C.split_fitted(12, 7, 0) == (12, 0))                       # donus ustte
    check(C.split_fitted(12, 3, 3) == (6, 6))


@test("stairs")
def test_plan_run_reaches_level_with_type_limits(tmp):
    C = _stairs_calc()
    # 3.00 m kat, tip en fazla 19 cm riht -> 16 riht; taranan 26.6 cm derinlik
    # tipin 25 cm alt sinirindan buyuk -> korunur; kol 15 x 0.266 = 3.99 m
    r = C.plan_run(3.0 * M2FT, 0.266 * M2FT, 0.19 * M2FT, 0.25 * M2FT)
    check(r["risers"] == 16 and approx(r["tread_ft"], 0.266 * M2FT, 1e-9), r)
    check(approx(r["run_ft"], 15 * 0.266 * M2FT, 1e-9), r)
    # 2.04 m kat -> 11 riht; taranan 23.1 cm < tipin 28 cm -> 28 cm
    r = C.plan_run(2.04 * M2FT, 0.231 * M2FT, 0.19 * M2FT, 0.28 * M2FT)
    check(r["risers"] == 11 and approx(r["tread_ft"], 0.28 * M2FT, 1e-9), r)
    check(approx(r["run_ft"], 10 * 0.28 * M2FT, 1e-9), r)
    # tip siniri okunamadi (0) -> 19 cm / taranan derinlik
    r = C.plan_run(3.0 * M2FT, 0.25 * M2FT, 0.0, 0.0)
    check(r["risers"] == 16 and approx(r["tread_ft"], 0.25 * M2FT, 1e-9), r)
    check(C.riser_ft(3.0 * M2FT, r["risers"]) <= 0.19 * M2FT + 1e-9)


@test("stairs")
def test_turn_detected_from_two_perpendicular_boxes(tmp):
    # Ornek tarama Kat 2: 7 basamakli duz kol (+y) ve ustune bitisik, 90 derece
    # donuk 3 basamakli kutu (kos -x) -> tek donen merdiven.
    import stairs as S
    a = {"start": (5.0, 1.0), "end": (5.0, 2.75), "width_m": 0.8, "depth_m": 0.25, "treads": 7,
         "direction_status": "olculdu"}
    b = {"start": (5.4, 3.25), "end": (4.6, 3.25), "width_m": 0.8, "depth_m": 0.27, "treads": 3,
         "direction_status": "olculdu"}
    far = {"start": (9.0, 9.0), "end": (9.0, 10.0), "width_m": 0.8, "depth_m": 0.25, "treads": 4}
    out = S.join_turns([a, b, far])
    turns = [x for x in out if x.get("turn")]
    check(len(out) == 2 and len(turns) == 1, out)
    t = turns[0]["turn"]
    check(t["turn_at"] == "top", t)
    check(approx(t["corner"][0], 5.0, 1e-6) and approx(t["corner"][1], 3.25, 1e-6), t)
    check(approx(t["u2"][0], -1.0, 1e-6) and t["winders"] == 3, t)
    levels = [{"floor": 2, "elevation_m": 0.0}, {"floor": 3, "elevation_m": 3.0}]
    recs = S.records({2: out}, levels, [])
    r = [x for x in recs if x.get("kind") == "turn"][0]
    check(r["run1_treads"] == 7 and r["run2_treads"] == 0 and r["winders"] == 3, r)
    check(approx(r["corner_ft"][0], 5.0 * M2FT, 1e-6) and approx(r["u2"][0], -1.0, 1e-6), r)


@test("stairs")
def test_turn_at_bottom_detected(tmp):
    # Ornek taramanin gercek hali: 7 basamakli kol GUNEYE cikiyor, donus
    # kutusu kolun BASLANGICINDA (kuzeyde), batiya. Yurume: bati -> donus -> guney.
    import stairs as S
    a = {"start": (5.0, 2.75), "end": (5.0, 1.0), "width_m": 0.8, "depth_m": 0.25, "treads": 7,
         "direction_status": "olculdu"}
    b = {"start": (5.4, 3.25), "end": (4.6, 3.25), "width_m": 0.8, "depth_m": 0.27, "treads": 3,
         "direction_status": "olculdu"}
    out = S.join_turns([a, b])
    check(len(out) == 1 and out[0].get("turn"), out)
    t = out[0]["turn"]
    check(t["turn_at"] == "bottom" and t["run1_treads"] == 0 and t["run2_treads"] == 7, t)
    check(approx(t["u1"][0], -1.0, 1e-6) and approx(t["u2"][1], -1.0, 1e-6), t)
    check(approx(t["corner"][0], 5.0, 1e-6) and approx(t["corner"][1], 3.25, 1e-6), t)


@test("stairs")
def test_parallel_boxes_not_joined(tmp):
    import stairs as S
    a = {"start": (5.0, 1.0), "end": (5.0, 2.75), "width_m": 0.8, "depth_m": 0.25, "treads": 7}
    b = {"start": (5.0, 3.0), "end": (5.0, 4.0), "width_m": 0.8, "depth_m": 0.25, "treads": 4}
    check(not any(x.get("turn") for x in S.join_turns([a, b])))


@test("stairs")
def test_prepare_prototype_has_stairs_key(tmp):
    fixtures.synthetic_building(tmp, write_files=True)
    check(run_proto_cli(["--input", str(tmp / "p.dxf"), "--output-dir", str(tmp / "out")]) == 0,
          run_proto_cli.last.stderr[-500:])
    j = _load_json(tmp / "out" / "prototip_input.json")
    check(j.get("stairs") == [], j.get("stairs"))


# --------------------------------------------------------------------------

def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--only", default="", help="virgulle ayrilmis gruplar")
    args = parser.parse_args(argv)
    groups = {g for g in args.only.split(",") if g}

    passed = failed = 0
    for group, fn in TESTS:
        if groups and group not in groups:
            continue
        with tempfile.TemporaryDirectory() as tmp:
            try:
                fn(Path(tmp))
                passed += 1
                print("  [OK]   {}:{}".format(group, fn.__name__))
            except Exception as exc:  # noqa: BLE001 - test raporu
                failed += 1
                print("  [HATA] {}:{} -> {!r}".format(group, fn.__name__, exc))
                tb = traceback.extract_tb(exc.__traceback__)[-1]
                print("         {}:{}".format(Path(tb.filename).name, tb.lineno))

    print("\n{} gecti, {} basarisiz".format(passed, failed))
    return 0 if failed == 0 and passed > 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
