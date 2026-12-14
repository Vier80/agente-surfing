# -*- coding: utf-8 -*-
"""
sonda_surfing.py  ·  versione 0.4 (14/12/2026)
Progetto LA28 · agente surfing-risultati · SESSIONE 1 (solo verifica, NESSUNA scrittura in Notion)

COSA FA
  1. ISA (surfscores.com): legge le pagine heat per heat dei World Surfing Games
     2018-2026 e del surf dei Giochi di Parigi 2024, una pagina per genere.
     Conta heat, surfisti, punteggi strani (virgola, DNS, vuoti) e dice se la
     pagina è COMPLETA o «ferma a metà» (succede nel 2018 e nel 2022).
  2. ISA (PDF): scarica i PDF dei risultati finali che sappiamo esistere e
     controlla che il testo si possa leggere (conta le parole "HEAT").
  3. WSL (parte «wsl»): legge l'elenco degli eventi del Championship Tour 2025 e
     2026, poi apre la pagina dei risultati di UN evento del 2025 e di UN suo
     turno, e SALVA sempre queste pagine (cartella pagine_wsl/) perché Claude non
     apre il sito WSL: le pagine servono per scrivere il lettore (scheda 76, D1).
     In tutto 4 richieste, 3 secondi di pausa l'una dall'altra.
  4. WSL (parte «wsl2», dalla 0.4): sullo stesso evento (Lexus Pipe Pro 2025,
     id 320) apre la pagina delle DONNE (statEventId=4771), il turno a tabellone
     degli uomini (roundId=24741), la vista «tutti i turni» (showAll=1) e il
     dettaglio di una heat (heatId=104704). 4 richieste, pagine in pagine_wsl/.

COSA PRODUCE (cartella di lavoro, poi negli Artifacts di GitHub)
  - rapporto_surfing.txt  : il riepilogo da leggere
  - prova_surfing.csv     : una riga per surfista e per heat (ISA), separatore ;
  - testi_pdf/            : testo estratto da ogni PDF (per costruire il lettore dei PDF)
  - pagine/               : copie delle pagine lette (solo con SALVA_PAGINE=true)
  - pagine_wsl/           : le 4 pagine WSL lette (sempre, se si fa la parte wsl)

VARIABILI D'AMBIENTE (le imposta il workflow)
  PARTI         quali prove fare, separate da virgola: isa, pdf, wsl
                (predefinito "isa,pdf"; per la WSL scrivere "wsl" oppure "wsl2")
  SALVA_PAGINE  "true" / "false" (predefinito false)
  SOLO_EVENTO   testo da cercare nel nome dell'evento (es. "2026"); vuoto = tutti
"""

import csv
import io
import os
import re
import sys
import time
from datetime import datetime

import requests
from bs4 import BeautifulSoup

# ---------------------------------------------------------------------------
# 1. IMPOSTAZIONI
# ---------------------------------------------------------------------------

VERSIONE = "0.4"

# User-Agent onesto: dice chi siamo e dove si trova il codice.
UA = "LA28-agente-surfing/0.4 (+https://github.com/vier80/agente-surfing)"

PAUSA = 2.0          # secondi tra una richiesta e l'altra (cortesia verso i siti)
TIMEOUT = 60         # secondi di attesa massima per una pagina

BASE_SS = "https://surfscores.com"

# Eventi ISA su surfscores.com.
#   percorso : parte dell'indirizzo, es. PER/2026/isawsg
#   eventid  : codice dell'evento nell'indirizzo
#   data     : ULTIMO giorno della gara (regola degli altri agenti) — vedi scheda 76 §3.4
#   incompleti: generi la cui pagina è già nota come «ferma a metà» (si userà il PDF)
EVENTI_SS = [
    # nome,                                 livello,              percorso,           eventid,          data,         incompleti
    ("2018 ISA World Surfing Games",        "ISA World Surfing Games", "JPN/2018/isawsg", "JPN2018isawsg", "2018-09-23", "Men Women"),
    ("2019 ISA World Surfing Games",        "ISA World Surfing Games", "JPN/2019/isawsg", "JPN2019isawsg", "2019-09-15", ""),
    ("2021 ISA World Surfing Games",        "ISA World Surfing Games", "ESA/2021/isawsg", "ESA2021isawsg", "2021-06-06", ""),
    ("2022 ISA World Surfing Games",        "ISA World Surfing Games", "USA/2022/isawsg", "USA2022isawsg", "2022-09-24", "Men"),
    ("2023 ISA World Surfing Games",        "ISA World Surfing Games", "ESA/2023/isawsg", "ESA2023isawsg", "2023-06-07", ""),
    ("2024 ISA World Surfing Games",        "ISA World Surfing Games", "PUR/2024/isawsg", "PUR2024isawsg", "2024-03-03", ""),
    ("2025 ISA World Surfing Games",        "ISA World Surfing Games", "ESA/2025/isawsg", "ESA2025isawsg", "2025-09-14", ""),
    ("2026 ISA World Surfing Games",        "ISA World Surfing Games", "PER/2026/isawsg", "PER2026isawsg", "2026-11-14", ""),
    ("Giochi Olimpici Parigi 2024",         "Giochi Olimpici",         "FRA/2024/paris",  "FRA2024paris",  "2024-08-05", ""),
]

