# -*- coding: utf-8 -*-
"""
scrape_surfing.py  ·  versione 0.5 (17/12/2026)
Progetto LA28 · Agente Surfing (scheda 76) · SESSIONE 2

COSA FA
  Legge i risultati heat per heat del surf e li scrive nel database Notion
  «🏄 Agente Surfing», UNA RIGA PER SURFISTA E PER HEAT (heat da 2, 3 o 4 surfisti).
  Fonti (dal 1/1/2025, decisione D0):
    1. WSL  · Championship Tour e WSL Finals (worldsurfleague.com):
              elenco degli eventi dell'anno  →  per ogni evento la pagina dei risultati
              «tutti i turni» (showAll=1) degli uomini e quella delle donne.
    2. ISA  · World Surfing Games (surfscores.com): una pagina per genere.
  Scrive le righe nuove (controllo sull'ID univoco). Delle righe già presenti corregge
  SOLO la colonna Data, se è diversa dal giorno del turno; non cancella mai nulla (regola 10 del README).

VARIABILI (le imposta il workflow «Agente Surfing»)
  NOTION_TOKEN, NOTION_DATABASE_ID   Secrets del repository
  DRY_RUN       "true" = prova, non scrive (predefinito) · "false" = scrive
  SOLO_EVENTO   testo da cercare nel nome della gara (es. "pipe" o "2026"); vuoto = tutte
  DATA_INIZIO   prima data (AAAA-MM-GG), predefinita 2025-01-01
  SALVA_PAGINE  "true" = salva le pagine lette nella cartella pagine/ (diagnosi)
  AGGIORNA_DATE "true" (predefinito dalla 0.5) = corregge la colonna Data delle righe già scritte
                quando è diversa da quella del turno · "false" = non tocca le righe già scritte

DATA DELLA HEAT (0.4, corretta nella 0.5)
  WSL: giorno di chiusura del turno della heat, dal menu dei turni della pagina («Completed Jan 29»);
       i turni del tabellone usano la data del «Bracket»; WSL Finals (senza menu): ultimo giorno.
  NOVITÀ 0.5 · gara IN CORSO: se il turno della heat non è ancora chiuso («In Progress», «Upcoming»)
       il giorno non si conosce: la heat NON si scrive e si aspetta il lancio dopo la chiusura del turno
       (prima si usava l'ultimo giorno della finestra di gara, una data nel futuro). Nessuna data
       può essere dopo oggi.
  NOVITÀ 0.5 · la correzione delle date delle righe già scritte è attiva a ogni lancio.
  ISA: surfscores non pubblica date: ultimo giorno della gara.

PRODUCE
  rapporto_surfing.txt   riepilogo del lancio
  prova_surfing.csv      tutte le righe lette (separatore ;) per controllarle in Excel
"""

import csv
import os
import re
import sys
import time
import unicodedata
from datetime import date, datetime

import requests
from bs4 import BeautifulSoup

VERSIONE = "0.5"

# ---------------------------------------------------------------------------
# 1. IMPOSTAZIONI
# ---------------------------------------------------------------------------

UA = f"LA28-agente-surfing/{VERSIONE} (+https://github.com/vier80/agente-surfing)"
PAUSA_WSL = 3.0        # secondi tra due pagine WSL (decisione D1: script cortese)
PAUSA_ISA = 2.0        # secondi tra due pagine surfscores
PAUSA_NOTION = 0.35    # secondi tra due scritture su Notion
TIMEOUT = 90
LIMITE_MINUTI = 330    # oltre, si ferma e riprende al lancio successivo
LIMITE_NOTION = 10000  # una ricerca Notion restituisce al massimo 10.000 righe (regola 11)

DRY_RUN = (os.getenv("DRY_RUN", "true").strip().lower() != "false")
SALVA_PAGINE = os.getenv("SALVA_PAGINE", "false").strip().lower() == "true"
DATA_INIZIO = (os.getenv("DATA_INIZIO") or "2025-01-01").strip()
# NOVITÀ 0.4 · "true" = corregge la colonna Data delle righe GIÀ scritte (solo Data, solo se diversa).
# Solo a mano, una volta, dopo il passaggio dalla 0.3 (data di fine gara) alla 0.4 (data del turno).
AGGIORNA_DATE = os.getenv("AGGIORNA_DATE", "true").strip().lower() == "true"   # 0.5: attivo di norma
# Tolleranza: se nel campo è stato scritto anche il nome («solo_evento = pipe»)
SOLO_EVENTO = re.sub(r"(?i)^\s*solo_evento\s*[:=]\s*", "",
                     os.getenv("SOLO_EVENTO") or "").strip(" '\"").lower()

NOTION_TOKEN = os.getenv("NOTION_TOKEN", "").strip()
DATABASE_ID = os.getenv("NOTION_DATABASE_ID", "").strip().replace("-", "")
NOTION_HEADERS = {
    "Authorization": f"Bearer {NOTION_TOKEN}",
    "Notion-Version": "2022-06-28",      # come gli altri agenti
    "Content-Type": "application/json",
}

# Nomi ESATTI delle colonne del database (scheda 76 §6, 01_schema_notion.md §5)
COLONNE = {
    "titolo": "Riga", "surfista": "Surfista", "noc": "NOC", "id_wsl": "ID WSL",
    "gender": "Gender", "circuito": "Circuito", "livello": "Livello", "torneo": "Torneo",
    "turno": "Turno", "ordine": "Ordine turno", "heat": "Heat", "n_heat": "Surfisti nella heat",
    "posizione": "Posizione", "punteggio": "Punteggio", "onde": "Onde", "n_onde": "Numero onde",
    "esito": "Esito", "stato": "Stato", "data": "Data", "fonte": "Fonte", "uid": "ID univoco",
}

