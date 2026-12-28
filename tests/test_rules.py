"""Test sui casi reali che il prompt del task documenta come errori già commessi."""
import datetime as dt
import json
import pathlib

import pytest
from lxml import etree

from debrief import fetch, pipeline, rules

CFG = pipeline.load_cfg()
NOW = dt.datetime(2026, 10, 22, 9, 30)


def rec(titolo, abstract="Background: x. Methods: y. Results: z. " * 3, rivista="Ann Surg",
        tipi=("Journal Article",), edat="2026-10-21T10:00:00", **kw):
    r = {"pmid": kw.get("pmid", "1"), "doi": kw.get("doi", "10.1097/SLA.1"),
         "titolo_en": titolo, "abstract": abstract, "rivista_sigla": rivista, "rivista": rivista,
         "tipi": list(tipi), "edat": edat, "autori": [], "revisione_paritaria": True}
    r["segnali"] = rules.segnali(r, CFG)
    return r


def score(r, area, giorni=3):
    cl = rules.classifica(r, CFG)
    return rules.punteggio(r, cl["punteggi_aree"][area], giorni, NOW, CFG)["score"], cl


# --- formula: i due correttivi documentati per le linee guida -------------------------------
def test_peso_linee_guida_vale_14_6_punti():
    r = rec("EAES-SAGES guideline update on diverticular disease", rivista="Surg Endosc",
            tipi=("Journal Article", "Practice Guideline"))
    con = rules.punteggio(r, 2.0, 7, NOW, CFG)["score"]
    r["segnali"] = []
    senza = rules.punteggio(r, 2.0, 7, NOW, CFG)["score"]
    # 0,35 x (1 - 0,7/1,2) x 100 = 14,58: è la differenza 45,6 -> 60,2 del 22/10/2026
    assert con - senza == pytest.approx(14.6, abs=0.1)


def test_linea_guida_riconosciuta_dal_titolo_ma_non_l_aderenza():
    assert "linea_guida_da_titolo" in rec("SAGES consensus statement on gastroparesis")["segnali"]
    assert "linea_guida_da_titolo" not in rec("Adherence to guidelines in rectal cancer")["segnali"]


# --- dizionari -----------------------------------------------------------------------------
def test_colecistectomia_robotica_non_sottostimata():
    s, cl = score(rec("Robotic cholecystectomy versus laparoscopic cholecystectomy: an RCT"), "hpb")
    assert cl["area"] == "hpb"
    # 0,9 + 0,9 + 0,7 (cholecystectomy isolata) = 2,5, non più il solo 0,7
    assert cl["punteggi_aree"]["hpb"] == pytest.approx(2.5)


def test_termini_brevi_solo_con_confine_di_parola():
    _, cl = score(rec("Step-by-step technique in a series of patients"), "parete")
    assert cl["punteggi_aree"]["parete"] == 0       # 'TEP' non aggancia 'step'
    _, cl = score(rec("eTEP versus TAPP for inguinal hernia"), "parete")
    assert set(cl["termini"]) >= {"eTEP", "TAPP", "inguinal hernia"}
    assert "TEP" not in cl["termini"]               # 'TEP' non aggancia 'eTEP'


def test_ancore_hpb_inizio_parola():
    # 'liver' dentro 'delivery' non è un'ancora: lavoro colorettale puro resta fuori dall'HPB
    _, cl = score(rec("Drug delivery and portal-free colectomy outcomes in rectal cancer",
                      abstract="Colectomy for rectal cancer with delivery of chemotherapy. " * 3),
                  "colon-retto")
    assert cl["punteggi_aree"]["hpb"] == 0
    assert cl["area"] == "colon-retto"


def test_rectal_cancer_non_contato_dentro_colorectal_cancer():
    # 16/12/2026: titolo chirurgico, perché 'colorectal cancer' senza ancora chirurgica non conta
    _, cl = score(rec("Colorectal cancer surgery outcomes"), "colon-retto")
    assert cl["termini"] == ["colorectal cancer"]


def test_metastasi_epatiche_colorettali_restano_hpb():
    _, cl = score(rec("Hepatectomy for colorectal liver metastases after colorectal cancer"),
                  "hpb")
    assert cl["area"] == "hpb"


def test_confine_proctologia_prevale_a_1_8():
    _, cl = score(rec("Perianal fistula in Crohn disease: seton and LIFT procedure"), "proctologia")
    assert cl["punteggi_aree"]["proctologia"] >= 1.8
    assert cl["area"] == "proctologia"


def test_ovaio_fuori_dal_colon_retto():
    _, cl = score(rec("HIPEC and cytoreductive surgery in advanced ovarian cancer"), "colon-retto")
    assert cl["punteggi_aree"]["colon-retto"] == 0


# --- scarti obbligatori --------------------------------------------------------------------
@pytest.mark.parametrize("titolo,tipi", [
    ("ASO Visual Abstract: Outcomes of hepatectomy", ("Journal Article",)),
    ("ASO Author Reflections: pancreatectomy", ("Journal Article",)),
    ("Invited Commentary: colectomy in the elderly", ("Journal Article",)),
    ("Reply to: hernia repair outcomes", ("Journal Article",)),
    ("Erratum to: gastrectomy trial", ("Published Erratum",)),
    ("Hernia repair outcomes", ("Letter",)),
    ("Thank you to our reviewers", ("Journal Article",)),
])
def test_scarti_obbligatori(titolo, tipi):
    assert rules.scarto(rec(titolo, tipi=tipi), CFG)


def test_abstract_vuoto_scartato_e_distinto():
    r = rec("Completion cholecystectomy is safe", abstract="")
    assert rules.scarto(r, CFG) == "abstract non ancora depositato"
    r["revisione_paritaria"] = False
    assert rules.scarto(r, CFG) == "abstract vuoto"


def test_editoriale_con_abstract_strutturato_ammesso():
    r = rec("Critical appraisal of the trial", tipi=("Editorial",), abstract="M: " + "x" * 500)
    assert rules.scarto(r, CFG) is None


def test_penalita_abstract_breve():
    r = rec("Ventral hernia repair", abstract="Short note.")
    pieno = rules.punteggio(rec("Ventral hernia repair"), 1.0, 7, NOW, CFG)["score"]
    assert rules.punteggio(r, 1.0, 7, NOW, CFG)["score"] == pytest.approx(pieno * 0.7, abs=0.1)


# --- recency e scalini ---------------------------------------------------------------------
def test_emivita_legata_allo_scalino():
    r = rec("x", edat="2026-10-18T09:30:00")         # 96 ore
    assert rules.punteggio(r, 0, 3, NOW, CFG)["c_recency"] == pytest.approx(0.5 ** (96 / 36), abs=1e-3)
    assert rules.punteggio(r, 0, 10, NOW, CFG)["c_recency"] == pytest.approx(0.5, abs=1e-3)


def test_etichette_finestra():
    d = dt.date(2026, 10, 5)
    assert pipeline.finestra(d, 3, 3) == "EDAT 2026/10/03 → 2026/10/05 (72h)"
    assert pipeline.finestra(d, 7, 3) == "EDAT 2026/09/29 → 2026/10/05 (7 giorni, allargata da 72h)"
    assert pipeline.finestra(d, 28, 7) == \
        "EDAT 2026/09/08 → 2026/10/05 (28 giorni, allargata da 7 giorni)"


def test_tutte_le_riviste_delle_query_hanno_un_tier():
    js = [j for q in pipeline.query_base(CFG) for j in q]
    js += [j for q in CFG["query"]["supplementare"].values() for j in q]
    for j in js:
        assert j in CFG["riviste"], j


def test_query_di_base_disgiunte_e_complete():
    # verifica_sigle confronta somma per rivista e unione: le query devono essere disgiunte
    js = [j for q in pipeline.query_base(CFG) for j in q]
    assert len(js) == len(set(js))
    assert {"A", "B", "C"} <= set(CFG["query"])
    # ogni rivista con un tier è recuperata da almeno una query di base; Liver Int e Surg Innov
    # sono in whitelist solo per il tier, come prima del 16/11/2026
    assert set(CFG["riviste"]) - set(js) <= {"Liver Int", "Surg Innov"}


def test_supplementari_dentro_il_recupero_di_base():
    js = {j for q in pipeline.query_base(CFG) for j in q}
    for area, lista in CFG["query"]["supplementare"].items():
        assert set(lista) <= js, area


def test_riviste_aggiunte_16_11_hanno_prefisso_doi():
    for j in CFG["query"]["C"]:
        assert j in rules.DOI_PREFISSI, j


def test_ann_surg_treat_res_non_e_tier_1():
    assert CFG["riviste"]["Ann Surg Treat Res"] == 3


def test_seen_dir_legge_documenti_nudi_e_incapsulati(tmp_path):
    import json
    (tmp_path / "edizioni").mkdir()
    (tmp_path / "edizioni" / "a.json").write_text(json.dumps(
        {"data": "2026-11-08", "articoli": [{"pmid": "111"}, {"pmid": "222"}]}))
    (tmp_path / "edizioni" / "b.json").write_text(json.dumps(
        {"data": {"data": "2026-11-09", "articoli": [{"pmid": 333}]}}))
    (tmp_path / "edizioni" / "c.json").write_text(json.dumps({"data": "2026-11-10", "articoli": []}))
    assert pipeline.leggi_seen_dir(tmp_path) == {"111", "222", "333"}


# --- DOI: errore del 05/10/2026 ------------------------------------------------------------
XML = """<PubmedArticle><MedlineCitation><PMID>9</PMID>
<Article><Journal><Title>Annals of surgical oncology</Title></Journal>
<ArticleTitle>T</ArticleTitle><ELocationID EIdType="doi">10.1245/s10434-026-1</ELocationID>
<PublicationTypeList><PublicationType>Journal Article</PublicationType></PublicationTypeList>
</Article><MedlineJournalInfo><MedlineTA>Ann Surg Oncol</MedlineTA></MedlineJournalInfo>
</MedlineCitation><PubmedData>
<ReferenceList><Reference><ArticleIdList><ArticleId IdType="doi">10.1200/JCO.99</ArticleId>
</ArticleIdList></Reference></ReferenceList>
<ArticleIdList><ArticleId IdType="pubmed">9</ArticleId></ArticleIdList>
</PubmedData></PubmedArticle>"""


def test_doi_mai_dalle_citazioni():
    r = fetch.parse_article(etree.fromstring(XML))
    assert r["doi"] == "10.1245/s10434-026-1"
    assert rules.doi_plausibile(r)
    r["doi"] = "10.1200/JCO.99"
    assert not rules.doi_plausibile(r)


def test_chemioipertermia_intratoracica_fuori_dal_colon_retto():
    # caso del 16/11/2026: CRS + HITHOC per tumori epiteliali timici finiva in colon-retto
    _, cl = score(rec("Cytoreductive Surgery with or without Hyperthermic Intrathoracic "
                      "Chemotherapy for Thymic Epithelial Tumors"), "colon-retto")
    assert cl["area"] != "colon-retto"


# --- 18/11/2026: penalità per tipo di testo e termini peritoneali ----------------------------
CHILO = ("A 55 year old woman presented with a recurrent mid-rectal sessile polyp with at least "
         "high-grade dysplasia, having previously undergone transanal minimally invasive surgery. "
         "She proceeded to elective laparoscopic ultralow anterior resection with covering loop "
         "ileostomy. On postoperative day 3, drain output became milky.")


def test_case_report_riconosciuto_dall_abstract_e_penalizzato():
    # PMID 43042530: nessun PublicationType «Case Reports», nessun «case report» nel titolo
    r = rec("Chyle Leak Following Laparoscopic Ultralow Anterior Resection for Recurrent Rectal "
            "Polyp.", abstract=CHILO, rivista="Dis Colon Rectum")
    assert "case_report" in r["segnali"]
    p = rules.punteggio(r, 2.0, 3, NOW, CFG)
    r["segnali"] = []
    assert p["score"] == pytest.approx(rules.punteggio(r, 2.0, 3, NOW, CFG)["score"] * 0.75, abs=0.1)


