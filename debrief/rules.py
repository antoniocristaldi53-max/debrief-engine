"""Regole deterministiche: scarti obbligatori, assegnazione all'area, punteggio."""
from __future__ import annotations

import datetime as dt
import re
from functools import lru_cache

# Prefissi DOI plausibili per rivista (controllo del PASSO 3)
DOI_PREFISSI = {
    "Ann Surg": ["10.1097"], "JAMA Surg": ["10.1001"], "Br J Surg": ["10.1093", "10.1002"],
    "Ann Surg Oncol": ["10.1245"], "Surgery": ["10.1016"], "N Engl J Med": ["10.1056"],
    "Lancet": ["10.1016"], "Lancet Oncol": ["10.1016"], "Lancet Gastroenterol Hepatol": ["10.1016"],
    "J Hepatol": ["10.1016"], "Gastroenterology": ["10.1053"], "Gut": ["10.1136"],
    "HPB (Oxford)": ["10.1016"], "Hernia": ["10.1007"], "Ann Surg Treat Res": ["10.4174"],
    "Dis Colon Rectum": ["10.1097"], "Gastric Cancer": ["10.1007"], "Surg Endosc": ["10.1007"],
    "World J Surg": ["10.1002", "10.1007"], "J Gastrointest Surg": ["10.1016", "10.1007"],
    "Int J Surg": ["10.1097", "10.1016"], "Am J Surg": ["10.1016"], "Eur J Surg Oncol": ["10.1016"],
    "Pancreatology": ["10.1016"], "Liver Int": ["10.1111"], "Surg Oncol": ["10.1016"],
    "J Am Coll Surg": ["10.1097"], "Colorectal Dis": ["10.1111"], "Dis Esophagus": ["10.1093"],
    "Obes Surg": ["10.1007"], "Tech Coloproctol": ["10.1007"], "J Surg Oncol": ["10.1002"],
    "Updates Surg": ["10.1007"], "Langenbecks Arch Surg": ["10.1007"], "BJS Open": ["10.1093"],
    "Int J Colorectal Dis": ["10.1007"], "Surg Innov": ["10.1177"],
    # 16/11/2026, prefissi verificati su E-utilities
    "J Hepatobiliary Pancreat Sci": ["10.1002"], "Surg Obes Relat Dis": ["10.1016"],
    "J Abdom Wall Surg": ["10.3389"], "Ann Coloproctol": ["10.3393"],
    "Ann Gastroenterol Surg": ["10.1002"], "BMC Surg": ["10.1186"], "Am Surg": ["10.1177"],
    "ANZ J Surg": ["10.1111"], "Ann R Coll Surg Engl": ["10.1308"], "Can J Surg": ["10.1503"],
    "J Robot Surg": ["10.1007"], "J Laparoendosc Adv Surg Tech A": ["10.1089", "10.1177"],
    # 24/11/2026
    "J Anus Rectum Colon": ["10.23922"],
    # 27/11/2026, prefissi verificati su E-utilities
    "J Crohns Colitis": ["10.1093"], "J Surg Res": ["10.1016"],
}

# 06/12/2026, PMID 43142641 (Ann Surg, Medicaid e carcinoma esofageo): «Guideline-concordant
# Therapy» nel titolo dava il peso 1,2 a uno studio di coorte. «guideline-» seguito da trattino è
# un aggettivo composto (concordant, directed, based...), non una linea guida.
# 18/12/2026, PMID 43203391 (Obes Surg): «Psychological Evaluation Follow-Up Recommendations,
# Sociodemographic Factors...» dava il peso 1,2 a una coorte retrospettiva. «recommendations» da
# sola indica anche i consigli dati al paziente: conta solo come raccomandazioni di pratica,
# cioè seguita da for/on/from/of the/by/regarding o preceduta da un qualificatore di pratica.
RACCOMANDAZIONI = (r"recommendations\s+(?:for|on|from|of\s+the|by|regarding)|"
                   r"(?:evidence-based|clinical|practice|expert|consensus|joint|society|"
                   r"international|national|updated)\s+recommendations")
LINEA_GUIDA_TITOLO = re.compile(
    r"\b(guidelines?(?!-)|consensus statement|consensus conference|delphi consensus|"
    r"position statement|" + RACCOMANDAZIONI + r")\b", re.I)
LINEA_GUIDA_NO = re.compile(r"\b(adherence|adherent|compliance|compliant|concordance|concordant|"
                            r"discordant|implementation of)\b", re.I)
# 01/12/2026: parole che nel titolo indicano una linea guida vera (raccomandazioni di pratica),
# distinte dalle sole parole di consenso, che possono riguardare anche una metrica
LINEA_GUIDA_PRATICA = re.compile(r"\b(guidelines?|position statement|" + RACCOMANDAZIONI + r")\b", re.I)


# 01/12/2026: numerosità dello studio dall'abstract. Numero (anche con separatori delle migliaia:
# 24,392 / 24 392 / 24.392, o in lettere fino a novantanove: «Six patients») seguito entro tre
# parole da un sostantivo di unità clinica, oppure «n = 1,253», oppure il denominatore di una
# frazione fra parentesi («14.3% (47/329)»). Il totale è il massimo: per una metanalisi è il
# campione aggregato, per una coorte il campione prima dell'appaiamento. Esclusi tempi e misure
# fra numero e sostantivo, i tassi («per 100,000 persons»), gli anni («in 2019 patients») e i
# numeri approssimati, che di solito sono il volume del centro («nearly 1,000 esophageal
# resections» in una serie di 7 pazienti, PMID 43043466).
_SEP = "[,    ]"
_CIFRE = r"\d{1,3}(?:" + _SEP + r"\d{3})+|\d{1,3}(?:\.\d{3})+(?!\d)|\d+"
_UNITA_LETTERE = {w: i for i, w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen "
    "fifteen sixteen seventeen eighteen nineteen".split())}
_DECINE = {w: 10 * (i + 2) for i, w in enumerate(
    "twenty thirty forty fifty sixty seventy eighty ninety".split())}
_LETTERE = (r"(?:" + "|".join(_DECINE) + r")(?:-(?:" + "|".join(list(_UNITA_LETTERE)[1:10]) + r"))?"
            r"|" + "|".join(sorted(_UNITA_LETTERE, key=len, reverse=True)))
# 22/12/2026: le cifre non devono essere attaccate a lettere, trattini o decimali. PMID 43197458
# (JAMA Surg, 2.350.768 pazienti): «GLP-1 RAs in Adults» nel titolo dava n_pazienti = 1; PMID
# 43193719 (eCura-C2, 105 pazienti): «eCura-C2 gastric cancer patients» dava 2; PMID 43195246 (note
# operatorie da LLM): «4.53 for standard cases» e «3.89 in high-complexity cases» davano 53 e 89.
_NUM = (r"((?<![A-Za-z0-9_.,-])(?:" + _CIFRE + r")|(?<![A-Za-z-])(?:" + _LETTERE
        + r")(?![A-Za-z]))")