# PDF dei risultati finali ISA già individuati (heat per heat, solo punteggio totale).
PDF_ISA = [
    ("2016 ISA World Surfing Games (uomini)", "https://isaworlds.com/wsg/2016/pdf/INS_ISA_WSG_2016_DAY_9_MENS.pdf"),
    ("2016 ISA World Surfing Games (donne)",  "https://isaworlds.com/wsg/2016/pdf/INS_ISA_WSG_2016_DAY_9_WOMEN.pdf"),
    ("2017 ISA World Surfing Games (uomini)", "https://isaworlds.com/wsg/2017/pdf/2017-wsg-men-results-finals.pdf"),
    ("2017 ISA World Surfing Games (donne)",  "https://isaworlds.com/wsg/2017/pdf/2017-wsg-women-final-results.pdf"),
    ("2018 ISA World Surfing Games",          "https://isaworlds.com/wsg/2018/pdf/wsg-2018-final_results.pdf"),
    ("2022 ISA World Surfing Games",          "https://www.isasurf.org/pdfs/FINAL_RESULTS_WSG_2022.pdf"),
    ("2024 ISA World Surfing Games",          "https://isasurf.org/pdfs/WSG_2024_final_results.pdf"),
    ("2025 ISA World Surfing Games",          "https://isasurf.org/pdfs/ISA_WSG_2025_final_results.pdf"),
    ("2026 ISA World Surfing Games",          "https://isasurf.org/pdfs/WSG_2026-final-results.pdf"),
    ("Giochi Olimpici Tokyo 2020",            "https://isasurf.org/wp-content/uploads/2022/08/Tokyo_2020_Results_Olympic-surfing.pdf"),
]

# WSL: anni del Championship Tour da elencare (dati dal 1/1/2025, decisione D0)
ANNI_WSL = [2025, 2026]
BASE_WSL = "https://www.worldsurfleague.com"
PAUSA_WSL = 3.0      # un po' più lunga per il sito WSL

# Nomi dei turni: dal codice della pagina al nome italiano.
TURNI = {
    "FINAL": "Finale", "GOLD": "Finale", "BRONZE": "Finale 3° posto",
    "SEMIFINALS": "Semifinale", "QUARTERFINALS": "Quarti di finale",
}

# ---------------------------------------------------------------------------
# 2. FUNZIONI DI SERVIZIO
# ---------------------------------------------------------------------------

SESSIONE = requests.Session()
SESSIONE.headers.update({"User-Agent": UA})
RICHIESTE = {"fatte": 0, "errori": 0}


def scarica(url):
    """Scarica una pagina e restituisce la risposta (o None se va male)."""
    time.sleep(PAUSA)
    RICHIESTE["fatte"] += 1
    try:
        r = SESSIONE.get(url, timeout=TIMEOUT)
        return r
    except requests.RequestException as e:
        RICHIESTE["errori"] += 1
        print(f"  ! errore di rete su {url}: {e}")
        return None


def testo_html(risposta):
    """surfscores dichiara iso-8859-1: lo decodifichiamo così, altrimenti
    «Hernández» diventerebbe «Hern�ndez»."""
    return risposta.content.decode("iso-8859-1", errors="replace")


def nome_turno(codice):
    """'ROUND-3' -> 'Main Round 3' · 'REPECHAGE-2' -> 'Repechage 2' · 'FINAL' -> 'Finale'."""
    c = codice.strip().upper().replace(" ", "-")
    m = re.match(r"ROUND-(\d+)$", c)
    if m:
        return f"Main Round {m.group(1)}"
    m = re.match(r"REPECHAGE-(\d+)$", c)
    if m:
        return f"Repechage {m.group(1)}"
    return TURNI.get(c, c.title())