BASE_WSL = "https://www.worldsurfleague.com"
BASE_SS = "https://surfscores.com"

# Eventi ISA su surfscores (scheda 76 §3.3). data = ULTIMO giorno della gara.
# Si leggono solo quelli con data >= DATA_INIZIO (oggi: WSG 2025 e 2026).
# Un'edizione nuova (es. WSG 2027) si aggiunge qui con una riga.
EVENTI_ISA = [
    # nome,                            percorso,          codice evento,   data
    ("ISA World Surfing Games 2025",   "ESA/2025/isawsg", "ESA2025isawsg", "2025-09-14"),
    ("ISA World Surfing Games 2026",   "PER/2026/isawsg", "PER2026isawsg", "2026-11-14"),
]

# Paese WSL (nome nella bandiera) → codice NOC. Hawaii → USA (decisione S12 del 14/12/2026).
PAESI_NOC = {
    "Argentina": "ARG", "Aruba": "ARU", "Australia": "AUS", "Austria": "AUT", "Bahamas": "BAH",
    "Barbados": "BAR", "Belgium": "BEL", "Brazil": "BRA", "Canada": "CAN", "Chile": "CHI",
    "China": "CHN", "Colombia": "COL", "Costa Rica": "CRC", "Cuba": "CUB", "Denmark": "DEN",
    "Dominican Republic": "DOM", "Ecuador": "ECU", "El Salvador": "ESA", "England": "GBR",
    "Fiji": "FIJ", "France": "FRA", "French Polynesia": "FRA", "Tahiti": "FRA", "Germany": "GER",
    "Great Britain": "GBR", "Guadeloupe": "FRA", "Guatemala": "GUA", "Hawaii": "USA",
    "India": "IND", "Indonesia": "INA", "Ireland": "IRL", "Israel": "ISR", "Italy": "ITA",
    "Jamaica": "JAM", "Japan": "JPN", "Korea": "KOR", "South Korea": "KOR", "Martinique": "FRA",
    "Mexico": "MEX", "Morocco": "MAR", "Netherlands": "NED", "New Caledonia": "FRA",
    "New Zealand": "NZL", "Nicaragua": "NCA", "Norway": "NOR", "Panama": "PAN", "Peru": "PER",
    "Philippines": "PHI", "Portugal": "POR", "Puerto Rico": "PUR", "Reunion": "FRA",
    "Réunion": "FRA", "Russia": "RUS", "Samoa": "SAM", "Scotland": "GBR", "Senegal": "SEN",
    "South Africa": "RSA", "Spain": "ESP", "Basque Country": "ESP", "Sri Lanka": "SRI",
    "Sweden": "SWE", "Switzerland": "SUI", "Taiwan": "TPE", "Chinese Taipei": "TPE",
    "Thailand": "THA", "Trinidad and Tobago": "TTO", "Turkey": "TUR", "Ukraine": "UKR",
    "United Kingdom": "GBR", "United States": "USA", "USA": "USA", "Uruguay": "URU",
    "Venezuela": "VEN", "Wales": "GBR",
}

MESI = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], start=1)}

# ---------------------------------------------------------------------------
# 2. SERVIZIO: rapporto, tempo, download
# ---------------------------------------------------------------------------

RAPPORTO = []
INIZIO = time.time()
RICHIESTE = {"fatte": 0, "errori": 0, "ripetute": 0}
SESSIONE = requests.Session()
SESSIONE.headers.update({"User-Agent": UA})


def log(testo=""):
    print(testo, flush=True)
    RAPPORTO.append(str(testo))


def minuti():
    return (time.time() - INIZIO) / 60


def salva_pagina(nome, contenuto):
    if not SALVA_PAGINE:
        return
    os.makedirs("pagine", exist_ok=True)
    pulito = re.sub(r"[^A-Za-z0-9_.-]+", "_", nome)[:90]
    with open(os.path.join("pagine", pulito + ".html"), "w", encoding="utf-8") as f:
        f.write(contenuto)


def scarica(url, pausa, codifica=None):
    """Scarica una pagina; se arriva tagliata (manca </html> in fondo) riprova fino a 3 volte.
    La WSL aggiunge due commenti dopo </html>, quindi si guardano gli ultimi 600 caratteri."""
    for tentativo in range(3):
        time.sleep(pausa)
        RICHIESTE["fatte"] += 1
        try:
            r = SESSIONE.get(url, timeout=TIMEOUT)
        except requests.RequestException as e:
            RICHIESTE["errori"] += 1
            log(f"  ! errore di rete ({e.__class__.__name__}) su {url}")
            continue
        if r.status_code != 200:
            log(f"  ! codice {r.status_code} su {url}")
            return None
        testo_p = r.content.decode(codifica, errors="replace") if codifica else r.text
        if "</html>" in testo_p[-600:].lower():
            return testo_p
        RICHIESTE["ripetute"] += 1
        log(f"  ! pagina tagliata, la riscarico: {url}")
    return None


def pulisci(t):
    return re.sub(r"\s+", " ", (t or "").replace("\xa0", " ")).strip()


