#!/usr/bin/env python3
"""Actualización automática de la agenda de Descubre Santiago.

Se ejecuta en GitHub Actions (ver .github/workflows/update-agenda.yml).
Solo usa la biblioteca estándar de Python: no requiere instalar nada ni APIs pagadas.

Qué hace en cada ejecución:
  1. Revisa las fuentes web del registro (data/sources.json) que "tocan" según su frecuencia.
     - Comprueba que la página responde y que menciona su comuna (señal de que es la fuente correcta).
     - Busca datos estructurados de eventos: JSON-LD schema.org/Event y la API pública de
       "The Events Calendar" de WordPress. Solo importa eventos con fecha explícita.
     - No toca Instagram: esas cuentas se revisan a mano (están marcadas como "restricted").
  2. Valida la agenda (events.json): formato, fechas, URLs y textos.
  3. Elimina duplicados (mismo día y comuna con título casi idéntico, o mismo enlace y fecha).
  4. Mueve a data/events-archive.json los eventos terminados o cancelados.
  5. Guarda el estado de cada fuente en data/source-status.json (reintentos progresivos).
  6. Nunca reemplaza una agenda válida por una vacía o mucho más chica.

Uso:  python3 scripts/update_agenda.py [--force] [--dry-run]
"""
import argparse
import hashlib
import html
import json
import os
import re
import sys
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import urllib.robotparser
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from difflib import SequenceMatcher
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from schema import enrich  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TZ = ZoneInfo("America/Santiago")
EVENTS = os.path.join(ROOT, "events.json")
SOURCES = os.path.join(ROOT, "data", "sources.json")
STATUS = os.path.join(ROOT, "data", "source-status.json")
ARCHIVE = os.path.join(ROOT, "data", "events-archive.json")
SW = os.path.join(ROOT, "sw.js")

RUN_HOURS = {18}                     # una vez al día, 18:00 de Santiago
MIN_GAP_HOURS = 2.5                  # evita doble ejecución por los dos horarios UTC (verano/invierno)
HORIZON_DAYS = 120                   # no importa eventos a más de 4 meses
UA = "DescubreSantiagoBot/1.0 (+https://diegokinelopez-create.github.io/Descubre-santiago/)"
TIMEOUT = 20
MAX_BYTES = 3_000_000
ARCHIVE_MAX = 3000

TP_RULES = [  # (palabras clave, tipo "tp", categoría "k")
    (r"rodeo|medialuna|media luna|domadura|trilla|topeadura", "Rodeo y tradiciones", "cul"),
    (r"vendimia|cosecha de uva", "Vendimia", "food"),
    (r"chilenidad|fiestas patrias|ramada|fonda", "Fiesta de la chilenidad", "cul"),
    (r"costumbrist|fiesta tradicional|fiesta del|fiesta de la|cuasimodo|fiesta religiosa", "Fiesta costumbrista", "cul"),
    (r"aniversario comunal|aniversario de la comuna|aniversario de", "Aniversario comunal", "top"),
    (r"feria (agricola|campesina|huerter|rural)|productores locales|mercado campesino", "Feria agrícola", "shop"),
    (r"turismo rural|agroturismo|ruta del vino|viña|vina ", "Turismo rural", "out"),
    (r"folclor|folklor|cueca", "Festival folclórico", "cul"),
    (r"feria.*(navide|navidad)|navidad.*feria|mercado navide", "Feria navideña", "shop"),
    (r"feria.*(gastron|comida|cerveza|vino)|gastron", "Evento gastronómico", "food"),
    (r"feria.*artesan|artesan", "Feria artesanal", "shop"),
    (r"feria.*antig|antigüedad|antiguedad", "Feria de antigüedades", "shop"),
    (r"feria.*(emprend|diseño|diseno)|emprendedor", "Feria de emprendimiento", "shop"),
    (r"feria.*libro|libro|lectura|literari|poes", "Feria de libros", "cul"),
    (r"concierto|orquesta|sinfón|sinfon|coro|recital", "Concierto", "cul"),
    (r"música|musica|banda|tocata|jazz|rock|cumbia|folclor", "Música en vivo", "cul"),
    (r"stand.?up|comedia|humor", "Stand-up", "cul"),
    (r"teatro|obra|danza|ballet|circo|títere|titere", "Teatro", "cul"),
    (r"(cine|película|pelicula).{0,40}(aire libre|bajo las estrellas)|autocine", "Cine al aire libre", "cul"),
    (r"\bcine\b|película|pelicula|documental|funci[oó]n de cine", "Cine", "cul"),
    (r"exposici|muestra|galería|galeria|museo", "Exposición", "cul"),
    (r"taller|workshop|clase abierta|curso", "Taller", "cul"),
    (r"corrida|maratón|maraton|cicletada|trail|running", "Corrida o cicletada", "out"),
    (r"yoga|zumba|deport|fútbol|futbol|tenis|natación|natacion|torneo", "Deporte", "out"),
    (r"trekking|caminata|sendero|cerro|naturaleza", "Trekking y naturaleza", "out"),
    (r"patrimoni|recorrido|ruta |tour", "Recorrido patrimonial", "cul"),
    (r"mascota|perro|gato|canin|felin", "Mascotas", "fam"),
    (r"niñ|infantil|cuentacuento|familia", "Actividad infantil", "fam"),
    (r"medioambient|reciclaj|sustentab|ecolog", "Actividad municipal", "out"),
    (r"fiesta|fest|carnaval", "Festival", "top"),
]
FREE_RE = re.compile(r"\b(gratis|gratuit[oa]|liberad[oa]|entrada libre|free)\b|^\s*\$?\s*0\s*$", re.I)
CANCEL_RE = re.compile(r"\b(cancelad[oa]|suspendid[oa]|postergad[oa])\b", re.I)


