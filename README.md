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
- Completen la selecció **Phenomena**, **Filmoteca** i **Zumzeig**.
- Cada sessió porta l’hora de Barcelona i, quan la font el dona, l’enllaç
  oficial. No s’infereixen dates ni horaris que la font no publica.
- La mitjana és sobre **10**, amb el mateix pes per font i només quan la
  pel·lícula és la mateixa. **IMDb** es llegeix del seu dataset oficial per a ús
  individual, personal i no comercial. Si falta la clau TMDb, es busca una
  coincidència exacta i única pel títol, l’any si consta i els àlies oficials.
  **Letterboxd**, **Filmin** i **FilmAffinity** només entren amb dades
  obtingudes amb permís i importades (CSV). Cada títol enllaça a IMDb, FilmAffinity, Filmin i Letterboxd: quan no hi ha
  una fitxa identificada, s’obre una cerca pel títol. FilmAffinity no entra
  automàticament a la mitjana. Si no hi ha cap d’aquestes notes,
  **TMDb** s’etiqueta com a font alternativa. Sense nota, la sessió es manté.
  Una fitxa enllaçada a IMDb no és una nota d’IMDb.

El CSV opcional `data/provider_ratings.csv` (o variable
`CINEMA_PROVIDER_RATINGS_CSV` amb la ruta) té capçaleres
`imdb_id,source,rating,scale`. Exemple de format, amb dades fictícies:

```csv
imdb_id,source,rating,scale
tt1234567,letterboxd,4.0,5
tt1234567,filmin,8.2,10
tt1234567,filmaffinity,8.1,10
```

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
`TMDB_API_KEY`; el CSV amb permís es pot proporcionar com a
`PROVIDER_RATINGS_CSV`.

La web de `web/` consumeix `guide.json` al mateix directori. Pots preparar-la amb
`python scripts/package_web.py --guide data/run/guide.json --output data/run/site`.
Allotja el directori resultant i sincronitza-hi `guide.json` a cada execució diària; fes-ho
en un destí privat si hi inclous notes d’ús personal. El repositori **no**
publica dades personals o amb llicència limitada a GitHub Pages automàticament.