def senza_accenti(t):
    return "".join(c for c in unicodedata.normalize("NFKD", t) if not unicodedata.combining(c))


def numero(t):
    """'10.8' → 10.8 · '9,63' → 9.63 · altro → None"""
    t = pulisci(t).replace(",", ".")
    return float(t) if re.fullmatch(r"\d+(\.\d+)?", t) else None


def nuova_riga(**k):
    """Una riga con tutti i campi (vuoti quelli non dati)."""
    base = {c: "" for c in ["Surfista", "NOC", "ID WSL", "Gender", "Circuito", "Livello", "Torneo",
                            "Turno", "Ordine turno", "Heat", "Surfisti nella heat", "Posizione",
                            "Punteggio", "Onde", "Numero onde", "Esito", "Stato", "Data", "Fonte",
                            "ID univoco"]}
    base.update(k)
    return base


# ---------------------------------------------------------------------------
# 3. WSL · elenco degli eventi e pagine «tutti i turni»
# ---------------------------------------------------------------------------

def ultima_data(intervallo, anno):
    """'Jan 27 - Feb 8' → 2025-02-08 · 'Dec 8 - 20' → 2026-12-20. Anno dalla pagina."""
    parti = re.findall(r"([A-Za-z]{3})?\s*(\d{1,2})", intervallo)
    mese = None
    ultima = None
    for m, g in parti:
        if m:
            mese = MESI.get(m.lower()[:3])
        if mese:
            ultima = (mese, int(g))
    if not ultima:
        return "", ""
    prima = parti[0]
    inizio = date(anno, MESI.get(prima[0].lower()[:3], ultima[0]), int(prima[1])) if prima[0] else None
    fine = date(anno, ultima[0], ultima[1])
    return (inizio.isoformat() if inizio else ""), fine.isoformat()


def eventi_wsl(anno):
    """Legge events/<anno>/ct?all=1 e restituisce gli eventi con data, stato e livello."""
    url = f"{BASE_WSL}/events/{anno}/ct?all=1"
    h = scarica(url, PAUSA_WSL)
    if not h:
        log(f"WSL {anno}: elenco NON letto")
        return []
    salva_pagina(f"wsl_elenco_{anno}", h)
    eventi = []
    for _, riga in re.findall(r'<tr class="event-(\d+)[^"]*">(.*?)</tr>', h, flags=re.S):
        a = re.search(r'/events/(\d{4})/ct/(\d+)/([a-z0-9-]+)/main">([^<]*)', riga)
        if not a:
            continue
        d = re.search(r'event-date-range[^>]*>(.*?)</td>', riga, flags=re.S)
        stato = re.search(r"event-status--([a-z-]+)", riga)
        inizio, fine = ultima_data(pulisci(d.group(1)) if d else "", int(a.group(1)))
        nome = pulisci(a.group(4))
        eventi.append({
            "anno": int(a.group(1)), "id": a.group(2), "slug": a.group(3), "nome": nome,
            "torneo": f"{nome} {a.group(1)}".replace(",", " "),
            "livello": "WSL Finals" if "finals" in nome.lower() else "Championship Tour",
            "inizio": inizio, "data": fine, "stato": stato.group(1) if stato else "",
        })
    return eventi


def date_turni_wsl(h, evento):
    """NOVITÀ 0.4 · Il sito non scrive il giorno di ogni heat, ma il menu dei turni della pagina
    (che è già quella di un genere) dice quando ogni turno è finito:
    «Opening Round · Completed Jan 29», «Elimination Round · Completed Feb 5», «Bracket · Completed Feb 8».
    Restituisce {nome del turno nel menu: 'AAAA-MM-GG'}."""
    date = {}
    inizio = evento.get("inizio") or evento.get("data") or ""
    for nome, stato in re.findall(r'<span class="round-name">(.*?)</span>\s*(?:<span class="round-heats">.*?</span>)?'
                                   r'\s*<span class="round-status[^"]*">(.*?)</span>', h, flags=re.S):
        m = re.search(r"([A-Za-z]{3})[a-z]*\.?\s+(\d{1,2})", pulisci(stato))
        if not m or m.group(1).lower() not in MESI:
            continue
        anno = evento["anno"]
        mese, giorno = MESI[m.group(1).lower()], int(m.group(2))
        # gara a cavallo d'anno (es. dicembre → gennaio): il mese è prima di quello d'inizio
        if inizio and mese < int(inizio[5:7]):
            anno += 1
        date[pulisci(nome)] = f"{anno:04d}-{mese:02d}-{giorno:02d}"
    return date


def data_heat(turno, date_menu, evento):
    """Giorno da scrivere in `Data` per una heat: quello di chiusura del suo turno.
    I turni del tabellone (Round of 32 … Final) nel menu stanno tutti sotto «Bracket»:
    si usa la data del Bracket. Restituisce (data, origine):
      origine 'turno' = dal menu dei turni · 'gara' = ultimo giorno della gara (WSL Finals, senza menu)
      (None, 'attesa') = gara in corso e turno non ancora chiuso: la heat si scrive in un lancio successivo."""
    oggi = date.today().isoformat()
    if turno in date_menu:
        return date_menu[turno], "turno"
    for nome in date_menu:
        if nome.lower() == "bracket":
            return date_menu[nome], "turno"
    if evento.get("stato") != "over":
        # Gara in corso (es. «standby»): il turno della heat non ha ancora una data.
        # Prima della 0.5 qui si prendeva l'ultimo giorno della finestra (es. 20/12/2026, futuro).
        return None, "attesa"
    if date_menu:                                   # gara finita: ultimo turno con una data
        return list(date_menu.values())[-1], "turno"
    if evento["data"] > oggi:                       # mai una data nel futuro
        return None, "attesa"
    return evento["data"], "gara"