# ----------------------------------------------------------------- utilidades
def now_local():
    return datetime.now(TZ)


def load(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def save(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
        f.write("\n")
    os.replace(tmp, path)


def norm(s):
    s = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9 ]+", " ", s).split()


def ntext(s):
    return " ".join(norm(s))


def clean(s, limit=200):
    """Quita HTML, entidades y espacios; corta largo. Nunca devuelve instrucciones ejecutables."""
    s = html.unescape(re.sub(r"<[^>]+>", " ", str(s or "")))
    s = re.sub(r"\s+", " ", s).strip()
    return s[:limit].rstrip()


def safe_url(u):
    u = str(u or "").strip()
    return u if re.match(r"^https?://[^\s\"'<>]+$", u) else ""


def pdate(s):
    try:
        return date.fromisoformat(str(s)[:10])
    except ValueError:
        return None


def event_id(e):
    key = f"{e.get('c','')}|{e.get('d','')}|{ntext(e.get('t',''))}"
    return hashlib.sha1(key.encode()).hexdigest()[:10]


CAT_DEFAULT = {"teatro": ("Teatro", "cul"), "comedia": ("Stand-up", "cul"), "musica": ("Música en vivo", "cul"),
               "cine": ("Cine", "cul"), "museos": ("Exposición", "cul"), "bibliotecas": ("Taller", "cul"),
               "deportes": ("Deporte", "out"), "ferias": ("Feria de emprendimiento", "shop"), "vinas": ("Turismo rural", "out"),
               "infantil": ("Actividad infantil", "fam"), "parques": ("Panorama familiar", "out"),
               "ticketera": ("Espectáculo", "cul"), "cartelera": ("Espectáculo", "cul"), "comunidad": ("Taller", "cul"),
               "comercio": ("Panorama familiar", "fam"), "turismo": ("Tour turístico", "out"), "cultura": ("Exposición", "cul"),
               "universidad": ("Taller", "cul")}


def classify(text, extra="", category=""):
    t = ntext(text)
    for pat, tp, k in TP_RULES:
        if re.search(pat, t):
            return tp, k
    if extra:                                   # el recinto ayuda: "Teatro …", "Cine …", "Museo …"
        x = ntext(extra)
        for pat, tp, k in TP_RULES:
            if tp in ("Teatro", "Cine", "Exposición", "Stand-up", "Música en vivo") and re.search(pat, x):
                return tp, k
    return CAT_DEFAULT.get(category, ("Actividad municipal", "cul"))


# ----------------------------------------------------------------- red
_robots = {}


def allowed(url):
    p = urllib.parse.urlparse(url)
    base = f"{p.scheme}://{p.netloc}"
    if base not in _robots:
        rp = urllib.robotparser.RobotFileParser()
        try:
            req = urllib.request.Request(base + "/robots.txt", headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=10) as r:
                rp.parse(r.read(200_000).decode("utf-8", "ignore").splitlines())
        except Exception:
            rp.parse([])  # sin robots.txt accesible: se permite
        _robots[base] = rp
    return _robots[base].can_fetch(UA, url)


def fetch(url, accept="text/html,application/json;q=0.9,*/*;q=0.8"):
    if not allowed(url):
        raise PermissionError("bloqueado por robots.txt")
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": accept,
                                               "Accept-Language": "es-CL,es;q=0.9"})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
        body = r.read(MAX_BYTES)
        ctype = r.headers.get("Content-Type", "")
        enc = re.search(r"charset=([\w-]+)", ctype)
        return r.status, r.geturl(), ctype, body.decode(enc.group(1) if enc else "utf-8", "ignore")