def leggi_punteggio(testo):
    """Restituisce (punteggio, stato).
    '10.8' -> (10.8, '') · '9,63' -> (9.63, '') · 'DNS' -> (None, 'DNS') · '' -> (None, '')."""
    t = (testo or "").strip().replace("\xa0", "")
    if not t:
        return None, ""
    t2 = t.replace(",", ".")
    if re.fullmatch(r"\d+(\.\d+)?", t2):
        return float(t2), ""
    return None, t.upper()


def salva_pagina(nome, contenuto):
    if os.environ.get("SALVA_PAGINE", "false").lower() != "true":
        return
    os.makedirs("pagine", exist_ok=True)
    pulito = re.sub(r"[^A-Za-z0-9_.-]+", "_", nome)[:80]
    with open(os.path.join("pagine", pulito + ".html"), "w", encoding="utf-8") as f:
        f.write(contenuto)


# ---------------------------------------------------------------------------
# 3. LETTURA DI UNA PAGINA SURFSCORES (il cuore della sonda)
# ---------------------------------------------------------------------------

def leggi_pagina_surfscores(html, evento, gender, url):
    """Legge una pagina men.php / women.php e restituisce (righe, statistiche).
    Una riga = un surfista in una heat."""
    nome, livello, percorso, eventid, data, _ = evento
    soup = BeautifulSoup(html, "html.parser")

    # Nomi dei turni dai pulsanti in alto (servono per le pagine vecchie,
    # dove i riquadri dei turni non hanno il nome nella classe).
    pulsanti = [a.get_text(" ", strip=True) for a in soup.select("#round-btns a")]
    non_finiti = [a.get_text(" ", strip=True) for a in soup.select("#round-btns a")
                  if re.search(r"running|upcoming", " ".join(a.get("class", [])))]

    righe = []
    st = {"heat": 0, "heat_vuote": 0, "surfisti": 0, "virgola": 0, "stati": {},
          "senza_punti": 0, "turni": 0, "turni_non_finiti": non_finiti}

    riquadri = soup.select("div.content")
    st["turni"] = len(riquadri)
    for i_turno, riq in enumerate(riquadri):
        classi = [c for c in riq.get("class", []) if c not in ("content", "content-transition")]
        if classi:
            turno = nome_turno(classi[0])
        elif i_turno < len(pulsanti):
            turno = nome_turno(pulsanti[i_turno])
        else:
            turno = f"Turno {i_turno + 1}"

        for n_heat, tab in enumerate(riq.select("table.heattab"), start=1):
            st["heat"] += 1
            # Numero della heat: dal titolo («HEAT 27», «H 64», «HEAT 1 - MEN ROUND 1»)
            titolo = tab.select_one("tr.header th")
            t_tit = titolo.get_text(" ", strip=True) if titolo else ""
            m = re.search(r"\bH(?:EAT)?\s*(\d+)", t_tit)
            heat_nel_turno = int(m.group(1)) if m else n_heat
            # Codice globale della heat (se c'è): showHeat("PER2026ISAWSG",27)
            m2 = re.search(r'showHeat\((?:&quot;|")?([A-Za-z0-9]+)(?:&quot;|")?,\s*(\d+)\)',
                           tab.get("onclick", "") or "")
            id_heat = f"{m2.group(1)}|{m2.group(2)}" if m2 else f"{eventid}|{turno}|{heat_nel_turno}"

            trovati = 0
            for tr in tab.select("tr"):
                if "header" in (tr.get("class") or []):
                    continue
                celle = tr.find_all("td")
                if len(celle) < 5:
                    continue
                surfista = celle[1].get_text(" ", strip=True)
                if not surfista:
                    continue
                noc = celle[2].get_text(" ", strip=True)[-3:]
                testo_punti = celle[3].get_text(" ", strip=True)
                punti, stato = leggi_punteggio(testo_punti)
                pos_txt = celle[4].get_text(" ", strip=True).replace("\xa0", "")
                pos = int(pos_txt) if pos_txt.isdigit() else None
                if "," in testo_punti:
                    st["virgola"] += 1
                if stato:
                    st["stati"][stato] = st["stati"].get(stato, 0) + 1
                if punti is None and not stato:
                    st["senza_punti"] += 1
                trovati += 1
                righe.append({
                    "Torneo": nome, "Livello": livello, "Data": data, "Gender": gender,
                    "Turno": turno, "Ordine turno": i_turno + 1, "Heat": heat_nel_turno,
                    "Surfista": surfista, "NOC": noc,
                    "Punteggio": "" if punti is None else f"{punti:.2f}",
                    "Posizione": "" if pos is None else pos, "Stato": stato,
                    "Fonte": url,
                    "ID univoco": f"ISA|{id_heat}|{gender}|{surfista.upper()}|{noc}",
                })
            st["surfisti"] += trovati
            if trovati == 0:
                st["heat_vuote"] += 1
    return righe, st