def leggi_pagina_wsl(h, evento, url):
    """Legge una pagina «tutti i turni» (showAll=1) e restituisce (righe, genere, statistiche)."""
    righe = []
    st = {"heat": 0, "heat_non_finite": 0, "senza_noc": set(), "data_turno": 0, "data_gara": 0,
          "heat_attesa": 0}
    date_menu = date_turni_wsl(h, evento)
    # Una heat inizia con class="hot-heat hot-heat--heat-id-NNNN ... hot-heat--heat-status-XXX"
    inizi = [m for m in re.finditer(
        r'class="hot-heat hot-heat--heat-id-(\d+)[^"]*?hot-heat--heat-status-([a-z-]+)', h)]
    ordine_turni = []
    genere = ""
    for i, m in enumerate(inizi):
        heat_id, stato_heat = m.group(1), m.group(2)
        pezzo = h[m.start(): inizi[i + 1].start() if i + 1 < len(inizi) else len(h)]
        # Dati della heat (scritti due volte nella pagina: con " oppure con &quot;)
        pz = pezzo.replace("&quot;", '"')
        turno = (re.search(r'"round_names":"([^"]*)"', pz) or [None, ""])[1]
        n_heat = (re.search(r'"heat_numbers":"(\d+)"', pz) or [None, ""])[1]
        tour = (re.search(r'"tour_codes":"(\w+)"', pz) or [None, ""])[1]
        if tour.startswith("W"):
            genere = "Women"
        elif tour.startswith("M"):
            genere = "Men"
        if not n_heat:
            t = re.search(r'<span class="heat-name">\s*(?:Heat\s*)?(\d+)', pezzo)
            n_heat = t.group(1) if t else "1"     # «Final Heat» = heat 1
        if turno and turno not in ordine_turni:
            ordine_turni.append(turno)
        st["heat"] += 1
        if stato_heat != "over":            # heat in corso o da disputare: si scrive dopo
            st["heat_non_finite"] += 1
            continue
        atleti = re.findall(
            r'(<div\s+class="hot-heat-athlete hot-heat-athlete--athlete-index.*?)'
            r'(?=<div\s+class="hot-heat-athlete hot-heat-athlete--athlete-index|$)', pezzo, flags=re.S)
        letti = []
        for a in atleti:
            classe = re.search(r'class="(hot-heat-athlete [^"]*)"', a).group(1)
            id_wsl = (re.search(r"athlete-id-(\d+)", classe) or [None, ""])[1]
            pos = (re.search(r"athlete-place-(\d+)", classe) or [None, ""])[1]
            nome = re.search(r'hot-heat-athlete__name--full">([^<]*)<', a)
            punti = re.search(r'hot-heat-athlete__score">([^<]*)<', a)
            # NOVITÀ 0.3 · Title Match delle WSL Finals al meglio delle 3 heat: un punteggio per heat,
            # con la classe --win (heat vinta) o --loss (heat persa), es. Picklum 10.50 / 15.83 / 16.93
            serie = re.findall(r'hot-heat-athlete__score hot-heat-athlete__score--(win|loss)">([^<]*)<', a)
            paese = re.search(r'athlete-country-flag[^>]*title="([^"]*)"', a)
            esito = re.search(r'hot-heat-athlete__abbreviated-advanced-to">([^<]*)<', a)
            n_onde = re.search(r'hot-heat-athlete__num-waves"[^>]*>\s*(\d+)', a)
            onde = re.search(r'hot-heat-athlete__counted-waves">([^<]*)<', a)
            ferito = re.search(r'hot-heat-athlete__injury(?:-abbr)?"[^>]*>([^<]*)<', a)
            nome = pulisci(nome.group(1)) if nome else ""
            if not nome:
                continue
            paese = pulisci(paese.group(1)) if paese else ""
            noc = PAESI_NOC.get(paese, "")
            if paese and not noc:
                st["senza_noc"].add(paese)
            esito_t = pulisci(esito.group(1)) if esito else ""
            if not esito_t and "--champion" in classe:
                esito_t = "Champion"
            if not esito_t and "--runner-up" in classe:
                esito_t = "Runner-up"
            if not esito_t and "--eliminated" in classe:
                esito_t = "Eliminated"
            p = numero(punti.group(1)) if punti else None
            letti.append(dict(serie=serie,
                Surfista=nome, NOC=noc, **{"ID WSL": id_wsl}, Posizione=int(pos) if pos else "",
                Punteggio=p if p is not None else "", Onde=pulisci(onde.group(1)) if onde else "",
                **{"Numero onde": int(n_onde.group(1)) if n_onde else ""}, Esito=esito_t,
                Stato="WD" if ferito and pulisci(ferito.group(1)) else "",
            ))
        genere_heat = "Women" if tour.startswith("W") else ("Men" if tour.startswith("M") else genere)
        giorno, origine = data_heat(turno, date_menu, evento)
        if giorno is None:                  # 0.5: heat finita ma turno ancora aperto → al prossimo lancio
            st["heat_attesa"] += 1
            continue
        st["data_" + origine] += len(letti)
        n_serie = max((len(r["serie"]) for r in letti), default=0)
        if n_serie >= 2:
            st["serie"] = st.get("serie", 0) + 1   # una sfida al meglio delle 3 heat
        for r in letti:
            serie = r.pop("serie")
            chi = r["ID WSL"] or senza_accenti(r["Surfista"]).upper()
            if n_serie >= 2 and len(serie) == n_serie:
                # Una riga per ogni heat della serie (H1, H2, H3): posizione 1 = heat vinta
                for k, (vp, testo_p) in enumerate(serie, start=1):
                    q = numero(testo_p)
                    righe.append(nuova_riga(
                        **{**r, "Posizione": 1 if vp == "win" else 2, "Punteggio": q if q is not None else "",
                           "Onde": "", "Numero onde": ""},
                        Gender=genere_heat, Circuito="WSL", Livello=evento["livello"],
                        Torneo=evento["torneo"], Turno=turno, Heat=k,
                        **{"Surfisti nella heat": len(letti)}, Data=giorno, Fonte=url,
                        **{"ID univoco": f"WSL|{heat_id}-H{k}|{chi}"},
                    ))
                continue
            righe.append(nuova_riga(
                **r, Gender=genere_heat, Circuito="WSL", Livello=evento["livello"], Torneo=evento["torneo"],
                Turno=turno, Heat=int(n_heat), **{"Surfisti nella heat": len(letti)},
                Data=giorno, Fonte=url,
                **{"ID univoco": f"WSL|{heat_id}|{chi}"},
            ))
    # Ordine turno: posizione del turno nella pagina (Opening Round = 1 …)
    for r in righe:
        r["Ordine turno"] = ordine_turni.index(r["Turno"]) + 1 if r["Turno"] in ordine_turni else ""
        if not r["Gender"]:
            r["Gender"] = genere
    return righe, genere, st