# ----------------------------------------------------------------- comuna de un evento
COMUNAS_RM = ["Santiago", "Providencia", "Las Condes", "Vitacura", "Ñuñoa", "La Reina", "Lo Barnechea", "Recoleta",
    "Independencia", "Peñalolén", "Macul", "La Florida", "Maipú", "San Miguel", "Estación Central", "Quinta Normal",
    "Huechuraba", "Pirque", "San José de Maipo", "Puente Alto", "Colina", "Buin", "Paine", "Talagante", "Isla de Maipo",
    "Calera de Tango", "Cerrillos", "Pudahuel", "Renca", "Conchalí", "Quilicura", "San Joaquín", "La Cisterna",
    "El Bosque", "Melipilla", "Curacaví", "Lampa", "Tiltil", "Padre Hurtado", "Peñaflor", "El Monte", "María Pinto",
    "San Pedro", "Alhué", "Lo Espejo", "Pedro Aguirre Cerda", "La Granja", "San Ramón", "La Pintana", "Lo Prado",
    "Cerro Navia", "San Bernardo"]
# recintos frecuentes de ticketeras -> comuna
VENUES = [("santander arena", "Santiago"), ("movistar arena", "Santiago"), ("parque o'higgins", "Santiago"),
    ("parque ohiggins", "Santiago"), ("club hipico", "Santiago"), ("estadio nacional", "Ñuñoa"),
    ("estadio monumental", "Macul"), ("teatro caupolican", "Santiago"), ("teatro coliseo", "Santiago"),
    ("teatro cariola", "Santiago"), ("teatro municipal de santiago", "Santiago"), ("municipal de santiago", "Santiago"),
    ("gam", "Santiago"), ("gabriela mistral", "Santiago"), ("matucana 100", "Estación Central"),
    ("teatro oriente", "Providencia"), ("nescafe de las artes", "Providencia"), ("teatro finis terrae", "Providencia"),
    ("teatro uc", "Ñuñoa"), ("mori bellavista", "Providencia"), ("mori recoleta", "Recoleta"),
    ("mori parque arauco", "Las Condes"), ("mori vitacura", "Vitacura"), ("teatro zoco", "Lo Barnechea"),
    ("club chocolate", "Recoleta"), ("espacio riesco", "Huechuraba"), ("hipodromo chile", "Independencia"),
    ("arena hipodromo", "Independencia"), ("claro arena", "Las Condes"), ("estadio san carlos de apoquindo", "Las Condes"),
    ("estacion mapocho", "Santiago"), ("teatro universidad de chile", "Providencia"), ("teatro municipal de las condes", "Las Condes"),
    ("teatro las condes", "Las Condes"), ("centro cultural la moneda", "Santiago"), ("teatro ictus", "Santiago"),
    ("teatro del puente", "Santiago"), ("casa comedia", "Providencia"), ("estadio bicentenario de la florida", "La Florida"),
    ("estadio santa laura", "Independencia"), ("teatro nacional chileno", "Santiago"), ("sala sCD", "Santiago"),
    ("cineteca nacional", "Santiago"), ("biblioteca nacional", "Santiago"), ("parque araucano", "Las Condes"),
    ("parque bicentenario", "Vitacura"), ("mut", "Las Condes"), ("costanera center", "Providencia"),
    ("parque arauco", "Las Condes"), ("teatro camilo henriquez", "Santiago"), ("teatro sidarte", "Recoleta"),
    ("centro mori", "Providencia"), ("teatro municipal de maipu", "Maipú"), ("espacio matta", "La Granja"),
    ("centro cultural chimkowe", "Peñalolén"), ("teatro la cupula", "Santiago"), ("blondie", "Santiago")]
OUTSIDE = ["valparaiso", "vina del mar", "concepcion", "temuco", "la serena", "coquimbo", "antofagasta", "rancagua",
    "talca", "puerto montt", "valdivia", "iquique", "arica", "chillan", "osorno", "punta arenas", "calama",
    "copiapo", "curico", "los angeles", "quillota", "san antonio", "pucon", "puerto varas", "buenos aires", "lima"]


