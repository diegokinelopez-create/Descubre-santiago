"""Prueba fuentes candidatas: responde?, robots.txt, eventos JSON-LD, API de WordPress (The Events Calendar),
y enlaces que parecen fichas de eventos. Guarda data/probe.json para decidir cómo incorporarlas."""
import json, os, re, sys, urllib.parse
from collections import Counter
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import update_agenda as UA
from candidate_sources import SRC

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PAT = re.compile(r'href="([^"#]+)"', re.I)
EVW = re.compile(r"/(evento|eventos|event|events|e|obra|obras|show|shows|espectaculo|espectaculos|cartelera|funcion|"
                 r"actividad|actividades|agenda|panorama|panoramas|concierto|conciertos|exposicion|exposiciones|"
                 r"pelicula|peliculas|programacion|calendario|tickets?|entradas)(/|-|$)", re.I)
out = []
for url, name, cat, com in SRC:
    r = {"url": url, "name": name, "category": cat, "comuna": com}
    try:
        if not UA.allowed(url):
            r["status"] = "robots"; out.append(r); print("robots", url); continue
        code, final, ctype, page = UA.fetch(url)
        r.update(status="ok", http=code, final=final, bytes=len(page))
        r["title"] = UA.clean((re.search(r"<title[^>]*>(.*?)</title>", page, re.S | re.I) or [None, ""])[1], 100)
        r["jsonld_events"] = len(UA.jsonld_events(page))
        r["wordpress"] = "wp-content" in page
        p = urllib.parse.urlparse(final)
        if r["wordpress"]:
            try:
                _, _, ct, body = UA.fetch(f"{p.scheme}://{p.netloc}/wp-json/tribe/events/v1/events?per_page=5", accept="application/json")
                r["tribe"] = len(json.loads(body).get("events", [])) if "json" in ct else None
            except Exception as ex:
                r["tribe"] = None
        links = set()
        for h in PAT.findall(page):
            u = urllib.parse.urljoin(final, h)
            q = urllib.parse.urlparse(u)
            if q.netloc.replace("www.", "") == p.netloc.replace("www.", "") and EVW.search(q.path) and q.path.rstrip("/") != p.path.rstrip("/"):
                links.add(q.scheme + "://" + q.netloc + q.path)
        r["event_links"] = len(links)
        pref = Counter("/".join(urllib.parse.urlparse(l).path.split("/")[:2]) for l in links)
        r["link_prefixes"] = pref.most_common(4)
        r["sample_links"] = sorted(links)[:4]
        r["spa"] = len(re.sub(r"<script.*?</script>|<style.*?</style>|<[^>]+>", "", page, flags=re.S).split()) < 150
        # probar JSON-LD dentro de 3 fichas
        if links and not r["jsonld_events"]:
            n = 0
            for l in sorted(links)[:3]:
                try:
                    n += len(UA.jsonld_events(UA.fetch(l)[3]))
                except Exception:
                    pass
            r["jsonld_in_detail"] = n
        print("ok ", url, r["jsonld_events"], r.get("tribe"), r["event_links"], r.get("jsonld_in_detail"))
    except Exception as ex:
        r["status"] = "error"; r["error"] = (type(ex).__name__ + ": " + str(ex))[:160]
        print("err", url, r["error"])
    out.append(r)
json.dump({"probe": out}, open(os.path.join(ROOT, "data", "probe.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