def leggi_evento_wsl(evento):
    """2 o 3 pagine: showAll (genere predefinito) e showAll dell'altro genere."""
    base = f"{BASE_WSL}/events/{evento['anno']}/ct/{evento['id']}/{evento['slug']}/results"
    url = f"{base}?showAll=1"
    h = scarica(url, PAUSA_WSL)
    if not h:
        return None
    salva_pagina(f"wsl_{evento['id']}_showAll", h)
    righe, genere, st = leggi_pagina_wsl(h, evento, url)
    tutte, stat = list(righe), [(genere or "?", st)]
    # Link agli altri generi: <a ... statEventId=4771" ... title="Women's Heats">
    # Link agli altri generi. Di solito <a ... statEventId=4771" ... title="Women's Heats">,
    # ma alle WSL Finals il titolo può essere diverso: NOVITÀ 0.2 → si prendono TUTTI i codici
    # statEventId della pagina; quelli con il titolo del genere già letto si saltano, gli altri
    # si aprono e il genere si ricava dalle heat (MCT/WCT). Un genere già letto non si riscrive.
    letti = {r["Gender"] for r in righe if r["Gender"]} or ({genere} if genere else set())
    codici = []
    for m in re.finditer(r'statEventId=(\d+)([^>]*)>', h):
        if m.group(1) not in [c for c, _ in codici]:
            titolo = re.search(r'title="([^"]*)"', m.group(2))
            codici.append((m.group(1), titolo.group(1).replace("&#039;", "'").replace("&#39;", "'") if titolo else ""))
    for se_id, titolo in codici:
        t = titolo.lower()
        g = "Women" if "women" in t else ("Men" if "men" in t else "")
        if g and g in letti:
            continue
        url2 = f"{base}?showAll=1&statEventId={se_id}"
        h2 = scarica(url2, PAUSA_WSL)
        if not h2:
            continue
        r2, g2, st2 = leggi_pagina_wsl(h2, evento, url2)
        nuovi = {r["Gender"] for r in r2 if r["Gender"]} - letti
        if not nuovi:                      # stesso genere già letto (o pagina vuota): non si ripete
            continue
        salva_pagina(f"wsl_{evento['id']}_showAll_{se_id}", h2)
        letti |= nuovi
        tutte += [r for r in r2 if r["Gender"] in nuovi]
        stat.append((g2, st2))
    if len(letti) < 2:
        log(f"  ! {evento['torneo']}: letto un solo genere ({', '.join(letti) or '-'}); "
            f"codici statEventId trovati: {codici or 'nessuno'}")
    return tutte, stat


# ---------------------------------------------------------------------------
# 4. ISA · pagine di surfscores
# ---------------------------------------------------------------------------

def nome_turno_isa(codice):
    """'ROUND-3' → 'Main Round 3' · 'REPECHAGE-2' → 'Repechage 2' · 'FINAL' → 'Final'."""
    c = re.sub(r"(?i)^content-transition", "", codice.strip()).upper().replace(" ", "-")
    m = re.match(r"ROUND-(\d+)$", c)
    if m:
        return f"Main Round {m.group(1)}"
    m = re.match(r"REPECHAGE-(\d+)$", c)
    if m:
        return f"Repechage {m.group(1)}"
    return {"FINAL": "Final", "GOLD": "Final", "BRONZE": "Bronze Final", "SEMIFINALS": "Semifinals",
            "QUARTERFINALS": "Quarterfinals"}.get(c, c.title())