def comuna_of(*texts):
    t = " " + ntext(" ".join(str(x or "") for x in texts)).replace("’", "'") + " "
    # Un nombre de comuna puede ser también el de una calle ("Av. Padre Hurtado 16360, San Bernardo"):
    # se descartan las menciones que son calle y se elige la primera mención restante.
    hits = []
    for c in sorted(COMUNAS_RM, key=len, reverse=True):
        if c == "Santiago":
            continue
        for m in re.finditer(r"\b" + re.escape(ntext(c)) + r"\b", t):
            if any(h[1] <= m.start() < h[2] for h in hits):
                continue
            pre, post = t[max(0, m.start() - 12):m.start()], t[m.end():m.end() + 8]
            street = bool(re.search(r"\b(av|avda|avenida|calle|pasaje|psje|camino|ruta|parque|metro|estacion)\.?\s*$", pre)
                          or re.match(r"\s*(n[°ºo]\.?\s*)?#?\d", post))
            hits.append((street, m.start(), m.end(), c))
    if hits:
        good = [h for h in hits if not h[0]] or hits
        return min(good, key=lambda h: h[1])[3]
    for v, c in VENUES:
        if re.search(r"\b" + re.escape(ntext(v)) + r"\b", t):
            return c
    if any(re.search(r"\b" + o + r"\b", t) for o in OUTSIDE):
        return None
    if re.search(r"\bsantiago\b", t):
        return "Santiago"
    return None


# ----------------------------------------------------------------- extracción
def jsonld_events(page):
    out = []
    for m in re.finditer(r'<script[^>]+application/ld\+json[^>]*>(.*?)</script>', page, re.S | re.I):
        try:
            data = json.loads(html.unescape(m.group(1).strip()))
        except json.JSONDecodeError:
            continue
        stack = data if isinstance(data, list) else [data]
        while stack:
            x = stack.pop()
            if isinstance(x, dict):
                if "@graph" in x:
                    stack.extend(x["@graph"] if isinstance(x["@graph"], list) else [x["@graph"]])
                types = x.get("@type")
                types = types if isinstance(types, list) else [types]
                if any(str(t).endswith("Event") for t in types if t):
                    out.append(x)
            elif isinstance(x, list):
                stack.extend(x)
    return out


def from_jsonld(x, src, today):
    loc = x.get("location") or {}
    if isinstance(loc, list):
        loc = loc[0] if loc else {}
    venue = loc.get("name", "") if isinstance(loc, dict) else str(loc)
    addr = loc.get("address", "") if isinstance(loc, dict) else ""
    if isinstance(addr, dict):
        addr = ", ".join(str(addr.get(k, "")) for k in ("streetAddress", "addressLocality") if addr.get(k))
    offers = x.get("offers") or {}
    if isinstance(offers, list):
        offers = offers[0] if offers else {}
    price = str(offers.get("price", "")) if isinstance(offers, dict) else ""
    status = str(x.get("eventStatus", ""))
    return build(x.get("name"), x.get("startDate"), x.get("endDate"), venue, addr,
                 price, x.get("url") or src["url"], x.get("description", ""), src, today,
                 cancelled="Cancelled" in status or "Postponed" in status)


def tribe_events(origin, src, today):
    """API pública de WordPress 'The Events Calendar' (si el sitio la tiene)."""
    url = f"{origin}/wp-json/tribe/events/v1/events?per_page=50&start_date={today.isoformat()}"
    try:
        _, _, ctype, body = fetch(url, accept="application/json")
    except Exception:
        return None
    if "json" not in ctype:
        return None
    try:
        data = json.loads(body)
    except json.JSONDecodeError:
        return None
    out = []
    tribe_events.raw = len(data.get("events", []))
    for x in data.get("events", []):
        v = x.get("venue") or {}
        out.append(build(x.get("title"), x.get("start_date"), x.get("end_date"),
                         v.get("venue", "") if isinstance(v, dict) else "",
                         v.get("address", "") if isinstance(v, dict) else "",
                         x.get("cost", ""), x.get("url"), x.get("description", ""), src, today,
                         all_day=x.get("all_day")))
    return out


SMALLW = {"de", "del", "la", "las", "los", "y", "en", "el", "a", "al", "con", "por", "para", "e", "o", "u"}


