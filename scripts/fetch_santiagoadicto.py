"""Descarga el catálogo público de santiagoadicto.cl (lugares, cafés, restaurantes, parques…)
y guarda solo datos de hecho (nombre, categoría, comuna, dirección, horario, web, Instagram)
en data/santiagoadicto.json. No guarda textos ni fotos del sitio."""
import json, os, re, time, urllib.request, html as H

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
UA = "DescubreSantiagoBot/1.0 (+https://diegokinelopez-create.github.io/Descubre-santiago/)"
KEEP = {"ARQUITECTURA", "BARES", "BARRIOS", "CAFES", "CULTURA", "FUERA DE STGO", "ICONOS", "MERCADOS",
        "MIRADORES", "MONUMENTOS NACIONALES", "NIÑOS", "PALACIOS", "PARQUES", "RESTAURANTES",
        "SORPRESAS URBANAS", "LA RUTA TOYOTA", "toprestoranes"}

def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=40) as r:
        return json.loads(r.read().decode("utf-8"))

posts, seen = [], set()
for off in range(0, 3000, 100):
    batch = get(f"https://www.santiagoadicto.cl/api/posts?limit=100&offset={off}")
    for p in batch:
        if p.get("slug") in seen:
            continue
        seen.add(p.get("slug"))
        posts.append(p)
    if len(batch) < 100:
        break
    time.sleep(1)

out = []
for p in posts:
    cats = p.get("categories") or []
    if p.get("publicationStatus") != "published" or not any(c in KEEP for c in cats):
        continue
    es, en = p.get("es") or {}, p.get("en") or {}
    out.append({
        "slug": p["slug"], "url": "https://www.santiagoadicto.cl/" + p["slug"],
        "name": es.get("name") or en.get("name"), "categories": cats,
        "communes": p.get("communes") or [], "address": p.get("address"), "hours": p.get("hours"),
        "website": p.get("website"), "instagram": p.get("instagram"), "reservation": p.get("reservationLink"),
        "phone": p.get("phone"), "locations": p.get("locations") or [],
        "info": re.sub(r"\s+", " ", H.unescape(re.sub(r"<[^>]+>", " ", es.get("infoHtmlNew") or es.get("infoHtml") or ""))).strip()[:500],
    })
json.dump({"fuente": "santiagoadicto.cl", "total": len(out), "items": out},
          open(os.path.join(ROOT, "data", "santiagoadicto.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print(len(posts), "posts;", len(out), "guardados")
