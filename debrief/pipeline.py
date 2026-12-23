"""Pipeline: recupero -> scarti -> assegnazione area -> deduplica -> scalini -> punteggio.

Uso:
  python -m debrief.pipeline --seen pmid_gia_usciti.txt --out candidati.json
  python -m debrief.pipeline --date 2026-11-02 --now 2026-11-02T09:30 ...   (backtest)

Il modello (scheduled task) riceve candidati.json e fa solo la parte editoriale:
titoli in italiano, take-home, rilevanza, trial, contesto, scrittura nel database.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import pathlib
import sys
from zoneinfo import ZoneInfo

import yaml

from . import fetch, rules

ROOT = pathlib.Path(__file__).resolve().parent.parent
ROMA = ZoneInfo("Europe/Rome")
ESPRESSIONI = {3: "nelle ultime 72 ore", 7: "nell'ultima settimana", 10: "negli ultimi 10 giorni",
               14: "nelle ultime due settimane", 21: "nelle ultime tre settimane",
               28: "nell'ultimo mese"}


def load_cfg(path: pathlib.Path | None = None) -> dict:
    with open(path or ROOT / "config.yaml") as f:
        cfg = yaml.safe_load(f)
    # chiavi numeriche dei pesi come float
    for a in cfg["aree"].values():
        a["termini"] = {float(k): v for k, v in a["termini"].items()}
    cfg["emivita_ore"] = {int(k): v for k, v in cfg["emivita_ore"].items()}
    return cfg


def etichetta_scalino(n: int) -> str:
    return "72h" if n == 3 else f"{n} giorni"


def finestra(date: dt.date, n: int, iniziale: int) -> str:
    da = date - dt.timedelta(days=n - 1)
    s = f"EDAT {da:%Y/%m/%d} → {date:%Y/%m/%d} ({etichetta_scalino(n)}"
    if n != iniziale:
        s += f", allargata da {etichetta_scalino(iniziale)}"
    return s + ")"


def recupera(journals_sets: list[list[str]], d_from: dt.date, d_to: dt.date,
             log: dict, chiave: str) -> list[dict]:
    pmids: set[str] = set()
    for js in journals_sets:
        ids = fetch.esearch(fetch.journal_query(js), d_from, d_to)
        log.setdefault(chiave, []).append(len(ids))
        pmids |= set(ids)
    recs = fetch.efetch(sorted(pmids))
    log[f"{chiave}_unione"] = len(pmids)
    log[f"{chiave}_metadati"] = len(recs)
    return recs


def query_base(cfg: dict) -> list[list[str]]:
    """Le query di riviste del recupero di base: tutte tranne le supplementari (A, B, C...)."""
    return [v for k, v in cfg["query"].items() if k != "supplementare"]


def verifica_sigle(cfg: dict, d_from: dt.date, d_to: dt.date, unione: int) -> dict:
    """La somma dei conteggi per rivista deve coincidere con l'unione (riviste disgiunte)."""
    js = [j for q in query_base(cfg) for j in q]
    per = {j: fetch.count(f'"{j}"[Journal]', d_from, d_to) for j in js}
    zero = [j for j, c in per.items() if c == 0]
    non_risolte = [j for j in zero if fetch.count(f'"{j}"[Journal]') < 100]
    # 02/12/2026: una rivista a zero con lavori indicizzati negli ultimi 120 giorni ha la sigla
    # giusta e deposita a lotti (Ann Coloproctol, J Anus Rectum Colon, Int J Surg): non è un errore
    lotti = {j: fetch.count(f'"{j}"[Journal]', d_to - dt.timedelta(days=119), d_to)
             for j in zero if j not in non_risolte}
    return {"somma_per_rivista": sum(per.values()), "unione": unione,
            "coincide": sum(per.values()) == unione, "riviste_a_zero": zero,
            "sigle_sospette": non_risolte,
            "riviste_a_lotti": {j: c for j, c in lotti.items() if c > 0},
            "riviste_ferme_120_giorni": [j for j, c in lotti.items() if c == 0]}