_UNITA = (r"patients|participants|subjects|individuals|cases|procedures|operations|repairs|"
          r"resections|hernias|adults|women|men|children|persons|people|invitees|recipients|"
          r"donors|survivors|hepatectomies|gastrectomies|esophagectomies|colectomies|"
          r"pancreatoduodenectomies|pancreaticoduodenectomies|cholecystectomies|appendectomies|"
          r"admissions|encounters|episodes|hospitalizations|discharges|reports|records|"
          r"candidates|veterans|beneficiaries|enrollees|controls|"
          # 08/12/2026, PMID 43147517 (Updates Surg, fistola tracheo-esofagea tipo H): «Nine
          # neonates (6 males, 3 females)» non era un'unità e n_pazienti prendeva «T1 (n = 5)»
          r"neonates|newborns|infants|"
          # 10/12/2026, PMID 43158778 (Ann Surg Oncol, MMC in HIPEC): «retrospectively reviewed
          # 105 charts» e PMID 43154425 (J Gastrointest Surg, ernie professionali): «5,779
          # occupational hernia claims from 5,169 claimants» lasciavano n_pazienti vuoto
          r"charts|claims|claimants|"
          # 06/12/2026, PMID 43142718 (JACS, esofagogramma di routine): l'unità era l'esame,
          # «1,479 postoperative studies», e n_pazienti prendeva «Two patients» (i falsi negativi)
          r"esophagrams|esophagograms|oesophagograms|(?:postoperative|contrast|imaging|"
          r"radiographic|radiologic|fluoroscopic) studies|"
          # 28/12/2026, PMID 43139491 (Can J Surg, aperta vs laparoscopica in British Columbia):
          # «30 207 open and 21 238 laparoscopic surgeries» non era un'unità
          r"surgeries|"
          r"Canadians|Americans|Europeans|Koreans|Japanese|Chinese|Danes|Swedes|Norwegians|Finns")
_DEMONIMI = r"Canadians|Americans|Europeans|Koreans|Japanese|Chinese|Danes|Swedes|Norwegians|Finns"
_TEMPO = r"(?:months?|years?|days?|weeks?|hours?|minutes?|mg|ml|cm|mm|kg|%)"
_INTERMEDIE_NO = (r"of|groups?|cohorts?|arms?|types?|categories|centers?|centres?|hospitals?|"
                  r"institutions?|studies|trials?|countries|times|subgroups?")
# 09/12/2026, PMID 43149802 (Surg Endosc, workflow Harmonic): «255 consecutive single-surgeon
# robotic distal gastrectomies» ha quattro parole fra numero e unità e n_pazienti prendeva il
# sottogruppo «Fusion (n = 143)». «consecutive» subito dopo il numero non conta fra le tre.
_CONSECUTIVI = r"(?:consecutive\s+)?"
_INTERMEDIE = (r"(?:(?!" + _TEMPO + r"\b|(?:" + _INTERMEDIE_NO
               + r")\b)[A-Za-z][A-Za-z-]*\s+){0,3}?")
_N_UNITA = re.compile(_NUM + r"\s+" + _CONSECUTIVI + _INTERMEDIE + r"(?:"
                      + _UNITA + r")\b(?!-)", re.I)
# 09/12/2026, PMID 43153078 (Hernia, VHA): «ventral hernia repair (VHR) ... Among 215,647 VHR»
# lasciava n_pazienti vuoto. Una sigla definita dall'abstract su un'unità clinica («repair (VHR)»,
# «pancreatoduodenectomy (PD)») vale come unità: «215,647 VHR», «1,203 PDs».
_UNITA_SINGOLARI = sorted({w[:-3] + "y" if w.endswith("ies") else w[:-1]
                           for w in _UNITA.split("|") if re.fullmatch(r"[a-z]+s", w)}
                          | {w for w in _UNITA.split("|") if re.fullmatch(r"[a-z]+s", w)},
                          key=len, reverse=True)
_DEF_SIGLA = re.compile(r"\b(?:" + "|".join(_UNITA_SINGOLARI) + r")\s*\(\s*([A-Z]{2,6})s?\s*\)", re.I)
# 09/12/2026, PMID 43149866 (Obes Surg, sleeve): «screened 384 patients ...; 336 were included»
# dava 384. Il numero preceduto da «screened» è lo screening; se nelle frasi successive c'è
# «N were included/enrolled/analyzed», quello è il campione.
_SCREENING_PRIMA = re.compile(r"\bscreened\s*$", re.I)
_INCLUSI_DOPO = re.compile(r"(?<![\d.,/])(" + _CIFRE + r")\s+(?:[A-Za-z-]+\s+){0,2}?(?:were|was)\s+"
                           r"(?:finally\s+)?(?:included|enrol?led|analy[sz]ed|eligible)\b", re.I)
# 04/12/2026, PMID 43126982: «between March 2020 and January 2023 at Zhejiang Provincial People's
# Hospital» dava n_pazienti = 2023 (anno preceduto dal mese, «People» letto come unità)
_MESE = (r"\b(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|"
         r"sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)")
# 04/12/2026, PMID 43132088 (EFFICACI): «165 patients were assessed for eligibility and 151 were
# enrolled» dava 165; i valutati per l'eleggibilità non sono il campione
_SCREENING = re.compile(r"\s*(?:\([^)]{0,30}\)\s*)?(?:were\s+|was\s+|had\s+been\s+)?"
                        r"(?:assessed|screened|evaluated|considered|reviewed)\s+for\s+"
                        r"(?:eligibility|inclusion|enrol?ment)\b|\s*(?:were\s+)?screened\b", re.I)
_N_UGUALE = re.compile(r"\b[nN]\s*=\s*(" + _CIFRE + r")")
_FRAZIONE = re.compile(r"\(\s*(" + _CIFRE + r")\s*/\s*(" + _CIFRE + r")\s*\)")
# 02/12/2026: frazione seguita dalla percentuale fra parentesi, «29/185 (15.7%)» (PMID 43114353,
# n_pazienti vuoto con 185 pazienti nell'abstract)
_FRAZIONE_PERC = re.compile(r"(?<![\d/.,])(" + _CIFRE + r")\s*/\s*(" + _CIFRE
                            + r")\s*\(\s*\d+(?:[.,]\d+)?\s*%")
# appaiamento: frasi con matching/PSM/pairs, esclusa la parte «before matching»
# 28/12/2026, PMID 43139491 (Can J Surg, 51.445 interventi): «including 24 pairs of the most common
# abdominal surgeries performed both open and laparoscopically» dava n_pazienti = 48 e il segnale
# piccola_serie. «pairs of» seguito entro cinque parole da interventi, tecniche, centri o variabili
# è un insieme di categorie confrontate, non coppie di pazienti appaiati.
_COPPIE_DI_CATEGORIE = (r"(?!\s+of\s+(?:[A-Za-z-]+\s+){0,5}?(?:surger|procedur|operation|intervention|"
                        r"technique|approach|hospital|cent(?:er|re)|institution|code|variable|"
                        r"diagnos|condition))")
_APPAIAMENTO = re.compile(r"match(?:ed|ing)|\bPSM\b|\bpairs\b" + _COPPIE_DI_CATEGORIE + r"|\bIPTW\b",
                          re.I)
_COPPIE = re.compile(r"(" + _CIFRE + r")\s+(?:well-)?(?:matched\s+)?pairs\b" + _COPPIE_DI_CATEGORIE,
                     re.I)