# ---------------------------------------------------------------------------
# 4. LE TRE PROVE
# ---------------------------------------------------------------------------

def prova_surfscores(rapporto, tutte_le_righe, filtro):
    rapporto.append("=" * 70)
    rapporto.append("1. ISA · surfscores.com (heat per heat)")
    rapporto.append("=" * 70)
    for ev in EVENTI_SS:
        nome, livello, percorso, eventid, data, incompleti = ev
        if filtro and filtro.lower() not in nome.lower():
            continue
        for gender, pagina in (("Men", "men"), ("Women", "women")):
            url = f"{BASE_SS}/{percorso}/{pagina}.php?eventid={eventid}&theme=isa&flags"
            r = scarica(url)
            if r is None or r.status_code != 200:
                rapporto.append(f"- {nome} · {gender}: NON letta (codice {getattr(r, 'status_code', 'rete')})")
                continue
            html = testo_html(r)
            salva_pagina(f"{percorso}_{pagina}", html)
            if "</html>" not in html[-600:].lower():
                rapporto.append(f"  ! {nome} · {gender}: pagina forse TAGLIATA (non finisce con </html>)")
            righe, st = leggi_pagina_surfscores(html, ev, gender, url)
            tutte_le_righe.extend(righe)
            esito = "COMPLETA"
            if st["heat_vuote"] or st["turni_non_finiti"]:
                esito = "FERMA A METÀ → usare il PDF"
            rapporto.append(
                f"- {nome} · {gender}: {st['turni']} turni, {st['heat']} heat "
                f"({st['heat_vuote']} vuote), {st['surfisti']} righe surfista · "
                f"virgole {st['virgola']} · stati {st['stati'] or '-'} · "
                f"senza punteggio {st['senza_punti']} · {esito}"
                + (" (atteso: incompleta)" if gender in incompleti.split() else "")
            )
            if st["turni_non_finiti"]:
                rapporto.append(f"    turni segnati come non finiti: {', '.join(st['turni_non_finiti'])}")
            # Righe da controllare a occhio (solo nelle pagine complete): senza punteggio o con uno stato
            if gender not in incompleti.split():
                strane = [r for r in righe if not r["Punteggio"]]
                for r in strane[:12]:
                    rapporto.append(f"    · {r['Turno']} heat {r['Heat']}: {r['Surfista']} ({r['NOC']}) "
                                    f"punteggio vuoto, stato '{r['Stato'] or '-'}', posizione {r['Posizione'] or '-'}")
                if len(strane) > 12:
                    rapporto.append(f"    · … e altre {len(strane) - 12}")


def prova_pdf(rapporto):
    rapporto.append("")
    rapporto.append("=" * 70)
    rapporto.append("2. ISA · PDF dei risultati finali")
    rapporto.append("=" * 70)
    try:
        import pdfplumber
    except ImportError:
        rapporto.append("pdfplumber non installato: prova saltata")
        return
    for nome, url in PDF_ISA:
        r = scarica(url)
        if r is None or r.status_code != 200 or not r.content.startswith(b"%PDF"):
            rapporto.append(f"- {nome}: NON scaricato (codice {getattr(r, 'status_code', 'rete')})")
            continue
        try:
            with pdfplumber.open(io.BytesIO(r.content)) as pdf:
                pagine = len(pdf.pages)
                testo = "\n".join((p.extract_text() or "") for p in pdf.pages)
        except Exception as e:  # PDF strano
            rapporto.append(f"- {nome}: scaricato ma non leggibile ({e})")
            continue
        n_heat = len(re.findall(r"HEAT\s*#?\s*\d+", testo, flags=re.I))
        # «REPECHAGE» nei PDF è scritto in vari modi (anche «REPERCHARGE» nel 2018)
        rep = len(re.findall(r"REPE?R?CHAR?GE", testo, flags=re.I))
        turni_main = len(re.findall(r"MAIN\s*(?:EVENT\s*)?ROUND", testo, flags=re.I))
        finali = len(re.findall(r"\bFINAL\b", testo))
        # Il testo estratto va negli Artifacts (cartella testi_pdf/): servirà per il lettore dei PDF
        os.makedirs("testi_pdf", exist_ok=True)
        pulito = re.sub(r"[^A-Za-z0-9_.-]+", "_", nome)[:80]
        with open(os.path.join("testi_pdf", pulito + ".txt"), "w", encoding="utf-8") as f:
            f.write(testo)
        rapporto.append(f"- {nome}: {pagine} pagine, {len(r.content)//1024} KB, "
                        f"scritte 'HEAT n' {n_heat}, 'REPECHAGE' {rep}, 'MAIN ROUND' {turni_main}, 'FINAL' {finali}, "
                        f"caratteri di testo {len(testo)}"
                        + ("  ← poco testo: forse immagini" if len(testo) < 2000 else ""))