def applica_limite_fascicolo(cand: list[dict], top_n: int, massimo: int | None) -> tuple[list, list]:
    """02/12/2026: top-N con al più 'massimo' lavori dallo stesso fascicolo. Gli esclusi vanno fra
    le riserve col segnale 'limite_fascicolo'; se il pool non basta a riempire la top-N, rientrano
    nell'ordine di score. Restituisce (top, resto) con il resto ordinato per score."""
    if not massimo:
        return cand[:top_n], cand[top_n:]
    top, spostati, conta = [], [], {}
    i = 0
    while i < len(cand) and len(top) < top_n:
        c = cand[i]
        k = rules.chiave_fascicolo(c)
        if conta.get(k, 0) >= massimo:
            spostati.append(c)
        else:
            top.append(c)
            conta[k] = conta.get(k, 0) + 1
        i += 1
    resto = cand[i:]
    while spostati and len(top) < top_n:        # pool insufficiente: rientrano
        top.append(spostati.pop(0))
    scelti = {id(c) for c in top}
    top = [c for c in cand if id(c) in scelti]   # ordine di partenza: i nuovi prima delle riprese
    for c in spostati:
        c["segnali"] = sorted(set(c["segnali"]) | {"limite_fascicolo"})
    resto = sorted(spostati + resto, key=lambda c: (-c["score"], c["pmid"]))
    return top, resto


def prepara(recs: list[dict], cfg: dict, now_naive: dt.datetime) -> list[dict]:
    out = []
    for r in recs:
        if r["edat"] and dt.datetime.fromisoformat(r["edat"]) > now_naive:
            continue  # backtest: non ancora indicizzato all'ora di esecuzione
        r["scarto"] = rules.scarto(r, cfg)
        r.update(rules.classifica(r, cfg))
        r["n_pazienti"] = rules.n_pazienti(r, cfg)
        r["segnali"] = rules.segnali(r, cfg)
        r["doi_plausibile"] = rules.doi_plausibile(r)
        out.append(r)
    return out


def riammessi(pool: list[dict], seen_date: dict[str, str], date: dt.date, usati: set[str],
              cfg: dict) -> list[dict]:
    """30/11/2026: PMID già usciti ma in un'edizione di almeno 'dopo_giorni' giorni fa.
    Ultima uscita = la data più recente fra le edizioni lette; senza date nessuna riammissione."""
    ra = cfg.get("riammissione") or {}
    soglia = date - dt.timedelta(days=ra.get("dopo_giorni", 10**6))
    out = []
    for r in pool:
        d = seen_date.get(r["pmid"])
        if d and r["pmid"] not in usati and dt.date.fromisoformat(d[:10]) <= soglia:
            out.append({**r, "gia_uscito_il": d[:10]})
    return out