# stesso PMID: «data from 30 207 open and 21 238 laparoscopic surgeries» dava solo il secondo
# braccio. Due numeri con un aggettivo ciascuno, uniti da «and» e seguiti dall'unità, valgono come
# candidato somma (il totale resta il massimo dei candidati).
_DUE_GRUPPI_E = re.compile(
    r"(?<![\d.,/])(" + _CIFRE + r")\s+(?!" + _TEMPO + r"\b)([A-Za-z-]+)\s+and\s+(" + _CIFRE + r")\s+"
    + _CONSECUTIVI + _INTERMEDIE + r"(?:" + _UNITA + r")\b(?!-)", re.I)
_OGNI_GRUPPO = re.compile(_NUM + r"\s+(?:[A-Za-z-]+\s+){0,4}?(?:in each (?:group|cohort|arm)\b|each\b)", re.I)


_ESCLUSI_IN = re.compile(r"\b(?:excluded|withdrawn|dropped|lost|ineligible)\b", re.I)
_ESCLUSI_DOPO = re.compile(r"\s+(?:were|was)\s+(?:subsequently\s+|later\s+)?"
                           r"(?:excluded|withdrawn|lost)\b", re.I)
_PERC_DOPO = re.compile(r"\s*\(\s*(\d+(?:[.,]\d+)?)\s*%\s*\)")
_VOLUME_DOPO = re.compile(r"\s*(?:/\s*(?:year|yr|annum|month)\b|per\s+(?:year|annum|month)\b|"
                          r"a\s+year\b|annually\b|each\s+year\b)", re.I)


def _intero(s: str) -> int:
    t = s.lower()
    if t in _UNITA_LETTERE:
        return _UNITA_LETTERE[t]
    if t.split("-")[0] in _DECINE:
        d, _, u = t.partition("-")
        return _DECINE[d] + (_UNITA_LETTERE.get(u, 0) if u else 0)
    return int(re.sub(r"[,.    ]", "", s))


def _numeri_con_unita(text: str, con_posizione: bool = False,
                      lettere_ovunque: bool = False) -> list:
    vals = []
    sigle = sorted({s.upper() for s in _DEF_SIGLA.findall(text)}, key=len, reverse=True)
    corrispondenze = list(_N_UNITA.finditer(text))
    if sigle:
        n_sigla = re.compile(r"(" + _CIFRE + r")\s+" + _CONSECUTIVI + r"(?:" + "|".join(sigle)
                             + r")s?\b(?![-(])")
        corrispondenze += list(n_sigla.finditer(text))
    for m in corrispondenze:
        pre = text[max(0, m.start() - 14):m.start()].lower()
        if _SCREENING_PRIMA.search(pre):
            inc = _INCLUSI_DOPO.search(text, m.end(), m.end() + 250)
            if inc:
                v = _intero(inc.group(1))
                vals.append((v, inc.start(), inc.end(), inc.group(0)) if con_posizione else v)
            continue
        # 22/12/2026, PMID 43209045 (miRNA nel carcinoma biliare): «in the remaining 56 patients»
        # è il sottoinsieme di un'analisi di sensibilità, non il campione (15 pazienti appaiati)
        if re.search(r"\bremaining\s*$", pre):
            continue
        # 23/12/2026, PMID 43224286 (BMC Surg, RCT dexmedetomidina): «imputations for the 11
        # excluded patients (11.2%)» dava n_pazienti = 11. Gli esclusi, ritirati o persi non sono
        # il campione; con la percentuale fra parentesi danno il denominatore (11/0,112 = 98).
        if _ESCLUSI_IN.search(m.group(0)) or _ESCLUSI_DOPO.match(text, m.end()):
            perc = _PERC_DOPO.match(text, m.end()) or (
                _ESCLUSI_DOPO.match(text, m.end())
                and _PERC_DOPO.match(text, _ESCLUSI_DOPO.match(text, m.end()).end()))
            if perc and m.group(1)[0].isdigit():
                p = float(perc.group(1).replace(",", "."))
                if 0 < p < 100:
                    v = round(_intero(m.group(1)) * 100 / p)
                    vals.append((v, m.start(), m.end(), m.group(0)) if con_posizione else v)
            continue
        # 25/12/2026, PMID 43237062 (Am Surg, gravidanza e stomia, NIS): «1 in 20,000 women with
        # an ostomy become pregnant» dava n_pazienti = 20.000 e il segnale grande_coorte. «1 in N»
        # è una frequenza citata in introduzione, non il campione.
        if re.search(r"\b(?:1|one)\s+(?:in|out of|of every)\s*$", pre):
            continue
        # stesso PMID: tolta la frequenza, «Between 750,000 and 1 million people» dava 1 (il
        # moltiplicatore non è letto) e il segnale piccola_serie. «N million/billion» è una stima
        # di popolazione o un campione pesato, non i pazienti analizzati.
        if re.match(r"\S+\s+(?:million|billion)\b", m.group(0), re.I):
            continue
        if re.search(r"\b(per|every)\s*$", pre) \
                or re.search(r"\b(nearly|approximately|about|around|roughly)\s*$", pre):
            continue
        # 24/12/2026, PMID 43233396 (BJS, programma SMART su 20 pazienti): «at 100 cases/year»
        # è il volume annuo del modello economico e dava n_pazienti = 100. Un numero seguito da
        # «/year», «per year», «annually» è un volume, non il campione.
        if _VOLUME_DOPO.match(text, m.end()):
            continue
        v = _intero(m.group(1))
        if not m.group(1)[0].isdigit():
            # in lettere solo a inizio frase («Fourteen patients were included»): a metà frase
            # è di solito un sottogruppo («in seven patients»)
            if not lettere_ovunque and not re.search(r"(^|[.:;]\s*|\n\s*)$", text[:m.start()]):
                continue
            molt = re.match(r"\S+\s+(hundred|thousand)\b(?:\s+and)?(?:\s+(" + _LETTERE + r")(?![A-Za-z]))?",
                            m.group(0), re.I)
            if molt:
                v *= 100 if molt.group(1).lower() == "hundred" else 1000
                if molt.group(2):
                    v += _intero(molt.group(2))   # «one hundred and twenty-five»
        if 1900 <= v <= 2035 and (
                re.search(r"\b(in|since|from|to|and|through|until)\s*$", pre)
                or re.search(_MESE + r"\.?\s*$", pre)
                or re.search(r"(?:" + _DEMONIMI + r")\s*$", m.group(0))):
            continue   # «in 2019 patients», «2023 Japanese», «January 2023 at ... People»
        if _SCREENING.match(text, m.end()):
            # «165 patients were assessed for eligibility»: valutati, non arruolati; il campione
            # è l'eventuale «151 were enrolled» che segue
            inc = _INCLUSI_DOPO.search(text, m.end(), m.end() + 250)
            if inc:
                v = _intero(inc.group(1))
                vals.append((v, inc.start(), inc.end(), inc.group(0)) if con_posizione else v)
            continue
        vals.append((v, m.start(), m.end(), m.group(0)) if con_posizione else v)
    for m in _N_UGUALE.finditer(text):
        v = _intero(m.group(1))
        vals.append((v, m.start(), m.end(), m.group(0)) if con_posizione else v)
    return vals


_DUE_BRACCI = re.compile(r"\b[nN]\s*=\s*(" + _CIFRE + r")\s*(?:vs\.?|versus|and)\s*[nN]\s*=\s*("
                        + _CIFRE + r")")
