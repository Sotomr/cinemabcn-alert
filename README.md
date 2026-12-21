# Butaca BCN

**Butaca BCN** és una cartellera personal, en català, dels cinemes de Barcelona
que projecten en versió original. Respon una pregunta senzilla: *què val la pena
veure avui, i on i a quina hora?*

- Mostra **avui i els sis dies següents**, amb les sessions que cada cinema ha
  publicat, ordenades per nota.
- Per a cada pel·lícula: nota (IMDb, amb TMDb com a complement), **durada**,
  versió (VOSE, VOE…), format de projecció i enllaç d’entrades quan el cinema
  els publica.
- Si obres una pel·lícula des d’un dia concret, veus **només els horaris
  d’aquell dia**; «Veure tota la setmana» desplega la resta.
- Es pot cercar un títol a tota la setmana o filtrar per cinema.
- Cada dilluns i dijous envia un **resum per Telegram** amb les millors sessions
  que encara no han començat.

## Tenir l’app al mòbil

L’app és una web privada allotjada a **ChatGPT Sites**. No cal instal·lar res de
l’App Store ni de Google Play: s’afegeix a la pantalla d’inici i s’obre a
pantalla completa, com una app.

**iPhone (Safari)**

1. Obre l’adreça de l’app a **Safari** i inicia la sessió amb el teu compte de
   ChatGPT (només hi té accés el propietari).
2. Toca el botó **Compartir** (el quadrat amb la fletxa cap amunt).
3. Tria **Afegir a la pantalla d’inici** i confirma amb **Afegir**.

**Android (Chrome)**

1. Obre l’adreça de l’app a **Chrome** i inicia la sessió amb el teu compte de
   ChatGPT.
2. Toca el menú **⋮** de dalt a la dreta.
3. Tria **Afegir a la pantalla d’inici** (o **Instal·lar l’aplicació**).

La cartellera s’actualitza sola cada dia. Si després d’un canvi continues veient
la versió antiga, tanca l’app del tot i torna-la a obrir.

> L’adreça de l’app no és en aquest repositori perquè el repositori és públic i
> l’app conté notes d’ús personal. La trobaràs a ChatGPT Sites, al projecte
> *Butaca BCN*.

## Com funciona

```
Webs dels cinemes ──► generador (Python, GitHub Actions) ──► guide.json privat ──► app a ChatGPT Sites
                                   │
                                   └──► resum per Telegram (dilluns i dijous)
```

1. **Recollida.** El generador (`src/main.py`) llegeix la cartellera de cada
   cinema. Només hi surten sessions que el cinema ha publicat: no s’inventen
   dates, horaris ni durades.
2. **Identificació i notes.** Cada títol s’identifica amb el
   [dataset no comercial d’IMDb](https://developer.imdb.com/non-commercial-datasets/)
   (títol, any i títols alternatius oficials) i, si cal, amb TMDb. D’aquí
   surten la nota i la durada.
3. **Publicació privada.** El workflow `private-guide.yml` desa `guide.json` en
   una *release* del repositori **privat** `butaca-bcn-guide`. L’app de ChatGPT
   Sites el llegeix d’allà.
4. **Avís.** El workflow `cinema-alerts.yml` prepara el resum i l’envia per
   Telegram els dilluns i dijous.

### Quan s’actualitza

| Què | Quan (hora de Barcelona) |
|---|---|
| Cartellera de l’app | cada dia a les **8:15** i a les **15:35**, amb reintents a les 9:07 i les 16:17 si l’actualització anterior no ha arribat o li falten Verdi o Balmes |
| Resum de Telegram | **dilluns i dijous a les 8:00**; si l’execució arriba tard, s’envia igualment dins de les 36 hores següents, i mai dues vegades |

## Cinemes

| Cinema | D’on surten els horaris |
|---|---|
| **Verdi** | cartellera oficial, completada amb CarteleraCines |
| **Mooby Balmes** | cartellera oficial, completada amb CarteleraCines |
| **Phenomena** | cartellera oficial |
| **Filmoteca de Catalunya** | agenda oficial |
| **Zumzeig** | cartellera oficial |
| **Cinemes Girona** | cartellera oficial |
| **Espai Texas** | cartellera oficial |

**Verdi** i **Mooby Balmes** són imprescindibles. Si no es poden verificar, l’app
ho avisa de manera visible i el resum de Telegram indica que la cobertura és
parcial, però continua mostrant les sessions dels altres cinemes. Per a cada
cinema, l’app indica fins a quin dia hi ha horaris publicats.

## Notes i durada

- La nota principal és la d’**IMDb**. Quan IMDb i TMDb confirmen la mateixa
  pel·lícula, s’hi afegeix la de TMDb (70% IMDb i 30% TMDb). Una nota només de
  TMDb compta si té almenys 10 vots i queda per sota de les notes que
  confirmen diverses fonts.
- Per evitar confusions entre pel·lícules amb el mateix títol (remakes,
  traduccions), es comproven l’any i els títols alternatius oficials.
- Les sessions dobles i els programes de curts conserven els horaris, però es
  mostren sense nota.
- La **durada** surt d’IMDb; si no hi és, de TMDb o de la cartellera del
  cinema. Si cap font la publica, no es mostra.

IMDb es fa servir per a ús personal i no comercial. No afegeixis dades
privades ni datasets comercials al repositori, i no publiquis les notes en una
web oberta: l’ús privat i una web pública no tenen la mateixa llicència.

Information courtesy of [IMDb](https://www.imdb.com) (https://www.imdb.com). Used with permission.

## Per a desenvolupadors

Amb Python 3.11+:

```sh
python -m pip install -r requirements.txt
python -m pytest -q
node --test web/
```

Reproduir una cartellera desada, sense xarxa i sense enviar res:

```sh
python src/main.py --from-snapshot data/latest_snapshot.json --at 2026-12-08T17:00:00+01:00
```

Consultar les webs reals sense enviar res a Telegram:

```sh
SKIP_TELEGRAM=1 python src/main.py --ratings-data /ruta/privada/imdb --output /tmp/butaca
```

`--ratings-data` apunta a una carpeta amb `title.ratings.tsv.gz`,
`title.basics.tsv.gz` i `title.akas.tsv.gz` d’IMDb (uns 770 MB en total). Sense
aquesta carpeta, la guia es genera igualment però sense notes ni durades
d’IMDb. La sortida és `guide.json` (la cartellera dels set dies) i
`telegram-preview.txt` (el resum).

Per configurar TMDb i Telegram en local pots partir de `.env.example`. A GitHub
Actions els secrets són `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` i
`TMDB_API_KEY`.

### Canviar el codi que fa servir l’app

El workflow `private-guide.yml` executa el generador d’una **revisió fixa**,
indicada a `GENERATOR_REF`. Un canvi a `main` no arriba a l’app fins que
s’actualitza aquest valor. Abans de canviar-lo, comprova que la revisió nova
passa les mateixes comprovacions que el workflow:

```sh
python scripts/snapshot_resilience.py --check-generator src/main.py
python scripts/snapshot_resilience.py --check-guide /tmp/butaca/guide.json
python scripts/publish_private_guide.py --guide /tmp/butaca/guide.json --validate-only
```

La carpeta `web/` conté una versió de la web que es pot allotjar pel teu compte
(`python scripts/package_web.py --guide guide.json --output site`). L’app que es
fa servir al mòbil és la de ChatGPT Sites, que té el seu propi codi.