def run(date: dt.date, now: dt.datetime, seen: set[str], cfg: dict,
        verifica: bool = False, seen_date: dict[str, str] | None = None) -> dict:
    now_naive = now.astimezone(ROMA).replace(tzinfo=None)
    log: dict = {}
    base_from = date - dt.timedelta(days=13)
    recs = prepara(recupera(query_base(cfg), base_from, date, log, "base"),
                   cfg, now_naive)
    if verifica:
        log["verifica_sigle"] = verifica_sigle(cfg, base_from, date, log["base_unione"])
    by_pmid = {r["pmid"]: r for r in recs}
    usati: set[str] = set()
    aree_out = {}
    f = cfg["formula"]
    # 23/12/2026: esclusioni per pertinenza per PMID (config esclusioni_pmid)
    esclusioni = {str(k): v for k, v in (cfg.get("esclusioni_pmid") or {}).items()}
    # 23/12/2026: segnali che non contano per fermare l'allargamento (minimo_area_esclude_segnali)
    deboli = set(f.get("minimo_area_esclude_segnali") or [])
    esclusi_trovati: dict[str, str] = {}
    for key, area in cfg["aree"].items():
        scalini = area["scalini"]
        supplementare_fatto = False
        tentativi = []
        for n in scalini:
            if n > 14 and not supplementare_fatto:
                extra = recupera([cfg["query"]["supplementare"][key]],
                                 date - dt.timedelta(days=27), date - dt.timedelta(days=14),
                                 log, f"supplementare_{key}")
                for r in prepara(extra, cfg, now_naive):
                    by_pmid.setdefault(r["pmid"], r)
                supplementare_fatto = True
            da = date - dt.timedelta(days=n - 1)
            in_fin = [r for r in by_pmid.values() if r["area"] == key and r["edat"]
                      and dt.date.fromisoformat(r["edat"][:10]) >= da]
            scartati = [r for r in in_fin if r["scarto"]]
            esclusi = [r for r in in_fin if not r["scarto"] and r["pmid"] in esclusioni]
            for r in esclusi:
                esclusi_trovati[r["pmid"]] = esclusioni[r["pmid"]]
            dedup = [r for r in in_fin if not r["scarto"] and r["pmid"] in seen
                     and r["pmid"] not in esclusioni]
            validi = [r for r in in_fin if not r["scarto"] and r["pmid"] not in seen
                      and r["pmid"] not in usati and r["pmid"] not in esclusioni]
            forti = [r for r in validi if not deboli & set(r.get("segnali") or [])]
            tentativi.append({"scalino": n, "in_finestra": len(in_fin),
                              "scarti_obbligatori": len(scartati),
                              "esclusi_pertinenza": len(esclusi), "gia_usciti": len(dedup),
                              "selezionabili": len(validi),
                              "selezionabili_per_minimo": len(forti)})
            if len(forti) >= f["minimo_area"]:
                break
        ripresi = []
        ra = cfg.get("riammissione") or {}
        if len(validi) < f["minimo_area"] and key in ra.get("aree", []) and seen_date:
            ripresi = riammessi(dedup, seen_date, date, usati, cfg)
            for r in ripresi:
                r["segnali"] = rules.segnali(r, cfg)
            tentativi[-1]["riammissibili"] = len(ripresi)
        cand, cand_r = [], []
        for r in validi + ripresi:
            kw = r["punteggi_aree"][key]
            p = rules.punteggio(r, kw, n, now_naive, cfg)
            c = {**{k: r[k] for k in ("pmid", "doi", "titolo_en", "abstract", "rivista",
                                       "rivista_sigla", "tipi", "edat", "autori",
                                       "segnali", "doi_plausibile", "aree_secondarie")},
                 "volume": r.get("volume", ""), "fascicolo": r.get("fascicolo", ""),
                 "termini": r["termini"], "keyword": kw, **p}
            c["segnali"] = list(c["segnali"])
            if r.get("gia_uscito_il"):
                c["gia_uscito_il"] = r["gia_uscito_il"]
                cand_r.append(c)
            else:
                cand.append(c)
        cand.sort(key=lambda c: (-c["score"], c["pmid"]))
        # i nuovi vengono sempre prima; le riprese solo a completare fino a 'minimo_area'
        cand_r.sort(key=lambda c: (-c["score"], c["pmid"]))
        n_r = min(ra.get("massimo", 0), max(0, f["minimo_area"] - len(cand)))
        cand = cand + cand_r[:n_r]
        top, resto = applica_limite_fascicolo(cand, f["top_n"], f.get("massimo_per_fascicolo"))
        for i, c in enumerate(top, 1):
            c["rank"] = i
            usati.add(c["pmid"])
        extra = resto[: f["candidati_extra"]]
        oltre14 = [c["pmid"] for c in top if c["edat"] and
                   (date - dt.date.fromisoformat(c["edat"][:10])).days >= 14]
        aree_out[key] = {
            "area": key, "areaLabel": area["label"], "scalino_giorni": n,
            "scalino_iniziale": scalini[0],
            "finestra": finestra(date, n, scalini[0]),
            "espressione_sintesi": ESPRESSIONI[n],
            "tetto_raggiunto": n == scalini[-1],
            "valutati": len(validi), "selezionati": len(top),
            "tentativi_scalini": tentativi,
            "pmid_oltre_14_giorni": oltre14,
            "pmid_ripresi": [c["pmid"] for c in top if c.get("gia_uscito_il")],
            "pmid_limite_fascicolo": [c["pmid"] for c in resto if "limite_fascicolo" in c["segnali"]],
            "articoli": top, "riserve": extra,
        }
    scarti_tot = sum(1 for r in by_pmid.values() if r["scarto"])
    dedup_tot = sum(1 for r in by_pmid.values() if r["pmid"] in seen and not r["scarto"]
                    and r["area"])
    return {
        "data_edizione": date.isoformat(), "generato": now.isoformat(),
        "recupero": log, "record_totali": len(by_pmid), "scarti_obbligatori": scarti_tot,
        "scartati_deduplica": dedup_tot, "pmid_gia_usciti_in_input": len(seen),
        "esclusi_pertinenza": esclusi_trovati,
        "aree": aree_out,
    }