# 10/12/2026, PMID 43155306 (Obes Surg, GLP-1 RA prima del RYGB): «comparing patients treated with
# preoperative GLP-1RA (MS group, n=68) versus upfront surgery (S group, n=202)» dava 202, cioè il
# solo braccio di confronto. Due bracci «n = X» separati da versus/vs/compared with nella stessa
# frase valgono come candidato X + Y (il totale resta il massimo dei candidati).
# 11/12/2026, PMID 43167141 (Surg Obes Relat Dis, bariatrica nelle IBD): «Crohn's disease (CD;
# n = 29) or ulcerative colitis (UC; n = 21)» dava 29, il solo sottogruppo Crohn, invece di 50.
# «or» separa categorie alternative come «versus»; la sigla con punto e virgola dentro la
# parentesi del secondo braccio («(UC; n = 21)») non interrompe la frase.
_BRACCI_CONFRONTO = re.compile(
    r"\b[nN]\s*=\s*(" + _CIFRE + r")\b[^.;]{0,80}?\b(?:vs\.?|versus|compared (?:with|to)|or)\s"
    r"[^.;]{0,80}?(?:\b[A-Za-z0-9-]{1,10};\s*)?\b[nN]\s*=\s*(" + _CIFRE + r")\b")
# 11/12/2026, PMID 43162945 (J Abdom Wall Surg, scoping review sull'imaging della parete): «The
# searches identified 1,992 records» dava n_pazienti = 1992 e il segnale grande_coorte. In una
# rassegna della letteratura i record, i report, le citazioni e gli articoli sono unità
# bibliografiche, non pazienti; nei registri («12,345 records from NSQIP») restano il campione.
_RASSEGNA = re.compile(r"systematic review|scoping review|umbrella review|meta-analy|metaanaly|"
                       r"PRISMA|literature search|(?:databases?|literature) (?:were|was) searched|"
                       r"\bsearched\s+(?:the\s+)?(?:PubMed|MEDLINE|Embase|Scopus|Web of Science|Cochrane)",
                       re.I)
_UNITA_BIBLIOGRAFICHE = re.compile(r"\b(?:records|reports|citations|articles)$", re.I)


# 22/12/2026, PMID 43197111 (Ann Surg Oncol, caso singolo di DCP senza ricostruzione venosa):
# «ypT1cN1 (2/41) R0» dava n_pazienti = 41, i linfonodi esaminati, e toglieva il segnale
# case_report. Una frazione subito dopo lo stadio N o seguita da «nodes» è il rapporto linfonodale.
_N_STADIO_PRIMA = re.compile(r"(?:(?:\bT[0-4]|\bT[0-4][a-d]|\b(?:y?p|c)T[0-4][a-d]?|\b)N[0-3][a-c]?|"
                             r"\bnodes?)\s*$")
_NODI_DOPO = re.compile(r"\s*(?:\w+\s+){0,2}?(?:lymph\s+)?nodes?\b", re.I)
# 22/12/2026, PMID 43223826 (Pancreatology, viroma orale): «46 patients with PDAC and 223 healthy
# controls» dava 223, i soli controlli. Casi e controlli nella stessa frase, uniti da «and», valgono
# come candidato somma (la regola esisteva solo nelle frasi di appaiamento).
_CASI_CONTROLLI_GAP = 80
# 22/12/2026, PMID 43216042 (Obes Surg, sleeve ed elastografia): «Of 110 patients who underwent
# surgery ... The analysis included 89 patients» dava 110. Il campione dichiarato come analizzato è
# il campione analizzato; il massimo resta n_totale.
_ANALIZZATI = re.compile(
    r"\b(?:the\s+(?:final\s+)?analysis\s+(?:included|comprised)|(?:were|was)\s+(?:finally\s+)?"
    r"included\s+in\s+the\s+(?:final\s+)?analysis)", re.I)
# 22/12/2026, PMID 43216477 (Surg Oncol, citoriduzione secondaria): «362 patients underwent CRS
# for CRPM. Of these, 246 developed recurrent disease, and 35 (14.2%) underwent sCRS» dava 362,
# l'attività del centro. In una cascata «N patients underwent X. Of these, ... and M (p%)
# underwent Y» il campione analizzato è l'ultimo anello.
_CASCATA = re.compile(r"(" + _CIFRE + r")\s+patients\s+underwent\b[^.]*\.\s+Of\s+(?:these|them),\s+"
                      r"[^.]*?\band\s+(" + _CIFRE + r")\s*\(\s*\d+(?:[.,]\d+)?\s*%\s*\)\s+underwent\b")


# 23/12/2026, PMID 43227565 (PLASTIC-2): «from 41% (82/198) in 2023 to 24% (26/109) in 2024» dava
# n_pazienti = 198, la coorte storica, mentre «In total 109 patients were included» è la coorte di
# studio. Il campione dichiarato come totale degli inclusi vale come campione analizzato.
_INCLUSI_TOTALE = re.compile(
    r"\b(?:in total,?|a total of|overall,?)\s+(" + _CIFRE + r")\s+(?:[A-Za-z-]+\s+){0,2}?"
    r"(?:patients|participants|subjects|individuals)\s+(?:were|was)\s+(?:finally\s+)?"
    r"(?:included|enrol?led|randomi[sz]ed|analy[sz]ed)\b", re.I)


# 24/12/2026, PMID 43233992 (ORACLE, Lancet Oncol): «564 patients were enrolled and screened and
# 240 patients had organoid cultures successfully established and were randomly assigned» dava
# n_pazienti = 564, gli arruolati allo screening. In un RCT il campione analizzato è quello
# randomizzato: l'ultimo numero con unità prima di «randomly assigned/allocated» o «were
# randomised» nella stessa frase (entro 200 caratteri). Il massimo resta n_totale.
_RANDOMIZZATI = re.compile(r"\b(?:randomly\s+(?:assigned|allocated)|(?:were|was)\s+randomi[sz]ed)\b",
                           re.I)
# 24/12/2026, PMID 43233364 (Dis Colon Rectum, redo-IPAA): «Among 258 redo IPAA procedures, 14
# patients (5.4%) required a pouch configuration change» dava 258, l'attività del centro, mentre lo
# studio analizza i 14. Un sottogruppo «Among/Of N <interventi>, M patients (p%)» è il campione
# solo se almeno una percentuale successiva ha M come denominatore («2 patients (14%)» = 2/14):
# altrimenti è un esito sul totale («Of 300 hepatectomies, 30 patients (10%) required reoperation»).
_SOTTOGRUPPO = re.compile(
    r"\b(?:among|of)\s+(" + _CIFRE + r")\s+(?:[A-Za-z-]+\s+){0,3}?(?:procedures|operations|"
    r"surger(?:y|ies)|interventions|resections|cases)\s*,\s*(" + _CIFRE + r")\s+patients\s*"
    r"\(\s*\d+(?:[.,]\d+)?\s*%\s*\)", re.I)
_K_PERC = re.compile(r"(?<![\d.,/])(\d+)\s+(?:[A-Za-z-]+\s+){0,2}?\(\s*(\d+(?:[.,]\d+)?)\s*%\s*\)")