def leggi_pagina_isa(html, evento, gender, url):
    nome_ev, _, codice, data = evento
    soup = BeautifulSoup(html, "html.parser")
    pulsanti = [pulisci(a.get_text(" ")) for a in soup.select("#round-btns a")]
    righe, st = [], {"heat": 0, "non_disputate": 0, "dns": 0}
    for i_t, riq in enumerate(soup.select("div.content")):
        # Classe del riquadro: «content ROUND-1», «content content-transitionREPECHAGE-8», «content»
        classi = [c for c in riq.get("class", []) if c not in ("content", "content-transition")]
        classi = [c for c in classi if re.sub(r"(?i)^content-transition", "", c)]
        if classi:
            turno = nome_turno_isa(classi[0])
        elif i_t < len(pulsanti):
            turno = nome_turno_isa(pulsanti[i_t])
        else:
            turno = f"Turno {i_t + 1}"
        for n, tab in enumerate(riq.select("table.heattab"), start=1):
            tit = tab.select_one("tr.header th")
            m = re.search(r"\bH(?:EAT)?\s*(\d+)", pulisci(tit.get_text(" ")) if tit else "")
            n_heat = int(m.group(1)) if m else n
            m2 = re.search(r'showHeat\((?:&quot;|")?([A-Za-z0-9]+)(?:&quot;|")?,\s*(\d+)\)',
                           tab.get("onclick", "") or "")
            id_heat = f"{m2.group(1)}|{m2.group(2)}" if m2 else f"{codice}|{turno}|{n_heat}"
            letti = []
            for tr in tab.select("tr"):
                if "header" in (tr.get("class") or []):
                    continue
                td = tr.find_all("td")
                if len(td) < 5 or not pulisci(td[1].get_text(" ")):
                    continue
                testo_p = pulisci(td[3].get_text(" "))
                p = numero(testo_p)
                pos = pulisci(td[4].get_text(" "))
                letti.append({"Surfista": pulisci(td[1].get_text(" ")),
                              "NOC": pulisci(td[2].get_text(" "))[-3:],
                              "Punteggio": p if p is not None else "",
                              "Posizione": int(pos) if pos.isdigit() else "",
                              "Stato": "" if p is not None or not testo_p else testo_p.upper()})
            if not letti:
                continue
            st["heat"] += 1
            # Heat senza NESSUN punteggio e senza stati: «Non disputata» (decisione del 14/12/2026)
            non_disputata = all(r["Punteggio"] == "" and not r["Stato"] for r in letti)
            if non_disputata:
                st["non_disputate"] += 1
            for r in letti:
                if non_disputata:
                    r["Stato"] = "Non disputata"
                elif r["Punteggio"] == "" and not r["Stato"] and r["Posizione"] == "":
                    r["Stato"] = "DNS"       # né punteggio né posizione: non è entrato in acqua
                if r["Stato"] == "DNS":
                    st["dns"] += 1
                righe.append(nuova_riga(
                    **r, Gender=gender, Circuito="ISA", Livello="ISA World Surfing Games",
                    Torneo=nome_ev, Turno=turno, **{"Ordine turno": i_t + 1}, Heat=n_heat,
                    **{"Surfisti nella heat": len(letti)}, Data=data, Fonte=url,
                    **{"ID univoco": f"ISA|{id_heat}|{gender}|{senza_accenti(r['Surfista']).upper()}|{r['NOC']}"},
                ))
    return righe, st


# ---------------------------------------------------------------------------
# 5. NOTION
# ---------------------------------------------------------------------------

def notion(metodo, percorso, **kw):
    """Chiamata all'API di Notion; riprova se Notion è occupato (429) o in errore (5xx)."""
    r = None
    for tentativo in range(5):
        r = requests.request(metodo, "https://api.notion.com/v1" + percorso,
                             headers=NOTION_HEADERS, timeout=60, **kw)
        if r.status_code == 429 or r.status_code >= 500:
            time.sleep(float(r.headers.get("Retry-After", 2)) + tentativo)
            continue
        break
    if r.status_code == 404:
        raise RuntimeError("Notion non trova il database: aprilo, ••• → Connessioni, "
                           "aggiungi la connessione «Agente Squash».")
    if not r.ok:
        raise RuntimeError(f"Notion ha risposto {r.status_code}: {r.text[:400]}")
    return r.json()


def controlla_colonne():
    props = notion("GET", f"/databases/{DATABASE_ID}")["properties"]
    mancanti = [c for c in COLONNE.values() if c not in props]
    if mancanti:
        sys.exit("ERRORE: nel database non trovo le colonne: " + ", ".join(mancanti))


def uid_notion():
    """Tutti gli ID univoci già scritti. Letti a blocchi (Circuito × Gender) per il limite
    delle 10.000 righe; se un blocco arriva al limite lo script si ferma (niente doppioni)."""
    ids = {}          # ID univoco → (id della pagina Notion, data scritta)
    for circuito in ("WSL", "ISA"):
        for genere in ("Men", "Women"):
            n, cursore = 0, None
            while True:
                corpo = {"page_size": 100, "filter": {"and": [
                    {"property": COLONNE["circuito"], "select": {"equals": circuito}},
                    {"property": COLONNE["gender"], "select": {"equals": genere}}]}}
                if cursore:
                    corpo["start_cursor"] = cursore
                dati = notion("POST", f"/databases/{DATABASE_ID}/query", json=corpo)
                for pg in dati["results"]:
                    t = pg["properties"].get(COLONNE["uid"], {}).get("rich_text") or []
                    uid = "".join(x.get("plain_text", "") for x in t)
                    d = (pg["properties"].get(COLONNE["data"], {}).get("date") or {}).get("start") or ""
                    if uid:
                        ids[uid] = (pg["id"], d[:10])
                    n += 1
                if not dati.get("has_more"):
                    break
                cursore = dati["next_cursor"]
            if n >= LIMITE_NOTION:
                sys.exit(f"ERRORE: {circuito} {genere}: {n} righe, limite di Notion: dividere la lettura.")
    return ids


