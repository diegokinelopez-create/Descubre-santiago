"""Pistas municipales: revisa las páginas de noticias, agenda y cultura de las 52 municipalidades
(y sus corporaciones), detecta publicaciones que anuncian actividades y las deja en data/muni-leads.json
para que la revisión diaria de Claude las lea y cree eventos verificados en events.json.

No crea eventos por su cuenta: una noticia rara vez trae fecha, hora y lugar en un formato fiable, y una
fecha mal leída es peor que ninguna. Este paso solo encuentra, filtra y prioriza.

También:
- descubre cada mes las agendas mensuales (Providencia, El Monte) sin dejar fijas las URL de diciembre;
- registra el estado de cada fuente (data/muni-probe.json);
- arma la auditoría por comuna (data/audit-comunas.json).

Uso: python scripts/muni_leads.py [--offline]   (--offline: solo rehace la auditoría)
"""
import json, os, re, sys, urllib.parse
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import update_agenda as UA

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LEADS = os.path.join(ROOT, "data", "muni-leads.json")
PROBE = os.path.join(ROOT, "data", "muni-probe.json")
AUDIT = os.path.join(ROOT, "data", "audit-comunas.json")

MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre",
         "octubre", "noviembre", "diciembre"]
MAX_AGE_DAYS = 45          # publicaciones más antiguas no se consideran
KEEP_DAYS = 60             # pistas sin novedades se olvidan después de esto

# Agendas mensuales: la URL cambia cada mes. {y}=año, {mes}=diciembre, {Mes}=Diciembre
MONTHLY = {
    "Providencia": ["https://www.providencia.cl/provi/{y}-actividades-de-{mes}"],
    "El Monte": ["https://www.munielmonte.cl/Noticias{Mes}{y}_1.html"],
}

ACT = re.compile(
    r"feria|festival|fest\b|concierto|m[uú]sica|show|teatro|obra|danza|ballet|circo|t[ií]teres|cine|pel[ií]cula|"
    r"exposici|muestra|taller|clase abierta|curso gratuito|inscripci|corrida|cicletada|trekking|caminata|yoga|"
    r"zumba|pilates|baile|cueca|deport|torneo|campeonato|cuentacuento|lectura|libro|vendimia|fiesta|aniversario|"
    r"celebra|navidad|navide|pesebre|villancico|caravana|encendido|[aá]rbol|panorama|actividad|carnaval|verano|"
    r"piscina|colonia|vacaciones|tour|recorrido|patrimoni|visita guiada|mascota|adulto mayor|infantil|"
    r"ni[nñ]os|familia|cultural|tocata|orquesta|coro|stand.?up|comedia|gastron|emprend|artesan|parque|plaza",
    re.I)
NOT_ACT = re.compile(
    r"concejo municipal|sesi[oó]n del concejo|licitaci|cuenta p[uú]blica|sumario|decreto|ordenanza|"
    r"permiso de circulaci|patente|pago de|subsidio|postulaci[oó]n.{0,20}(vivienda|beca)|vacunaci|operativo "
    r"(de salud|m[eé]dico|oftalmol)|cesfam|consultorio|corte de (agua|luz)|desvío|desvio|tr[aá]nsito|"
    r"seguridad p[uú]blica|detenid|carabineros|incendio|emergencia|alerta|obituario|condolencia|"
    r"elecci[oó]n|candidat|plebiscito|reuni[oó]n con|firma convenio|convenio con|transparencia|"
    r"recolecci[oó]n de basura|retiro de (voluminosos|escombros)|pavimentaci|obras viales", re.I)
DATE_RX = re.compile(r"\b(\d{1,2})(?:(?:\s*(?:y|al|-|–|,)\s*|\s+)\d{1,2})*\s+de\s+(" + "|".join(MESES) + r")\b", re.I)
NUM_RX = re.compile(r"\b(\d{1,2})[/.-](\d{1,2})(?:[/.-](\d{2,4}))?\b")


def now_local():
    return UA.now_local()