def leggi_seen_date(d: pathlib.Path) -> dict[str, str]:
    """PMID -> data dell'ultima edizione in cui è uscito, da una cartella di documenti di
    edizione. Accetta il documento nudo ({"data": "AAAA-MM-GG", "articoli": [...]}) o
    incapsulato ({"data": {...}})."""
    out: dict[str, str] = {}
    for f in d.rglob("*.json"):
        doc = json.loads(f.read_text())
        if isinstance(doc.get("data"), dict):
            doc = doc["data"]
        data = str(doc.get("data") or "")
        for a in doc.get("articoli") or []:
            if a.get("pmid"):
                p = str(a["pmid"]).strip()
                out[p] = max(out.get(p, ""), data)
    return out


def leggi_seen_dir(d: pathlib.Path) -> set[str]:
    return set(leggi_seen_date(d))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", help="data edizione AAAA-MM-GG (default: oggi a Roma)")
    ap.add_argument("--now", help="ISO, ora di Roma (default: adesso)")
    ap.add_argument("--seen", help="file con i PMID già pubblicati, uno per riga")
    ap.add_argument("--seen-dir", help="cartella con i documenti JSON delle edizioni (out_dir di "
                    "ArtifactData): si leggono tutti gli articoli[].pmid")
    ap.add_argument("--out", default="candidati.json")
    ap.add_argument("--verifica-sigle", action="store_true")
    a = ap.parse_args(argv)
    now = dt.datetime.fromisoformat(a.now).replace(tzinfo=ROMA) if a.now \
        else dt.datetime.now(ROMA)
    date = dt.date.fromisoformat(a.date) if a.date else now.date()
    seen = set()
    seen_date: dict[str, str] = {}
    if a.seen:
        seen = {l.strip() for l in open(a.seen) if l.strip()}
    if a.seen_dir:
        seen_date = leggi_seen_date(pathlib.Path(a.seen_dir))
        seen |= set(seen_date)
        print(f"seen: {len(seen)} PMID", file=sys.stderr)
    res = run(date, now, seen, load_cfg(), a.verifica_sigle, seen_date)
    pathlib.Path(a.out).write_text(json.dumps(res, ensure_ascii=False, indent=1))
    for k, v in res["aree"].items():
        print(f'{k:13s} {v["finestra"]:55s} sel {v["selezionati"]}  valutati {v["valutati"]}')
    print(f'record {res["record_totali"]}  scarti {res["scarti_obbligatori"]}  '
          f'dedup {res["scartati_deduplica"]}', file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