def testo(v):
    return {"rich_text": [{"text": {"content": str(v)[:2000]}}] if v not in ("", None) else []}


def scelta(v):
    return {"select": {"name": str(v).replace(",", " ")[:100]} if v not in ("", None) else None}


def num(v):
    return {"number": v if v not in ("", None) else None}


def crea_riga(r):
    titolo = f"{r['Surfista']} · {r['Turno']} H{r['Heat']} · {r['Torneo']}"
    props = {
        COLONNE["titolo"]: {"title": [{"text": {"content": titolo[:2000]}}]},
        COLONNE["surfista"]: testo(r["Surfista"]), COLONNE["noc"]: testo(r["NOC"]),
        COLONNE["id_wsl"]: testo(r["ID WSL"]), COLONNE["gender"]: scelta(r["Gender"]),
        COLONNE["circuito"]: scelta(r["Circuito"]), COLONNE["livello"]: scelta(r["Livello"]),
        COLONNE["torneo"]: scelta(r["Torneo"]), COLONNE["turno"]: scelta(r["Turno"]),
        COLONNE["ordine"]: num(r["Ordine turno"]), COLONNE["heat"]: num(r["Heat"]),
        COLONNE["n_heat"]: num(r["Surfisti nella heat"]), COLONNE["posizione"]: num(r["Posizione"]),
        COLONNE["punteggio"]: num(r["Punteggio"]), COLONNE["onde"]: testo(r["Onde"]),
        COLONNE["n_onde"]: num(r["Numero onde"]), COLONNE["esito"]: testo(r["Esito"]),
        COLONNE["stato"]: scelta(r["Stato"]),
        COLONNE["data"]: {"date": {"start": r["Data"]} if r["Data"] else None},
        COLONNE["fonte"]: {"url": r["Fonte"] or None}, COLONNE["uid"]: testo(r["ID univoco"]),
    }
    notion("POST", "/pages", json={"parent": {"database_id": DATABASE_ID}, "properties": props})


# ---------------------------------------------------------------------------
# 6. GIRO COMPLETO
# ---------------------------------------------------------------------------

def scelto(nome):
    return not SOLO_EVENTO or SOLO_EVENTO in nome.lower()


