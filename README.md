# Descubre Santiago

## 👉 [Abrir la app: diegokinelopez-create.github.io/Descubre-santiago](https://diegokinelopez-create.github.io/Descubre-santiago/)


Static website: no server or database needed. It installs on phones like an app (own icon, full screen) and works offline.

## Files
- `index.html`: the whole app
- `events.json`: this week's municipal activities (replace it every week)
- `manifest.webmanifest`, `sw.js`, `icons/`: what makes it installable and work offline

## Put it online (free)
**GitHub Pages:** create a public repository, upload all these files (keep the `icons` folder), then go to Settings → Pages → Branch: `main` / root → Save. In a minute it is live at `https://<your-user>.github.io/<repository>/`.

**Netlify:** go to app.netlify.com/drop and drag this whole folder.

It must be served over https (both options do) so it can be installed and work offline.

## Install on the phone
- **iPhone:** open the address in Safari → Share → "Agregar a inicio".
- **Android:** open it in Chrome → menu ⋮ → "Instalar app" or "Agregar a la pantalla principal".

## Actualización automática de la agenda

La agenda se mantiene sola con dos procesos que se complementan:

| Proceso | Cuándo | Qué hace |
|---|---|---|
| GitHub Actions (`.github/workflows/update-agenda.yml` + `scripts/update_agenda.py`) | 07:00, 12:00, 18:00 y 22:00 (hora de Santiago) | Revisa las webs del registro de fuentes, importa eventos publicados como datos estructurados (JSON-LD schema.org/Event, API de The Events Calendar), valida la agenda, une duplicados, archiva lo terminado o cancelado y guarda el estado de cada fuente. Gratis. |
| Tarea diaria de Claude | 18:47 | Lee las páginas municipales y la prensa como lo haría una persona, y agrega los eventos que no vienen en formato estructurado. |
| Revisión manual de Instagram | Cuando se pide | Con el navegador del usuario; Instagram no permite extracción automática. |

**Ejecutar a mano:** pestaña *Actions* → *Actualizar agenda* → *Run workflow*.

### Archivos de datos
- `events.json`: agenda activa que muestra la app.
- `data/sources.json`: registro de fuentes de las 52 comunas (webs municipales y culturales, cuentas de Instagram verificadas o descartadas).
- `data/source-status.json`: último resultado de cada fuente (activa, error, restringida…), reintentos y resumen de cada ejecución.
- `data/events-archive.json`: eventos terminados o cancelados.

### Reglas de calidad
- Solo se importan eventos con fecha explícita; si falta horario o lugar se indica "por confirmar" (`v: partial`).
- Un precio desconocido nunca se marca como gratis.
- Si una actualización dejaría la agenda vacía o con menos del 60 % de los eventos, no se guarda nada.
- Se respeta `robots.txt` de cada sitio y no se usan claves ni servicios pagados.

## Weekly update
Replace `events.json` with the new week's file. If the site is on GitHub, the weekly scheduled task can do it automatically once it has access to the repository.