def detect_dates(text, today):
    """Fechas mencionadas en el texto (no la fecha de publicación). Solo días con mes explícito."""
    out = set()
    t = UA.ntext(text)
    for m in DATE_RX.finditer(t):
        mes = MESES.index(m.group(2).lower()) + 1
        days = [int(x) for x in re.findall(r"\d{1,2}", m.group(0))]
        for d in days:
            for y in (today.year, today.year + 1):
                try:
                    dt = date(y, mes, d)
                except ValueError:
                    continue
                if today - timedelta(days=31) <= dt <= today + timedelta(days=200):
                    out.add(dt); break
    for m in NUM_RX.finditer(text or ""):
        d, mo, y = int(m.group(1)), int(m.group(2)), m.group(3)
        if not (1 <= mo <= 12):
            continue
        yy = int(y) + (2000 if y and len(y) == 2 else 0) if y else today.year
        try:
            dt = date(yy, mo, d)
        except ValueError:
            continue
        if today - timedelta(days=31) <= dt <= today + timedelta(days=180):
            out.add(dt)
    return sorted(out)


def strip(html):
    return UA.clean(re.sub(r"<[^>]+>", " ", html or ""), 400)


_wp_cache = {}


def wp_posts(final, page):
    """Últimas publicaciones por la API pública de WordPress (si el sitio la expone)."""
    p = urllib.parse.urlparse(final)
    base = f"{p.scheme}://{p.netloc}"
    q = "per_page=20&_fields=date,link,title,excerpt"
    m = re.search(r"/category/([^/]+)/?$", p.path) or re.search(r"[?&]cat=(\d+)", final)
    if m and not m.group(1).isdigit():
        try:
            cats = json.loads(UA.fetch(f"{base}/wp-json/wp/v2/categories?slug={m.group(1)}&_fields=id",
                                       accept="application/json")[3])
            if cats:
                q += f"&categories={cats[0]['id']}"
        except Exception:
            pass
    elif m:
        q += f"&categories={m.group(1)}"
    key = base + "?" + q
    if key in _wp_cache:
        return _wp_cache[key]
    items = None
    try:
        _, _, ct, body = UA.fetch(f"{base}/wp-json/wp/v2/posts?{q}", accept="application/json")
        data = json.loads(body)
        if isinstance(data, list):
            items = [{"title": strip(x.get("title", {}).get("rendered")), "link": x.get("link"),
                      "pub": (x.get("date") or "")[:10], "excerpt": strip(x.get("excerpt", {}).get("rendered"))}
                     for x in data if x.get("link")]
    except Exception:
        items = None
    _wp_cache[key] = items
    return items


def rss_items(final):
    p = urllib.parse.urlparse(final)
    for u in (final.rstrip("/") + "/feed/", f"{p.scheme}://{p.netloc}/feed/"):
        try:
            _, _, ct, body = UA.fetch(u, accept="application/rss+xml,application/xml,text/xml")
        except Exception:
            continue
        if "<item" not in body:
            continue
        out = []
        for it in re.findall(r"<item>(.*?)</item>", body, re.S)[:25]:
            g = lambda tag: (re.search(rf"<{tag}[^>]*>(.*?)</{tag}>", it, re.S) or [None, ""])[1]
            title = strip(re.sub(r"<!\[CDATA\[|\]\]>", "", g("title")))
            link = strip(g("link"))
            pub = g("pubDate")
            try:
                pub = datetime.strptime(pub.strip()[:25], "%a, %d %b %Y %H:%M:%S").date().isoformat()
            except Exception:
                pub = ""
            desc = strip(re.sub(r"<!\[CDATA\[|\]\]>", "", g("description")))
            if link:
                out.append({"title": title, "link": link, "pub": pub, "excerpt": desc})
        if out:
            return out
    return None


