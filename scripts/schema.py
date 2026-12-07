"""Esquema de cada actividad de events.json (versión 2).

Las claves cortas de siempre se mantienen para que la app no se rompa.
Los campos nuevos se agregan al lado y solo se llenan con datos que existen:
nunca se infieren precio, edad, accesibilidad ni inscripción.

Claves de siempre
  t título · c comuna · d/d2 fecha inicio/término · h horario · l lugar y dirección
  k categoría · tp tipo · o organizador · u URL de la fuente · u2 otras URLs
  g gratis (true solo si gr == "gratis") · n nota para el público
  v verificación del contenido (verified/partial) · chk fecha de esa verificación
  st "cancelado" · src fuentes del registro · or muni/show/pub (lo usa la app)

Claves nuevas
  gr  precio: "gratis" | "pagado" | "desconocido"
  pr  precio en texto, tal como lo publica la fuente (opcional)
  cl  clasificación: "municipal" | "privada" | "comunitaria" | "publica"
  lu  nombre del lugar · di dirección (separados de l cuando se puede)
  la/lo coordenadas · gp precisión ("exacto" o "aprox")
  ext fecha en que la actividad entró a la agenda
  est estado: "programada" | "cancelada" | "cambiada" | "finalizada"
  vu  fecha de la última revisión del enlace · ve resultado ("ok", "404", "error", ...)
  ins inscripción · ed edad · ac accesibilidad · es interior/aire libre
      (solo si la fuente lo dice; hoy vacíos)
"""
import re
from urllib.parse import urlparse

FREE_RE = re.compile(r"\b(gratis|gratuit[oa]s?|liberad[oa]|entrada libre|sin costo|free)\b", re.I)
UNKNOWN_RE = re.compile(r"no indica (costo|precio|valor)|precio por confirmar|costo por confirmar|sin informaci[oó]n de precio", re.I)
PAID_RE = re.compile(r"\$\s?\d|entradas? pagadas?|\b(passline|puntoticket|ticketplus|ticketmaster|eventrid|joinnus|"
                     r"ticketpro|welcu)\b", re.I)
STREET_RE =re.compile(r"\b(av|avda|avenida|calle|pasaje|psje|camino|ruta|pje)\b\.?|\d", re.I)

PUBLIC_HOSTS = re.compile(r"(\.gob\.cl|\.gov\.cl|uchile\.cl|usach\.cl|museodelamemoria\.cl|mnhn\.gob\.cl|"
                          r"bibliotecanacional|cclm\.cl|gam\.cl|parquemet|mavi\.cl|mnba\.gob\.cl|ccplm|"
                          r"teatromunicipal|municipal\.cl|cultura\.gob\.cl|patrimonio\.gob\.cl)$", re.I)
PUBLIC_ORG = re.compile(r"\b(museo nacional|museo hist[oó]rico nacional|biblioteca nacional|centro cultural la moneda|"
                        r"\bgam\b|gabriela mistral|parque metropolitano|parquemet|teatro nacional chileno|"
                        r"universidad de chile|usach|universidad de santiago|ministerio|gobierno regional|"
                        r"servicio nacional del patrimonio|museo de la memoria|teatro municipal de santiago|"
                        r"municipal de santiago|biblioteca de santiago|matucana 100)\b", re.I)


def price_state(e):
    """gr a partir de lo que ya hay. g=True viene de una fuente que dijo gratis."""
    if e.get("gr") in ("gratis", "pagado", "desconocido"):
        return e["gr"]
    if e.get("g") is True:
        return "gratis"
    if e.get("pr") and re.search(r"\$\s?\d", e["pr"]):
        return "pagado"
    if PAID_RE.search(e.get("n") or ""):          # la nota ya cita precio, entradas pagadas o ticketera
        return "pagado"
    # g False o None sin precio publicado: no sabemos
    return "desconocido"


def classification(e, src_cat=""):
    if e.get("cl"):
        return e["cl"]
    o = e.get("or")
    if o == "muni" or re.match(r"(ilustre )?municipalidad de ", e.get("o") or "", re.I):
        return "municipal"
    if src_cat == "comunidad":
        return "comunitaria"
    host = (urlparse(e.get("u") or "").hostname or "").removeprefix("www.")
    if PUBLIC_HOSTS.search(host) or PUBLIC_ORG.search(f"{e.get('o', '')} {e.get('l', '')}"):
        return "publica"
    if o == "show" or re.search(r"\b(productora|entertainment|events|spa|ltda|s\.a\.)\b|smart fit", e.get("o") or "", re.I):
        return "privada"  # organizador privado según la propia fuente
    return None  # sin datos suficientes: queda sin clasificar


def split_place(l):
    """'Teatro Oriente, Av. Pedro de Valdivia 099' -> ('Teatro Oriente', 'Av. Pedro de Valdivia 099')."""
    l = (l or "").strip()
    if not l or "confirmar" in l.lower():
        return None, None
    head, sep, rest = l.partition(",")
    if sep and STREET_RE.search(rest) and not STREET_RE.search(head):
        rest = re.sub(r"(\s*,?\s*(Chile|Región Metropolitana)\.?\s*)+$", "", rest.strip(" ,"), flags=re.I)
        return head.strip(), rest.strip(" ,.") or None
    if STREET_RE.search(head) and not sep:
        return None, l
    return (head.strip() if sep else l), None


def state(e):
    if e.get("st") == "cancelado":
        return "cancelada"
    return e.get("est") if e.get("est") in ("cambiada", "finalizada") else "programada"


def enrich(e, geo=None, src_cat="", today=None, first_seen=None):
    """Agrega los campos nuevos sin tocar las claves de siempre (salvo g, que queda coherente con gr)."""
    e["gr"] = price_state(e)
    e["g"] = e["gr"] == "gratis"
    cl = classification(e, src_cat)
    if cl:
        e["cl"] = cl
    lu, di = split_place(e.get("l"))
    if lu:
        e["lu"] = lu
    if di:
        e["di"] = di
    if geo is not None and "la" not in e:
        p = geo.get(f"L|{e.get('l', '')}|{e.get('c', '')}")
        if p and len(p) >= 2:
            e["la"], e["lo"] = p[0], p[1]
            if len(p) > 2:
                e["gp"] = p[2]
    if "ext" not in e:
        if first_seen:
            e["ext"] = first_seen
        elif today:
            e["ext"] = today
    e["est"] = state(e)
    return e