def test_studio_clinico_non_e_case_report():
    r = rec("Robotic TEP and testicular morbidity",
            abstract="BACKGROUND: We compared 484 patients. A 30-day outcome was assessed. " * 3)
    assert "case_report" not in r["segnali"]


def test_revisione_narrativa_penalizzata_ma_non_la_meta_analisi_indicizzata_come_review():
    # PMID 43044915 (Gastroenterology, solo «Review») vs PMID 43039755 (NMA indicizzata «Review»)
    narr = rec("Serrated neoplasia of the colorectum: updates on pathology and clinical management.",
               abstract="Serrated neoplasia represents an increasingly recognized pathway. " * 5,
               rivista="Gastroenterology", tipi=("Journal Article", "Review"))
    nma = rec("Linear, circular and hand-sewn gastrojejunostomy: a systematic review and network "
              "meta-analysis", rivista="Surg Obes Relat Dis", tipi=("Journal Article", "Review"))
    assert "revisione_narrativa" in narr["segnali"]
    assert "revisione_narrativa" not in nma["segnali"]
    assert rules.punteggio(narr, 2.0, 3, NOW, CFG)["penalita_tipo"] == 0.85
    assert rules.punteggio(nma, 2.0, 3, NOW, CFG)["penalita_tipo"] == 1.0


def test_carcinosi_gastrica_non_finisce_in_colon_retto():
    # PMID 43044526, «PERISCOPE II: lessons learned»: 2,4 punti peritoneali contro 2,0 gastrici
    _, cl = score(rec("The PERISCOPE II study in patients with gastric cancer and limited "
                      "peritoneal metastases: lessons learned.",
                      abstract="Cytoreductive surgery with HIPEC for gastric cancer with limited "
                               "peritoneal metastases versus systemic therapy; gastrectomy. " * 2,
                      rivista="Eur J Surg Oncol"), "eso-gastrico")
    assert cl["punteggi_aree"]["colon-retto"] == 0
    assert cl["area"] == "eso-gastrico"


def test_carcinosi_colorettale_resta_in_colon_retto():
    _, cl = score(rec("Cytoreductive surgery and HIPEC for colorectal peritoneal metastases"),
                  "colon-retto")
    assert cl["area"] == "colon-retto"
    assert {"HIPEC", "cytoreductive", "peritoneal metastases"} <= set(cl["termini"])


def test_case_control_non_e_case_report():
    # PMID 43035620: «A Case-Control Analysis» agganciava '\ba case\b' del titolo
    assert "case_report" not in rec("Post-bariatric hypoglycaemia: A Case-Control Analysis")["segnali"]
    assert "case_report" in rec("Jejunal perforation after pancreatoduodenectomy: a case report")["segnali"]


def test_revisione_narrativa_con_abstract_strutturato():
    # PMID 43111855 (J Crohns Colitis, 01/12/2026): abstract BACKGROUND/METHODS/RESULTS ma i METHODS
    # dicono «The available evidence on PDE4 signaling and inhibition in IBD was reviewed»
    r = rec("Targeting phosphodiesterase 4 in inflammatory bowel disease: from inflammation to "
            "fibrosis.",
            abstract="BACKGROUND: IBDs remain associated with unmet needs.\nMETHODS: The available "
                     "evidence on PDE4 signaling and inhibition in IBD was reviewed.\nRESULTS: "
                     "PDE4 influences cytokine production.\nCONCLUSIONS: encouraging.",
            rivista="J Crohns Colitis", tipi=("Journal Article", "Review"))
    assert "revisione_narrativa" in r["segnali"]
    assert rules.punteggio(r, 2.0, 3, NOW, CFG)["penalita_tipo"] == 0.85


def test_consenso_su_metrica_non_prende_il_peso_linea_guida():
    # PMID 43111145 (Eur J Surg Oncol, 01/12/2026): Delphi che definisce un textbook oncologic
    # outcome per CRS+HIPEC, marcato linea_guida_da_titolo e pesato 1,2
    too = rec("A histology-specific textbook oncologic outcome for CRS+HIPEC: Development through a "
              "national Delphi consensus and preliminary survival validation.",
              rivista="Eur J Surg Oncol")
    assert "consenso_metrica" in too["segnali"]
    assert "linea_guida_da_titolo" not in too["segnali"]
    con = rules.punteggio(too, 2.0, 3, NOW, CFG)
    assert con["c_rivista"] < 1.0               # peso del tier, non 1,2
    # un consenso su una pratica clinica resta linea guida
    assert "linea_guida_da_titolo" in rec("Delphi consensus on the management of "
                                          "pilonidal disease")["segnali"]
    # guideline + metrica nel titolo: prevale la linea guida
    assert "linea_guida_da_titolo" in rec("ERAS Society guidelines and definitions for "
                                          "perioperative care")["segnali"]


def test_studio_originale_indicizzato_come_review_non_e_narrativo():
    # PMID 43013967: coorte di 253 pazienti con abstract strutturato, PublicationType «Review»
    r = rec("Time-dependent prognostic value of preoperative CA19-9 after resection",
            abstract="BACKGROUND: x.\nMETHODS: retrospective cohort of 253 patients.\nRESULTS: y.",
            tipi=("Journal Article", "Review"))
    assert "revisione_narrativa" not in r["segnali"]


# --- 19/11/2026: confine eso-gastrico per i termini deboli ---------------------------------
def test_tumore_della_colecisti_con_invasione_duodenale_va_in_hpb():
    # PMID 43049805: 0,7 punti eso-gastrici da 'direct duodenal invasion' contro 0,5 HPB
    _, cl = score(rec("Stage-tailored role of extrahepatic bile duct resection in gallbladder "
                      "cancer: limited value in T2 disease",
                      abstract="EBDR was selectively performed based on lymph node metastasis, "
                               "positive cystic duct margins, or direct duodenal invasion. " * 2,
                      rivista="Langenbecks Arch Surg"), "hpb")
    assert cl["punteggi_aree"]["eso-gastrico"] == 0
    assert cl["area"] == "hpb"


def test_varici_da_ipertensione_portale_non_sono_eso_gastrico():
    _, cl = score(rec("TIPS versus endoscopic therapy for variceal bleeding in cirrhosis",
                      abstract="Patients with cirrhosis and variceal bleeding after hepatectomy. " * 2),
                  "hpb")
    assert cl["punteggi_aree"]["eso-gastrico"] == 0


def test_termini_deboli_restano_con_ancora_esogastrica():
    _, cl = score(rec("Duodenal switch versus Roux-en-Y gastric bypass in severe obesity"),
                  "eso-gastrico")
    assert cl["area"] == "eso-gastrico"
    assert "duodenal" in cl["termini"]
    _, cl = score(rec("Gastroesophageal variceal bleeding: gastric varices after sleeve"),
                  "eso-gastrico")
    assert "variceal" in cl["termini"]


# --- 24/11/2026: resoconti di congresso e bacino della proctologia ----------------------------
def test_resoconto_di_congresso_marcato_e_penalizzato():
    # PMID 43072058: «Take-home messages from the 2025 15th PSOGI congress», 57,7, rank 2
    r = rec("Key updates on Peritoneal Surface Oncology: Take-home messages from the 2025 15th "
            "PSOGI congress.", rivista="Eur J Surg Oncol")
    assert "sintesi_congresso" in r["segnali"]
    p = rules.punteggio(r, 2.0, 3, NOW, CFG)
    assert p["penalita_tipo"] == 0.85
    r["segnali"] = []
    assert p["score"] == pytest.approx(rules.punteggio(r, 2.0, 3, NOW, CFG)["score"] * 0.85, abs=0.1)


@pytest.mark.parametrize("titolo", [
    "Consensus conference on the management of rectal cancer: summary of recommendations",
    "Outcomes of TaTME presented at the ESCP meeting: a multicentre cohort",
    "Highlights of robotic hepatectomy in 300 patients",
])
def test_consenso_e_studi_non_sono_resoconti(titolo):
    assert "sintesi_congresso" not in rec(titolo)["segnali"]


def test_grafia_britannica_conta_per_la_proctologia():
    _, uk = score(rec("Haemorrhoidal artery ligation versus haemorrhoidectomy and faecal "
                      "incontinence", rivista="Colorectal Dis"), "proctologia")
    _, us = score(rec("Hemorrhoidal artery ligation versus hemorrhoidectomy and fecal "
                      "incontinence", rivista="Dis Colon Rectum"), "proctologia")
    assert uk["area"] == us["area"] == "proctologia"
    assert uk["punteggi_aree"]["proctologia"] == us["punteggi_aree"]["proctologia"]


def test_j_anus_rectum_colon_nel_recupero_e_nella_supplementare():
    assert CFG["riviste"]["J Anus Rectum Colon"] == 3
    assert "J Anus Rectum Colon" in CFG["query"]["supplementare"]["proctologia"]
    assert rules.doi_plausibile({"rivista_sigla": "J Anus Rectum Colon",
                                 "doi": "10.23922/jarc.2026-039"})


def test_riviste_aggiunte_27_11_per_la_proctologia():
    assert CFG["riviste"]["J Crohns Colitis"] == 2
    assert CFG["riviste"]["J Surg Res"] == 3
    for j in ("J Crohns Colitis", "J Surg Res"):
        assert j in CFG["query"]["C"]
        assert j in CFG["query"]["supplementare"]["proctologia"]
    assert rules.doi_plausibile({"rivista_sigla": "J Crohns Colitis",
                                 "doi": "10.1093/ecco-jcc/jjag199"})
    assert rules.doi_plausibile({"rivista_sigla": "J Surg Res",
                                 "doi": "10.1016/j.jss.2026.10.003"})
    _, r = score(rec("Microfragmented autologous adipose tissue for perianal fistula in Crohn's "
                     "disease: randomized trial", rivista="J Crohns Colitis"), "proctologia")
    assert r["area"] == "proctologia"


# --- 29/11/2026: 'anastomotic leak' senza ancora colorettale --------------------------------
VUA = ("Vesicourethral anastomotic (VUA) leakage is a frequent complication after robot-assisted "
       "radical prostatectomy (RARP). We retrospectively analysed 475 consecutive men undergoing "
       "RARP. A retrograde cystogram with incremental filling was performed on postoperative day "
       "6-7. Leakage was found in 106 patients (22.3%). Prostate volume, bladder neck "
       "reconstruction and pT3 stage were independent predictors of VUA leakage.")


def test_anastomosi_vescico_uretrale_fuori_dal_colon_retto():
    # caso del 29/11/2026: PMID 43102693 (J Robot Surg) finiva in colon-retto con 0,9 punti
    _, cl = score(rec("Vesicourethral anastomotic leakage after robot-assisted radical "
                      "prostatectomy: predictors and prognostic value of filling volume",
                      abstract=VUA, rivista="J Robot Surg"), "colon-retto")
    assert cl["punteggi_aree"]["colon-retto"] == 0
    assert cl["area"] != "colon-retto"


def test_deiscenza_colorettale_resta_nel_colon_retto():
    _, cl = score(rec("Anastomotic leak after low anterior resection for rectal cancer"),
                  "colon-retto")
    assert cl["area"] == "colon-retto"
    assert "anastomotic leak" in cl["termini"]


def test_deiscenza_esofagea_non_prende_punti_colorettali():
    _, cl = score(rec("Anastomotic leakage after minimally invasive esophagectomy"),
                  "eso-gastrico")
    assert cl["area"] == "eso-gastrico"
    assert cl["punteggi_aree"]["colon-retto"] == 0