def _denominatore_confermato(text: str, da: int, m_val: int, n_val: int) -> bool:
    for k in _K_PERC.finditer(text, da):
        p = float(k.group(2).replace(",", "."))
        if 0 < p < 100 and int(k.group(1)) < m_val:
            d = int(k.group(1)) * 100 / p
            if abs(d - m_val) <= max(1.0, 0.05 * m_val) and abs(d - n_val) > abs(d - m_val):
                return True
    return False


def _frazione_linfonodale(text: str, m: re.Match) -> bool:
    return bool(_N_STADIO_PRIMA.search(text[max(0, m.start() - 20):m.start()])
                or _NODI_DOPO.match(text, m.end()))


def _casi_e_controlli(text: str) -> list[int]:
    nums = sorted(_numeri_con_unita(text, True), key=lambda x: x[1])
    out = []
    for a, b in zip(nums, nums[1:]):
        tra = text[a[2]:b[1]]
        if re.search(r"\bcontrols\b", b[3], re.I) and not re.search(r"\bcontrols\b", a[3], re.I) \
                and len(tra) <= _CASI_CONTROLLI_GAP and re.search(r"\band\b", tra) \
                and not re.search(r"[.;]", tra):
            out.append(a[0] + b[0])
    return out


def _analizzati(text: str) -> int | None:
    vals = []
    for m in _ANALIZZATI.finditer(text):
        dopo = [x[0] for x in _numeri_con_unita(text[m.end():m.end() + 40], True) if x[1] < 5]
        prima = [x[0] for x in _numeri_con_unita(text[max(0, m.start() - 40):m.start()], True)
                 if x[2] >= len(text[max(0, m.start() - 40):m.start()]) - 25]
        vals += dopo if m.group(0).lower().startswith("the") else prima
    for m in _CASCATA.finditer(text):
        vals.append(_intero(m.group(2)))
    for m in _INCLUSI_TOTALE.finditer(text):
        vals.append(_intero(m.group(1)))
    for m in _RANDOMIZZATI.finditer(text):
        inizio = max(text.rfind(". ", 0, m.start()) + 1, m.start() - 200)
        prima = [x for x in _numeri_con_unita(text[inizio:m.start()], True)
                 if not re.match(r"[nN]\s*=", x[3])]
        if prima:
            vals.append(max(prima, key=lambda x: x[1])[0])
    for m in _SOTTOGRUPPO.finditer(text):
        n_val, m_val = _intero(m.group(1)), _intero(m.group(2))
        if m_val < n_val and _denominatore_confermato(text, m.end(), m_val, n_val):
            vals.append(m_val)
    return max(vals) if vals else None


def _appaiati_nella_frase(frase: str) -> int | None:
    chiavi = [m.start() for m in _APPAIAMENTO.finditer(frase)]
    bracci = [(min(abs(m.start() - k) for k in chiavi), _intero(m.group(1)) + _intero(m.group(2)))
              for m in _DUE_BRACCI.finditer(frase)] if chiavi else []
    if bracci:
        return min(bracci)[1]   # «matched cohort (n = 104 vs. n = 104)», la coppia più vicina
    coppie = [2 * _intero(m.group(1)) for m in _COPPIE.finditer(frase)]
    ogni = [2 * _intero(m.group(1)) for m in _OGNI_GRUPPO.finditer(frase)]
    if coppie or ogni:
        return max(coppie + ogni)
    nums = sorted((x for x in _numeri_con_unita(frase, True) if x[0] >= 10), key=lambda x: x[1])
    if not nums or not chiavi:
        return None
    # il numero più vicino a «matched/matching»: in «421 patients were included, with 142
    # patients matched after PSM» è 142, non il totale
    i = min(range(len(nums)), key=lambda j: min(abs(nums[j][1] - k) for k in chiavi))
    v = nums[i][0]
    # casi e controlli: «54 female patients ... and 292 female controls» -> 346
    if i + 1 < len(nums) and re.search(r"\bcontrols\b", nums[i + 1][3], re.I) \
            and re.search(r"\band\b", frase[nums[i][2]:nums[i + 1][1]]):
        v += nums[i + 1][0]
    return v


def n_campione(rec: dict) -> tuple[int | None, int | None]:
    """(totale, analizzati): il totale è il massimo trovato; gli analizzati sono il campione
    dopo propensity score matching quando l'abstract lo dichiara oppure, in mancanza, il campione
    dichiarato come analizzato (22/12/2026)."""
    text = f'{rec["titolo_en"]} {rec["abstract"]}'
    rassegna = bool(_RASSEGNA.search(text))
    vals = [v for v, _, _, frammento in _numeri_con_unita(text, True)
            if not (rassegna and _UNITA_BIBLIOGRAFICHE.search(frammento))]
    vals += [_intero(m.group(1)) + _intero(m.group(2)) for m in _BRACCI_CONFRONTO.finditer(text)]
    vals += _casi_e_controlli(text)
    vals += [_intero(m.group(1)) + _intero(m.group(3)) for m in _DUE_GRUPPI_E.finditer(text)]
    for m in [*_FRAZIONE.finditer(text), *_FRAZIONE_PERC.finditer(text)]:
        if _frazione_linfonodale(text, m):
            continue
        num, den = _intero(m.group(1)), _intero(m.group(2))
        if den >= num and den >= 10:
            vals.append(den)
    vals = [v for v in vals if 0 < v < 50_000_000]
    app = []
    for frase in re.split(r"(?<=[.;])\s+(?=[A-Z(])|\n+", text):
        if _APPAIAMENTO.search(frase) and not re.search(r"\bbefore\b", frase, re.I):
            v = _appaiati_nella_frase(frase)
            if v and v < 50_000_000:
                app.append(v)
    app_max = max(app) if app else None
    if app_max is None:
        app_max = _analizzati(text)
    tot = max(vals + ([app_max] if app_max else [])) if (vals or app_max) else None
    return tot, app_max


def n_dal_titolo(rec: dict) -> int | None:
    """Campione dichiarato nel titolo («a case series of ten patients»): è quello analizzato.
    03/12/2026, PMID 43120197: l'abstract dava «Of the 1368 patients who underwent PD, 10 (0.7%)
    underwent BAE-ERCP» e n_pazienti prendeva il denominatore 1368 invece dei 10 casi studiati.
    Nel titolo i numeri in lettere valgono ovunque; se ce ne sono più d'uno si prende il massimo."""
    vals = [v for v in _numeri_con_unita(rec.get("titolo_en") or "", lettere_ovunque=True)
            if 0 < v < 50_000_000]
    return max(vals) if vals else None


def n_pazienti(rec: dict, cfg: dict | None = None) -> int | None:
    if "n_pazienti" in rec:
        return rec["n_pazienti"]
    tot, app = n_campione(rec)
    usa = ((cfg or {}).get("formula", {}).get("numerosita") or {}).get("usa_appaiati", True)
    if usa and app:
        return app
    tit = n_dal_titolo(rec)
    return tit if tit else tot


@lru_cache(maxsize=None)
def anchor_regex(term: str) -> re.Pattern:
    """Ancora come inizio di parola: 'liver' non deve agganciare 'delivery'."""
    return re.compile(rf"(?<![A-Za-z]){re.escape(term)}", re.I)