def salva_wsl(nome, contenuto):
    """Le pagine WSL si salvano SEMPRE: Claude non apre il sito, le legge da qui."""
    os.makedirs("pagine_wsl", exist_ok=True)
    with open(os.path.join("pagine_wsl", nome + ".html"), "w", encoding="utf-8") as f:
        f.write(contenuto)


def descrivi_wsl(nome, r):
    """Una riga di rapporto con i conteggi utili di una pagina WSL."""
    h = r.text
    n_round = sorted(set(re.findall(r"roundId=(\d+)", h)), key=int)
    n_heat = len(set(re.findall(r"heatId=(\d+)", h)))
    n_onde = len(re.findall(r"\d+\.\d\d \+ \d+\.\d\d", h))
    api = sorted(set(re.findall(r"[\"'](/api/[^\"']{3,80}|https?://[^\"']*api[^\"']{3,80})[\"']", h)))[:10]
    return (f"- {nome}: codice {r.status_code}, {len(h)} caratteri · 'Adv to' {h.count('Adv to')} · "
            f"'Eliminated' {h.count('Eliminated')} · roundId diversi {len(n_round)} {n_round[:12]} · "
            f"heatId diversi {n_heat} · punteggi onde 'x.xx + y.yy' {n_onde} · "
            f"__NEXT_DATA__ {'sì' if '__NEXT_DATA__' in h else 'no'} · "
            f"pagina intera {'sì' if '</html>' in h[-600:].lower() else 'NO'} · "
            f"surfisti nelle heat {h.count('class=\"hot-heat-athlete hot-heat-athlete--athlete-index')} · "
            f"heat {len(set(re.findall(r'hot-heat--heat-id-(\d+)', h)))} · "
            f"turni nel menu {re.findall(r'<span class=\"round-name\">(.*?)</span>', h)}"
            + (f"\n    indirizzi «api» trovati: {api}" if api else ""))


def prova_wsl(rapporto):
    rapporto.append("")
    rapporto.append("=" * 70)
    rapporto.append("3. WSL · worldsurfleague.com (4 richieste, pagine salvate in pagine_wsl/)")
    rapporto.append("=" * 70)
    global PAUSA
    pausa_isa, PAUSA = PAUSA, PAUSA_WSL
    primo_evento = None
    for anno in ANNI_WSL:
        url = f"{BASE_WSL}/events/{anno}/ct?all=1"
        r = scarica(url)
        if r is None:
            rapporto.append(f"- Elenco CT {anno}: errore di rete")
            continue
        salva_wsl(f"elenco_ct_{anno}", r.text)
        rapporto.append(descrivi_wsl(f"Elenco CT {anno}", r))
        # Eventi: /events/2025/ct/<id>/<nome>  (tolgo i doppioni, tengo l'ordine)
        eventi = []
        for ev_id, slug in re.findall(rf"/events/{anno}/ct/(\d+)/([a-z0-9-]+)", r.text):
            if (ev_id, slug) not in eventi:
                eventi.append((ev_id, slug))
        rapporto.append(f"    eventi trovati {len(eventi)}:")
        for ev_id, slug in eventi:
            rapporto.append(f"      {ev_id} · {slug}")
        if anno == ANNI_WSL[0] and eventi:
            primo_evento = (anno, eventi[0][0], eventi[0][1])

    if not primo_evento:
        rapporto.append("Nessun evento trovato nell'elenco: guardare le pagine salvate.")
        PAUSA = pausa_isa
        return
    anno, ev_id, slug = primo_evento
    url = f"{BASE_WSL}/events/{anno}/ct/{ev_id}/{slug}/results"
    r = scarica(url)
    if r is not None:
        salva_wsl(f"risultati_{anno}_{ev_id}", r.text)
        rapporto.append(descrivi_wsl(f"Risultati {slug} ({anno})", r))
        rounds = sorted(set(re.findall(r"roundId=(\d+)", r.text)), key=int)
        if rounds:
            url2 = f"{url}?roundId={rounds[0]}"
            r2 = scarica(url2)
            if r2 is not None:
                salva_wsl(f"risultati_{anno}_{ev_id}_round_{rounds[0]}", r2.text)
                rapporto.append(descrivi_wsl(f"Turno roundId={rounds[0]}", r2))
    PAUSA = pausa_isa


