#!/usr/bin/env python3
"""Coordenadas para el mapa de Descubre Santiago.

Usa Nominatim (OpenStreetMap), gratis, respetando su política de uso:
1 consulta por segundo, User-Agent identificable y caché permanente.
Guarda todo en data/geo.json:
  "C|<comuna>"          centro de cada comuna
  "P|<nombre>"          lugares imperdibles (const P de index.html)
  "X|<nombre>"          vino, nieve y naturaleza (const X de index.html)
  "G|<nombre>|<comuna>" guía de restaurantes, cafés y lugares (guia.json)
  "L|<lugar>|<comuna>"  lugar de cada actividad de events.json
Cada valor: [lat, lng, precisión] con precisión "exacto" o "comuna";
o null si no se encontró (se reintenta después de 14 días).

Un resultado solo se acepta si cae dentro de la Región Metropolitana
(o cerca, para escapadas) y a menos de 25 km del centro de su comuna.
"""
import json
import math
import os
import re
import sys
import time
import urllib.parse
import urllib.request
from datetime import date, timedelta

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GEO = os.path.join(ROOT, "data", "geo.json")
UA = "DescubreSantiagoBot/1.0 (+https://diegokinelopez-create.github.io/Descubre-santiago/)"
API = "https://nominatim.openstreetmap.org/search"
BUDGET = int(os.environ.get("GEO_BUDGET", "300"))   # consultas máximas por ejecución
RM = (-34.35, -71.75, -32.85, -69.75)                # sur, oeste, norte, este (con margen)
WIDE = (-34.6, -72.0, -32.5, -69.6)                  # escapadas (Portillo, La Campana)
RETRY_DAYS = 14

calls = 0


def inside(lat, lng, box):
    return box[0] <= lat <= box[2] and box[1] <= lng <= box[3]


def km(a, b):
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(h))


def query(q, box=RM):
    global calls
    if calls >= BUDGET:
        raise TimeoutError("presupuesto de consultas agotado")
    calls += 1
    params = {"q": q, "format": "jsonv2", "limit": 3, "countrycodes": "cl",
              "viewbox": f"{box[1]},{box[2]},{box[3]},{box[0]}", "bounded": 1}
    req = urllib.request.Request(API + "?" + urllib.parse.urlencode(params),
                                 headers={"User-Agent": UA, "Accept-Language": "es"})
    time.sleep(1.1)
    try:
        with urllib.request.urlopen(req, timeout=25) as r:
            res = json.loads(r.read().decode())
    except Exception as ex:
        print("  error:", ex)
        return []
    return [(float(x["lat"]), float(x["lon"])) for x in res if inside(float(x["lat"]), float(x["lon"]), box)]


def variants(place, comuna):
    p = re.sub(r"\s+", " ", place or "").strip()
    out = []
    inner = re.findall(r"\(([^)]*\d[^)]*)\)", p)           # dirección entre paréntesis
    base = re.sub(r"\([^)]*\)", "", p).strip(" ,")
    for v in inner + [base, base.split(",")[0], p.split("·")[0]]:
        v = v.strip(" ,.")
        if len(v) > 3 and v not in out and not re.search(r"por confirmar|distintos|varios|recorre", v, re.I):
            out.append(v)
    return [f"{v}, {comuna}" for v in out[:3]]


def name_variants(name, comuna):
    n = re.sub(r"\s+", " ", name).strip()
    inner = re.findall(r"\(([^)]*)\)", n)
    base = re.sub(r"\([^)]*\)", "", n).strip()
    parts = [base] + re.split(r"\s*[·/]\s*|\s+y\s+", base) + inner
    out = []
    for v in parts:
        v = v.strip(" ,.")
        if len(v) > 3 and v not in out:
            out.append(v)
    return [f"{v}, {comuna}" for v in out[:4]] + [out[0]] if out else []


def load_js_array(html, name):
    m = re.search(r"const " + name + r"=(\[.*?\]);\n", html, re.S)
    return json.loads(m.group(1)) if m else []