@lru_cache(maxsize=None)
def term_regex(term: str, max_len: int) -> re.Pattern:
    esc = re.escape(term)
    if len(term) <= max_len:
        return re.compile(rf"(?<![A-Za-z0-9]){esc}(?![A-Za-z0-9])", re.I)
    # Termini lunghi: inizio di parola obbligatorio, desinenze libere (plurali).
    # Senza questo 'rectal cancer' viene contato dentro 'colorectal cancer'.
    return re.compile(rf"(?<![A-Za-z0-9]){esc}", re.I)


def area_keyword(text: str, termini: dict, max_len: int) -> tuple[float, list[str]]:
    tot, hit = 0.0, []
    for peso, lista in termini.items():
        for t in lista:
            if term_regex(t, max_len).search(text):
                tot += float(peso)
                hit.append(t)
    return round(tot, 3), hit


def togli_condizionati(key: str, area: dict, text: str, punteggi: dict, hits: dict) -> None:
    """16/12/2026: termini generici che contano solo nel contesto giusto.
    'richiede': il termine conta solo se nel testo c'è almeno una di queste ancore.
    'esclude_se' + 'salvo': il termine non conta se c'è un'ancora di esclusione e nessuna
    delle ancore 'salvo'. Il peso del termine tolto si sottrae al punteggio dell'area."""
    cond = area.get("termini_condizionati") or {}
    if not cond:
        return
    pesi = {t: float(p) for p, lista in area["termini"].items() for t in lista}
    presente = lambda ancore: any(anchor_regex(a).search(text) for a in ancore or [])
    tolti = []
    for t in hits[key]:
        regola = cond.get(t)
        if not regola:
            continue
        if regola.get("richiede") and not presente(regola["richiede"]):
            tolti.append(t)
        elif regola.get("esclude_se") and presente(regola["esclude_se"]) and not presente(regola.get("salvo")):
            tolti.append(t)
    if tolti:
        punteggi[key] = round(max(0.0, punteggi[key] - sum(pesi[t] for t in tolti)), 3)
        hits[key] = [t for t in hits[key] if t not in tolti]


def scarto(rec: dict, cfg: dict) -> str | None:
    """Motivo dello scarto obbligatorio, oppure None."""
    s = cfg["scarti"]
    tipi = set(rec["tipi"])
    for t in s["tipi_pubblicazione"]:
        if t in tipi:
            return f"tipo: {t}"
    titolo = rec["titolo_en"].lower()
    for pat in s["titolo"]:
        if re.search(pat, titolo):
            return f"titolo: {pat}"
    if s["editoriale"] in tipi and len(rec["abstract"]) < s["editoriale_abstract_min"]:
        return "editoriale senza abstract strutturato"
    if not rec["abstract"].strip():
        # Regola del 25/10/2026: scarto. Ma un record con date di revisione paritaria è quasi
        # sempre un articolo originale il cui abstract l'editore non ha ancora depositato:
        # lo si conta a parte, perché potrebbe rientrare nei giorni successivi.
        if rec.get("revisione_paritaria"):
            return "abstract non ancora depositato"
        return "abstract vuoto"
    return None


def classifica(rec: dict, cfg: dict) -> dict:
    """Punteggi keyword per area e area assegnata (una sola: nessun PMID in due aree)."""
    ml = cfg["formula"]["boundary_max_len"]
    text = f'{rec["titolo_en"]} {rec["abstract"]}'
    punteggi, hits = {}, {}
    # 30/11/2026: esclusioni globali (chirurgia neonatale): nessuna area
    if any(anchor_regex(e).search(text) for e in cfg.get("esclusioni_globali", [])):
        return {"area": None, "punteggi_aree": {k: 0.0 for k in cfg["aree"]}, "termini": [],
                "aree_secondarie": []}
    for key, area in cfg["aree"].items():
        punteggi[key], hits[key] = area_keyword(text, area["termini"], ml)
        togli_condizionati(key, area, text, punteggi, hits)
    # Confine HPB: termine colorettale senza ancora HPB -> fuori dall'HPB
    ancore = cfg["aree"]["hpb"]["ancore"]
    if punteggi["colon-retto"] > 0 and not any(
            anchor_regex(a).search(text) for a in ancore):
        punteggi["hpb"] = 0.0
    # Pertinenza colon-retto: oncologia ginecologica fuori
    cr = cfg["aree"]["colon-retto"]
    escl = cr.get("esclusioni_pertinenza", [])
    if any(anchor_regex(e).search(text) for e in escl) and punteggi["colon-retto"] > 0:
        punteggi["colon-retto"] = 0.0
    # Termini peritoneali senza ancora colorettale: carcinosi di altra origine (gastrica...).
    # 29/11/2026: stessa regola per i termini deboli ('anastomotic leak'), che senza ancora
    # colorettale agganciavano l'anastomosi vescico-uretrale dopo prostatectomia.
    perit = set(cr.get("termini_peritoneali", [])) | set(cr.get("termini_deboli", []))
    # 30/11/2026: il colon come condotto esofageo ('colon interposition') non è un'ancora
    testo_ancore = text
    for frase in cr.get("ancore_neutre", []):
        testo_ancore = re.sub(re.escape(frase), " ", testo_ancore, flags=re.I)
    if perit & set(hits["colon-retto"]) and not any(
            anchor_regex(a).search(testo_ancore) for a in cr.get("ancore_colorettali", [])):
        pesi = {t: p for p, lista in cr["termini"].items() for t in lista}
        tolti = [t for t in hits["colon-retto"] if t in perit]
        punteggi["colon-retto"] = round(max(0.0, punteggi["colon-retto"]
                                            - sum(pesi[t] for t in tolti)), 3)
        hits["colon-retto"] = [t for t in hits["colon-retto"] if t not in perit]
    # 19/11/2026: termini eso-gastrici deboli senza ancora esofago-gastrica (invasione duodenale
    # di un tumore biliare, varici da ipertensione portale): non agganciano l'eso-gastrico
    eg = cfg["aree"]["eso-gastrico"]
    deboli = set(eg.get("termini_deboli", []))
    if deboli & set(hits["eso-gastrico"]) and not any(
            anchor_regex(a).search(text) for a in eg.get("ancore_esogastriche", [])):
        pesi = {t: p for p, lista in eg["termini"].items() for t in lista}
        tolti = [t for t in hits["eso-gastrico"] if t in deboli]
        punteggi["eso-gastrico"] = round(max(0.0, punteggi["eso-gastrico"]
                                             - sum(pesi[t] for t in tolti)), 3)
        hits["eso-gastrico"] = [t for t in hits["eso-gastrico"] if t not in deboli]
    soglia = cfg["aree"]["proctologia"]["soglia_prevalenza"]
    if punteggi["proctologia"] >= soglia:
        area = "proctologia"
    else:
        positive = {k: v for k, v in punteggi.items() if v > 0}
        area = max(positive, key=positive.get) if positive else None
        # 06/12/2026, PMID 43139964 (J Robot Surg, colectomia robotica in Giappone): 'gastrectomy'
        # citata solo fra le covariate (1,0) batteva 'colectomy' del titolo (0,9). Se l'area
        # vincente non ha termini nel titolo e un'altra area positiva sì, vince il titolo.
        if area and (cfg.get("assegnazione") or {}).get("prevalenza_titolo"):
            tit = rec["titolo_en"]
            nel_titolo = {k: any(term_regex(t, ml).search(tit) for t in hits[k]) for k in positive}
            if not nel_titolo[area]:
                cand = {k: v for k, v in positive.items() if nel_titolo[k]}
                if cand:
                    area = max(cand, key=cand.get)
    secondarie = [k for k, v in punteggi.items() if v > 0 and k != area]
    return {"area": area, "punteggi_aree": punteggi, "termini": hits.get(area, []),
            "aree_secondarie": secondarie}