# Pagine della seconda prova WSL (evento 320 = Lexus Pipe Pro 2025, trovate dalla 0.3)
EVENTO_WSL2 = "/events/2025/ct/320/lexus-pipe-pro/results"
PAGINE_WSL2 = [
    ("donne_statEventId_4771", "?statEventId=4771"),
    ("uomini_tabellone_roundId_24741", "?roundId=24741"),
    ("tutti_i_turni_showAll", "?showAll=1"),
    ("dettaglio_heat_104704", "?heatId=104704"),
]


def prova_wsl2(rapporto):
    rapporto.append("")
    rapporto.append("=" * 70)
    rapporto.append("4. WSL · seconda prova sull'evento 320 (4 richieste, pagine in pagine_wsl/)")
    rapporto.append("=" * 70)
    global PAUSA
    pausa_isa, PAUSA = PAUSA, PAUSA_WSL
    for nome, coda in PAGINE_WSL2:
        r = scarica(BASE_WSL + EVENTO_WSL2 + coda)
        if r is None:
            rapporto.append(f"- {nome}: errore di rete")
            continue
        salva_wsl(nome, r.text)
        rapporto.append(descrivi_wsl(nome, r))
        # Quante volte compaiono le schede uomini e donne nei dati della pagina
        rapporto.append(f"    \"tour_codes\":\"MCT\" {r.text.count('tour_codes\":\"MCT')} · "
                        f"\"tour_codes\":\"WCT\" {r.text.count('tour_codes\":\"WCT')}")
    PAUSA = pausa_isa


# ---------------------------------------------------------------------------
# 5. PROGRAMMA PRINCIPALE
# ---------------------------------------------------------------------------

def main():
    filtro = (os.environ.get("SOLO_EVENTO") or "").strip()
    # Tolleranza: se nel campo è stato scritto anche il nome («solo_evento = 2026»)
    filtro = re.sub(r"(?i)^\s*solo_evento\s*[:=]\s*", "", filtro).strip(" '\"")
    inizio = datetime.now()
    rapporto = [f"SONDA SURFING {VERSIONE} · {inizio:%d/%m/%Y %H:%M} (UTC del server)",
                f"Filtro SOLO_EVENTO: {filtro or '(nessuno)'}", ""]
    righe = []

    parti = [x.strip().lower() for x in (os.environ.get("PARTI") or "isa,pdf").split(",")]
    rapporto.append(f"Parti richieste: {', '.join(parti)}")
    if "isa" in parti:
        prova_surfscores(rapporto, righe, filtro)
    if "pdf" in parti:
        prova_pdf(rapporto)
    if "wsl" in parti:
        prova_wsl(rapporto)
    if "wsl2" in parti:
        prova_wsl2(rapporto)

    # Controllo doppioni sull'ID univoco
    ids = [r["ID univoco"] for r in righe]
    doppi = len(ids) - len(set(ids))
    rapporto += ["", "=" * 70, "RIEPILOGO", "=" * 70,
                 f"Righe surfista lette da surfscores: {len(righe)}",
                 f"ID univoci ripetuti: {doppi}",
                 f"Richieste fatte: {RICHIESTE['fatte']} (errori di rete {RICHIESTE['errori']})",
                 f"Durata: {(datetime.now() - inizio).seconds} s"]

    with open("rapporto_surfing.txt", "w", encoding="utf-8") as f:
        f.write("\n".join(rapporto) + "\n")
    if righe:
        with open("prova_surfing.csv", "w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(righe[0].keys()), delimiter=";")
            w.writeheader()
            w.writerows(righe)
    print("\n".join(rapporto))
    return 0


if __name__ == "__main__":
    sys.exit(main())