# --- 30/11/2026 -----------------------------------------------------------------------------
NEONATALE = 'BACKGROUND: We report our experience of delivering a neonatal surgical course in low- and middle-income countries (LMICs) since 2008.\nMATERIALS AND METHODS: The course partnered with local professional bodies to facilitate hands-on workshops. Animal and hybrid models were developed to simulate small bowel anastomosis, gastrostomy, stoma formation, and repairs for duodenal and esophageal atresia. Workshops held in 2022-2024 were evaluated via participant feedback questionnaires. Participants were asked to rate their confidence in performing each procedure both before and after the course.\nRESULTS: Over 16\xa0years (2008-2024), 26 workshops were held across 19 LMICs, with a median of 25 participants per workshop (range: 10-72). 94 participants provided feedback during 2022-2024 workshops. Most participants found the course highly relevant (n\xa0=\xa077, 82%) and rated the information presented as extremely clear (n\xa0=\xa070, 75%). They reported an increase in their confidence in performing bowel anastomosis, gastrostomy, and duodenal atresia by 30%-45%. The highest percentage increase (65%) in confidence was observed for esophageal atresia repair.\nCONCLUSION: These courses were highly rated by participants and significantly increased their confidence in performing the respective surgical procedures.'
ESOFAGO_COLON = 'INTRODUCTION: Esophageal reconstruction remains challenging when conventional conduits are unavailable or unsuitable. Supercharged colon interposition may improve graft perfusion; however, optimal recipient vessels remain debated, particularly when cervical vessels cannot be used because of previous surgery, radiation therapy, or scarring. This single-center study describes a technical modification of the supercharged ileocolon technique, using the internal mammary vessels as recipient vessels via a minimally invasive, sternotomy-free intercostal approach.\nPATIENTS AND METHODS: Between 1995 and October 2024, nearly 1,000 esophageal resections were performed at our institution. Microsurgical reconstruction was required in 49 cases (38 free jejunal grafts, 11 supercharged colon interpositions); among the latter, 7 patients underwent supercharged ileocolon interposition using the internal mammary vessels as recipient vessels. Data were extracted retrospectively from a prospectively maintained institutional database. Given the small sample size, no formal statistical analysis was performed; results are reported descriptively as absolute numbers, with percentages given as supplementary information only.\nRESULTS: Among 7 patients (mean age 42 years; range 18-76), 2 delayed primary and 5 secondary reconstructions were performed. Five of 7 patients (71.4%) had an uneventful postoperative course with satisfactory swallowing function. One patient (14.3%) developed an anastomotic leak that progressed to sepsis and death, and one patient (14.3%) developed graft thrombosis requiring graft removal. The internal mammary vessels were accessed through a left second-intercostal-space approach, in most cases without rib resection.\nDISCUSSION: This study describes a technical modification of the previously established supercharged colon interposition technique - the use of internal mammary vessels as recipient vessels via a sternotomy-free intercostal route - rather than a fundamentally new reconstructive principle. It provides structured early clinical data supporting the technical feasibility of this approach in patients with unsuitable cervical vessels, while confirming that this remains a high-risk salvage procedure.\nCONCLUSION: Supercharged ileocolon reconstruction using internal mammary vessels accessed via an intercostal approach is technically feasible and represents a useful addition to the reconstructive armamentarium when cervical recipient vessels are unavailable. The small sample size and retrospective design preclude conclusions regarding efficacy or superiority; larger series with long-term follow-up are required.'


def test_corso_di_chirurgia_neonatale_fuori_da_tutte_le_aree():
    # PMID 43081898 (World J Surg): colon-retto con 0,7 dal solo 'stoma'; tolto 'stoma'
    # sarebbe finito in eso-gastrico con 'duodenal atresia' ancorato da 'esophageal atresia'
    _, cl = score(rec('Building Pediatric Surgical Capacity in Low-Middle Income Countries: A 16-Year Experience of a Neonatal Surgery Course.', abstract=NEONATALE, rivista="World J Surg"), "colon-retto")
    assert cl["area"] is None


def test_stoma_senza_ancora_colorettale_non_conta():
    _, cl = score(rec("Stoma site marking by nurses before emergency laparotomy"), "colon-retto")
    assert cl["punteggi_aree"]["colon-retto"] == 0


def test_stoma_con_ancora_colorettale_conta():
    _, cl = score(rec("Stoma reversal after anterior resection for rectal cancer"), "colon-retto")
    assert cl["area"] == "colon-retto"
    assert "stoma" in cl["termini"]


def test_colon_come_condotto_esofageo_va_in_eso_gastrico():
    # PMID 43043466 (Langenbecks Arch Surg): 'anastomotic leak' teneva il colon-retto grazie a
    # 'colon' in 'supercharged colon interposition'
    _, cl = score(rec('Internal mammary vessels as recipient vessels in supercharged ileocolon interposition for esophageal reconstruction: a single-center early technical experience.', abstract=ESOFAGO_COLON, rivista="Langenbecks Arch Surg"),
                  "eso-gastrico")
    assert cl["punteggi_aree"]["colon-retto"] == 0
    assert cl["area"] == "eso-gastrico"


def test_deiscenza_dopo_colectomia_resta_nel_colon_retto_con_ancore_neutre():
    _, cl = score(rec("Anastomotic leak after colectomy: colon conduit perfusion is not the "
                      "issue"), "colon-retto")
    assert cl["area"] == "colon-retto"


def _riammissione_run(monkeypatch, seen_date, n_nuovi=1):
    """Pipeline su record finti: parete con n_nuovi lavori nuovi e 3 già usciti."""
    base = []
    for i in range(n_nuovi + 3):
        r = rec(f"Inguinal hernia repair outcomes {i}", rivista="Hernia",
                edat="2026-11-25T10:00:00", pmid=str(100 + i))
        r.update(scarto=None, doi_plausibile=True, **rules.classifica(r, CFG))
        base.append(r)
    monkeypatch.setattr(pipeline, "recupera", lambda *a, **k: [dict(x) for x in base])
    monkeypatch.setattr(pipeline, "prepara", lambda recs, cfg, now: recs)
    seen = set(seen_date)
    return pipeline.run(dt.date(2026, 11, 30), dt.datetime(2026, 11, 30, 9, 30,
                        tzinfo=pipeline.ROMA), seen, CFG, seen_date=seen_date)["aree"]["parete"]


def test_riammissione_dopo_21_giorni_completa_fino_a_3(monkeypatch):
    # 101 uscito 22 giorni fa (riammesso), 102 e 103 uscito 10 giorni fa (no)
    out = _riammissione_run(monkeypatch, {"101": "2026-11-08", "102": "2026-11-20",
                                           "103": "2026-11-20"})
    pm = [a["pmid"] for a in out["articoli"]]
    assert pm[0] == "100"                      # i nuovi sempre prima
    assert out["pmid_ripresi"] == ["101"]
    a = out["articoli"][1]
    assert a["gia_uscito_il"] == "2026-11-08" and "ripresa" in a["segnali"]
    assert "102" not in pm and "103" not in pm


def test_riammissione_mai_sopra_il_minimo(monkeypatch):
    # 3 nuovi: l'area è già a 3, nessuna ripresa anche se ce ne sono di riammissibili
    out = _riammissione_run(monkeypatch, {"103": "2026-11-01", "104": "2026-11-01",
                                           "105": "2026-11-01"}, n_nuovi=3)
    assert out["pmid_ripresi"] == []


def test_riammissione_senza_date_non_avviene(monkeypatch):
    out = _riammissione_run(monkeypatch, {"101": "", "102": "", "103": ""})
    assert out["pmid_ripresi"] == []


def test_seen_date_tiene_l_ultima_uscita(tmp_path):
    (tmp_path / "a.json").write_text(json.dumps({"data": "2026-11-01", "articoli": [{"pmid": "9"}]}))
    (tmp_path / "b.json").write_text(json.dumps({"data": {"data": "2026-11-20",
                                                          "articoli": [{"pmid": "9"}]}}))
    assert pipeline.leggi_seen_date(tmp_path) == {"9": "2026-11-20"}


def test_chiusura_di_stomia_e_reversal_di_hartmann_restano_nel_colon_retto():
    for tit in ("Pursestring closure in stoma reversal: a milestone in stoma care",
                "Anvil through the stoma in robotic Hartmann's reversal"):
        _, cl = score(rec(tit), "colon-retto")
        assert cl["area"] == "colon-retto", tit


# --- 01/12/2026: numerosità, grandi coorti, piccole serie, preclinici ----------------------
@pytest.mark.parametrize("testo,atteso", [
    ("Of the 24,392 patients, 6932 (28.4%) underwent surgery within 1-14 days.", 24392),  # NCDB
    ("A total of 2574 repairs (2233 patients; median age 72 years) were analysed.", 2574),
    ("ResultsOf 11 223 patients, 136 were excluded.", 11223),     # spazio insecabile
    ("Fistula was detected in 115/145 patients (grade 1 [n = 55]).", 145),
    ("Five retrospective studies included 1,211 patients (493 hepatectomy, 718 nonsurgical).", 1211),
    ("After matching, 6,827 patients remained in each cohort.", 13654),  # 6.827 x 2
])
def test_numerosita_estratta(testo, atteso):
    assert rules.n_pazienti(rec("Study", abstract=testo)) == atteso


@pytest.mark.parametrize("testo", [
    "Patients treated between 2010 and 2019 were followed for a median of 24 months.",
    "Incidence rose from 1.8 to 4.9 per 100,000 persons.",
    # PMID 43043466: volume del centro, non campione dello studio
    "Between 2019 and October 2024, nearly 1,000 esophageal resections were performed.",
])
def test_numerosita_non_estratta(testo):
    assert rules.n_pazienti(rec("Study", abstract=testo)) is None


def test_grande_coorte_in_tier3_sale_di_una_fascia():
    # PMID 43111232 (BJS Open, tier 3, 46,0): prospettico multicentrico, promosso a rank 1
    ab = ("BACKGROUND: chronic pain.\nMETHODS: prospective multicentre cohort.\nRESULTS: A total "
          "of 2574 repairs (2233 patients) were analysed.")
    r = rec("Chronic pain following inguinal hernia repair", abstract=ab, rivista="BJS Open")
    assert "grande_coorte" in r["segnali"]
    p = rules.punteggio(r, 2.0, 7, NOW, CFG)
    assert p["c_rivista"] == pytest.approx(0.7 / 1.2, abs=1e-3)   # tier 2, non 3
    assert p["n_pazienti"] == 2574
    r1 = rec("Same", abstract=ab, rivista="Ann Surg")             # tier 1 resta tier 1
    assert rules.punteggio(r1, 2.0, 7, NOW, CFG)["c_rivista"] == pytest.approx(1 / 1.2, abs=1e-3)


def test_piccola_serie_penalizzata_ma_non_l_rct():
    # PMID 43112735 (Surgery, 61,9): 34 pazienti, retrocesso dal redattore
    ab = "METHODS: consecutive cohort.\nRESULTS: Seven of 34 patients developed grade B fistula."
    serie = rec("Quantitative fluorescence of the pancreaticojejunostomy", abstract=ab)
    assert "piccola_serie" in serie["segnali"]
    # 11/12/2026: da 0,85 a 0,75
    assert rules.punteggio(serie, 2.0, 3, NOW, CFG)["penalita_tipo"] == 0.75
    # PMID 43107949: RCT su 78 pazienti, nessuna penalità
    rct = rec("Ultrasonic hemorrhoidectomy: a randomized controlled trial",
              abstract="METHODS: A total of 78 patients were randomly assigned.",
              tipi=("Journal Article", "Randomized Controlled Trial"))
    assert "piccola_serie" not in rct["segnali"]