def html_items(final, page):
    """Enlaces de la misma web con texto descriptivo (titulares de noticias, tarjetas de agenda)."""
    p = urllib.parse.urlparse(final)
    host = p.netloc.replace("www.", "")
    out, seen = [], set()
    for h, txt in re.findall(r'<a[^>]+href="([^"#]+)"[^>]*>(.*?)</a>', page, re.S | re.I):
        u = urllib.parse.urljoin(final, h)
        q = urllib.parse.urlparse(u)
        if q.netloc.replace("www.", "") != host or u.rstrip("/") == final.rstrip("/"):
            continue
        t = strip(txt)
        if len(t) < 18 or len(t) > 220 or u in seen:
            continue
        if re.search(r"/(tag|author|page|wp-admin|wp-login|feed)/|\.(jpg|png|pdf|docx?)$", q.path, re.I):
            continue
        seen.add(u)
        out.append({"title": t, "link": u.split("#")[0], "pub": "", "excerpt": ""})
    return out[:80]


def monthly_urls(comuna, today):
    out = []
    for tpl in MONTHLY.get(comuna, []):
        for d in (today, (today.replace(day=1) + timedelta(days=32))):
            mes = MESES[d.month - 1]
            out.append(tpl.format(y=d.year, mes=mes, Mes=mes.capitalize()))
    return out


def scan(src, today):
    res = {"source_id": src["source_id"], "comuna": src["comuna"], "url": src["url"], "items": [], "method": None}
    urls = [src["url"]]
    if src.get("monthly"):
        urls = monthly_urls(src["comuna"], today) + urls
    page = final = None
    for u in urls:
        try:
            code, final, ctype, page = UA.fetch(u)
            res.update(http=code, final=final)
            break
        except PermissionError as ex:
            res.update(status="robots", error=str(ex)); continue
        except Exception as ex:
            code = getattr(ex, "code", None)
            res.update(status="unavailable" if code in (404, 410) else "error",
                       error=(type(ex).__name__ + ": " + str(ex))[:140]); continue
    if page is None:
        return res
    res.pop("error", None)
    res["status"] = "ok"
    res["title"] = UA.clean((re.search(r"<title[^>]*>(.*?)</title>", page, re.S | re.I) or [None, ""])[1], 100)
    items = None
    if "wp-content" in page or "wp-json" in page:
        items = wp_posts(final, page)
        if items:
            res["method"] = "wp_api"
        else:
            items = rss_items(final)
            if items:
                res["method"] = "rss"
    if not items:
        items = html_items(final, page)
        res["method"] = "html"
        text_words = len(re.sub(r"<script.*?</script>|<style.*?</style>|<[^>]+>", " ", page, flags=re.S).split())
        if text_words < 150:
            res["spa"] = True          # la página se arma con JavaScript: necesita navegador
    # páginas de agenda que listan actividades en el mismo texto (sin enlaces individuales)
    if src.get("monthly") or re.search(r"agenda|actividades|cartelera|eventos|panorama|talleres", final, re.I):
        body = UA.clean(re.sub(r"<script.*?</script>|<style.*?</style>|<[^>]+>", " ", page, flags=re.S), 200000)
        ds = [d for d in detect_dates(body, today) if d >= today]
        if ds:
            items.insert(0, {"title": f"Página de agenda: {res['title'] or final}", "link": final, "pub": "",
                             "excerpt": f"Menciona {len(ds)} fechas próximas", "page": True})
    res["items"] = items
    return res


def is_lead(it, today):
    txt = f"{it['title']} {it.get('excerpt','')}"
    if it.get("page"):
        return True
    if NOT_ACT.search(txt) or not ACT.search(txt):
        return False
    if it.get("pub"):
        try:
            if date.fromisoformat(it["pub"]) < today - timedelta(days=MAX_AGE_DAYS):
                return False
        except ValueError:
            pass
    return True


