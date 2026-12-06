"""Convierte data/santiagoadicto.json en guia.json (lo que lee la app): restaurantes, cafés, bares,
lugares y escapadas, clasificados por tipo y comuna. Solo datos de hecho + enlace a la fuente."""
import json, os, re, unicodedata

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = json.load(open(os.path.join(ROOT, "data", "santiagoadicto.json"), encoding="utf-8"))["items"]
COM = ["Santiago", "Providencia", "Las Condes", "Vitacura", "Ñuñoa", "La Reina", "Lo Barnechea", "Recoleta",
       "Independencia", "Peñalolén", "Macul", "La Florida", "Maipú", "San Miguel", "Estación Central", "Quinta Normal",
       "Huechuraba", "Pirque", "San José de Maipo", "Puente Alto", "Colina", "Buin", "Paine", "Talagante", "Isla de Maipo",
       "Calera de Tango", "Cerrillos", "Pudahuel", "Renca", "Conchalí", "Quilicura", "San Joaquín", "La Cisterna",
       "El Bosque", "Melipilla", "Curacaví", "Lampa", "Tiltil", "Padre Hurtado", "Peñaflor", "El Monte", "María Pinto",
       "San Pedro", "Alhué", "Lo Espejo", "Pedro Aguirre Cerda", "La Granja", "San Ramón", "La Pintana", "Lo Prado",
       "Cerro Navia", "San Bernardo"]
OUT_RM = {"CASABLANCA": "Casablanca", "VALPARAÍSO": "Valparaíso", "VIÑA DEL MAR": "Viña del Mar", "SANTA CRUZ": "Colchagua",
          "FARELLONES": "Lo Barnechea", "CAJÓN DEL MAIPO": "San José de Maipo"}
BARRIO = [("LASTARRIA", "Santiago"), ("BELLAS ARTES", "Santiago"), ("YUNGAY", "Santiago"), ("BARRIO BRASIL", "Santiago"),
          ("PARÍS", "Santiago"), ("REPÚBLICA", "Santiago"), ("SAN DIEGO", "Santiago"), ("ALONSO DE CÓRDOVA", "Vitacura"),
          ("EL GOLF", "Las Condes"), ("BELLAVISTA", "Providencia"), ("INFANTE", "Providencia"), ("BARRIO ITALIA", "Providencia"),
          ("DRUGSTORE", "Providencia"), ("COSTANERA CENTER", "Providencia"), ("SAN CRISTÓBAL", "Providencia"),
          ("ESTACIÓN MAPOCHO", "Santiago"), ("ALAMEDA", "Santiago"), ("AHUMADA", "Santiago"), ("MERCADO CENTRAL", "Santiago"),
          ("LA VEGA", "Recoleta"), ("PATRONATO", "Recoleta"), ("FANTASILANDIA", "Santiago"), ("PARQUE O’HIGGINS", "Santiago"),
          ("QUINTA NORMAL", "Quinta Normal"), ("ARAUCANO", "Las Condes"), ("BICENTENARIO VITACURA", "Vitacura"),
          ("BICENTENARIO DE CERRILLOS", "Cerrillos"), ("PEÑALOLÉN", "Peñalolén"), ("LA HONDONADA", "Cerro Navia"),
          ("GUAY GUAY", "Las Condes"), ("TITANIUM", "Las Condes"), ("PIER DUBOIS", "Independencia"), ("VIOLETA PARRA", "Cerrillos"),
          ("SAN ALBERTO HURTADO", "Lo Prado"), ("MAPOCHO RÍO", "Cerro Navia"), ("DE LA FAMILIA", "Quinta Normal"),
          ("ESCULTURAS", "Providencia"), ("BICENTENARIO DE LA INFANCIA", "Recoleta"), ("JARDÍN JAPONÉS", "Providencia"),
          ("GABRIELA MISTRAL", "Recoleta"), ("VICTOR JARA", "Cerrillos"), ("BUIN ZOO", "Buin"), ("CONCHA Y TORO", "Pirque"),
          ("SANTA RITA", "Buin"), ("MAJADAS DE PIRQUE", "Pirque"), ("MATETIC", "Casablanca"), ("LEONERA", "Colina"),
          ("CENTROS DE ESQUÍ", "Lo Barnechea"), ("ARTEQUIN", "Estación Central"), ("MIM", "La Granja"), ("CEPAL", "Vitacura"),
          ("ANTUMAPU", "La Pintana"), ("TORRES DE SAN BORJA", "Santiago"), ("UNIDAD VECINAL PORTALES", "Estación Central"),
          ("VILLA PRESIDENTE FREI", "Ñuñoa"), ("CATEDRAL", "Santiago"), ("CASA COLORADA", "Santiago"), ("BOLSA DE COMERCIO", "Santiago"),
          ("CONGRESO", "Santiago"), ("COUSIÑO", "Santiago"), ("REAL ADUANA", "Santiago"), ("BIBLIOTECA NACIONAL", "Santiago"),
          ("LO CONTADOR", "Providencia"), ("CALLE VIÑA DEL MAR", "Providencia"), ("PALACIO FALABELLA", "Santiago"),
          ("PALACIO PEREIRA", "Santiago"), ("PALACIO BRUNA", "Providencia"), ("ESTACIÓN DE FERROCARRILES", "Estación Central"),
          ("CERRO SANTA LUCÍA", "Santiago"), ("SKY COSTANERA", "Providencia"), ("CENTRO NACIONAL DE ARTE CONTEMPORÁNEO", "Cerrillos")]
