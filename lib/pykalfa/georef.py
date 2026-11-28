# -*- coding: utf-8 -*-
"""Parsel/Bina GIS cizimlerinin Lambert 72 konumu, projenin icinde (Extensible Storage).

`revit_input.json` cizimden sonra silinir (parsel geometrisi diskte kalmaz);
cizimin haritadaki yeri ise cizildigi VIEW'da kalir (ProjectInformation'a
yazilmaz: merkezi modelde baskasinin proje bilgisini kilitlemez). Tek bir
String alan (`Data`), JSON:

    {"version": 1, "view": <view UniqueId>, "view_name": ...,
     "region": "wal" | "vla", "capakey": ..., "numero": ..., "margin_m": ...,
     "box_l72": [x0, y0, x1, y1],             # cerceve, EPSG:31370 metre
     "selected": [{"uid": <DetailCurve UniqueId>,
                   "p0_ft": [x, y], "p1_ft": [x, y]}, ...],    # cizildigi yer
     "made": "2026-11-28T16:00:00"}

Cizimde orijin cercevenin sol-alt kosesidir: Lambert = box_l72[:2] +
0.3048 * (x_ft, y_ft). Cizim sonradan tasinir / dondurulurse secilen
parselin kayitli cizgileri simdiki yerini verir. Okuyan: Claude Bridge
`ng.geo_set()` (arazi kotu, komsu yukseklikleri, profiller); pyKalfa'nin
kendisi kullanmaz, kayit yazilamazsa cizim yine yapilir.

`save` belge degistirir: ACIK bir Transaction icinde cagrilmalidir. Sema
GUID'i sabittir (ng_recipes.PYKALFA_GIS_SCHEMA ile ayni).
IronPython 2.7 uyumlu yazilmistir.
"""

import json
import time

from System import Guid, String

from Autodesk.Revit.DB import FilteredElementCollector, View
from Autodesk.Revit.DB.ExtensibleStorage import AccessLevel, Entity, Schema, SchemaBuilder

SCHEMA_GUID = "8c3f2a71-5d4e-4b9a-a0e6-3f71c2d9b845"
SCHEMA_NAME = "pyKalfaGIS"
FIELD = "Data"


def _schema():
    sch = Schema.Lookup(Guid(SCHEMA_GUID))
    if sch is not None:
        return sch
    b = SchemaBuilder(Guid(SCHEMA_GUID))
    b.SetSchemaName(SCHEMA_NAME)
    b.SetReadAccessLevel(AccessLevel.Public)
    b.SetWriteAccessLevel(AccessLevel.Public)
    b.SetDocumentation("pyKalfa Parsel/Bina GIS: cizimin Lambert 72 konumu")
    b.AddSimpleField(FIELD, String)
    return b.Finish()


def load(doc):
    """Projedeki kayitlar, eskiden yeniye (her biri bir view'un son cizimi)."""
    sch = Schema.Lookup(Guid(SCHEMA_GUID))
    if sch is None:
        return []
    out = []
    for v in FilteredElementCollector(doc).OfClass(View):
        try:
            ent = v.GetEntity(sch)
            if ent is not None and ent.IsValid():
                out.append(json.loads(ent.Get[String](FIELD) or "{}"))
        except Exception:  # noqa: BLE001 - bozuk / eski kayit atlanir
            continue
    return sorted(out, key=lambda r: r.get("made") or "")


def save(doc, view, data, selected_curves):
    """Bu cizimin kaydini view'a yazar (view'un eski kaydinin yerine).
    `selected_curves`: [(DetailCurve, p1_ft, p2_ft)] secilen parselin cizgileri."""
    sel = data.get("selected") or {}
    rec = {
        "version": 1,
        "view": view.UniqueId,
        "view_name": view.Name,
        "region": data.get("region"),
        "capakey": sel.get("capakey"),
        "numero": sel.get("numero"),
        "margin_m": data.get("margin_m"),
        "box_l72": data.get("box_lambert72"),
        "selected": [{"uid": c.UniqueId, "p0_ft": [p1[0], p1[1]], "p1_ft": [p2[0], p2[1]]}
                     for c, p1, p2 in selected_curves],
        "made": time.strftime("%Y-%m-%dT%H:%M:%S"),
    }
    ent = Entity(_schema())
    ent.Set[String](FIELD, json.dumps(rec))
    view.SetEntity(ent)
    return rec
