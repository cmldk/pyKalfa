# -*- coding: utf-8 -*-
"""Egimli cati yuzeyleri icin FilledRegionType: tarama cizgileri EGIM yonunde.

Kullanici bir sablon tip secer (ör. "ANA-PENTE PETIT 041"). Her yuzey icin
ayni aileden, aciya gore adlandirilmis bir tip kullanilir; yoksa sablon
kopyalanir ve acili bir Model dolgu deseni (paralel cizgiler) verilir. Cizgi
araligi sablonun kendi deseninden alinir (ofis standardi korunur).

Adlandirma:
  - Sablon "<onek> GRANDE|PETIT <nnn>" ise (NG/ANA ofis standardi): kuzeye
    bakan yuzey GRANDE, digerleri PETIT -> "<onek> GRANDE 128". Diger boyutun
    tipi projede yoksa sablonun boyutu kullanilir.
  - Degilse: "<sablon adi> <nnn>".

IronPython 2.7 uyumlu yazilmistir.
"""

import math
import re

from Autodesk.Revit.DB import (
    FillPattern,
    FillPatternElement,
    FillPatternHostOrientation,
    FillPatternTarget,
    FilledRegionType,
    FilteredElementCollector,
)

_OFFICE = re.compile(r"^(.*) (GRANDE|PETIT) (\d{3})$")
DEFAULT_SPACING_FT = 0.75 / 0.3048
OFFICE_PREFIX = u"ANA-PENTE"


def find_office_template(doc):
    """Projede ofis tipi (ANA-PENTE PETIT/GRANDE nnn) varsa biri (once PETIT); yoksa None.
    Varsa buton sablon sormaz, yalniz cati cizilsin mi diye sorar."""
    found = {}
    for t in FilteredElementCollector(doc).OfClass(FilledRegionType):
        m = _OFFICE.match(_name(t) or u"")
        if m and m.group(1) == OFFICE_PREFIX:
            found.setdefault(m.group(2), []).append((_name(t), t))
    for size in (u"PETIT", u"GRANDE"):
        if found.get(size):
            return sorted(found[size])[0][1]
    return None


def _name(e):
    try:
        return e.Name
    except Exception:
        from Autodesk.Revit.DB import Element
        return Element.Name.GetValue(e)


def _spacing(doc, region_type):
    """Sablonun on plan deseninin cizgi araligi (ft); okunamazsa 0.75 m."""
    try:
        pe = doc.GetElement(region_type.ForegroundPatternId)
        grids = pe.GetFillPattern().GetFillGrids()
        if grids.Count:
            off = abs(grids[0].Offset)
            if off > 1e-6:
                return off
    except Exception:
        pass
    return DEFAULT_SPACING_FT


def facing_north(downhill_deg):
    """Kuzeye bakan (golgede) yuzey: cizim cercevesinde y yukari = kuzey."""
    a = math.radians(downhill_deg)
    return (math.sin(a) + 0.3 * math.cos(a)) > 0


class SlopeTypes(object):
    """`get(downhill_deg)` -> FilledRegionType (gerekirse olusturur; acik transaction icinde)."""

    def __init__(self, doc, template):
        self.doc = doc
        self.template = template
        self._by_name = dict((_name(t), t) for t in FilteredElementCollector(doc).OfClass(FilledRegionType))
        m = _OFFICE.match(_name(template) or u"")
        self.office = m is not None
        self.prefix = m.group(1) if m else (_name(template) or u"PENTE")
        self.created = 0

    def _template_for(self, size):
        if not self.office:
            return self.template
        for n, t in sorted(self._by_name.items()):
            if n.startswith(u"{} {} ".format(self.prefix, size)):
                return t
        return self.template

    def get(self, downhill_deg):
        angle = int(round(downhill_deg)) % 180
        if self.office:
            size = u"GRANDE" if facing_north(downhill_deg) else u"PETIT"
            if self._template_for(size) is self.template and not _name(self.template).startswith(
                    u"{} {} ".format(self.prefix, size)):
                size = _OFFICE.match(_name(self.template)).group(2)
            name = u"{} {} {:03d}".format(self.prefix, size, angle)
            tmpl = self._template_for(size)
        else:
            name = u"{} {:03d}".format(self.prefix, angle)
            tmpl = self.template
        t = self._by_name.get(name)
        if t is not None:
            return t
        pats = [p for p in FilteredElementCollector(self.doc).OfClass(FillPatternElement) if p.Name == name]
        if pats:
            pe = pats[0]
        else:
            fp = FillPattern(name, FillPatternTarget.Model, FillPatternHostOrientation.ToHost,
                             math.radians(angle), _spacing(self.doc, tmpl))
            pe = FillPatternElement.Create(self.doc, fp)
        t = tmpl.Duplicate(name)
        t.ForegroundPatternId = pe.Id
        self._by_name[name] = t
        self.created += 1
        return t