def test_preclinico_penalizzato():
    # PMID 43109984 (J Hepatol, 51,3): modello murino, escluso dal redattore il 01/12/2026
    r = rec("Chronic stress promotes intrahepatic cholangiocarcinoma by depleting "
            "Lactobacillus-derived indole-3-lactic acid",
            abstract="METHODS: Two primary ICC mouse models were subjected to stress.\nRESULTS: "
                     "In murine models, chronic stress accelerated tumor growth.",
            rivista="J Hepatol")
    assert "preclinico" in r["segnali"]
    assert rules.punteggio(r, 2.0, 3, NOW, CFG)["penalita_tipo"] == 0.50   # 06/12/2026
    # uno studio clinico che cita un modello animale una sola volta non è preclinico
    clin = rec("Outcomes after hepatectomy",
               abstract="METHODS: 210 patients. Previous mouse data suggested benefit.")
    assert "preclinico" not in clin["segnali"]


def test_trial_di_fase_ii_non_e_piccola_serie():
    # PMID 43112243 (BJS, fase II FLOT, 54 pazienti): promosso dal redattore
    r = rec("Multicentre phase II study of neoadjuvant FLOT for oesophageal SCC",
            abstract="RESULTS: Of the 54 patients enrolled into the trial, 53 were analysed.",
            tipi=("Journal Article", "Clinical Trial, Phase II", "Multicenter Study"))
    assert "piccola_serie" not in r["segnali"]


def test_segnalazioni_maude_contano_come_unita():
    # PMID 43108202: 617 segnalazioni MAUDE, «n = 70» è il campione di validazione
    r = rec("Device failure mode in robotic cholecystectomy: FDA MAUDE analysis",
            abstract="Of 617 reports, 89 involved harm; a blinded sample (n = 70) was reviewed.")
    assert rules.n_pazienti(r) == 617
    assert "piccola_serie" not in r["segnali"]


# --- 01/12/2026 (sera): numeri in lettere, frazioni, appaiamento ---------------------------
@pytest.mark.parametrize("testo,atteso", [
    ("RESULTS: Fourteen patients (10 adenocarcinoma and 4 ASCC) were included.", 14),
    ("METHODS: One hundred and twenty-five patients underwent RYGB.", 125),
    ("Four hundred eighty-four patients underwent rTEP.", 484),
    ("De novo hiatal hernia incidence was 14.3% (47/329).", 329),
    ("RESULTS: 8,545 Canadians with gastric cancer were included.", 8545),
    ("RESULTS: 38,188 Veterans underwent colectomy.", 38188),
])
def test_numerosita_forme_aggiuntive(testo, atteso):
    assert rules.n_pazienti(rec("Study.", abstract=testo)) == atteso


@pytest.mark.parametrize("testo", [
    "Two groups of patients were compared.",                 # 'groups of' non è un campione
    "Bleeding occurred in seven patients.",                  # in lettere a metà frase: sottogruppo
    "Validated in 2023 Japanese cohorts.",                   # anno, non pazienti
    "Fifteen surgeons participated in the Delphi rounds.",   # chirurghi, non pazienti
])
def test_numerosita_forme_escluse(testo):
    assert rules.n_pazienti(rec("Study.", abstract=testo)) is None


@pytest.mark.parametrize("testo,totale,appaiati", [
    ("A total of 421 patients were included, with 142 patients matched after PSM.", 421, 142),
    ("RESULTS: 260 patients were eligible. After propensity score matching using 7 variables, "
     "34 patients were included in each group.", 260, 68),
    ("Matching yielded 372 pairs (N = 744).", 744, 744),
    # PMID 43112736 (TriNetX): 6.827 per braccio dopo il matching. 11/12/2026: con «or» fra i
    # bracci il totale è la somma 113.654 + 7.401 (prima il solo braccio maggiore); gli appaiati
    # e quindi n_pazienti non cambiano
    ("Appendectomy (n = 113,654) or antibiotics (n = 7,401). After propensity score matching, "
     "6,827 patients remained in each cohort.", 121055, 13654),
    ("The matched cohort comprised 54 female patients with fibromyalgia and 292 female controls.",
     346, 346),
    ("Before matching, a leak occurred in 3.1% (7/228). After matching, the matched cohort (n = 104 vs. n = 104) "
     "was analysed.", 228, 208),
])
def test_campione_appaiato(testo, totale, appaiati):
    r = rec("Study.", abstract=testo)
    assert rules.n_campione(r) == (totale, appaiati)
    assert rules.n_pazienti(r, CFG) == appaiati
    assert rules.punteggio(r, 2.0, 3, NOW, CFG)["n_totale"] == totale


# --- 02/12/2026: revisioni dichiarate narrative, frazioni con percentuale, fascicoli, lotti -----
RLT = ("Robotic liver transplantation (RLT) is moving from proof of technical feasibility toward "
       "expansion of clinical indications. This structured narrative review uses a recent systematic "
       "review as an evidence map and updates the literature through September 2026.")
SP_ESO = ("We searched PubMed/MEDLINE, Scopus and the Cochrane Library through July 31, 2026. Two "
          "reviewers independently screened studies and extracted data. Ten reports described 123 "
          "index procedures. Registration: PROSPERO CRD420261478811.")


def test_revisione_sistematica_che_si_dichiara_narrativa():
    # PMID 43117632 (J Robot Surg, 49,7, rank 3): sostituito dal redattore il 02/12/2026
    tipi = ("Journal Article", "Systematic Review", "Review")
    r = rec("Expanding indications for robotic liver transplantation", abstract=RLT,
            rivista="J Robot Surg", tipi=tipi)
    assert "revisione_narrativa" in r["segnali"] and "revisione_sistematica" not in r["segnali"]
    assert rules.punteggio(r, 2.0, 3, NOW, CFG)["penalita_tipo"] == 0.85
    # PMID 43117637: revisione sistematica vera, invariata
    sr = rec("Esophagectomy with the da Vinci single-port system: a systematic review",
             abstract=SP_ESO, rivista="J Robot Surg", tipi=tipi)
    assert "revisione_sistematica" in sr["segnali"] and "revisione_narrativa" not in sr["segnali"]
    # con Meta-Analysis il segnale resta sistematico anche se il testo cita una «narrative review»
    ma = rec("X", abstract="This narrative review and meta-analysis pooled 12 trials.",
             tipi=tipi + ("Meta-Analysis",))
    assert "revisione_narrativa" not in ma["segnali"]


@pytest.mark.parametrize("testo,atteso", [
    # PMID 43114353 (BMC Surg): n_pazienti era vuoto
    ("Mismatch repair-deficient (dMMR) and mismatch repair-proficient (pMMR) tumors were observed "
     "in 29/185 (15.7%) and 156/185 (84.3%) patients, respectively.", 185),
    ("Recurrence occurred in 12/48 (25 %) of cases.", 48),
])
def test_numerosita_da_frazione_con_percentuale(testo, atteso):
    assert rules.n_pazienti(rec("Study.", abstract=testo)) == atteso


def test_frazione_senza_percentuale_non_conta():
    # «R0 18/20»: senza percentuale né parentesi la frazione resta fuori
    assert rules.n_pazienti(rec("Study.", abstract="R0 was achieved in 18/20; morbidity 7/20.")) is None


def _cand(pmid, score, rivista="Surg Obes Relat Dis", edat="2026-12-01T18:00:00", **kw):
    return {"pmid": pmid, "score": score, "rivista_sigla": rivista, "edat": edat, "segnali": [], **kw}


def test_limite_di_tre_lavori_per_fascicolo():
    # 02/12/2026: 4 lavori di SOARD dallo stesso deposito ai rank 1-4 dell'eso-gastrico
    cand = [_cand(str(i), 90 - i) for i in range(4)] + \
           [_cand(str(10 + i), 50 - i, rivista="Surg Endosc", edat=f"2026-11-2{i}T10:00:00")
            for i in range(5)]
    top, resto = pipeline.applica_limite_fascicolo(cand, 7, 3)
    assert [c["pmid"] for c in top] == ["0", "1", "2", "10", "11", "12", "13"]
    assert resto[0]["pmid"] == "3" and "limite_fascicolo" in resto[0]["segnali"]
    assert [c["pmid"] for c in resto] == ["3", "14"]


def test_limite_fascicolo_non_svuota_l_area():
    # pool insufficiente: il quarto lavoro dello stesso fascicolo rientra
    cand = [_cand(str(i), 90 - i) for i in range(4)] + [_cand("9", 10, rivista="Surg Endosc")]
    top, resto = pipeline.applica_limite_fascicolo(cand, 7, 3)
    assert [c["pmid"] for c in top] == ["0", "1", "2", "3", "9"] and resto == []
    assert "limite_fascicolo" not in top[3]["segnali"]


def test_fascicolo_e_il_deposito_del_giorno_non_il_numero():
    # stesso giorno, stessa rivista: stesso fascicolo; giorni diversi: fascicoli diversi
    c = _cand("3", 1, edat="2026-12-01T08:00:00")
    d = _cand("4", 1, edat="2026-12-01T23:00:00")
    e = _cand("5", 1, edat="2026-11-30T23:00:00")
    assert rules.chiave_fascicolo(c) == rules.chiave_fascicolo(d) != rules.chiave_fascicolo(e)
    # pubblicazione continua (J Robot Surg, «volume 20, numero 1» per tutto l'anno): il numero
    # non unisce lavori depositati in giorni diversi
    a = _cand("1", 1, rivista="J Robot Surg", volume="20", fascicolo="1", edat="2026-12-01T08:00:00")
    b = _cand("2", 1, rivista="J Robot Surg", volume="20", fascicolo="1", edat="2026-11-20T08:00:00")
    assert rules.chiave_fascicolo(a) != rules.chiave_fascicolo(b)
    # nessun limite nella configurazione: comportamento di prima
    cand = [_cand(str(i), 90 - i) for i in range(5)]
    assert len(pipeline.applica_limite_fascicolo(cand, 7, None)[0]) == 5


def test_volume_e_numero_dal_record_pubmed():
    x = XML.replace("<Title>", "<JournalIssue><Volume>33</Volume><Issue>4</Issue></JournalIssue><Title>")
    r = fetch.parse_article(etree.fromstring(x))
    assert (r["volume"], r["fascicolo"]) == ("33", "4")
    r = fetch.parse_article(etree.fromstring(XML))
    assert (r["volume"], r["fascicolo"]) == ("", "")


def test_riviste_a_zero_distinte_fra_lotti_e_ferme(monkeypatch):
    # Ann Coloproctol e J Anus Rectum Colon: sigla giusta, deposito a lotti bimestrali/trimestrali
    ZERO = ("Ann Coloproctol", "J Anus Rectum Colon", "Can J Surg")

    def finto(term, d_from=None, d_to=None):
        if d_from is None:
            return 900                      # sigla risolta: migliaia di record storici
        if (d_to - d_from).days < 20:
            return 0 if any(f'"{j}"' in term for j in ZERO) else 5
        return 0 if '"Can J Surg"' in term else 11
    monkeypatch.setattr(fetch, "count", finto)
    v = pipeline.verifica_sigle(CFG, dt.date(2026, 11, 19), dt.date(2026, 12, 2), 0)
    assert v["sigle_sospette"] == []
    assert set(v["riviste_a_lotti"]) == {"Ann Coloproctol", "J Anus Rectum Colon"}
    assert v["riviste_ferme_120_giorni"] == ["Can J Surg"]


# --- 03/12/2026: campione dichiarato nel titolo prevale sul denominatore dell'abstract -------
def test_numerosita_dal_titolo_serie_di_casi():
    # PMID 43120197 (Surg Endosc): n_pazienti era 1368, il denominatore delle DCP
    r = rec("Endoscopic salvage treatment with balloon-assisted enteroscopy for pancreatojejunostomy "
            "dehiscence after pancreaticoduodenectomy: a case series of ten patients.",
            abstract="METHODS: We retrospectively reviewed consecutive patients who underwent PD. "
                     "RESULTS: Of the 1368 patients who underwent PD, 10 (0.7%) underwent BAE-ERCP "
                     "for PJ dehiscence. Technical success was 90.0%.")
    assert rules.n_pazienti(r) == 10
    assert rules.n_campione(r)[0] == 1368   # n_totale resta quello di partenza