TYPE = [("toprestoranes", "rest"), ("RESTAURANTES", "rest"), ("CAFES", "cafe"), ("BARES", "bar"), ("FUERA DE STGO", "fuera"),
        ("MIRADORES", "mirador"), ("PARQUES", "parque"), ("LA RUTA TOYOTA", "parque"), ("MERCADOS", "mercado"),
        ("BARRIOS", "barrio"), ("PALACIOS", "palacio"), ("CULTURA", "cultura"), ("ICONOS", "icono"), ("ARQUITECTURA", "arq"),
        ("NIÑOS", "ninos"), ("SORPRESAS URBANAS", "tienda"), ("MONUMENTOS NACIONALES", "monumento")]
GENERIC = {"BASÍLICA", "PALACIO", "EDIFICIO", "CLUB", "TEATRO", "POSADA", "VIÑA", "CENTRO CULTURAL", "CASA MATRIZ",
           "EDIFICIO COMERCIAL", "CASA DE LA CULTURA", "PISCINA ESCOLAR", "ASILO DE ANCIANOS", "TEATRO C"}
SMALL = {"de", "del", "la", "las", "los", "y", "en", "el", "e", "a", "al", "con", "por", "para"}
UP = {"CCU", "CEPAL", "UC", "GAM", "MAC", "MIM", "AC", "BBQ", "II", "III", "CCCR", "CV", "DAE", "MNBA", "CEINA", "UDP", "XL"}

def norm(s): return unicodedata.normalize("NFD", s or "").encode("ascii", "ignore").decode().upper()
def tc(s):
    w = re.split(r"(\s+|-|/|\()", s.strip())
    out = []
    for i, x in enumerate(w):
        lx = x.lower()
        if not x.strip() or x in "-/(":
            out.append(x)
        elif x.upper() in UP:
            out.append(x.upper())
        elif lx in SMALL and i:
            out.append(lx)
        else:
            out.append(lx[:1].upper() + lx[1:])
    s = "".join(out)
    return re.sub(r"’(\w)", lambda m: "’" + m.group(1).lower(), s).replace("O’higgins", "O’Higgins")
def from_slug(slug):
    w = slug.split("-")
    out = []
    for x in w:
        if len(" ".join(out + [x])) > 60:
            break
        out.append(x)
    while out and out[-1] in SMALL:
        out.pop()
    return tc(" ".join(out))
def field(info, key):
    m = re.search(key + r"\s*:\s*(.+?)(?=\s+(DIRECCI[OÓ]N|HORARIOS?|INSTAGRAM|WEB|SITIO WEB|DATO DE INTER[EÉ]S|RESERVAS?|TEL[EÉ]FONO|PRECIO|VALOR|ENTRADA)\s*:|$)", info or "", re.I)
    return m.group(1).strip(" .;") if m else ""
MANUAL = {"CEINA": "Santiago", "ESPACIO MATTA": "La Granja", "LA POSADA DEL CORREGIDOR": "Santiago",
          "MUSEO BENJAMIN VICUNA MACKENNA": "Providencia", "MUSEO HISTORICO Y MILITAR": "Santiago", "MUSEO RALLI SANTIAGO": "Vitacura",
          "SALA GASCO": "Santiago", "METRO DE SANTIAGO": "Santiago", "PLAZA DE ARMAS": "Santiago", "TEATRO MUNICIPAL": "Santiago",
          "PERSA BIO BIO": "Santiago", "ANFITEATRO DEL INSTITUTO DE ANATOMIA": "Independencia", "CASA IGNACIO DOMEYKO": "Santiago",
          "CASA DE LAS GARGOLAS": "Santiago", "PALACIO ERRAZURIZ": "Santiago", "PARQUE METROPOLITANO SUR CERRO CHENA": "San Bernardo",
          "IZIPIZI CASA COSTANERA": "Vitacura"}