def esegui():
    limite = datetime.strptime(DATA_INIZIO, "%Y-%m-%d").date()
    oggi = date.today()
    log(f"AGENTE SURFING {VERSIONE} · {datetime.now():%d/%m/%Y %H:%M} (UTC del server)")
    log(f"Modalità: {'PROVA (nessuna scrittura)' if DRY_RUN else 'LANCIO VERO'} · dal {DATA_INIZIO}"
        f" · filtro SOLO_EVENTO: {SOLO_EVENTO or '(nessuno)'}"
        f"{' · AGGIORNA_DATE' if AGGIORNA_DATE else ''}")

    gia = {}
    if NOTION_TOKEN and DATABASE_ID:
        try:
            controlla_colonne()
            gia = uid_notion()
            log(f"Righe già in Notion: {len(gia)}")
        except (RuntimeError, SystemExit) as e:
            if not DRY_RUN:
                raise
            log(f"(prova) Notion non letto: {e}")
    elif not DRY_RUN:
        sys.exit("ERRORE: mancano NOTION_TOKEN o NOTION_DATABASE_ID (Secrets del repository).")

    tutte = []
    # ---- WSL
    log("")
    log("=" * 70)
    log("WSL · Championship Tour e WSL Finals")
    log("=" * 70)
    for anno in range(limite.year, oggi.year + 1):
        for ev in eventi_wsl(anno):
            if not scelto(ev["torneo"]):
                continue
            if ev["data"] and ev["data"] < DATA_INIZIO:
                continue
            if ev["inizio"] and ev["inizio"] > oggi.isoformat():
                log(f"- {ev['torneo']}: non ancora iniziato ({ev['inizio']}), saltato")
                continue
            if minuti() > LIMITE_MINUTI:
                log("! tempo quasi finito: gli altri eventi al prossimo lancio")
                break
            esito = leggi_evento_wsl(ev)
            if esito is None:
                log(f"- {ev['torneo']}: pagina dei risultati NON letta")
                continue
            righe, stat = esito
            per_g = {}
            for r in righe:
                per_g.setdefault(r["Gender"] or "?", set()).add(r["ID univoco"].rsplit("|", 1)[0])
            non_finite = sum(s["heat_non_finite"] for _, s in stat)
            serie = sum(s.get("serie", 0) for _, s in stat)
            dett = " · ".join(f"{g}: {len(h_)} heat" for g, h_ in sorted(per_g.items()))
            if non_finite:
                dett += f" · heat non finite {non_finite}"
            attesa = sum(s.get("heat_attesa", 0) for _, s in stat)
            if attesa:
                dett += f" · heat finite in turni non ancora chiusi (si scrivono dopo) {attesa}"
            if serie:
                dett += f" · sfide al meglio delle 3 heat {serie}"
            d_t = sum(s.get("data_turno", 0) for _, s in stat)
            d_g = sum(s.get("data_gara", 0) for _, s in stat)
            giorni = sorted({r["Data"] for r in righe if r["Data"]})
            dett += f" · date: {', '.join(giorni)}" + (f" (dal turno {d_t}, fine gara {d_g})" if d_g else "")
            senza = set().union(*[s["senza_noc"] for _, s in stat]) if stat else set()
            log(f"- {ev['torneo']} [{ev['livello']}, {ev['stato']}, fino al {ev['data']}]: "
                f"{len(righe)} righe · {dett}" + (f" · PAESI SENZA NOC: {sorted(senza)}" if senza else ""))
            tutte += righe

    # ---- ISA
    log("")
    log("=" * 70)
    log("ISA · World Surfing Games (surfscores.com)")
    log("=" * 70)
    for ev in EVENTI_ISA:
        if ev[3] < DATA_INIZIO or not scelto(ev[0]):
            continue
        for gender, pagina in (("Men", "men"), ("Women", "women")):
            url = f"{BASE_SS}/{ev[1]}/{pagina}.php?eventid={ev[2]}&theme=isa&flags"
            h = scarica(url, PAUSA_ISA, codifica="iso-8859-1")
            if not h:
                log(f"- {ev[0]} · {gender}: NON letta")
                continue
            salva_pagina(f"isa_{ev[2]}_{pagina}", h)
            righe, st = leggi_pagina_isa(h, ev, gender, url)
            log(f"- {ev[0]} · {gender}: {st['heat']} heat, {len(righe)} righe · "
                f"non disputate {st['non_disputate']} · DNS {st['dns']}")
            tutte += righe

    # ---- Controlli
    ids = [r["ID univoco"] for r in tutte]
    doppi = len(ids) - len(set(ids))
    nuove, viste = [], set()
    for r in tutte:
        if r["ID univoco"] in gia or r["ID univoco"] in viste:
            continue
        viste.add(r["ID univoco"])
        nuove.append(r)
    log("")
    log(f"Righe lette: {len(tutte)} · ID univoci ripetuti nella lettura: {doppi} · "
        f"già in Notion: {len(tutte) - len(nuove) - doppi} · NUOVE: {len(nuove)}")
    for chiave in ("Stato", "Turno"):
        conta = {}
        for r in tutte:
            conta[r[chiave] or "-"] = conta.get(r[chiave] or "-", 0) + 1
        log(f"Per {chiave}: " + ", ".join(f"{k} {v}" for k, v in sorted(conta.items())))

    with open("prova_surfing.csv", "w", encoding="utf-8-sig", newline="") as f:
        if tutte:
            w = csv.DictWriter(f, fieldnames=list(tutte[0].keys()), delimiter=";")
            w.writeheader()
            w.writerows(tutte)

    # ---- Scrittura
    scritte = errori = 0
    if DRY_RUN:
        log("PROVA: nessuna riga scritta in Notion.")
    else:
        for i, r in enumerate(nuove, start=1):
            if minuti() > LIMITE_MINUTI:
                log(f"! tempo quasi finito: scritte {scritte}, le altre al prossimo lancio")
                break
            try:
                crea_riga(r)
                scritte += 1
            except RuntimeError as e:
                errori += 1
                log(f"  ! {r['ID univoco']}: {e}")
                if errori >= 20:
                    log("! troppi errori di Notion: mi fermo")
                    break
            time.sleep(PAUSA_NOTION)
            if i % 500 == 0:
                log(f"  … scritte {scritte} di {len(nuove)} ({minuti():.0f} min)")
        log(f"Righe scritte in Notion: {scritte} · errori: {errori}")

    # ---- Correzione delle date delle righe già scritte (con AGGIORNA_DATE, attivo di norma dalla 0.5)
    da_correggere = [(gia[r["ID univoco"]][0], r) for r in tutte
                     if r["ID univoco"] in gia and r["Data"] and gia[r["ID univoco"]][1] != r["Data"]]
    if da_correggere:
        log(f"Righe già in Notion con una data diversa da quella del turno: {len(da_correggere)}"
            + ("" if AGGIORNA_DATE else " (non corrette: aggiorna_date = false)"))
    if AGGIORNA_DATE and not DRY_RUN:
        corrette = 0
        for pagina, r in da_correggere:
            if minuti() > LIMITE_MINUTI:
                log("! tempo quasi finito: le altre date al prossimo lancio")
                break
            try:
                notion("PATCH", f"/pages/{pagina}",
                       json={"properties": {COLONNE["data"]: {"date": {"start": r["Data"]}}}})
                corrette += 1
            except RuntimeError as e:
                errori += 1
                log(f"  ! data di {r['ID univoco']}: {e}")
                if errori >= 20:
                    break
            time.sleep(PAUSA_NOTION)
        log(f"Date corrette in Notion: {corrette}")

    log(f"Richieste ai siti: {RICHIESTE['fatte']} (errori di rete {RICHIESTE['errori']}, "
        f"pagine riscaricate {RICHIESTE['ripetute']}) · durata {minuti():.1f} min")
    return 1 if errori else 0


def main():
    try:
        uscita = esegui()
    finally:
        with open("rapporto_surfing.txt", "w", encoding="utf-8") as f:
            f.write("\n".join(RAPPORTO) + "\n")
    sys.exit(uscita)


if __name__ == "__main__":
    main()