@pytest.mark.parametrize("titolo,atteso", [
    ("Outcomes of 245 patients undergoing robotic hepatectomy", 245),
    ("Hepatic resection in two patients with giant hemangioma", 2),
    ("Ten-year experience with laparoscopic pancreatoduodenectomy", None),
    ("Long-term outcomes after sleeve gastrectomy: a 5 years follow-up", None),
])
def test_n_dal_titolo(titolo, atteso):
    assert rules.n_dal_titolo({"titolo_en": titolo}) == atteso


def test_titolo_senza_numero_lascia_il_totale():
    r = rec("Robotic vs laparoscopic distal pancreatectomy across a national registry",
            abstract="Of 1802 procedures, 1071 (59.4%) were LDP and 731 (40.6%) RDP.")
    assert rules.n_pazienti(r) == 1802


def test_appaiati_prevalgono_sul_titolo():
    r = rec("Laparoscopic versus open colectomy in 2000 patients",
            abstract="After propensity score matching, 300 pairs were analysed.")
    assert rules.n_pazienti(r, CFG) == 600


def test_anno_preceduto_dal_mese_non_e_un_campione():
    # PMID 43126982 (Langenbeck's): n_pazienti era 2023, l'anno di «January 2023 ... People's Hospital»
    r = rec("Home enteral nutrition and adjuvant chemotherapy after minimally invasive "
            "pancreaticoduodenectomy",
            abstract="METHODS: Patients who underwent laparoscopic or robotic PD with PDAC between "
                     "March 2020 and January 2023 at Zhejiang Provincial People's Hospital were "
                     "enrolled. RESULTS: A total of 95 patients met the inclusion criteria and 42 "
                     "patients received the HEN.")
    assert rules.n_pazienti(r) == 95
    assert rules.n_campione(r)[0] == 95


@pytest.mark.parametrize("frase", [
    "165 patients were assessed for eligibility and 151 were enrolled",
    "165 patients were screened for eligibility; 151 were enrolled",
    "Of 165 patients screened, 151 were enrolled",
])
def test_valutati_per_eleggibilita_non_sono_il_campione(frase):
    # PMID 43132088 (EFFICACI): n_pazienti era 165, i valutati; i randomizzati sono 151
    r = rec("Infliximab versus vedolizumab after failure of a first anti-TNF agent (EFFICACI): "
            "a randomised controlled trial",
            abstract=f"FINDINGS: {frase} and randomly assigned to infliximab (n=73) or vedolizumab "
                     "(n=78). 60 (40%) of 151 patients were female.")
    assert rules.n_pazienti(r) == 151


def test_anno_dopo_in_resta_escluso_e_numero_normale_resta():
    r = rec("Outcomes after hepatectomy",
            abstract="In 2019 patients were enrolled. A total of 412 patients were analysed.")
    assert rules.n_pazienti(r) == 412


# --- 06/12/2026: correzioni dall'edizione del 06/12 ----------------------------------------
def test_guideline_concordant_non_e_linea_guida():
    # PMID 43142641 (Ann Surg): studio di coorte SEER, non una linea guida
    r = rec("Association Between Statewide Medicaid Expansion, Receipt of Guideline-concordant "
            "Therapy, and Mortality in Esophageal Cancer.")
    assert "linea_guida_da_titolo" not in r["segnali"]
    for tit in ("Guideline-directed medical therapy before bariatric surgery",
                "Concordant care with NCCN guidelines in gastric cancer"):
        assert "linea_guida_da_titolo" not in rec(tit)["segnali"], tit
    # le linee guida vere restano riconosciute
    assert "linea_guida_da_titolo" in rec("EAES guidelines on hiatal hernia repair")["segnali"]
    assert "linea_guida_da_titolo" in rec("Guidelines for perioperative care in esophagectomy")["segnali"]


def test_esofagogrammi_contano_come_unita():
    # PMID 43142718 (JACS): n_pazienti era 2 («Two patients had negative studies»)
    ab = ("RESULTS: Among 1,479 postoperative studies (1,132 after myotomy and 347 after hiatal "
          "hernia repair), 1,473 (99.6%) were negative for leak. Two patients had negative studies "
          "after peroral endoscopic myotomy but subsequently re-presented.")
    r = rec("Routine Esophagogram after Surgery for Benign Esophageal Diseases: Is It Necessary?",
            abstract=ab, rivista="J Am Coll Surg")
    assert rules.n_pazienti(r) == 1479
    assert "piccola_serie" not in r["segnali"]
    # i «studies» di una metanalisi non diventano pazienti
    assert rules.n_pazienti(rec("Meta-analysis", abstract="Fourteen studies with 2153 patients "
                                "were included.")) == 2153


def test_preclinico_scende_sotto_gli_studi_clinici():
    # PMID 43140020 (Obes Surg): modello di ratto, 55,9 al rank 2 con 0,75
    ab = ("METHODS: Male Wistar rats were fed a high-fat diet. RESULTS: In rats, sleeve "
          "gastrectomy was feasible.")
    r = rec("Obese rat model for bariatric surgery research", abstract=ab, rivista="Obes Surg")
    assert "preclinico" in r["segnali"]
    p = rules.punteggio(r, 4.8, 3, NOW, CFG)
    assert p["penalita_tipo"] == 0.50


def test_area_del_titolo_prevale_sulle_covariate():
    # PMID 43139964 (J Robot Surg): 'gastrectomy' solo fra le covariate
    ab = ("Robot-assisted colectomy was covered by national health insurance in Japan in 2022. "
          "We adjusted for robotic system density, prior robotic gastrectomy and robot-assisted "
          "radical prostatectomy volumes.")
    r = rec("Prefecture-level uptake of robot-assisted colectomy in Japan", abstract=ab,
            rivista="J Robot Surg")
    cl = rules.classifica(r, CFG)
    assert cl["area"] == "colon-retto"
    assert "eso-gastrico" in cl["aree_secondarie"]
    # se nessuna area ha termini nel titolo, resta il punteggio keyword
    r2 = rec("Regional uptake of robotic surgery in Japan", abstract=ab, rivista="J Robot Surg")
    assert rules.classifica(r2, CFG)["area"] == "eso-gastrico"


# --- 08/12/2026: proposte dal debrief dell'08/12 ---------------------------------------------
RAMPS_TME = (
    "BACKGROUND: Radical antegrade modular pancreatosplenectomy (RAMPS) is an oncological procedure "
    "for left-sided pancreatic tumors. Robotic low anterior resection of the rectum (LARR) with total "
    "mesorectal excision (TME) is a well-established minimally invasive approach to treating rectal cancer.\n"
    "PATIENTS AND METHODS: A 70-year-old woman with cT3N1 low rectal adenocarcinoma underwent neoadjuvant "
    "chemoradiation with the intention of total neoadjuvant therapy (TNT).\n"
    "RESULTS: A two-phase robotic workflow was performed using the daVinci Xi system. The accompanying "
    "surgical video illustrates key steps of both procedures. Postoperative recovery was uneventful.\n"
    "CONCLUSIONS: Simultaneous robotic anterior RAMPS and TME is feasible and oncologically safe.")


def test_caso_singolo_in_sezione_interna_e_video_dall_abstract():
    # PMID 43147414: 84,4 e rank 1 colon-retto senza segnali
    r = rec("Simultaneous Robotic Anterior RAMPS and Low Anterior Rectal Resection with TME.",
            abstract=RAMPS_TME, rivista="Ann Surg Oncol")
    assert {"case_report", "video"} <= set(r["segnali"])
    con, _ = score(r, "colon-retto")
    r["segnali"] = []
    senza, _ = score(r, "colon-retto")
    # 09/12/2026: caso singolo + video, penalità combinata 0,50 (era 0,75 del solo case_report)
    assert con == pytest.approx(senza * 0.50, abs=0.1)


def test_coorte_con_un_caso_descritto_non_e_case_report():
    ab = ("METHODS: We retrospectively analysed 152 patients who underwent hepatectomy.\n"
          "RESULTS: Mortality was 1.3%. A 64-year-old man died of liver failure on day 12.")
    assert "case_report" not in rec("Outcomes after major hepatectomy", abstract=ab)["segnali"]


def test_video_solo_se_dichiarato_come_contenuto():
    ab = "METHODS: 120 patients were recorded on video-assisted thoracoscopic surgery. RESULTS: ok."
    assert "video" not in rec("Thoracoscopic esophagectomy outcomes", abstract=ab)["segnali"]


def test_rassegna_critica_senza_tipo_review():
    # PMID 43147417: TNT nel retto con metastasi epatiche, solo «Journal Article», 60,1 rank 2
    ab = ("BACKGROUND: The role of total neoadjuvant therapy (TNT) in rectal cancer with synchronous "
          "liver metastases remains uncertain.\nMETHODS: We critically reviewed prospective single-arm "
          "studies and retrospective surgical cohorts, distinguishing conventional TNT from induction "
          "systemic therapy.\nRESULTS: A TNT-like approach can deliver systemic therapy early.\n"
          "CONCLUSIONS: TNT-like treatment is a reasonable option for selected patients.")
    r = rec("Total Neoadjuvant Therapy for Rectal Cancer with Synchronous Liver Metastases",
            abstract=ab, rivista="Ann Surg Oncol")
    assert "revisione_narrativa" in r["segnali"]


@pytest.mark.parametrize("frase", [
    "METHODS: We retrospectively reviewed the medical records of 240 patients. RESULTS: ok.",
    "METHODS: Two surgeons critically reviewed the operative videos of 88 patients. RESULTS: ok.",
])
def test_revisione_di_cartelle_resta_studio_originale(frase):
    assert "revisione_narrativa" not in rec("Outcomes of hernia repair", abstract=frase)["segnali"]


def test_neonati_sono_unita_del_campione():
    # PMID 43147517: n_pazienti 5 da «T1 (n = 5)» invece dei 9 neonati
    ab = ("METHODS: We retrospectively included all infants diagnosed with H-TEF.\n"
          "RESULTS: Nine neonates (6 males, 3 females) underwent thoracoscopic repair. Fistula levels "
          "were T2 (n = 3), T1 (n = 5), and C7 (n = 1).")
    r = rec("Thoracoscopic management of congenital H-type tracheoesophageal fistula: a case series",
            abstract=ab)
    assert rules.n_pazienti(r, CFG) == 9


# --- 09/12/2026: regole dal debrief del 09/12 ---------------------------------------------
def test_sigla_definita_su_unita_clinica_vale_come_unita():
    # PMID 43153078 (Hernia, VHA): n_pazienti era vuoto
    testo = ("PURPOSE: examines the changes in volume and practice patterns of ventral hernia repair "
             "(VHR) performed within the Veterans Health Administration. RESULTS: Among 215,647 VHR, "
             "19.9% were minimally invasive (MIS-VHR) while 80.1% were open operations.")
    r = rec("Two decades of ventral hernia repairs in the VHA system.", abstract=testo, rivista="Hernia")
    assert rules.n_pazienti(r, CFG) == 215647
    assert "grande_coorte" in r["segnali"]


def test_sigla_non_definita_non_e_unita():
    testo = "METHODS: We compared 1,200 VHR performed in two centres with outcomes at 30 days."
    assert rules.n_pazienti(rec("Study.", abstract=testo)) is None


