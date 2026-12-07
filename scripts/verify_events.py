#!/usr/bin/env python3
"""Revisión diaria de las actividades de events.json.

1. Enlaces: abre la URL de cada actividad que ocurre en los próximos 7 días y guarda
   la fecha (vu) y el resultado (ve: ok, 404, 410, error, robots). No oculta nada:
   la app avisa cuando el enlace no responde.
2. Cancelaciones: si la página dice cancelado/suspendido/postergado cerca del título,
   lo anota como alerta para revisión humana; no cancela solo.
3. Precio: para fichas con precio "desconocido", busca en su página, cerca del título,
   un valor en pesos o "gratis/entrada liberada". Solo cambia el precio si lo encuentra.

Respeta robots.txt (usa el fetch del robot de agenda), una petición por sitio a la vez,
y nunca entra a Instagram. Corre una vez al día salvo --force. --all revisa enlaces
de todas las actividades, no solo de los próximos 7 días.
"""
import argparse
import html
import json
import os
import re
import sys
import time
import unicodedata
import urllib.error
from datetime import timedelta
from urllib.parse import urlparse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import update_agenda as U  # noqa: E402

REPORT = os.path.join(U.ROOT, "data", "verify.json")
SKIP_HOSTS = ("instagram.com", "facebook.com", "tiktok.com", "x.com", "twitter.com")
PRICE_RE = re.compile(r"\$\s?[1-9]\d{0,2}(?:\.\d{3})+|\$\s?[1-9]\d{3,}")
FREE_RE = re.compile(r"\b(gratis|gratuit[oa]|entrada liberada|acceso liberado|entrada libre|sin costo)\b", re.I)
CANCEL_RE = re.compile(r"\b(cancelad[oa]|suspendid[oa]|postergad[oa]|reprogramad[oa])\b", re.I)


def page_text(body):
    body = re.sub(r"(?is)<(script|style|noscript)\b.*?</\1>", " ", body)
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"(?s)<[^>]+>", " ", body)))


def fold(s):
    """Minúsculas y sin tildes, conservando el largo (para ubicar el título en el texto original)."""
    out = []
    for ch in s:
        b = unicodedata.normalize("NFKD", ch)[:1].lower()
        out.append(b if len(b) == 1 and b.isalnum() else " ")
    return "".join(out)


def near_title(text, title, width=300):
    """Texto que sigue a la primera aparición del título (o de sus primeras palabras)."""
    nt = fold(text)
    words = U.ntext(title).split()
    for n in (len(words), 4, 3):
        probe = " ".join(words[:n])
        if len(probe) >= 8:
            i = re.search(r"\s+".join(map(re.escape, probe.split())), nt)
            if i:
                return text[i.start(): i.start() + width]
    return ""


def main(force=False, all_links=False):
    now = U.now_local()
    today = now.date()
    rep = U.load(REPORT, {})
    if not force and rep.get("fecha") == today.isoformat():
        print("Ya se revisó hoy.")
        return 0
    D = U.load(U.EVENTS, None)
    if not D or not isinstance(D.get("eventos"), list):
        print("events.json no se pudo leer; no se modifica nada.")
        return 1
    ev = D["eventos"]
    soon = today + timedelta(days=7)
    per_url = {}
    for e in ev:
        per_url[e.get("u")] = per_url.get(e.get("u"), 0) + 1
    cache, alerts, stats = {}, [], {"enlaces": 0, "ok": 0, "caidos": 0, "precios": 0, "omitidos": 0}
    last_host = {}

    def get(url):
        if url in cache:
            return cache[url]
        host = urlparse(url).hostname or ""
        wait = 2.0 - (time.time() - last_host.get(host, 0))
        if wait > 0:
            time.sleep(wait)
        last_host[host] = time.time()
        try:
            st, final, ctype, body = U.fetch(url)
            res = ("ok", page_text(body) if "html" in ctype else "")
        except PermissionError:
            res = ("robots", "")
        except urllib.error.HTTPError as ex:
            res = (str(ex.code), "")
        except Exception:
            res = ("error", "")
        cache[url] = res
        return res

    for e in ev:
        url = e.get("u") or ""
        host = (urlparse(url).hostname or "").removeprefix("www.")
        if not url.startswith("http") or any(host.endswith(h) for h in SKIP_HOSTS):
            stats["omitidos"] += 1
            continue
        start, end = U.pdate(e.get("d")), U.pdate(e.get("d2") or e.get("d"))
        upcoming = start <= soon and end >= today
        need_price = e.get("gr", "desconocido") == "desconocido"
        if not (upcoming or all_links or need_price):
            continue
        status, text = get(url)
        if upcoming or all_links:
            stats["enlaces"] += 1
            e["vu"], e["ve"] = today.isoformat(), status
            if status == "ok":
                stats["ok"] += 1
            elif status in ("404", "410"):
                stats["caidos"] += 1
                alerts.append({"id": e["id"], "t": e["t"], "u": url, "problema": f"enlace {status}"})
        if not text:
            continue
        chunk = near_title(text, e.get("t", ""))
        if not chunk:
            continue
        if upcoming and CANCEL_RE.search(chunk):
            alerts.append({"id": e["id"], "t": e["t"], "u": url, "problema": "la página dice cancelado/suspendido cerca del título",
                           "texto": CANCEL_RE.search(chunk).group(0)})
        # precio solo en páginas propias de la actividad: en una cartelera con varias
        # actividades el precio cercano puede ser de otra
        if need_price and per_url[url] == 1:
            m, f = PRICE_RE.search(chunk), FREE_RE.search(chunk)
            if m and (not f or m.start() < f.start()):
                e["gr"], e["g"], e["pr"] = "pagado", False, m.group(0).replace(" ", "")
                stats["precios"] += 1
            elif f and not m:
                e["gr"], e["g"] = "gratis", True
                e.pop("pr", None)
                stats["precios"] += 1

    rep = {"fecha": today.isoformat(), "hora": now.strftime("%H:%M"), "resumen": stats, "alertas": alerts[:200]}
    print(json.dumps(rep, ensure_ascii=False, indent=1))
    U.save(REPORT, rep)
    U.save(U.EVENTS, D)
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--all", action="store_true", help="revisar enlaces de todas las actividades")
    a = ap.parse_args()
    sys.exit(main(a.force, a.all))