def run(offline=False):
    now = now_local()
    today = now.date()
    reg = UA.load(UA.SOURCES, {"sources": []})
    events = UA.load(UA.EVENTS, {"eventos": []}).get("eventos", [])
    known_urls = set()
    for e in events:
        for u in [e.get("u")] + (e.get("u2") or []):
            if u:
                known_urls.add(u.rstrip("/"))
    L = UA.load(LEADS, {"leads": {}})
    P = UA.load(PROBE, {"sources": {}})
    srcs = [s for s in reg["sources"] if s.get("type") == "web" and s.get("enabled")
            and s.get("province") != "Región Metropolitana"]
    if not offline:
        with ThreadPoolExecutor(max_workers=8) as ex:
            results = list(ex.map(lambda s: scan(s, today), srcs))
        stamp = now.isoformat(timespec="minutes")
        for r in results:
            leads = [it for it in r["items"] if is_lead(it, today)]
            P["sources"][r["source_id"]] = {
                "comuna": r["comuna"], "url": r["url"], "final": r.get("final"), "status": r.get("status"),
                "http": r.get("http"), "title": r.get("title"), "method": r.get("method"), "spa": r.get("spa", False),
                "items": len(r["items"]), "leads": len(leads), "error": r.get("error"), "checked": stamp}
            for it in leads:
                link = it["link"].rstrip("/")
                ds = detect_dates(f"{it['title']} {it.get('excerpt','')}", today)
                old = L["leads"].get(link)
                if old:
                    old["last_seen"] = today.isoformat()
                    if it.get("excerpt"):
                        old["excerpt"] = it["excerpt"][:300]
                    continue
                L["leads"][link] = {
                    "comuna": r["comuna"], "source_id": r["source_id"], "title": it["title"][:200],
                    "link": it["link"], "pub": it.get("pub") or None, "excerpt": (it.get("excerpt") or "")[:300],
                    "dates": [d.isoformat() for d in ds], "first_seen": today.isoformat(),
                    "last_seen": today.isoformat(), "status": "new"}
        P["last_run"] = stamp
    # estado de cada pista
    for link, ld in list(L["leads"].items()):
        if link in known_urls and ld["status"] == "new":
            ld["status"] = "added"
        ds = [date.fromisoformat(d) for d in ld.get("dates") or []]
        if ds and max(ds) < today and ld["status"] == "new":
            ld["status"] = "past"
        if date.fromisoformat(ld["last_seen"]) < today - timedelta(days=KEEP_DAYS):
            del L["leads"][link]
    pend = [l for l in L["leads"].values() if l["status"] == "new"]
    # prioridad: con fecha próxima primero (hoy, mañana, finde, 7 y 30 días), luego sin fecha
    def prio(l):
        ds = [date.fromisoformat(d) for d in l.get("dates") or [] if date.fromisoformat(d) >= today]
        return (0, (min(ds) - today).days) if ds else (1, 0)
    L["pendientes_por_revisar"] = [l["link"] for l in sorted(pend, key=prio)]
    L["actualizado"] = now.isoformat(timespec="minutes")
    L["nota"] = ("Pistas detectadas automáticamente en webs municipales. status: new (por revisar), "
                 "added (ya está en la agenda), discarded (no es panorama), past (ya ocurrió). "
                 "La revisión diaria de Claude abre cada pista nueva, confirma fecha, hora, lugar y precio, "
                 "y solo entonces crea el evento.")
    UA.save(LEADS, L)
    UA.save(PROBE, P)
    audit(reg, events, L, P, today)
    print(f"Fuentes municipales: {len(srcs)} · pistas nuevas por revisar: {len(pend)}")