def test_consecutivi_non_contano_fra_le_parole_intermedie():
    # PMID 43149802 (Surg Endosc, workflow Harmonic): prendeva il sottogruppo «n = 143»
    testo = ("METHODS: We retrospectively analyzed 255 consecutive single-surgeon robotic distal "
             "gastrectomies with D2 lymphadenectomy (April 2018-June 2024). Three sequential "
             "workflows were implemented: simple (n = 54), Fusion (n = 143), and Harmonic (n = 58).")
    assert rules.n_pazienti(rec("Study.", abstract=testo)) == 255


def test_screened_prima_del_numero_usa_gli_inclusi():
    # PMID 43149866 (Obes Surg, sleeve): prendeva i 384 valutati invece dei 336 inclusi
    testo = ("METHODS: This single-center retrospective cohort study screened 384 patients undergoing "
             "SG from August 2024 to August 2025; 336 were included. RESULTS: Mean BMI was 44.3.")
    assert rules.n_pazienti(rec("Study.", abstract=testo)) == 336


def test_rivisti_prima_del_numero_restano_il_campione():
    testo = "METHODS: We retrospectively reviewed 412 patients; 380 were included in the analysis."
    assert rules.n_pazienti(rec("Study.", abstract=testo)) == 412


def test_video_caso_penalizzato_piu_del_solo_case_report():
    # PMID 43147414 (Ann Surg Oncol): RAMPS + TME, 59,5 al rank 1 del colon-retto
    testo = ("BACKGROUND: RAMPS is an oncological procedure. PATIENTS AND METHODS: A 70-year-old "
             "woman with cT3N1 low rectal adenocarcinoma underwent neoadjuvant chemoradiation. "
             "RESULTS: The accompanying surgical video illustrates key steps of both procedures.")
    r = rec("Simultaneous Robotic Anterior RAMPS and Low Anterior Rectal Resection with TME.",
            abstract=testo, rivista="Ann Surg Oncol")
    assert {"case_report", "video"} <= set(r["segnali"])
    p = rules.punteggio(r, 2.0, 3, NOW, CFG)
    assert p["penalita_tipo"] == 0.50
    r["segnali"] = ["case_report"]
    assert rules.punteggio(r, 2.0, 3, NOW, CFG)["penalita_tipo"] == 0.75


# --- 10/12/2026 -----------------------------------------------------------------------------
def test_cartelle_e_denunce_sono_unita_del_campione():
    # PMID 43158778 (Ann Surg Oncol, MMC in HIPEC) e 43154425 (J Gastrointest Surg): n vuoto
    t1 = ("METHODS: We retrospectively reviewed 105 charts of patients treated with CRS-HIPEC "
          "between September 2013 and September 2025 at the National Cancer Institute.")
    assert rules.n_pazienti(rec("Study.", abstract=t1)) == 105
    t2 = ("METHODS: This retrospective study analyzed 5,779 occupational hernia claims from 5,169 "
          "claimants (2018-2026).")
    assert rules.n_pazienti(rec("Study.", abstract=t2)) == 5779


def test_due_bracci_in_confronto_si_sommano():
    # PMID 43155306 (Obes Surg, GLP-1 RA prima del RYGB): prendeva 202, il solo braccio di confronto
    testo = ("METHODS: All primary laparoscopic RYGB at our tertiary center between January 2017 and "
             "April 2023 were retrospectively analyzed, comparing patients treated with preoperative "
             "GLP-1RA followed by surgery (MS group, n=68) versus upfront surgery (S group, n=202). "
             "RESULTS: Baseline BMI was comparable.")
    assert rules.n_pazienti(rec("Study.", abstract=testo)) == 270


def test_somma_dei_bracci_non_supera_il_totale_dichiarato():
    testo = ("METHODS: We included 1,240 patients. RESULTS: Leak occurred in robotic (n = 12) versus "
             "laparoscopic (n = 30) resections.")
    assert rules.n_pazienti(rec("Study.", abstract=testo)) == 1240


def test_metanalisi_dichiarata_nel_titolo_e_marcata():
    # PMID 43160374 (J Gastrointest Surg): solo «Review» in PubMed, nessun segnale
    r = rec("Is Hiatal Hernia Repair During Laparoscopic Sleeve Gastrectomy Superior to Sleeve "
            "Gastrectomy Alone? A Systematic Review and Meta-Analysis of Randomized controlled Trials.",
            tipi=("Journal Article", "Review"), rivista="J Gastrointest Surg")
    assert {"metanalisi", "revisione_sistematica"} <= set(r["segnali"])
    assert "revisione_narrativa" not in r["segnali"]
    # la marcatura non cambia lo score
    a = rules.punteggio(r, 2.0, 3, NOW, CFG)["score"]
    r["segnali"] = []
    assert rules.punteggio(r, 2.0, 3, NOW, CFG)["score"] == a


def test_protocollo_di_revisione_sistematica_non_e_marcato():
    r = rec("Robotic versus laparoscopic rectal surgery: protocol for a systematic review and "
            "meta-analysis.")
    assert not {"metanalisi", "revisione_sistematica"} & set(r["segnali"])


# --- 11/12/2026 ---------------------------------------------------------------------------
def test_bracci_alternativi_con_or_e_sigla_si_sommano():
    # PMID 43167141 (Surg Obes Relat Dis, bariatrica nelle IBD): prendeva 29, il solo Crohn
    testo = ("METHODS: Multicenter retrospective cohort study of patients with Crohn's disease (CD; "
             "n = 29) or ulcerative colitis (UC; n = 21) undergoing SG or RYGB (2002-2017). "
             "RESULTS: Major revisions occurred in 1/22 CD-SG, 1/10 UC-RYGB, and 3/7 CD-RYGB patients.")
    assert rules.n_pazienti(rec("Ten-year weight and longitudinal safety outcomes.", abstract=testo)) == 50


def test_record_bibliografici_di_una_rassegna_non_sono_pazienti():
    # PMID 43162945 (J Abdom Wall Surg, scoping review): 1.992 record davano grande_coorte
    testo = ("METHODS: This scoping review followed the Arksey-O'Malley framework, JBI guidance, and "
             "PRISMA-ScR. PubMed/MEDLINE, Embase, and Web of Science were searched. RESULTS: The "
             "searches identified 1,992 records; after removal of 164 cross-database duplicates, 1,827 "
             "were screened, 52 reports were assessed in full text, and 45 were included.")
    r = rec("Quantitative functional imaging of abdominal wall biomechanics: a scoping review.",
            abstract=testo, tipi=("Journal Article", "Review"))
    assert rules.n_pazienti(r) is None
    assert "grande_coorte" not in r["segnali"]


def test_record_di_registro_restano_il_campione():
    testo = ("METHODS: We identified 12,345 records from the ACS-NSQIP database (2018-2022). "
             "RESULTS: Leak occurred in 3.1%.")
    assert rules.n_pazienti(rec("Anastomotic leak after colectomy.", abstract=testo)) == 12345


def test_metanalisi_conta_i_pazienti_non_i_record():
    testo = ("METHODS: A systematic review was conducted following PRISMA. RESULTS: The search "
             "yielded 2,310 records; twelve studies comprising 2045 patients were included.")
    assert rules.n_pazienti(rec("Pancreatic exocrine function after bariatric surgery: a "
                                "systematic review and meta-analysis.", abstract=testo)) == 2045


# --- 15/12/2026: sintesi di casi (revisioni sistematiche di case report) ---------------------
def test_revisione_di_case_report_con_pazienti_in_lettere_e_penalizzata():
    # PMID 43183069 (Ann R Coll Surg Engl): 7 studi, 8 pazienti; 32,5 e rank 5 senza penalità
    testo = ("INTRODUCTION: Intramural haematoma of the gastrointestinal tract is rare. METHODS: A "
             "systematic review was conducted in accordance with PRISMA guidelines. RESULTS: Seven "
             "studies comprising eight patients were included. The median age was 40.5 years.")
    r = rec("Intramural caecal haematoma: a systematic review of clinical presentation, diagnosis, "
            "management and outcomes.", abstract=testo, rivista="Ann R Coll Surg Engl")
    assert "sintesi_casi" in r["segnali"]
    pen = rules.punteggio(r, 2.0, 3, NOW, CFG)["penalita_tipo"]
    assert pen == pytest.approx(CFG["formula"]["penalita_segnali"]["sintesi_casi"])


def test_revisione_con_meno_di_100_pazienti_aggregati_e_penalizzata():
    # PMID 43181638 (J Robot Surg, Morgagni robotica): 20 case report, 49 pazienti, 35,5 al rank 2
    testo = ("Robotic repair has gained popularity, but the evidence is confined to isolated case "
             "reports and small series. PubMed, CENTRAL, Web of Science and Scopus were searched. "
             "Thirty-two studies (20 case reports, 12 case series) provided 50 patient records "
             "(49 unique patients): 43 adults and 7 children. No conversion occurred.")
    r = rec("Robotic management of Morgagni hernias in pediatric and adult populations: a "
            "stratified systematic review and descriptive analysis.", abstract=testo,
            rivista="J Robot Surg", tipi=("Journal Article", "Review"))
    assert "sintesi_casi" in r["segnali"]


def test_metanalisi_senza_campione_leggibile_ma_senza_casi_non_e_marcata():
    # PMID 43181562 (single-port vs multi-port robotico): coorti comparative, nessun case report
    testo = ("PubMed/MEDLINE, Embase, CENTRAL, Scopus, and Web of Science were searched. Comparative "
             "adult studies were assessed with ROBINS-I and GRADE. Eleven reports representing 10 "
             "independent cohorts were included. Six independent cohorts used propensity matching.")
    r = rec("Single-port versus multi-port robotic colorectal surgery: a systematic review and "
            "meta-analysis of short-term perioperative and pathological outcomes.", abstract=testo,
            rivista="J Robot Surg", tipi=("Journal Article", "Review"))
    assert "sintesi_casi" not in r["segnali"]


def test_metanalisi_grande_con_sottogruppo_piccolo_non_e_marcata():
    testo = ("METHODS: A systematic review following PRISMA. RESULTS: Twenty-eight studies including "
             "6,009 patients were included; two studies with 40 patients reported spirometry.")
    r = rec("Bariatric surgery and asthma: a systematic review and meta-analysis.", abstract=testo,
            rivista="Obes Surg", tipi=("Journal Article", "Review"))
    assert "sintesi_casi" not in r["segnali"]


def test_metanalisi_di_rct_piccola_non_e_sintesi_di_casi():
    testo = ("METHODS: Randomized controlled trials were identified in four databases. RESULTS: Four "
             "trials including 86 patients were pooled.")
    r = rec("Drain versus no drain after hernia repair: a meta-analysis of randomized controlled "
            "trials.", abstract=testo, tipi=("Journal Article", "Meta-Analysis"))
    assert "sintesi_casi" not in r["segnali"]


# --- 16/12/2026: termini generici condizionati e ernia paraesofagea --------------------------
def test_hepatobiliary_senza_chirurgia_non_aggancia_hpb():
    # PMID 43190641 (NEJM): rank 1 dell'HPB dal solo «potential hepatobiliary disease»
    _, cl = score(rec("Bitopertin for Erythropoietic Protoporphyria and X-Linked Protoporphyria.",
                      abstract="Rare genetic disorders of heme biosynthesis with phototoxic reactions "
                               "and potential hepatobiliary disease. Randomized placebo-controlled "
                               "trial of a glycine transporter inhibitor. " * 2), "hpb")
    assert cl["punteggi_aree"]["hpb"] == 0
    assert cl["area"] is None


def test_hepatobiliary_con_chirurgia_resta():
    _, cl = score(rec("Outcomes of hepatobiliary surgery in octogenarians"), "hpb")
    assert "hepatobiliary" in cl["termini"]