def nice_title(t):
    """TÍTULOS EN MAYÚSCULAS -> Títulos legibles (las siglas cortas se mantienen)."""
    letters = [c for c in t if c.isalpha()]
    if len(letters) < 6 or sum(c.isupper() for c in letters) / len(letters) < 0.85:
        return t
    out = []
    for i, w in enumerate(t.split(" ")):
        lw = w.lower()
        if len(w) <= 4 and w.isalpha() and w.isupper() and w not in ("LA", "EL", "LOS", "LAS", "DE", "DEL", "Y", "EN", "CON", "POR", "UN", "UNA", "MI", "TU", "SU", "AL"):
            out.append(w)                      # siglas: GAM, MAC, SCD, UC
        elif lw in SMALLW and i:
            out.append(lw)
        else:
            out.append(lw[:1].upper() + lw[1:])
    return " ".join(out)


def build(title, start, end, venue, addr, price, url, desc, src, today, cancelled=False, all_day=False):
    t = nice_title(clean(title, 140))
    d = pdate(start)
    if not t or not d:
        return None
    d2 = pdate(end) if end else None
    last = d2 or d
    if last < today or d > today + timedelta(days=HORIZON_DAYS):
        return None
    hour = ""
    m = re.search(r"[T ](\d{2}):(\d{2})", str(start or ""))
    if m and not all_day and m.group(0)[1:] != "00:00":
        hour = f"{int(m.group(1))}:{m.group(2)}"
    tp, k = classify(f"{t} {clean(desc, 400)}", venue, src.get("category", ""))
    place = ", ".join(p for p in (clean(venue, 120), clean(addr, 120)) if p)
    com = src["comuna"]
    if not com or com == "RM":                      # ticketeras y carteleras: la comuna sale del recinto
        com = comuna_of(venue, addr)
        if not com:
            return None                             # fuera de la RM o sin lugar identificable: no se importa
    elif any(re.search(r"\b" + o + r"\b", ntext(f"{venue} {addr}")) for o in OUTSIDE):
        return None
    e = {"t": t, "c": com, "d": d.isoformat()}
    if d2 and d2 != d:
        e["d2"] = d2.isoformat()
    e["h"] = hour or "Horario por confirmar"
    e["l"] = place or "Lugar por confirmar"
    e["g"] = bool(FREE_RE.search(str(price or "")))   # precio desconocido NUNCA se marca gratis
    if src.get("category") in ("ticketera", "cartelera", "comunidad") and not FREE_RE.search(f"{t} {clean(desc, 400)}"):
        e["g"] = False                                 # en ticketeras "0" suele ser precio no informado
    ptxt = clean(str(price or ""), 80)
    if e["g"]:
        e["gr"] = "gratis"
    elif re.search(r"\$\s?[1-9]|\b[1-9]\d{0,2}\.\d{3}\b", ptxt):
        e["gr"], e["pr"] = "pagado", ptxt
    else:
        e["gr"] = "desconocido"                       # sin precio publicado: se muestra "Precio por confirmar"
    e["k"], e["tp"] = k, tp
    e["o"] = src["name"]
    e["u"] = safe_url(url) or src["url"]
    missing = [x for x, ok in (("horario", hour), ("lugar", place)) if not ok]
    e["v"] = "partial" if missing else "verified"
    if missing:
        e["n"] = "Falta confirmar " + " y ".join(missing) + " en la fuente oficial."
    if cancelled or CANCEL_RE.search(t):
        e["st"] = "cancelado"
    # origen: municipal / espectáculo con entrada (va a la pestaña Espectáculos) / otra institución pública o cultural
    e["or"] = ("muni" if src.get("province") != "Región Metropolitana"
               else "show" if src.get("category") in ("ticketera", "teatro", "musica", "comedia", "cartelera") else "pub")
    e["src"] = [src["source_id"]]
    e["chk"] = today.isoformat()
    e["id"] = event_id(e)
    return e


