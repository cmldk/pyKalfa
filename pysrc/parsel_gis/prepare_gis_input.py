"""Parsel-Bina GIS: parsel -> `revit_input.json` (+ dogrulama gorseli).

    prepare_gis_input.py --capakey 92053D0515/00B002 --margin 80 --output-dir output
    prepare_gis_input.py --x 210000 --y 120000 --margin 80 --output-dir output [--no-labels] [--no-roads] [--no-streets]
    prepare_gis_input.py --capakey 31804D0468/00A000 --region vla --margin 80 --output-dir output
    prepare_gis_input.py --capakey 62312A0771/00P000 --margin 80 --output-dir output --roofs

`--region`: "wal" (Valonya, SPW; varsayilan) ya da "vla" (Flaman, Digitaal
Vlaanderen). Cikti bicimi bolgeden bagimsizdir.

Cikti: `revit_input.json` (`parcel_lines`, `frame_lines`, `buildings`,
`labels`, `north`, yol ve sokak adlari); Revit tarafinda
`lib/pykalfa/parsel_draw.py` cizer.

`--roofs` (yalniz Valonya): her bina blogu icin cati yuzeyleri (`roof`:
mahya / kirma / dere sinirli yuzeyler, egim yonu) LiDAR yuzey yuksekliginden
hesaplanir (`roofs.py`, yapay zeka yok) ve renkli ortofoto uzerine kontrol
gorseli `revit_input_roofs.jpg` yazilir.

Arayuz icin `PROGRESS|yuzde|mesaj`, hata durumunda son satir
`ERROR|mesaj` basilir ve JSON yazilmaz.
Cikis kodlari: 0 basari, 2 servis hatasi, 3 parsel bulunamadi, 4 gecersiz girdi.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import layout
import preview
import regions as gis_regions
import roofs as gis_roofs
import services
from gis_http import UpstreamError


class NotFound(Exception):
    pass


class BadInput(Exception):
    pass


def _progress(percent, message):
    print("PROGRESS|{}|{}".format(percent, message), flush=True)


def prepare(capakey, x, y, margin_m, output_dir, labels=True, roads=True, streets=True, region="wal",
            roofs=False):
    try:
        svc = gis_regions.module(region)
    except ValueError as ex:
        raise BadInput(str(ex))
    if roofs and region != "wal":
        raise BadInput("Cati yuzeyleri simdilik yalniz Valonya icin (SPW MNS); Flaman icin --roofs olmadan calistirin.")
    if not (0 < margin_m <= layout.MAX_MARGIN_M):
        raise BadInput("Pay 0 ile {:.0f} m arasinda olmali (verilen: {})".format(layout.MAX_MARGIN_M, margin_m))
    output_dir = Path(output_dir)

    _progress(5, "Parsel araniyor")
    if capakey:
        try:
            selected = svc.parcel_by_capakey(capakey)
        except ValueError as ex:
            raise BadInput(str(ex))
        if not selected:
            raise NotFound("CaPaKey {} {} kadastro verisinde bulunamadi.".format(
                services.normalise_capakey(capakey), gis_regions.NAMES[region]))
    elif x is not None and y is not None:
        selected = svc.parcel_by_point(x, y, services.ADDRESS_SEARCH_M)
        if not selected:
            raise NotFound("Bu adreste {} m icinde kadastro parseli yok (kamusal alan veya {} disi?).".format(
                services.ADDRESS_SEARCH_M, gis_regions.NAMES[region]))
    else:
        raise BadInput("--capakey veya --x/--y gerekli")

    box = layout.frame_box(selected["rings"], margin_m)
    _progress(30, "Komsu parseller")
    parcels = svc.parcels_in_box(box)
    if not any(p["capakey"] == selected["capakey"] for p in parcels):
        parcels.append(selected)
    _progress(50, "Binalar")
    buildings = svc.buildings_in_box(box)
    _progress(65, "Yollar")
    road_items = svc.road_lines_in_box(box) if roads else []
    axes = svc.street_axes_in_box(box) if streets else []

    _progress(85, "Geometri")
    parcel_lines = layout.parcel_segments(parcels, box, exclude=selected)
    selected_lines = layout.selected_parcel_segments(selected, box)
    regions = layout.building_regions(buildings, box)
    label_records = layout.parcel_labels(parcels, box, selected["capakey"]) if labels else []
    road_lines = layout.road_segments(road_items, box)
    street_records = layout.street_labels(axes, box)
    roof_summary = None
    if roofs:
        output_dir.mkdir(parents=True, exist_ok=True)

        def _roof_progress(done, total):
            pct = 86 + int(8 * done / total) if total else 86
            _progress(pct, "Cati yukseklikleri {}/{}".format(done, total))

        _progress(86, "Cati yuzeyleri")
        roof_summary = gis_roofs.add_roofs(regions, box, output_dir, on_progress=_roof_progress)

    data = {
        "source": "GIS",
        "region": region,
        "attribution": gis_regions.ATTRIBUTION[region],
        "margin_m": margin_m,
        "selected": {"capakey": selected["capakey"], "numero": services.parcel_numero(selected["attributes"])},
        "box_lambert72": [round(v, 3) for v in box],
        "origin_note": "vertices_ft/position_ft: X sagda artar, Y yukarida artar; orijin cercevenin sol-alt kosesidir.",
        "parcel_count": len(parcels),
        "building_count": len(regions),
        "label_count": len(label_records),
        "parcel_line_count": len(parcel_lines),
        "parcel_lines": parcel_lines,
        "selected_parcel_lines_note": "Secilen parselin siniri (komsularla ortak kenarlar dahil); parcel_lines bu kenarlari icermez. Ayri line style secilmezse parsel stiliyle cizilir.",
        "selected_parcel_lines": selected_lines,
        "frame_lines": layout.frame_lines(box),
        "north": layout.north_record(box),
        "buildings": regions,
        "labels": label_records,
        "road_line_count": len(road_lines),
        "road_lines_note": "Yol ve kaldirim kenarlari (Valonya: PICC 20 Voirie - Bord, Chemin - Bord, Trottoir; Flaman: GRB WGO); DetailLine segmentleri, ust uste binenler tek.",
        "road_lines": road_lines,
        "street_label_count": len(street_records),
        "street_labels_note": "Sokak adlari (Valonya: PICC 21 RUE_NOM1/VOIRIE_NOM; Flaman: GRB Wegsegment LSTRNM/RSTRNM); position_ft metnin ORTASI, rotation_deg yol yonu (-90..90].",
        "street_labels": street_records,
    }
    if roof_summary is not None:
        data["roofs_note"] = ("buildings[].roof: kind (flat/mono_u/mono_v/plane/gable_u/gable_v/hip/valley) ve faces "
                              "(vertices_ft, downhill_deg = cizimde inis yonu, slope_deg). Kaynak: SPW MNS 2021-2022.")
        data["roof_summary"] = roof_summary

    _progress(95, "Onizleme")
    output_dir.mkdir(parents=True, exist_ok=True)
    preview.write(data, str(output_dir / "revit_input_preview.png"))
    if roofs:
        _progress(97, "Ortofoto kontrol gorseli")
        data["roof_check_image"] = str(output_dir / "revit_input_roofs.jpg") if gis_roofs.write_check(
            data, output_dir / "revit_input_roofs.jpg") else None
    with open(output_dir / "revit_input.json", "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    _progress(100, "Tamamlandi")
    print("Parsel {} ({}) | parsel: {} | cizgi: {} | bina: {} | etiket: {} | yol: {} | sokak: {} -> {}".format(
        data["selected"]["numero"], selected["capakey"], len(parcels), len(parcel_lines),
        len(regions), len(label_records), len(road_lines), len(street_records),
        output_dir / "revit_input.json"), flush=True)
    if roof_summary is not None:
        print("Cati: {} egimli, {} duz bina blogu ({} yukseklik noktasi) | kontrol: {}".format(
            roof_summary["pitched"], roof_summary["flat"], roof_summary["samples"], data.get("roof_check_image")), flush=True)
    return data


def main(argv=None):
    parser = argparse.ArgumentParser(description="SPW / Digitaal Vlaanderen verisinden Revit ara formati")
    parser.add_argument("--capakey")
    parser.add_argument("--x", type=float)
    parser.add_argument("--y", type=float)
    parser.add_argument("--region", choices=sorted(gis_regions.REGIONS), default="wal")
    parser.add_argument("--margin", type=float, default=80.0)
    parser.add_argument("--output-dir", type=Path, default=Path("output"))
    parser.add_argument("--labels", action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument("--roads", action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument("--streets", action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument("--roofs", action=argparse.BooleanOptionalAction, default=False)
    args = parser.parse_args(argv)
    try:
        prepare(args.capakey, args.x, args.y, args.margin, args.output_dir,
                labels=args.labels, roads=args.roads, streets=args.streets, region=args.region,
                roofs=args.roofs)
    except UpstreamError as ex:
        print("ERROR|Servis hatasi: {}".format(ex), flush=True)
        return 2
    except NotFound as ex:
        print("ERROR|{}".format(ex), flush=True)
        return 3
    except BadInput as ex:
        print("ERROR|{}".format(ex), flush=True)
        return 4
    return 0


if __name__ == "__main__":
    sys.exit(main())