def test_colorectal_cancer_come_screening_non_aggancia_colon_retto():
    # PMID 43188420 (J Am Coll Surg): screening oncologico nei sopravvissuti a trauma grave
    _, cl = score(rec("Routine Primary Care Cancer Screening and Long-Term Survival After Severe "
                      "Traumatic Injury.",
                      abstract="Adults discharged alive after severe injury were eligible for cervical, "
                               "breast, or colorectal cancer screening. Up-to-date screening was "
                               "associated with lower mortality. " * 2), "colon-retto")
    assert cl["punteggi_aree"]["colon-retto"] == 0


def test_colorectal_cancer_chirurgico_resta():
    _, cl = score(rec("Preoperative phase angle and survival after curative colorectal cancer "
                      "surgery"), "colon-retto")
    assert cl["area"] == "colon-retto"
    assert "colorectal cancer" in cl["termini"]


def test_incisional_hernia_senza_ancora_di_parete_non_aggancia():
    # PMID 43190853 (J Robot Surg): estrazione transvaginale nella nefrectomia robotica
    _, cl = score(rec("Natural orifice specimen extraction during robot-assisted nephrectomy: a "
                      "systematic review.",
                      abstract="Transvaginal specimen extraction during robot-assisted nephrectomy. "
                               "None of the reports documented open conversion, infection at the "
                               "extraction site, incisional hernia, or death. " * 2), "parete")
    assert cl["punteggi_aree"]["parete"] == 0


def test_incisional_hernia_con_ancora_di_parete_resta():
    # PMID 43127133: laparocele lombare, nessun altro termine di parete
    _, cl = score(rec("Three arm Hugo RAS setup for preperitoneal repair of a lumbar incisional "
                      "hernia."), "parete")
    assert cl["area"] == "parete"
    # profilassi del laparocele dopo laparotomia mediana
    _, cl = score(rec("Reinforced tension-line suture versus conventional abdominal closure",
                      abstract="Midline laparotomy closure and incidence of incisional hernia. " * 2),
                  "parete")
    assert cl["area"] == "parete"


def test_ernia_paraesofagea_va_in_eso_gastrico():
    # PMID 43187760 (Surg Endosc): finiva in parete a pari punti con l'eso-gastrico
    _, cl = score(rec("Operative trends and predictors of recurrence and reoperation in "
                      "paraesophageal hernia repair: a single-institutional cohort study.",
                      abstract="Adults undergoing PEH repair; mesh use and fundoplication increased. " * 2),
                  "eso-gastrico")
    assert cl["area"] == "eso-gastrico"
    assert cl["punteggi_aree"]["parete"] == 0


def test_hernia_repair_inguinale_con_iato_citato_resta_in_parete():
    _, cl = score(rec("Inguinal hernia repair after previous hiatal surgery"), "parete")
    assert cl["area"] == "parete"


# --- 18/12/2026: correzioni dall'edizione del 18/12 ----------------------------------------
def test_raccomandazioni_di_follow_up_non_sono_linea_guida():
    # PMID 43203391 (Obes Surg): coorte retrospettiva sulle raccomandazioni dello psicologo
    r = rec("Retrospective Analysis of Preoperative Psychological Evaluation Follow-Up "
            "Recommendations, Sociodemographic Factors and Early Metabolic and Bariatric Surgery "
            "Outcomes.", rivista="Obes Surg")
    assert "linea_guida_da_titolo" not in r["segnali"]
    assert "linea_guida_da_titolo" not in rec("Adherence to dietary recommendations after "
                                              "sleeve gastrectomy")["segnali"]
    # le raccomandazioni di pratica restano linee guida
    for tit in ("Recommendations for the management of anal fissure",
                "ESCP recommendations on the use of mesh in parastomal hernia",
                "Evidence-based recommendations for perioperative care in pancreatoduodenectomy",
                "Management of diverticulitis: recommendations from the WSES",
                "Consensus conference on the management of rectal cancer: summary of "
                "recommendations"):
        assert "linea_guida_da_titolo" in rec(tit)["segnali"], tit


# --- 22/12/2026: proposte dai debrief del 17-22/12 -----------------------------------------
def test_numero_attaccato_a_sigla_o_trattino_non_e_campione():
    # PMID 43197458 (JAMA Surg): «GLP-1 RAs in Adults» dava n_pazienti = 1 e piccola_serie
    r = rec("Weight Loss After Metabolic and Bariatric Surgery vs GLP-1 RAs in Adults With Class "
            "II or III Obesity.", rivista="JAMA Surg",
            abstract="RESULTS: A total of 2 350 768 patients were included (mean [SD] age, 49.6 "
                     "[13.7] years); 230 467 (9.8%) underwent MBS. " * 2)
    assert rules.n_pazienti(r) == 2350768
    assert "grande_coorte" in r["segnali"] and "piccola_serie" not in r["segnali"]
    # PMID 43193719 (Langenbecks Arch Surg): «eCura-C2 gastric cancer patients» dava 2
    r = rec("The optimal time of additional surgery after non-curative endoscopic submucosal "
            "dissection in eCura-C2 gastric cancer patients.",
            abstract="METHODS: A retrospective study was conducted. A total of 105 patients were "
                     "included: early surgery group (n = 72) and delayed surgery group (n = 33).")
    assert rules.n_pazienti(r) == 105


def test_decimali_non_sono_campioni():
    # PMID 43195246 (note operatorie da LLM): «4.53 for standard cases» dava 53, «3.89 in
    # high-complexity cases» 89; il campione sono 45 note, nessun paziente
    r = rec("Operative notes under pressure: assessing large language models",
            abstract="RESULTS: The mean score across all 45 notes was 4.24. Overall scores declined "
                     "from 4.53 for standard cases to 3.89 in high-complexity cases (P < 0.001).")
    assert rules.n_pazienti(r) is None
    assert "piccola_serie" not in r["segnali"]


def test_rapporto_linfonodale_non_e_campione():
    # PMID 43197111 (Ann Surg Oncol): caso singolo, «ypT1cN1 (2/41) R0» dava 41
    r = rec("Resection Without Reconstruction of the Occluded Superior Mesenteric Vein in Locally "
            "Advanced Pancreatic Cancer", rivista="Ann Surg Oncol",
            abstract="BACKGROUND: In LA-PDAC, venous obstruction may preclude resection. METHODS: A "
                     "60-year-old man with LA-PDAC presented with SMV obstruction. RESULTS: The "
                     "postoperative course was uneventful. Histopathologic examination confirmed "
                     "PDAC, staged ypT1cN1 (2/41) R0.")
    assert rules.n_pazienti(r) is None
    assert "case_report" in r["segnali"] and "piccola_serie" not in r["segnali"]
    t = "Lymph node ratio was 3/25 (12%) positive nodes in 120 patients."
    assert rules.n_pazienti(rec("Study", abstract=t)) == 120


def test_sottoinsieme_rimanente_non_e_campione():
    # PMID 43209045 (J Hepatobiliary Pancreat Sci): «in the remaining 56 patients» dava 56
    t = ("METHODS: Paired-tissue miRNA profiling was performed on 15 patients from a 71-patient "
         "metabolomic cohort. RESULTS: In a within-cohort sensitivity analysis, both metabolites "
         "met the criteria in the remaining 56 patients.")
    assert rules.n_pazienti(rec("Paired MicroRNA-Metabolite Analysis", abstract=t)) == 15


def test_casi_e_controlli_si_sommano():
    # PMID 43223826 (Pancreatology): «46 patients with PDAC and 223 healthy controls» dava 223
    t = ("METHODS: We performed metagenomic analysis of saliva samples from 46 patients with PDAC "
         "and 223 healthy controls (HC). RESULTS: Beta diversity differed.")
    assert rules.n_pazienti(rec("Oral virome in pancreatic cancer", abstract=t)) == 269


def test_campione_analizzato_dichiarato():
    # PMID 43216042 (Obes Surg): «Of 110 patients who underwent surgery ... The analysis
    # included 89 patients» dava 110
    t = ("METHODS: Of 110 patients who underwent surgery, nine did not attend follow-up. Among "
         "the 101 who returned, 12 were excluded. The analysis included 89 patients (median age, "
         "36 years).")
    r = rec("Liver elasticity after sleeve gastrectomy", abstract=t)
    assert rules.n_pazienti(r) == 89 and rules.n_campione(r)[0] == 110
    t2 = "A total of 300 patients were screened; 250 patients were included in the final analysis."
    assert rules.n_pazienti(rec("Study", abstract=t2)) == 250


def test_cascata_di_interventi_prende_l_ultimo_anello():
    # PMID 43216477 (Surg Oncol): 362 CRS del centro, 35 citoriduzioni secondarie studiate
    t = ("RESULTS: During the study period, 362 patients underwent CRS for CRPM. Of these, 246 "
         "developed recurrent disease, and 35 (14.2%) underwent sCRS. Major complications "
         "occurred in 14%.")
    r = rec("Outcomes of secondary cytoreductive surgery for recurrent colorectal peritoneal "
            "metastases", abstract=t)
    assert rules.n_pazienti(r) == 35 and rules.n_campione(r)[0] == 362


def test_delphi_su_dataset_minimo_e_consenso_metrica():
    # PMID 43193832 (ANZ J Surg, 17 e 20/12): linea_guida_da_titolo e peso 1,2 su un consenso
    # che definisce un dataset minimo e un textbook outcome
    r = rec("Establishing a Novel Minimum Dataset for Anti-Reflux Surgery-Results From a "
            "Binational Delphi Consensus.", rivista="ANZ J Surg")
    assert "consenso_metrica" in r["segnali"] and "linea_guida_da_titolo" not in r["segnali"]
    assert "linea_guida_da_titolo" in rec("Delphi consensus on the management of "
                                          "anti-reflux surgery")["segnali"]


def test_scalini_oltre_14_giorni_hanno_la_query_supplementare():
    # 22/12/2026: HPB a 21 giorni; senza la query supplementare il motore si fermava (KeyError)
    for key, area in CFG["aree"].items():
        if max(area["scalini"]) > 14:
            assert key in CFG["query"]["supplementare"], key
            assert max(area["scalini"]) in CFG["emivita_ore"], key
    assert CFG["aree"]["hpb"]["scalini"][-1] == 21
    assert CFG["aree"]["colon-retto"]["scalini"][-1] == 21


# --- regole dal debrief del 23/12/2026 --------------------------------------------------------
CASI_23_12 = json.loads((pathlib.Path(__file__).parent / "dati" / "casi_2026-12-23.json").read_text())


def caso(pmid):
    r = {**CASI_23_12[pmid], "autori": [], "revisione_paritaria": True}
    r["segnali"] = rules.segnali(r, CFG)
    return r


def test_esclusi_in_rct_danno_il_denominatore():
    # PMID 43224286 (BMC Surg): «the 11 excluded patients (11.2%)» dava n_pazienti = 11
    assert rules.n_pazienti(caso("43224286")) == 98
    t = "Of the enrolled patients, 12 patients were excluded (10%). Outcomes were similar."
    assert rules.n_pazienti(rec("Trial", abstract=t)) == 120
    t2 = "We studied 340 patients; 25 patients were lost to follow-up."
    assert rules.n_pazienti(rec("Cohort", abstract=t2)) == 340


def test_totale_inclusi_batte_la_coorte_storica():
    # PMID 43227565 (PLASTIC-2): 198 è la coorte 2023, «In total 109 patients were included»
    r = caso("43227565")
    assert rules.n_pazienti(r) == 109 and rules.n_campione(r)[0] == 198


def test_expert_consensus_su_un_punteggio_e_consenso_metrica():
    # PMID 43109697 (VR-ISQ): prendeva solo il segnale video
    sg = caso("43109697")["segnali"]
    assert "consenso_metrica" in sg and "linea_guida_da_titolo" not in sg
    # parole di consenso senza metrica: nessun segnale, e mai il peso 1,2
    sg2 = rec("Management of perianal Crohn's disease: an expert consensus approach")["segnali"]
    assert not {"consenso_metrica", "linea_guida_da_titolo"} & set(sg2)
    assert "consenso_metrica" in rec("A Delphi study to define textbook outcome after "
                                     "pancreatoduodenectomy")["segnali"]