def main():
    geo = {}
    if os.path.exists(GEO):
        geo = json.load(open(GEO, encoding="utf-8"))
    today = date.today()
    meta = geo.setdefault("_fallidos", {})
    if geo.get("_version") != 2:          # nueva forma de buscar nombres: reintentar lugares fallidos
        for k in [k for k in meta if k[:2] in ("P|", "X|")]:
            meta.pop(k)
        geo["_version"] = 2
    html = open(os.path.join(ROOT, "index.html"), encoding="utf-8").read()
    comunas = json.loads(re.search(r"const COMUNAS=(\[.*?\]);", html).group(1))
    P = load_js_array(html, "P")
    X = load_js_array(html, "X")
    events = json.load(open(os.path.join(ROOT, "events.json"), encoding="utf-8"))["eventos"]

    manual = {}
    if os.path.exists(os.path.join(ROOT, "data", "geo-manual.json")):
        manual = json.load(open(os.path.join(ROOT, "data", "geo-manual.json"), encoding="utf-8"))

    def due(key):
        if key in manual or (key in geo and geo[key]):
            return False
        last = meta.get(key)
        return not last or date.fromisoformat(last) <= today - timedelta(days=RETRY_DAYS)

    def solve(key, qs, center=None, box=RM, maxkm=25):
        if not due(key):
            return
        for q in qs:
            for lat, lng in query(q, box):
                if center is None or km((lat, lng), center) <= maxkm:
                    geo[key] = [round(lat, 5), round(lng, 5), "exacto"]
                    meta.pop(key, None)
                    print("ok ", key)
                    return
        geo[key] = None
        meta[key] = today.isoformat()
        print("no ", key)

    try:
        for c in comunas:                                   # 1) centros de comuna
            solve("C|" + c, [f"{c}, Región Metropolitana", f"Municipalidad de {c}"])
        cen = lambda c: (geo.get("C|" + c) or [None])[0] is not None and tuple(geo["C|" + c][:2])
        for p in P:                                          # 2) lugares imperdibles
            solve("P|" + p[0], name_variants(p[0], p[1]), cen(p[1]) or None)
        for x in X:                                          # 3) escapadas (pueden estar fuera de la RM)
            solve("X|" + x[0], name_variants(x[0], x[2]), None, WIDE)
        seen = set()
        for e in sorted(events, key=lambda e: e.get("d", "")):   # 4) lugares de actividades, las más próximas primero
            key = f"L|{e.get('l','')}|{e.get('c','')}"
            if key in seen or not e.get("l") or not e.get("c"):
                continue
            seen.add(key)
            solve(key, variants(e["l"], e["c"]), cen(e["c"]) or None)
        gp = os.path.join(ROOT, "guia.json")                 # 5) guía de restaurantes, cafés y lugares
        if os.path.exists(gp):
            G = json.load(open(gp, encoding="utf-8")).get("items", [])
            FOC = ["Providencia", "Las Condes", "Vitacura", "Santiago", "Ñuñoa"]
            G.sort(key=lambda g: FOC.index(g.get("c")) if g.get("c") in FOC else 9)
            for g in G:
                c, a = g.get("c", ""), g.get("a", "")
                qs = []
                if a:
                    a1 = a.split("(")[0].strip(" .,")
                    qs += [f"{a1}, {c}, Chile" if c and c.lower() not in a1.lower() else f"{a1}, Chile"]
                qs += [f"{g['n']}, {c or 'Santiago'}, Chile"]
                solve(f"G|{g['n']}|{c}", qs, cen(c) or None if c in comunas else None, WIDE if g.get("k") == "fuera" else RM)
    except TimeoutError as ex:
        print("Fin parcial:", ex)

    man_path = os.path.join(ROOT, "data", "geo-manual.json")   # correcciones hechas a mano: siempre ganan
    if os.path.exists(man_path):
        for k, v in json.load(open(man_path, encoding="utf-8")).items():
            if not k.startswith("_") and v:
                geo[k] = v
                meta.pop(k, None)
    geo["_actualizado"] = today.isoformat()
    tmp = GEO + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(geo, f, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp, GEO)
    ok = sum(1 for k, v in geo.items() if not k.startswith("_") and v)
    print(f"Consultas: {calls} · con coordenadas: {ok} · sin ubicar: {len(meta)}")


if __name__ == "__main__":
    sys.exit(main())
