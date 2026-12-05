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

## Weekly update
Replace `events.json` with the new week's file. If the site is on GitHub, the weekly scheduled task can do it automatically once it has access to the repository.