def _run_area(monkeypatch, recs, area, cfg=CFG, seen=()):
    for r in recs:
        r.update(scarto=None, doi_plausibile=True, **rules.classifica(r, cfg))
    monkeypatch.setattr(pipeline, "recupera", lambda *a, **k: [dict(x) for x in recs])
    monkeypatch.setattr(pipeline, "prepara", lambda rs, c, now: rs)
    return pipeline.run(dt.date(2026, 12, 23), dt.datetime(2026, 12, 23, 9, 30,
                        tzinfo=pipeline.ROMA), set(seen), cfg)


def test_preclinico_non_ferma_l_allargamento(monkeypatch):
    # 23/12/2026, colon-retto: fermo a 72 ore con 3 selezionabili, uno su 8 topi (PMID 43219994)
    tre = [caso("43227563"), caso("43226845"), caso("43219994")]
    assert "preclinico" in tre[2]["segnali"]
    vecchio = rec("Robotic versus laparoscopic colectomy for colon cancer outcomes",
                  rivista="Dis Colon Rectum", edat="2026-12-18T10:00:00", pmid="900")
    out = _run_area(monkeypatch, tre + [vecchio], "colon-retto")["aree"]["colon-retto"]
    assert out["scalino_giorni"] == 7
    t0 = out["tentativi_scalini"][0]
    assert t0["selezionabili"] == 3 and t0["selezionabili_per_minimo"] == 2
    assert {"43219994", "900"} <= {a["pmid"] for a in out["articoli"]}   # resta pubblicabile


def test_esclusioni_pmid_allargano_la_finestra(monkeypatch):
    epat = [rec(f"Liver resection outcomes {i}", rivista="HPB (Oxford)", pmid=p,
                edat="2026-12-22T10:00:00") for i, p in enumerate(["43223298", "701", "702"])]
    vecchio = rec("Hepatectomy for colorectal liver metastases outcomes", rivista="HPB (Oxford)",
                  edat="2026-12-18T10:00:00", pmid="703")
    res = _run_area(monkeypatch, epat + [vecchio], "hpb")
    out = res["aree"]["hpb"]
    assert out["scalino_giorni"] == 7 and out["tentativi_scalini"][0]["esclusi_pertinenza"] == 1
    assert "43223298" not in {a["pmid"] for a in out["articoli"] + out["riserve"]}
    assert "43223298" in res["esclusi_pertinenza"]


CASI_24_12 = json.loads((pathlib.Path(__file__).parent / "dati" / "casi_2026-12-24.json").read_text())


def caso24(pmid):
    r = {**CASI_24_12[pmid], "autori": [], "revisione_paritaria": True}
    r["segnali"] = rules.segnali(r, CFG)
    return r


def test_rct_con_organoidi_non_e_preclinico_e_conta_i_randomizzati():
    # PMID 43233992 (ORACLE): preclinico per «organoid» e n_pazienti = 564 arruolati
    r = caso24("43233992")
    assert "preclinico" not in r["segnali"]
    assert rules.n_pazienti(r, CFG) == 240 and rules.n_campione(r)[0] == 564
    # lo studio sul ratto resta preclinico («randomly divided», nessun paziente)
    assert "preclinico" in caso24("43229121")["segnali"]
    sg = rec("Patient-derived organoids predict response",
             abstract="Methods: 80 patients were randomly assigned to organoid-guided therapy. "
                      "Organoid cultures were established from biopsies.")["segnali"]
    assert "preclinico" not in sg
    assert "preclinico" in rec("Organoid models of colorectal cancer",
                               abstract="Organoid lines and mice xenografts were studied.")["segnali"]


def test_randomizzati_dopo_lo_screening():
    t = "Of 412 patients screened, 160 patients were randomly assigned (80 vs 80). Results: x."
    assert rules.n_pazienti(rec("Trial", abstract=t)) == 160


def test_volume_annuo_non_e_il_campione():
    # PMID 43233396 (SMART, BJS): «at 100 cases/year» dava 100 su 20 pazienti
    r = caso24("43233396")
    assert rules.n_pazienti(r, CFG) == 20
    assert "piccola_serie" in r["segnali"]


def test_sottogruppo_confermato_dalle_percentuali():
    # PMID 43233364 (redo-IPAA): «Among 258 redo IPAA procedures, 14 patients (5.4%)» → 14
    assert rules.n_pazienti(caso24("43233364"), CFG) == 14
    # esito sul totale: le percentuali successive non hanno 30 come denominatore
    t = ("Among 300 hepatectomies, 30 patients (10%) required reoperation. "
         "Bile leak occurred in 45 patients (15%).")
    assert rules.n_pazienti(rec("Cohort", abstract=t)) == 300


def test_consenso_internazionale_su_una_stadiazione_e_consenso_metrica():
    # PMID 43234605 (EDGE, Gut): Delphi su grading della metaplasia, nessun segnale
    sg = caso24("43234605")["segnali"]
    assert "consenso_metrica" in sg and "linea_guida_da_titolo" not in sg
    assert not {"consenso_metrica", "linea_guida_da_titolo"} & set(
        rec("International consensus on the management of acute appendicitis")["segnali"])


CASI_25_12 = json.loads((pathlib.Path(__file__).parent / "dati" / "casi_2026-12-25.json").read_text())


def caso25(pmid):
    r = {**CASI_25_12[pmid], "autori": [], "revisione_paritaria": True}
    r["segnali"] = rules.segnali(r, CFG)
    return r


def test_rassegna_senza_review_ne_abstract_strutturato_e_revisione_narrativa():
    # PMID 43240275 (Surgery, ricerca qualitativa): nessun segnale, 53,9, rank 1 colon-retto
    r = caso25("43240275")
    assert "revisione_narrativa" in r["segnali"]
    assert rules.punteggio(r, 2.0, 3, NOW, CFG)["penalita_tipo"] == 0.85
    # uno studio originale con campione resta tale
    sg = rec("Outcomes of hernia repair",
             abstract="We reviewed 120 patients and summarized the published literature on mesh.")["segnali"]
    assert "revisione_narrativa" not in sg
    # la rassegna già marcata via PublicationType Review non cambia
    assert "revisione_narrativa" in caso25("43237394")["segnali"]


def test_frequenza_uno_su_n_non_e_il_campione():
    # PMID 43237062 (Am Surg, NIS): «1 in 20,000 women with an ostomy» dava 20.000 e grande_coorte
    r = caso25("43237062")
    # né 20.000 (la frequenza) né 1 («1 million people»): nessun campione leggibile
    assert rules.n_pazienti(r, CFG) is None
    assert not {"grande_coorte", "piccola_serie"} & set(r["segnali"])
    t = "Methods: 450 patients were included. Inguinal hernia affects one in 4 men."
    assert rules.n_pazienti(rec("Cohort", abstract=t)) == 450
    # il registro propensity-matched resta una grande coorte
    r = caso25("43240276")
    assert rules.n_pazienti(r, CFG) == 224728 and "grande_coorte" in r["segnali"]


def test_commento_senza_dati():
    # PMID 43235034 (Colorectal Dis, editoriale sulle tecniche per la fistola anale): nessun segnale
    r = caso25("43235034")
    assert "commento" in r["segnali"]
    assert rules.punteggio(r, 2.0, 7, NOW, CFG)["penalita_tipo"] == 0.85
    # il caso clinico didattico resta case_report, non commento
    sg = caso25("43237252")["segnali"]
    assert "case_report" in sg and "commento" not in sg
    # un abstract breve con numeri o strutturato non è un commento
    assert "commento" not in rec("Short study", abstract="Of 40 patients, 12 healed.")["segnali"]
    assert "commento" not in rec("Short study")["segnali"]


def test_quasi_randomizzato_non_e_rct():
    # PMID 43130814 (Hernia, 26/12/2026): PublicationType Randomized Controlled Trial ma
    # «prospective quasi-randomized study», allocazione alternata
    ab = ("PURPOSE: x. METHODS: This prospective quasi-randomized study included 285 consecutive "
          "patients undergoing emergency exploratory laparotomy who were allocated in an alternating "
          "sequential form to receive conventional fascia closure (CFC, n = 144), and modified fascia "
          "closure (MFC, n = 141). RESULTS: y.")
    tit = ("Evaluation of modified far-near-near-far fascia closure technique after emergency "
           "exploratory laparotomy: a prospective quasi-randomized study.")
    r = rec(tit, abstract=ab, tipi=("Journal Article", "Randomized Controlled Trial"))
    assert "quasi_randomizzato" in r["segnali"] and "rct" not in r["segnali"]
    assert rules.punteggio(r, 2.0, 7, NOW, CFG)["penalita_tipo"] == 1.0
    # piccolo studio ad allocazione alternata: niente piccola_serie, come un RCT
    r = rec("Closure trial", abstract="METHODS: 40 patients were alternately allocated to A or B. "
                                      "RESULTS: z.", tipi=("Journal Article", "Randomized Controlled Trial"))
    assert "quasi_randomizzato" in r["segnali"] and "piccola_serie" not in r["segnali"]
    # un RCT vero resta rct; una metanalisi che cita studi quasi-randomizzati non cambia
    assert "rct" in rec("Trial", abstract="METHODS: 200 patients were randomly assigned. RESULTS: z.",
                        tipi=("Journal Article", "Randomized Controlled Trial"))["segnali"]
    sg = rec("Mesh: a meta-analysis", abstract="Randomized and quasi-randomized trials were included.",
             tipi=("Journal Article", "Meta-Analysis"))["segnali"]
    assert "quasi_randomizzato" not in sg


def test_eso_gastrico_scalino_a_21_giorni():
    # 26/12/2026: eso-gastrico vuoto al tetto dei 14 giorni (78 in finestra, 65 già usciti)
    assert CFG["aree"]["eso-gastrico"]["scalini"][-1] == 21
    assert "eso-gastrico" in CFG["query"]["supplementare"]
    assert set(CFG["query"]["supplementare"]["eso-gastrico"]) <= set(CFG["riviste"])


def test_coppie_di_interventi_non_sono_pazienti_appaiati():
    # PMID 43139491 (Can J Surg, 28/12/2026): «24 pairs of the most common abdominal surgeries»
    # dava n_pazienti = 48 e piccola_serie; il campione sono i 51.445 interventi
    ab = ("METHODS: We analyzed provincial billing data from British Columbia over an 8-year period, "
          "including 24 pairs of the most common abdominal surgeries performed both open and "
          "laparoscopically. RESULTS: We included data from 30\u00a0207 open and 21\u00a0238 "
          "laparoscopic surgeries. Open surgery had an odds ratio of 3.51.")
    r = rec("Open vs laparoscopic surgery and later adhesiolysis", abstract=ab, rivista="Can J Surg")
    assert rules.n_campione(r) == (51445, None)
    assert rules.n_pazienti(r, CFG) == 51445
    assert "piccola_serie" not in r["segnali"] and "grande_coorte" in r["segnali"]


@pytest.mark.parametrize("testo,appaiati", [
    ("After propensity score matching, 300 pairs were analysed.", 600),
    ("Matching yielded 120 pairs of patients.", 240),
])
def test_coppie_di_pazienti_restano_appaiate(testo, appaiati):
    assert rules.n_campione(rec("Study.", abstract=testo))[1] == appaiati


@pytest.mark.parametrize("testo,atteso", [
    ("RESULTS: We included 45 open and 30 laparoscopic repairs.", 75),
    ("RESULTS: 12 male and 8 female patients were treated.", 20),
])
def test_due_gruppi_uniti_da_and(testo, atteso):
    assert rules.n_campione(rec("Study.", abstract=testo))[0] == atteso