def check_source(src, today):
    """Devuelve (estado, detalle, eventos)."""
    url = src["url"]
    try:
        code, final, ctype, page = fetch(url)
    except PermissionError as ex:
        return "restricted", str(ex), [], None
    except urllib.error.HTTPError as ex:
        return ("unavailable" if ex.code in (404, 410) else "error"), f"HTTP {ex.code}", [], None
    except Exception as ex:  # DNS, TLS, timeout...
        return "error", type(ex).__name__ + ": " + str(ex)[:120], [], None
    title = clean((re.search(r"<title[^>]*>(.*?)</title>", page, re.S | re.I) or [None, ""])[1], 120)
    mentions = ntext(src["comuna"]) in ntext(page[:400_000])
    events, methods = [], []
    for x in jsonld_events(page):
        e = from_jsonld(x, src, today)
        if e:
            events.append(e)
    if events:
        methods.append("jsonld")
    p = urllib.parse.urlparse(final)
    if src.get("follow"):                         # fichas de eventos enlazadas desde la cartelera
        rx = re.compile(src["follow"], re.I)
        links = []
        for h in re.findall(r'href="([^"#]+)"', page, re.I):
            u = urllib.parse.urljoin(final, h).split("?")[0]
            if rx.search(u) and u not in links and u.rstrip("/") != final.rstrip("/"):
                links.append(u)
        got = 0
        for u in links[: int(src.get("max_follow", 40))]:
            try:
                for x in jsonld_events(fetch(u)[3]):
                    e = from_jsonld(x, dict(src, url=u), today)
                    if e:
                        events.append(e); got += 1
            except Exception:
                continue
        if got:
            methods.append(f"follow:{got}/{min(len(links), int(src.get('max_follow', 40)))}")
    if "wp-content" in page or "wp-json" in page:
        tr = tribe_events(f"{p.scheme}://{p.netloc}", src, today)
        if tr is not None:
            methods.append("tribe_api")
            events += [e for e in tr if e]
    info = {"http": code, "final_url": final, "title": title, "mentions_comuna": mentions,
            "structured": methods}
    if "tribe_api" in methods:
        info["tribe_raw"] = getattr(tribe_events, "raw", None)
    return "active", "", events, info


# ----------------------------------------------------------------- agenda
def valid_event(e):
    errs = []
    if not isinstance(e, dict):
        return ["no es objeto"]
    if not clean(e.get("t")):
        errs.append("sin título")
    if not pdate(e.get("d")):
        errs.append("fecha inválida")
    if e.get("d2") and not pdate(e["d2"]):
        errs.append("fecha de término inválida")
    if not e.get("c"):
        errs.append("sin comuna")
    if e.get("u") and not safe_url(e["u"]):
        errs.append("URL inválida")
    return errs


def similar(a, b):
    if a.get("c") != b.get("c") or a.get("d") != b.get("d"):
        return False
    if a.get("u") and a.get("u") == b.get("u") and ntext(a.get("t")) == ntext(b.get("t")):
        return True
    r = SequenceMatcher(None, ntext(a.get("t")), ntext(b.get("t"))).ratio()
    if r >= 0.9:
        return True
    # títulos parecidos solo se combinan si además coinciden hora o lugar
    same_h = ntext(a.get("h")) and ntext(a.get("h")) == ntext(b.get("h"))
    same_l = ntext(a.get("l"))[:25] and ntext(a.get("l"))[:25] == ntext(b.get("l"))[:25]
    return r >= 0.75 and (same_h or same_l)


def merge(keep, other, conflicts):
    srcs = list(dict.fromkeys((keep.get("src") or []) + (other.get("src") or [])))
    if srcs:
        keep["src"] = srcs
    if other.get("u") and other.get("u") != keep.get("u"):
        keep.setdefault("u2", [])
        if other["u"] not in keep["u2"]:
            keep["u2"].append(other["u"])
    for f in ("h", "l"):
        a, b = ntext(keep.get(f)), ntext(other.get(f))
        if a and b and a != b and "confirmar" not in a and "confirmar" not in b:
            conflicts.append({"evento": keep.get("t"), "campo": f, "valores": [keep.get(f), other.get(f)]})
        if (not a or "confirmar" in a) and b and "confirmar" not in b:
            keep[f] = other[f]
    # precio: un dato publicado (gratis o con valor) reemplaza a "desconocido"
    if keep.get("gr", "desconocido") == "desconocido" and other.get("gr") in ("gratis", "pagado"):
        keep["gr"], keep["g"] = other["gr"], other["gr"] == "gratis"
        if other.get("pr"):
            keep["pr"] = other["pr"]


