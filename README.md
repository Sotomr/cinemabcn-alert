# Cinema BCN

Cartellera setmanal personal en català. La web mostra **avui i els sis dies següents** i
permet filtrar per dia i cinema. L’avís de Telegram destaca només les sessions
**futures** i s’envia **els dilluns i dijous**. No cal instal·lar una app de
l’App Store: la web es pot afegir a la pantalla d’inici quan està allotjada per
HTTPS.

## Cinemes, verificació i notes

- **Verdi** i **Mooby Balmes** són imprescindibles. Si no es poden verificar,
  la web els marca explícitament i l’avís no presenta el rànquing com a complet.
- Verdi i Balmes consulten la [interfície pública de CarteleraCines.es](https://www.carteleracines.es/mcp_server.php) amb els identificadors exactes de cada sala. La font pot publicar només una part de la setmana.
- Completen la selecció **Phenomena**, **Filmoteca**, **Zumzeig** i **Cinemes Girona**.
- Cada sessió porta l’hora de Barcelona. S’hi afegeixen la versió, el format i
  l’enllaç d’entrades quan la font els publica. La guia indica fins a quin dia
  s’han confirmat horaris per a cada cinema.
- La web editorial i Telegram ordenen per nota d’IMDb. Els workflows que
  executen el generador amb `--ratings-data` reben també la nota de TMDb si
  té almenys 10 vots. Si totes dues fonts confirmen la mateixa identitat,
  la guia inclou la nota combinada (70% IMDb i 30% TMDb).
- IMDb es llegeix del seu dataset oficial per a ús personal i no comercial.
  Es comproven el títol, l’any si consta i els àlies oficials. Els programes
  amb diverses obres conserven els horaris i es mostren sense nota.

No afegeixis les teves dades privades o datasets comercials al repositori.
La publicació de notes en una web accessible per tercers requereix els permisos
de les fonts; l’avís privat i una web pública no tenen la mateixa llicència.

## Provar-ho

Amb Python 3.11+:

```sh
python -m pip install -r requirements.txt
python -m pytest -q
python src/main.py --from-snapshot data/latest_snapshot.json --at 2026-12-08T17:00:00+01:00
```

L’última ordre és una **reproducció històrica**, no accedeix a les webs ni envia
res a Telegram. Per provar la consulta real sense notificacions:

```sh
SKIP_TELEGRAM=1 python src/main.py
```

El directori `data/run/` conté `guide.json` (els set dies següents amb les sessions que les fonts
hagin publicat) i `telegram-preview.txt` (la selecció futura).
Per configurar TMDb i Telegram pots partir de `.env.example`. L’execució
programada descarrega `title.ratings.tsv.gz`, `title.basics.tsv.gz` i
`title.akas.tsv.gz` del [dataset no comercial d’IMDb](https://developer.imdb.com/non-commercial-datasets/).
Si falta un fitxer, continua amb les identificacions i fonts disponibles.
Els fitxers ocupen aproximadament 770 MB en total, no es pugen com a artefactes
i no s’han de publicar. Per verificar la generació sense xarxa, afegeix
`--ratings-data /ruta/privada` a l’ordre amb `--from-snapshot`.

Information courtesy of [IMDb](https://www.imdb.com) (https://www.imdb.com). Used with permission.

## Execució i desplegament

GitHub Actions està configurat per generar les dades **cada dia a les 8:00
(hora de Barcelona)**. Només s’intenta enviar a Telegram el dilluns i el
dijous programats. Una execució manual és una previsualització si no es marca
`send`. Un PR sempre fa una prova local sense secrets ni enviaments. Els
secrets existents són `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` i
`TMDB_API_KEY`.

La web de `web/` consumeix `guide.json` al mateix directori. Pots preparar-la amb
`python scripts/package_web.py --guide data/run/guide.json --output data/run/site`.
Allotja el directori resultant i sincronitza-hi `guide.json` a cada execució diària; fes-ho
en un destí privat si hi inclous notes d’ús personal. El repositori **no**
publica dades personals o amb llicència limitada a GitHub Pages automàticament.