def audit(reg, events, L, P, today):
    status = UA.load(UA.STATUS, {"sources": {}})["sources"]
    comunas = [c for cs in reg.get("provinces", {}).values() for c in cs]
    out = {}
    for c in comunas:
        ss = [s for s in reg["sources"] if s.get("comuna") == c]
        web = [s for s in ss if s.get("type") == "web"]
        ig = [s for s in ss if s.get("type") == "instagram"]
        act, err, restricted = 0, [], []
        for s in web:
            pr = P["sources"].get(s["source_id"]) or {}
            st = status.get(s["source_id"]) or {}
            ok = pr.get("status") == "ok" or st.get("status") == "active"
            act += ok
            if not ok and (pr.get("error") or st.get("last_error")):
                err.append({"url": s["url"], "error": pr.get("error") or st.get("last_error")})
            if pr.get("status") == "robots" or pr.get("spa"):
                restricted.append(s["url"])
        restricted += [s["url"] for s in ig]
        evs = [e for e in events if e.get("c") == c and UA.pdate(e.get("d2") or e.get("d")) >= today]
        muni = [e for e in evs if e.get("or") == "muni"]
        checks = [x for x in [s.get("last_checked") for s in ig] + [
            (status.get(s["source_id"]) or {}).get("last_check", "")[:10] for s in web] if x]
        out[c] = {
            "fuentes_identificadas": len(ss), "web": len(web), "instagram": len(ig),
            "fuentes_verificadas": sum(1 for s in ss if s.get("official_status") == "verified"),
            "fuentes_web_activas": act,
            "ultima_revision": max(checks) if checks else None,
            "actividades_futuras": len(evs), "actividades_municipales": len(muni),
            "actividades_gratuitas": sum(1 for e in evs if e.get("g") is True),
            "pistas_por_verificar": sum(1 for l in L["leads"].values() if l["comuna"] == c and l["status"] == "new"),
            "errores_extraccion": err[:6],
            "fuentes_restringidas": restricted[:8],
            "fuentes_alternativas": [s["url"] for s in web if s.get("category") != "municipalidad"][:6],
            "cubierta": bool(act) and (len(evs) > 0),
        }
    UA.save(AUDIT, {"generado": today.isoformat(), "comunas": out,
                    "resumen": {"comunas": len(out), "con_actividades": sum(1 for v in out.values() if v["actividades_futuras"]),
                                "con_fuente_web_activa": sum(1 for v in out.values() if v["fuentes_web_activas"]),
                                "sin_actividades": [c for c, v in out.items() if not v["actividades_futuras"]]}})




def page_text(html):
    m = re.search(r"<(article|main)\b.*?</\1>", html, re.S | re.I)
    h = m.group(0) if m and len(m.group(0)) > 800 else html
    h = re.sub(r"<(script|style|nav|header|footer|noscript|svg)\b.*?</\1>", " ", h, flags=re.S | re.I)
    imgs = re.findall(r'<img[^>]+(?:alt)="([^"]{8,})"', h, re.I)
    h = re.sub(r"<(br|p|div|li|h\d|tr)\b", "\n<", h, flags=re.I)
    t = re.sub(r"<[^>]+>", " ", h)
    import html as H
    t = H.unescape(t)
    t = "\n".join(re.sub(r"[ \t]+", " ", l).strip() for l in t.splitlines())
    t = re.sub(r"\n{3,}", "\n\n", t)
    return t.strip()[:9000] + ("\n[imágenes: " + " | ".join(imgs[:8]) + "]" if imgs else "")


def dump(outdir, extra=None):
    """Guarda el texto de cada pista nueva y de cada página de agenda (para la revisión con Claude)."""
    os.makedirs(outdir, exist_ok=True)
    L = UA.load(LEADS, {"leads": {}})
    reg = UA.load(UA.SOURCES, {"sources": []})
    todo = [(l["comuna"], l["link"], l["title"]) for l in L["leads"].values() if l["status"] == "new"]
    todo += [(s["comuna"], s["url"], s["name"]) for s in reg["sources"] if s.get("type") == "web" and s.get("enabled")
             and s.get("province") != "Región Metropolitana"]
    for x in extra or []:
        todo.append(x)

    def one(i_x):
        i, (com, url, title) = i_x
        try:
            code, final, ct, page = UA.fetch(url)
            body = page_text(page)
        except Exception as ex:
            body = "ERROR " + (type(ex).__name__ + ": " + str(ex))[:200]
        with open(os.path.join(outdir, f"{i:04d}.txt"), "w", encoding="utf-8") as f:
            f.write(f"COMUNA: {com}\nURL: {url}\nTITULO: {title}\n\n{body}\n")
    with ThreadPoolExecutor(max_workers=8) as ex:
        list(ex.map(one, enumerate(todo)))
    print(f"{len(todo)} páginas guardadas en {outdir}")


if __name__ == "__main__":
    if "--dump" in sys.argv:
        dump(sys.argv[sys.argv.index("--dump") + 1])
    else:
        run(offline="--offline" in sys.argv)