def run(force=False, dry=False):
    now = now_local()
    today = now.date()
    status = load(STATUS, {"sources": {}, "runs": []})
    last_run = status.get("last_run")
    if not force:
        if now.hour not in RUN_HOURS and (now.hour - 1) not in RUN_HOURS:
            print(f"Fuera del horario de actualización ({now:%H:%M} Santiago). Nada que hacer.")
            return 0
        if last_run and now - datetime.fromisoformat(last_run) < timedelta(hours=MIN_GAP_HOURS):
            print(f"Ya se actualizó a las {last_run[11:16]}. Nada que hacer.")
            return 0

    registry = load(SOURCES, {"sources": []})
    D = load(EVENTS, None)
    if not D or not isinstance(D.get("eventos"), list):
        print("ERROR: events.json no se pudo leer; no se modifica nada.")
        return 1
    original = json.dumps(D, ensure_ascii=False, sort_keys=True)
    old = D["eventos"]

    # ---- 1. fuentes web que tocan
    due = []
    for s in registry["sources"]:
        if s.get("type") != "web" or not s.get("enabled"):
            continue
        st = status["sources"].get(s["source_id"], {})
        nxt = st.get("next_check")
        if force or not nxt or now >= datetime.fromisoformat(nxt) - timedelta(hours=1):
            due.append(s)
    with ThreadPoolExecutor(max_workers=8) as ex:
        results = list(ex.map(lambda s: (s, *check_source(s, today)), due))

    found, promoted = [], []
    for s, state, err, evs, info in results:
        st = status["sources"].setdefault(s["source_id"], {"consecutive_failures": 0, "events_found": 0})
        st.update({"name": s["name"], "comuna": s["comuna"], "url": s["url"], "last_check": now.isoformat(timespec="minutes")})
        freq = float(s.get("freq_hours") or 6)
        if state == "active":
            st.update({"status": "active", "last_success": st["last_check"], "consecutive_failures": 0,
                       "last_error": None, "info": info, "events_found": len(evs)})
            st["next_check"] = (now + timedelta(hours=freq)).isoformat(timespec="minutes")
            found += evs
            if s.get("official_status") == "pending" and info and info.get("mentions_comuna"):
                s["official_status"] = "verified"
                s["verification_url"] = info.get("final_url")
                s["notes"] = (s.get("notes") or "") + f" Verificada automáticamente el {today.isoformat()}: responde ('{info.get('title','')[:60]}') y menciona la comuna."
                promoted.append(s["source_id"])
        else:
            st["consecutive_failures"] = st.get("consecutive_failures", 0) + 1
            st.update({"status": state, "last_error": err})
            back = min(freq * 2 ** min(st["consecutive_failures"], 5), 24 * 7)
            st["next_check"] = (now + timedelta(hours=back)).isoformat(timespec="minutes")
    for s in registry["sources"]:          # fuentes que no se consultan automáticamente
        if s.get("type") == "instagram":
            status["sources"][s["source_id"]] = {
                "name": s["name"], "comuna": s["comuna"], "url": s["url"],
                "status": s.get("status", "restricted"),
                "last_error": "Instagram no permite extracción automática; revisión manual con el navegador."
                if s.get("official_status") == "verified" else "La cuenta no existe.",
            }

    # ---- 2. validar
    rejected, kept = [], []
    for e in old:
        errs = valid_event(e)
        (rejected if errs else kept).append((e, errs) if errs else e)

    # ---- 3. agregar nuevos y deduplicar
    conflicts, added = [], 0
    agenda = []
    for e in kept + found:
        twin = next((x for x in agenda if similar(x, e)), None)
        if twin:
            merge(twin, e, conflicts)
        else:
            agenda.append(e)
            if e in found:
                added += 1

    # ---- 4. vigencia: terminados y cancelados al archivo
    active, gone = [], []
    for e in agenda:
        e.setdefault("id", event_id(e))
        last = pdate(e.get("d2") or e.get("d"))
        if last < today or e.get("st") == "cancelado" or CANCEL_RE.search(e.get("t", "")):
            gone.append(dict(e, archivado=today.isoformat()))
        else:
            active.append(e)
    active.sort(key=lambda e: (e["d"], e["c"], e["t"]))

    # ---- 4b. esquema v2: precio en tres valores, clasificación, lugar/dirección, coordenadas, estado
    geo = load(os.path.join(ROOT, "data", "geo.json"), {})
    geo.update({k: v for k, v in load(os.path.join(ROOT, "data", "geo-manual.json"), {}).items() if not k.startswith("_")})
    cats = {s["source_id"]: s.get("category", "") for s in registry["sources"]}
    for e in active:
        cat = next((cats[x] for x in (e.get("src") or []) if x in cats), "")
        enrich(e, geo=geo, src_cat=cat, today=today.isoformat())
    D["esquema"] = 2

    # ---- 5. salvaguarda: nunca dejar la agenda vacía o mucho más chica sin explicación
    expected = len([e for e in kept if pdate(e.get("d2") or e.get("d")) >= today])
    if not active or (expected >= 20 and len(active) < 0.6 * expected):
        print(f"ERROR: la agenda quedaría con {len(active)} eventos (antes {expected}). No se guarda nada.")
        return 1

    D["eventos"] = active
    changed = json.dumps(D, ensure_ascii=False, sort_keys=True) != original
    if changed:
        D["actualizado"] = today.isoformat()

    counts = {}
    for e in active:
        counts[e["c"]] = counts.get(e["c"], 0) + 1
    all_comunas = [c for cs in registry.get("provinces", {}).values() for c in cs]
    summary = {
        "fecha": now.isoformat(timespec="minutes"),
        "fuentes_consultadas": len(due),
        "fuentes_ok": sum(1 for r in results if r[1] == "active"),
        "fuentes_con_datos_estructurados": sum(1 for r in results if r[4] and r[4]["structured"]),
        "eventos_encontrados": len(found), "eventos_nuevos": added,
        "duplicados_unidos": len(kept) + len(found) - len(agenda),
        "archivados": len(gone), "rechazados": len(rejected), "conflictos": conflicts[:20],
        "eventos_activos": len(active), "comunas_con_eventos": len(counts),
        "comunas_sin_eventos": [c for c in all_comunas if c not in counts],
    }
    status["last_run"] = now.isoformat(timespec="minutes")
    status["last_summary"] = summary
    status["runs"] = ([{k: summary[k] for k in ("fecha", "fuentes_consultadas", "fuentes_ok",
                                                 "eventos_nuevos", "archivados", "eventos_activos")}]
                      + status.get("runs", []))[:60]
    status["rejected"] = [{"evento": e, "errores": er} for e, er in rejected][:50]

    print(json.dumps(summary, ensure_ascii=False, indent=1))
    lines = ["## Agenda Descubre Santiago", f"- Hora: {now:%d-%m-%Y %H:%M} (Santiago)",
             f"- Fuentes web consultadas: {summary['fuentes_consultadas']} (respondieron {summary['fuentes_ok']})",
             f"- Con datos estructurados de eventos: {summary['fuentes_con_datos_estructurados']}",
             f"- Eventos encontrados: {summary['eventos_encontrados']} · nuevos: {added}",
             f"- Duplicados unidos: {summary['duplicados_unidos']} · archivados: {len(gone)} · rechazados: {len(rejected)}",
             f"- Agenda activa: {len(active)} eventos en {len(counts)} comunas", "",
             "| Fuente | Estado | Detalle |", "|---|---|---|"]
    for s, state, err, evs, info in sorted(results, key=lambda r: r[0]["comuna"]):
        det = err or (f"{info['title'][:50]} · comuna {'sí' if info['mentions_comuna'] else 'NO'} mencionada"
                      + (f" · {', '.join(info['structured'])}: {len(evs)} eventos" if info["structured"] else ""))
        lines.append(f"| {s['comuna']} – {s['url']} | {state} | {det.replace('|', '/')} |")
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")

    if dry:
        print("(simulación: no se escribió nada)")
        return 0
    if changed:
        save(EVENTS, D)
        if gone:
            arch = load(ARCHIVE, {"eventos": []})
            ids = {e.get("id") for e in arch["eventos"]}
            arch["eventos"] = ([e for e in gone if e.get("id") not in ids] + arch["eventos"])[:ARCHIVE_MAX]
            save(ARCHIVE, arch)
        try:  # fuerza a los teléfonos a bajar la agenda nueva
            sw = open(SW, encoding="utf-8").read()
            sw2 = re.sub(r"(const CACHE\s*=\s*['\"][^'\"]*?)(\d+)(['\"])",
                         lambda m: f"{m.group(1)}{int(m.group(2)) + 1}{m.group(3)}", sw, count=1)
            open(SW, "w", encoding="utf-8").write(sw2)
        except OSError:
            pass
    if promoted:
        registry["updated"] = today.isoformat()
        save(SOURCES, registry)
        print("Fuentes verificadas automáticamente:", ", ".join(promoted))
    save(STATUS, status)
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true", help="ejecutar aunque no sea hora y revisar todas las fuentes")
    ap.add_argument("--dry-run", action="store_true", help="no escribir archivos")
    a = ap.parse_args()
    sys.exit(run(a.force, a.dry_run))