def segnali(rec: dict, cfg: dict) -> list[str]:
    out = sorted({v for k, v in cfg["scarti"]["segnali_editoriali"].items() if k in rec["tipi"]})
    s = cfg["scarti"]
    titolo = rec["titolo_en"]
    # 26/12/2026, PMID 43130814: studio quasi-randomizzato (allocazione alternata) indicizzato come
    # RCT. Segnale quasi_randomizzato al posto di rct; nelle regole seguenti conta come rct.
    if s.get("quasi_randomizzato_testo") \
            and not {"metanalisi", "revisione_sistematica"} & set(out) \
            and re.search(s["quasi_randomizzato_testo"], f'{titolo} {rec["abstract"]}', re.I):
        out = [x for x in out if x != "rct"] + ["quasi_randomizzato"]
    rct = {"rct", "quasi_randomizzato"} & set(out)
    # 10/12/2026: metanalisi e revisione sistematica dichiarate nel titolo ma indicizzate solo come
    # Review (PMID 43160374, J Gastrointest Surg, «Systematic Review and Meta-Analysis of Randomized
    # controlled Trials», segnali vuoti). Il segnale non cambia lo score: marca per il riordino ed
    # esenta dalla penalità piccola_serie.
    protocollo = s.get("protocollo_titolo") and re.search(s["protocollo_titolo"], titolo, re.I)
    if not protocollo and "metanalisi" not in out and s.get("metanalisi_titolo") \
            and re.search(s["metanalisi_titolo"], titolo, re.I):
        out.append("metanalisi")
    if not protocollo and "revisione_sistematica" not in out and s.get("revisione_sistematica_titolo") \
            and re.search(s["revisione_sistematica_titolo"], titolo, re.I):
        out.append("revisione_sistematica")
    # 02/12/2026: PublicationType Systematic Review ma abstract che si dichiara revisione narrativa
    if "revisione_sistematica" in out and "metanalisi" not in out and s.get("revisione_narrativa_dichiarata") \
            and re.search(s["revisione_narrativa_dichiarata"], rec["abstract"], re.I):
        out.remove("revisione_sistematica")
        out.append("revisione_narrativa")
    if "linea_guida" not in out and LINEA_GUIDA_TITOLO.search(titolo) \
            and not LINEA_GUIDA_NO.search(titolo):
        # 01/12/2026: un consenso (Delphi, consensus statement) che definisce una metrica
        # (textbook outcome, score, definizione, classificazione) non è una raccomandazione di
        # pratica clinica: niente peso 1,2, segnale distinto per il riordino editoriale
        if not LINEA_GUIDA_PRATICA.search(titolo) \
                and re.search(s["consenso_metrica_titolo"], titolo, re.I):
            out.append("consenso_metrica")
        else:
            out.append("linea_guida_da_titolo")
    # 23/12/2026, PMID 43109697 (VR-ISQ, «Video-Based Expert Consensus Approach»): altre parole di
    # consenso (expert consensus, Delphi, consensus-based...) valgono solo con una metrica nel
    # titolo e danno consenso_metrica, mai il peso 1,2
    elif not {"linea_guida", "consenso_metrica"} & set(out) and s.get("consenso_titolo") \
            and re.search(s["consenso_titolo"], titolo, re.I) \
            and not LINEA_GUIDA_NO.search(titolo) and not LINEA_GUIDA_PRATICA.search(titolo) \
            and re.search(s["consenso_metrica_titolo"], titolo, re.I):
        out.append("consenso_metrica")
    if "video" not in out and (re.search(r"\bvideo\b", titolo, re.I) or (
            s.get("video_abstract") and re.search(s["video_abstract"], rec["abstract"], re.I))):
        out.append("video")
    if "case_report" not in out and (
            re.search(r"\bcase report\b|\ba case\b(?![- ](control|series|mix))", rec["titolo_en"], re.I)
            or re.search(s["case_report_abstract"], rec["abstract"][:300], re.I)):
        out.append("case_report")
    # 08/12/2026: caso singolo in una sezione interna dell'abstract («PATIENTS AND METHODS: A
    # 70-year-old woman»), purché l'abstract non dichiari un campione vero
    if "case_report" not in out and s.get("case_report_sezione") \
            and re.search(s["case_report_sezione"], rec["abstract"], re.I):
        n_tot = n_campione(rec)[0]
        if n_tot is None or n_tot <= s.get("case_report_sezione_n_max", 4):
            out.append("case_report")
    # 08/12/2026: rassegna critica dichiarata anche senza PublicationType Review
    if not {"metanalisi", "revisione_sistematica", "revisione_narrativa", "rct",
             "quasi_randomizzato"} & set(out) \
            and s.get("revisione_critica") \
            and re.search(s["revisione_critica"], rec["abstract"], re.I) \
            and not re.search(s["revisione_sistematica_testo"],
                              f'{rec["titolo_en"]} {rec["abstract"]}', re.I):
        out.append("revisione_narrativa")
    # 18/11/2026: revisione narrativa = PublicationType Review senza segni di revisione sistematica
    # (molte meta-analisi sono indicizzate solo come Review: si guarda anche il testo)
    # 01/12/2026: un abstract strutturato non basta a escluderla se i METHODS descrivono una
    # rassegna della letteratura (PMID 43111855, PDE4 nelle IBD: «The available evidence ...
    # was reviewed»)
    if "Review" in rec["tipi"] and not {"metanalisi", "revisione_sistematica",
                                        "revisione_narrativa"} & set(out) \
            and not re.search(s["revisione_sistematica_testo"],
                              f'{rec["titolo_en"]} {rec["abstract"]}', re.I) \
            and (not re.search(s["abstract_strutturato"], rec["abstract"])
                 or re.search(s["revisione_narrativa_metodi"], rec["abstract"], re.I)):
        out.append("revisione_narrativa")
    # 25/12/2026, PMID 43240275 (Surgery, ricerca qualitativa e decisione condivisa, 53,9, rank 1
    # colon-retto): rassegna senza PublicationType Review né abstract strutturato («We summarize
    # several existing qualitative research studies»), nessun segnale. Con abstract non strutturato,
    # nessun campione leggibile e una frase che dichiara di riassumere o discutere studi o
    # letteratura è una revisione narrativa.
    testi = {"metanalisi", "revisione_sistematica", "revisione_narrativa", "rct", "case_report",
             "quasi_randomizzato",
             "linea_guida", "linea_guida_da_titolo", "consenso_metrica"}
    non_strutturato = not re.search(s["abstract_strutturato"], rec["abstract"])
    if not testi & set(out) and non_strutturato and s.get("revisione_narrativa_riassunto") \
            and re.search(s["revisione_narrativa_riassunto"], rec["abstract"], re.I) \
            and not re.search(s["revisione_sistematica_testo"],
                              f'{rec["titolo_en"]} {rec["abstract"]}', re.I) \
            and n_campione(rec)[0] is None:
        out.append("revisione_narrativa")
    # 25/12/2026, PMID 43235034 (Colorectal Dis, «The Proliferation of Techniques: Innovation or
    # White Noise?», 47,3, rank 2 proctologia): testo d'opinione indicizzato solo come Journal
    # Article, nessun segnale. Abstract breve, non strutturato e senza un solo numero, fuori dai
    # tipi già riconosciuti e senza segni di trial: segnale commento.
    ab = rec["abstract"].strip()
    if not (testi | {"video", "sintesi_congresso"}) & set(out) and non_strutturato \
            and s.get("commento_abstract_max") \
            and cfg["formula"]["abstract_breve_caratteri"] <= len(ab) <= s["commento_abstract_max"] \
            and not re.search(r"\d", ab) \
            and not re.search(s["commento_sezioni"], ab, re.I) \
            and not any(t.startswith("Clinical Trial") for t in rec["tipi"]) \
            and not re.search(s["trial_testo"], ab, re.I):
        out.append("commento")
    # 01/12/2026: numerosità (vedi n_pazienti e formula.numerosita)
    nf = cfg["formula"].get("numerosita") or {}
    n = n_pazienti(rec, cfg)
    if nf:
        grande = n is not None and n >= nf["grande_coorte_min"]
        if grande:
            out.append("grande_coorte")
        elif n is not None and n < nf["piccola_serie_max"] \
                and not {"rct", "quasi_randomizzato", "metanalisi", "revisione_sistematica"} & set(out) \
                and not any(t.startswith("Clinical Trial") for t in rec["tipi"]) \
                and not re.search(s["revisione_sistematica_testo"] + "|" + s["trial_testo"],
                                  f'{rec["titolo_en"]} {rec["abstract"]}', re.I):
            out.append("piccola_serie")
        tit, ab = rec["titolo_en"], rec["abstract"]
        # 15/12/2026: revisione sistematica o metanalisi di case report e piccole serie
        # (PMID 43183069, ematoma del cieco: 7 studi, 8 pazienti; PMID 43181638, Morgagni
        # robotica: 20 case report, 49 pazienti). Escluse le sintesi di RCT.
        if not grande and {"revisione_sistematica", "metanalisi"} & set(out) \
                and "rct" not in out and s.get("sintesi_casi_testo") \
                and not re.search(s["sintesi_casi_esclusione"], f"{tit} {ab}", re.I) \
                and ((n is not None and n < nf["piccola_serie_max"])
                     or (n is None and (re.search(s["sintesi_casi_testo"], ab, re.I)
                                        or re.search(s["sintesi_casi_case_report"], ab, re.I)))):
            out.append("sintesi_casi")
        # 24/12/2026, PMID 43233992 (ORACLE, Lancet Oncol): un RCT su 240 pazienti con adiuvante
        # scelto su organoidi prendeva «preclinico» (× 0,75) per la parola «organoid». Uno studio
        # clinico (RCT, PublicationType Clinical Trial, registrazione in un registro di trial, o
        # pazienti randomizzati) non è preclinico anche se usa organoidi o modelli.
        clinico = bool(rct) or any(t.startswith("Clinical Trial") for t in rec["tipi"]) \
            or bool(s.get("preclinico_esclusione_clinica")
                    and re.search(s["preclinico_esclusione_clinica"], ab, re.I))
        if not grande and not clinico and (len(re.findall(s["preclinico_testo"], tit, re.I)) >= 1
                                           or len(re.findall(s["preclinico_testo"], ab, re.I)) >= 2):
            out.append("preclinico")
    if rec.get("gia_uscito_il"):
        out.append("ripresa")   # 30/11/2026: riammesso dopo 21 giorni (vedi config riammissione)
    # 24/11/2026: resoconto di congresso (sintesi senza dati originali)
    if not {"linea_guida", "linea_guida_da_titolo", "consenso_metrica"} & set(out) \
            and re.search(s["congresso_titolo"], rec["titolo_en"], re.I) \
            and re.search(s["resoconto_titolo"], rec["titolo_en"], re.I):
        out.append("sintesi_congresso")
    return sorted(out)