def comuna(it, addr, nm):
    if norm(nm) in MANUAL:
        return MANUAL[norm(nm)]
    if norm(nm).startswith("PALACIO DE LA MONEDA"):
        return "Santiago"
    a = norm(addr or "")
    best = (-1, "")
    for c in COM + list(OUT_RM.values()):
        for m in re.finditer(r"\b" + norm(c) + r"\b", a):
            if c == "Santiago" and m.start() < best[0]:
                continue
            if m.start() > best[0] or (m.start() == best[0] and len(c) > len(best[1])):
                best = (m.start(), c)
    for k, v in OUT_RM.items():
        i = a.rfind(norm(k))
        if i > best[0]:
            best = (i, v)
    if best[1]:
        # "Santiago" al final suele ser la ciudad: si hay otra comuna antes, gana esa
        if best[1] == "Santiago":
            others = [(a.rfind(norm(c)), c) for c in COM if c != "Santiago" and re.search(r"\b" + norm(c) + r"\b", a)]
            if others:
                return max(others)[1]
        return best[1]
    for k, v in BARRIO:
        if norm(k) in norm(nm):
            return v
    if len(it["communes"]) == 1:
        return it["communes"][0]
    return ""

items, seen = [], set()
for it in SRC:
    cats = it["categories"]
    k = next((t for c, t in TYPE if c in cats), None)
    if not k:
        continue
    name = (it["name"] or "").strip()
    rank = ""
    m = re.search(r"\s*Nº\s*(\d+)\s*$", name)
    if m:
        rank, name = m.group(1), name[:m.start()]
    nm = from_slug(it["slug"]) if name.upper() in GENERIC or len(name) < 3 else tc(name)
    key = norm(nm)
    if key in seen:
        continue
    seen.add(key)
    addr = it["address"] or field(it["info"], "DIRECCI[OÓ]N")
    addr = re.sub(r"\s+", " ", addr).strip()
    addr = re.split(r"\.?\s+(A[ÑN]O DE CONSTRUCCI|CATEGOR[ÍI]A|HORARIOS?\s*:|C[OÓ]MO LLEGAR)", addr, flags=re.I)[0].strip(" .;")
    hours = it["hours"] or field(it["info"], "HORARIOS?")
    c = comuna(it, addr, nm)
    ig = it["instagram"] or ""
    if not ig:
        m = re.search(r"@([A-Za-z0-9_.]+)", field(it["info"], "INSTAGRAM"))
        ig = "https://www.instagram.com/" + m.group(1).lower() if m else ""
    ig = ig.split("?")[0]
    items.append({k2: v for k2, v in {
        "n": nm, "k": k, "c": c, "a": tc(addr)[:140] if addr else "", "h": re.sub(r"\s+", " ", hours or "")[:160].capitalize() if hours else "",
        "w": it["website"] or "", "ig": ig, "r": it["reservation"] or "", "u": it["url"],
        "top": rank or ("1" if "toprestoranes" in cats else ""), "kids": "NIÑOS" in cats and k != "ninos" or None}.items() if v})
# Restaurantes agregados a mano (nota 4,2+ en Google Maps al momento de agregarlos): data/restaurantes.json
_extra = os.path.join(ROOT, "data", "restaurantes.json")
if os.path.exists(_extra):
    for it in json.load(open(_extra, encoding="utf-8"))["items"]:
        key = norm(it["n"])
        if key in seen or any(key.startswith(h) and len(h) > 5 for h in seen):
            continue
        seen.add(key)
        items.append(it)
items.sort(key=lambda x: (x["k"], x.get("c", ""), x["n"]))
json.dump({"fuente": "Santiago Adicto (santiagoadicto.cl) y selección propia de restaurantes bien evaluados en Google Maps", "items": items},
          open(os.path.join(ROOT, "guia.json"), "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
from collections import Counter
print(len(items), Counter(i["k"] for i in items))
print("sin comuna:", [i["n"] for i in items if not i.get("c")])