def chiave_fascicolo(rec: dict) -> tuple:
    """02/12/2026: fascicolo = rivista + giorno di indicizzazione, cioè lo stesso deposito
    dell'editore. Non volume e numero: gli online-first non hanno numero e le riviste a
    pubblicazione continua (J Robot Surg, Langenbecks Arch Surg, BMC Surg) mettono tutto l'anno
    in «volume N, numero 1»."""
    return (rec["rivista_sigla"], (rec.get("edat") or "")[:10])


def doi_plausibile(rec: dict) -> bool:
    pref = DOI_PREFISSI.get(rec["rivista_sigla"])
    if not rec["doi"]:
        return False
    return pref is None or any(rec["doi"].startswith(p) for p in pref)


def punteggio(rec: dict, kw: float, giorni_scalino: int, now: dt.datetime, cfg: dict) -> dict:
    f = cfg["formula"]
    tier = cfg["riviste"].get(rec["rivista_sigla"])
    if tier is None:
        return {"score": 0.0, "fuori_whitelist": True}
    sg = rec.get("segnali", [])
    peso = f["peso_linee_guida"] if ("linea_guida" in sg or "linea_guida_da_titolo" in sg) \
        else cfg["tier_peso"][tier]
    # 01/12/2026: un grande studio in rivista tier 2-3 sale di una fascia (non oltre il tier 1)
    if "grande_coorte" in sg and peso < cfg["tier_peso"][1]:
        peso = cfg["tier_peso"][max(1, tier - 1)]
    c_riv = peso / f["peso_linee_guida"]
    c_kw = min(kw, f["keyword_cap"]) / f["keyword_cap"]
    if rec["edat"]:
        ore = max(0.0, (now - dt.datetime.fromisoformat(rec["edat"])).total_seconds() / 3600)
        c_rec = 0.5 ** (ore / cfg["emivita_ore"][giorni_scalino])
    else:
        ore, c_rec = None, f["recency_data_mancante"]
    s = (f["w_rivista"] * c_riv + f["w_keyword"] * c_kw + f["w_recency"] * c_rec) * 100
    breve = len(rec["abstract"].strip()) < f["abstract_breve_caratteri"]
    if breve:
        s *= f["penalita_abstract_breve"]
    # 18/11/2026: penalità per tipo di testo (la più severa se più segnali)
    pen_tipo = min([f.get("penalita_segnali", {}).get(x, 1.0) for x in sg] or [1.0])
    # 09/12/2026: combinazioni di segnali con penalità propria («case_report+video»)
    for chiave, val in (f.get("penalita_combinate") or {}).items():
        if all(p in sg for p in chiave.split("+")):
            pen_tipo = min(pen_tipo, val)
    s *= pen_tipo
    return {"score": round(s, 1), "tier": tier, "c_rivista": round(c_riv, 3),
            "c_keyword": round(c_kw, 3), "c_recency": round(c_rec, 3),
            "ore_eta": round(ore, 1) if ore is not None else None,
            "penalita_abstract": breve, "penalita_tipo": pen_tipo,
            "n_pazienti": n_pazienti(rec, cfg),
            "n_totale": rec.get("n_totale", n_campione(rec)[0])}
