# debrief-engine

Motore deterministico del **Debrief chirurgico** di Antonio Cristaldi
(artefatto claude.ai «Debrief Chirurgico», scheduled task delle 9:30).

Il codice fa la parte meccanica che prima stava dentro il prompt del task:

| Passo | Modulo | Cosa fa |
|---|---|---|
| Recupero | `debrief/fetch.py` | E-utilities NCBI, query A + B + C su 14 giorni, supplementare 15-28 giorni solo se serve. DOI solo da `PubmedData/ArticleIdList` |
| Scarti obbligatori | `debrief/rules.py` → `scarto()` | errata, lettere, commenti, visual abstract, editoriali senza abstract, abstract vuoto |
| Aree e confini | `rules.classifica()` | una sola area per PMID; confine HPB/colon-retto, proctologia ≥ 1,8, ovaio fuori dal colon-retto |
| Deduplica | `pipeline.run()` | scarta i PMID già pubblicati **prima** del ranking |
| Scalini | `pipeline.run()` | 72h→7→10→14 (alto volume), 7→10→14→21→28 (basso volume), stop al primo con ≥ 3 |
| Esclusioni per pertinenza | `config.yaml` → `esclusioni_pmid` | PMID esclusi in redazione: non selezionabili, contati come `esclusi_pertinenza`, la finestra si allarga da sola |
| Minimo per area | `formula.minimo_area_esclude_segnali` | preclinici, case report, sintesi di congresso e di casi restano pubblicabili ma non fermano l'allargamento (`selezionabili_per_minimo`) |
| Punteggio | `rules.punteggio()` | `(0,35×rivista + 0,45×keyword + 0,20×recency)×100`, emivita per scalino, peso 1,2 linee guida, penalità 0,70 |

Il modello (scheduled task) riceve `candidati.json` e fa solo la parte editoriale:
titoli in italiano, take-home, rilevanza, riordino editoriale motivato, trial, contesto, scrittura nel database.

## Uso

```bash
pip install -r requirements.txt --break-system-packages
python -m debrief.pipeline --seen-dir <cartella out_dir di ArtifactData> --out candidati.json
python -m debrief.pipeline --seen pmid_gia_usciti.txt --out candidati.json   # in alternativa
python -m debrief.pipeline --date 2026-10-14 --now 2026-10-14T09:45 --seen ... --out ...   # backtest
python -m pytest -q
```

`--seen-dir`: la cartella in cui ArtifactData salva i documenti delle edizioni degli ultimi 29 giorni;
il motore legge tutti gli `articoli[].pmid`. `--seen`: in alternativa, un PMID per riga.

## Cambiare una regola

Tutte le regole stanno in `config.yaml`: riviste e tier, termini e pesi per area, scalini, emivite,
scarti. Si cambia una riga, si fanno girare i test, si fa il commit con il motivo.
Ogni errore già visto in produzione ha un test in `tests/test_rules.py`.

## Backtest (08/11/2026)

`backtest/run_backtest.py` confronta il codice con le edizioni pubblicate del 13 e 14 ottobre 2026,
aree a 72h (hpb, colon-retto, eso-gastrico): **32 dei 35 articoli pubblicati** stanno nella top-7 del codice,
2 fra le riserve, 1 escluso correttamente (senza abstract, regola introdotta dopo).
Differenza mediana di score rispetto al task: 1,2 punti.

## Allargamento del recupero (16/11/2026)

Dal 09/11 parete e proctologia uscivano vuote anche a 28 giorni e colon-retto, eso-gastrico e HPB
arrivavano al tetto dei 14 giorni con 0-2 articoli: con un'edizione al giorno, il pool delle 35 riviste
veniva consumato più in fretta di quanto si riempisse (circa 3,5-4 lavori nuovi al giorno per le aree
ad alto volume, 1,4 per la parete, 0,7 per la proctologia).

- Query **C** con 12 riviste chirurgiche (sigla MedlineTA e prefisso DOI verificati): J Hepatobiliary
  Pancreat Sci e Surg Obes Relat Dis tier 2, le altre tier 3. Aggiunte anche alle supplementari
  di parete e proctologia.
- `Ann Surg Treat Res` da tier 1 a tier 3 (errore di tier).
- `thymic`, `thymoma`, `intrathoracic` fra le esclusioni del colon-retto (HITHOC agganciava
  `cytoreductive`).
- `--seen-dir`: il motore legge i PMID già usciti direttamente dai JSON delle edizioni.

Prova sullo stato del 16/11 sera (stesse edizioni già uscite): parete da 0 a 3 articoli a 7 giorni,
proctologia da 0 a 2 a 28 giorni, HPB da 2 a 14 giorni a 3 a 72 ore; colon-retto ed eso-gastrico
invariati o +1. La proctologia resta strutturalmente scarsa (in tutto MEDLINE meno di 2 lavori al giorno):
edizioni corte o vuote in quell'area sono attese. `Int J Surg` non ha nuovi record in PubMed dal
29/09/2026: è un ritardo di deposito dell'editore, non della sigla.

## Penalità per tipo di testo e carcinosi non colorettale (18/11/2026)

Nell'edizione del 18/11 lo score metteva in top-7 un case report (chilo-peritoneo dopo resezione
anteriore ultrabassa, 57,0) e una revisione narrativa (lesioni serrate, 60,7) sopra studi clinici
comparativi, e assegnava al colon-retto «PERISCOPE II: lessons learned» (cancro gastrico) per i soli
termini peritoneali.

- `formula.penalita_segnali`: score × 0,75 per `case_report`, × 0,85 per `revisione_narrativa`
  (si applica la più severa). Il campo `penalita_tipo` di ogni candidato riporta il fattore usato.
- `case_report` riconosciuto anche dall'inizio dell'abstract («A 55 year old woman…», «We present a
  case…»); «a case-control/series» non è più un case report.
- `revisione_narrativa`: PublicationType Review senza segni di revisione sistematica/meta-analisi
  nel testo e senza abstract strutturato (METHODS/RESULTS). Molte meta-analisi e alcune coorti sono
  indicizzate solo come Review: restano senza penalità.
- `aree.colon-retto.termini_peritoneali`: HIPEC, cytoreductive, peritoneal metastases e peritonectomy
  contano per il colon-retto solo con un'ancora colorettale o appendicolare (`ancore_colorettali`).
- `aree.colon-retto.termini_deboli`: anche `anastomotic leak` richiede un'ancora colorettale
  (29/11/2026, anastomosi vescico-uretrale dopo prostatectomia finita in colon-retto).

Prova sul recupero del 18/11 (729 record): PERISCOPE II passa a eso-gastrico; escono dal colon-retto
anche una serie PIPAC sul mesotelioma e un consenso PSOGI generico senza riferimenti colorettali
(restano senza area). In top-7 colon-retto il case report e la revisione narrativa escono e
entrano LASRE e la stadiazione Medicare, le stesse scelte fatte a mano nell'edizione. Fra i record in
area, 6 marcati case report e 10 revisioni narrative; un'analisi bibliometrica resta marcata
narrativa (falso positivo accettato).

## Resoconti di congresso e bacino della proctologia (24/11/2026)

Nell'edizione del 24/11 il resoconto del congresso PSOGI 2025 («Take-home messages from the 2025 15th
PSOGI congress», nessun dato originale) stava al rank 2 del colon-retto con 57,7, e la proctologia
arrivava al tetto dei 28 giorni con un solo articolo (27 in finestra: 17 già usciti, 9 scarti).

- Segnale `sintesi_congresso`: titolo con una parola del congresso (congress, meeting, symposium,
  summit, conference, workshop) **e** una del resoconto (take-home, highlights, key updates/messages,
  proceedings, meeting/conference report, report from, summary of, lessons from). Non si applica se
  il lavoro è già marcato linea guida (le consensus conference restano tali). Penalità × 0,85,
  come le revisioni narrative.
- `J Anus Rectum Colon` (Japan Society of Coloproctology, tier 3, DOI 10.23922) nella query C e nella
  supplementare della proctologia: 7 lavori proctologici in 28 giorni, quanti Dis Colon Rectum.
  Fuori whitelist nessun'altra rivista chirurgica superava un lavoro proctologico in 28 giorni
  (il resto è pediatria, case report e riviste generaliste).
- Grafia britannica fra i termini della proctologia: haemorrhoid, faecal incontinence, fistula in ano
  (1,0), obstructed defaecation (0,9). Colorectal Dis, Tech Coloproctol e BJS la usano.

Prova sul recupero del 24/11 con gli stessi PMID già usciti: il PSOGI scende da 57,7 a 48,9 (rank 4);
la proctologia passa da 1 a 7 articoli (9 selezionabili a 28 giorni), di cui 5 di J Anus Rectum Colon
e 1 recuperato dalla grafia britannica. Gran parte dei lavori JARC viene da un unico fascicolo
indicizzato il 29/10: il guadagno stabile atteso è di circa un lavoro proctologico in più a settimana,
non uno al giorno. La proctologia resta un'area a basso volume.

## Proctologia: due riviste in più (27/11/2026)

La proctologia usciva vuota al tetto dei 28 giorni in quattro edizioni su sette (21-27/11): il pool
delle whitelist produce meno di un lavoro nuovo al giorno. Allungare gli scalini oltre i 28 giorni
non serve: i 13 lavori proctologici fra 29 e 42 giorni erano tutti già pubblicati (10-28/10) e
sarebbero stati ripubblicati, perché i PMID già usciti coprono 29 giorni.

- `J Crohns Colitis` (ECCO, tier 2) e `J Surg Res` (tier 3) nella query C e nella supplementare
  della proctologia, con prefissi DOI verificati.
- Prova sull'edizione del 27/11: proctologia da 0 articoli a 28 giorni a 3 articoli a 14 giorni.

## Confini e riprese (30/11/2026)

- `stoma` diventa termine debole del colon-retto: conta solo con un'ancora colorettale. Fra le ancore
  entrano ileostomia, colostomia, Hartmann, chiusura e reversal di stomia.
- `ancore_neutre`: «colon interposition», «colon conduit» e simili si tolgono dal testo prima di cercare
  le ancore colorettali. In eso-gastrico entrano `esophageal reconstruction` e `colon interposition`.
- `esclusioni_globali`: chirurgia neonatale e atresie non ricevono un'area.
- `riammissione`: per parete e proctologia, se al tetto dei 28 giorni l'area resta sotto 3 lavori nuovi,
  il motore riammette fino a 3 PMID usciti in un'edizione di almeno 22 giorni prima (`pmid_ripresi`,
  segnale `ripresa`, campo `gia_uscito_il`). Richiede `--seen-dir`. I nuovi vengono sempre prima.

Effetto sul pool del 30/11 (1673 record a 28 giorni): 6 record cambiano area, tutti fuori dal colon-retto
(pediatria, un visual abstract già scartato, la ricostruzione esofagea in eso-gastrico, la qualità di vita
dopo laparotomia d'urgenza). Parete e proctologia passano da 0 a 3 articoli (3 riprese ciascuna),
eso-gastrico da 2 a 3.

## Revisioni narrative con abstract strutturato e consensi su metriche (01/12/2026)

Nell'edizione del 01/12 due lavori avevano un segnale sbagliato:

- la revisione sulla PDE4 nelle IBD (PMID 43111855, J Crohns Colitis, 49,6) non era marcata
  `revisione_narrativa` perché l'abstract è strutturato, anche se i METHODS dicono «The available
  evidence ... was reviewed»;
- il textbook oncologic outcome per CRS+HIPEC (PMID 43111145, Eur J Surg Oncol, 57,3) era marcato
  `linea_guida_da_titolo` e pesato 1,2 per «Delphi consensus» nel titolo, ma il consenso definisce una
  metrica di qualità, non una pratica clinica.

Modifiche:

- `scarti.revisione_narrativa_metodi`: con PublicationType Review, senza segni di revisione
  sistematica, l'abstract strutturato non esclude più la revisione narrativa se il testo descrive una
  rassegna della letteratura («narrative review», «literature review», SANRA, «the available evidence
  ... was reviewed», «we reviewed the literature»). Penalità × 0,85 come prima.
- `scarti.consenso_metrica_titolo`: se il titolo fa scattare il riconoscimento linea guida solo per
  parole di consenso (Delphi consensus, consensus statement/conference) e contiene una parola di
  metrica (textbook outcome, core outcome set, quality indicator, benchmark, score, definition,
  classification, terminology, grading), il segnale è `consenso_metrica` invece di
  `linea_guida_da_titolo`: nessun peso 1,2, vale il tier della rivista, nessuna penalità. Con
  guideline/recommendations/position statement nel titolo resta linea guida (per «recommendations» vedi le correzioni del 18/12/2026).

Effetto sui candidati del 01/12: PDE4 49,6 → 42,2, TOO 57,3 → 42,7; entrambi restano in top-7.
Sui due file di backtest cambia solo la revisione sulla colecistite perforata (PMID 42869210, titolo
«a narrative review» con abstract strutturato), che ora è marcata narrativa: vero positivo.

## Numerosità: grandi coorti, piccole serie, studi preclinici (01/12/2026)

Nelle note editoriali le correzioni più frequenti erano tre: i grandi studi su database in riviste
tier 2-3 finivano troppo in basso, le piccole serie troppo in alto, i lavori preclinici in riviste tier 1
in testa all'area. Taratura sull'ordine editoriale di 88 edizioni con almeno 3 articoli
(02/11-01/12/2026, 544 articoli, abstract riscaricati da PubMed): il redattore promuoveva in media di
1,15 posizioni gli studi tier 3 con almeno 1.000 pazienti e retrocedeva le serie sotto 100 pazienti
(−0,56); i 5 preclinici pubblicati erano retrocessi di 1,8 posizioni e un sesto escluso.

- `rules.n_pazienti`: numerosità dall'abstract (numero entro tre parole da un'unità clinica:
  patients, repairs, resections, reports…, oppure «n = …»; separatori delle migliaia compresi).
  Si prende il massimo. Esclusi tassi («per 100,000»), anni, numeri approssimati («nearly 1,000»,
  di solito il volume del centro). Ogni candidato ha il campo `n_pazienti` (null se non trovato).
- `grande_coorte` (n ≥ `formula.numerosita.grande_coorte_min`, 2.000): in rivista tier 2-3 il peso
  della rivista sale di una fascia.
- `piccola_serie` (n < 100): × 0,85, esclusi RCT, metanalisi, revisioni sistematiche, PublicationType
  Clinical Trial e testi con «randomly assigned», «were randomized», fase I-III, single-arm.
- `preclinico` (una parola di modello animale/in vitro nel titolo o due nell'abstract, senza grande
  coorte): × 0,75, come i case report.

Soglie scelte su griglia (grande coorte 1.000-5.000, piccola serie 50-100, penalità 0,75-0,92) e
verificate separatamente sulle due metà del mese. Concordanza con l'ordine editoriale (tau di Kendall
media per edizione): da 0,441 a 0,461 (prima metà 0,372 → 0,381, seconda 0,481 → 0,506); primo
classificato coincidente con quello del redattore in 46 edizioni su 88 (prima 42).

Candidati del 01/12: NCDB su 24.392 PDAC 47,6 → 56,4; prospettico su 2.574 riparazioni (BJS Open)
46,0 → 54,8; SEER su 64.493 GEP-NEN 30,7 → 39,5, entra in top-7 al posto del case report su
May-Thurner; modello murino sul colangiocarcinoma 51,3 → 38,5; fluorescenza NIR su 34 pazienti
61,9 → 52,6. Il fase II FLOT (54 pazienti) resta senza penalità. Backtest: cambia una sola top-7
(HPB del 14/10).

Limiti noti: per le coorti con matching il massimo è il campione prima del matching; per i lavori
senza unità riconoscibile `n_pazienti` è null e non scatta nulla.

## Numerosità: appaiamento e forme mancanti (01/12/2026, sera)

Due limiti della versione del mattino: con il propensity score matching la numerosità era il campione
di partenza, non quello analizzato; 123 abstract su 562 dello storico restavano senza numerosità.

- **Campione appaiato.** Nelle frasi con matched/matching/PSM/pairs/IPTW (escluse quelle «before»)
  `rules.n_campione` legge: «372 pairs» → 744; «143 in each group», «51 patients each» → ×2;
  «matched cohort (n = 104 vs. n = 104)» → somma dei due bracci; altrimenti il numero con unità più
  vicino alla parola chiave («421 patients were included, with 142 patients matched» → 142), più
  i controlli se nominati insieme ai casi. Con `formula.numerosita.usa_appaiati` le regole usano il
  campione analizzato; il candidato porta entrambi: `n_pazienti` (usato dalle regole) e `n_totale`.
- **Forme aggiunte.** Numeri in lettere a inizio frase, centinaia comprese («One hundred and
  twenty-five patients»); a metà frase sono quasi sempre sottogruppi («in seven patients») e non
  contano. Denominatore delle frazioni fra parentesi («14.3% (47/329)»). Unità: candidates, veterans,
  beneficiaries, enrollees, controls e alcuni demonimi («8,545 Canadians»; «2023 Japanese» è un anno).
- **Forme escluse di proposito.** «surgeons» e «respondents»: in consensi, survey e studi di formazione
  il numero di chirurghi non misura la forza clinica, e marcarli `piccola_serie` peggiorava l'accordo
  con il redattore. Parole intermedie che rompono il legame numero-unità: of, groups, cohorts, arms,
  centers, hospitals, studies, trials («two groups of patients» non è n = 2).

Sullo storico: abstract senza numerosità da 123 a 103 (i rimasti sono revisioni, case report,
preclinici, consensi, registri senza numeri); 32 campioni appaiati riconosciuti; 64 valori cambiati,
rivisti uno per uno. La concordanza con l'ordine editoriale resta 0,461 (primo classificato coincidente
47/88, prima 46): le soglie (2.000 / 100) restano valide e usare il campione appaiato o il totale non
cambia la classifica, ma il numero che il redattore legge ora è quello giusto. Una versione intermedia
che contava anche numeri in lettere a metà frase e i chirurghi scendeva a 0,452: è il motivo delle due
esclusioni sopra.

## Revisioni dichiarate narrative, frazioni, fascicoli e riviste a lotti (02/12/2026)

Quattro proposte del redattore dopo l'edizione del 02/12:

- `scarti.revisione_narrativa_dichiarata`: un lavoro indicizzato come Systematic Review il cui abstract
  si dichiara revisione narrativa («This structured narrative review uses a recent systematic review as
  an evidence map», PMID 43117632, 49,7, rank 3 in HPB) passa da `revisione_sistematica` a
  `revisione_narrativa` (× 0,85: 42,2, rank 5). Non vale con Meta-Analysis. La revisione sistematica
  vera dello stesso giorno (PMID 43117637) resta invariata.
- Numerosità: denominatore delle frazioni seguite dalla percentuale fra parentesi, «29/185 (15.7%)»
  (PMID 43114353, prima null, ora 185). Senza percentuale la frazione resta fuori.
- `formula.massimo_per_fascicolo: 3`: al più 3 lavori per area dallo stesso fascicolo, inteso come
  rivista + giorno di indicizzazione (il singolo deposito dell'editore). Non volume e numero: gli
  online-first non hanno numero e le riviste a pubblicazione continua (J Robot Surg, Langenbecks Arch
  Surg, BMC Surg) mettono l'intero anno in «volume N, numero 1». Gli esclusi passano fra le riserve con
  il segnale `limite_fascicolo` (elenco in `pmid_limite_fascicolo`); se il pool non basta a riempire
  la top-7 rientrano. Il 02/12 l'eso-gastrico aveva 4 lavori su 7 da un unico deposito di Surg Obes
  Relat Dis: il quarto (CGM dopo bypass, 53,5) va fra le riserve ed entra la serie di esofagectomie SP
  (34,3). Volume e numero restano nel candidato come informazione.
- `verifica_sigle`: le riviste a zero nei 14 giorni non sono sigle sbagliate se hanno lavori negli
  ultimi 120 giorni. Verificato su E-utilities il 02/12: Ann Coloproctol, J Anus Rectum Colon, Int J
  Surg, Ann Surg Treat Res, Ann Gastroenterol Surg e Can J Surg depositano a lotti (bimestrali o
  trimestrali; Int J Surg 119 record in un solo blocco a settembre). Nuovi campi
  `riviste_a_lotti` (con il conteggio a 120 giorni) e `riviste_ferme_120_giorni`. Nessuna sigla
  cambiata: la scarsità della proctologia dipende dal ritmo di deposito, non dal recupero.

## Numerosità dichiarata nel titolo (03/12/2026)

Errore segnalato dall'edizione del 03/12/2026: PMID 43120197 (Surg Endosc), «a case series of ten
patients», aveva `n_pazienti` = 1368 perché l'abstract parte dal denominatore («Of the 1368 patients
who underwent PD, 10 (0.7%) underwent BAE-ERCP»); `piccola_serie` non scattava.

- **Regola.** `rules.n_dal_titolo` legge il campione dichiarato nel titolo (numero + unità clinica,
  stesse regole dell'abstract, ma nel titolo i numeri in lettere valgono anche a metà frase: «ten
  patients»; con più numeri si prende il massimo). In `rules.n_pazienti` l'ordine è: campione appaiato
  (se `usa_appaiati`), poi campione del titolo, poi massimo dell'abstract. `n_totale` non cambia.
- **Scartata** la lettura del pattern «Of N …, M (x%)» nell'abstract: nella maggior parte dei casi M è
  un esito («120 (24%) developed POPF») o un braccio, non il campione studiato.
- **Impatto.** Su 91 candidati reali (backtest 13-14/10 e candidati del 03/12) cambia un solo valore,
  43120197: 1368 → 10, ora `piccola_serie`. Test: `test_numerosita_dal_titolo_*`, `test_n_dal_titolo`.

## Correzioni del 06/12/2026

Dall'edizione del 06/12 (riordini editoriali dichiarati in nota):

- `guideline-` seguito da trattino («Guideline-concordant therapy») non è più una linea guida:
  niente segnale `linea_guida_da_titolo` né peso 1,2 (PMID 43142641).
- Esofagogrammi e «postoperative / contrast / imaging studies» contano come unità del campione
  (PMID 43142718: n_pazienti passava da 2 a 1.479).
- Penalità `preclinico` da 0,75 a 0,50 (PMID 43140020, modello di ratto al rank 2 eso-gastrico).
- `assegnazione.prevalenza_titolo`: se l'area vincente non ha termini nel titolo e un'altra area
  positiva sì, vince il titolo (PMID 43139964, colectomia robotica finita nell'eso-gastrico).

## Correzioni del 18/12/2026

Dall'edizione del 18/12 (riordino editoriale dichiarato in nota eso-gastrico):

- «recommendations» da sola nel titolo non basta più per il segnale `linea_guida_da_titolo` e il peso
  1,2: conta solo come raccomandazione di pratica, cioè seguita da for/on/from/of the/by/regarding
  o preceduta da evidence-based, clinical, practice, expert, consensus, joint, society,
  international, national o updated. Caso: PMID 43203391 (Obes Surg), «Psychological Evaluation
  Follow-Up Recommendations, Sociodemographic Factors…», coorte retrospettiva pesata 1,2 (57,8).
  Guideline, consensus statement/conference, Delphi consensus e position statement non cambiano.
  Test: `test_raccomandazioni_di_follow_up_non_sono_linea_guida`.

## Correzioni del 22/12/2026

Dalle note delle edizioni del 17, 18, 20, 21 e 22/12 (proposte dichiarate in «nota» e nei riassunti):

- **Cifre attaccate a lettere, trattini o decimali** non sono più numerosità: «GLP-1 RAs in Adults»
  (PMID 43197458, JAMA Surg: n_pazienti 1 → 2.350.768, da `piccola_serie` a `grande_coorte`),
  «eCura-C2 gastric cancer patients» (PMID 43193719: 2 → 105), «4.53 for standard cases» (PMID
  43195246, note operatorie da LLM: 89 → nessun campione, il lavoro non ha pazienti).
- **Rapporto linfonodale**: una frazione subito dopo lo stadio N («ypT1cN1 (2/41)») o seguita da
  «nodes» non è il campione (PMID 43197111, video-caso di DCP: 41 → nessuno; ora `case_report`).
- **«the remaining N patients»** è un sottoinsieme di sensibilità (PMID 43209045: 56 → 15).
- **Casi e controlli** nella stessa frase, uniti da «and», si sommano anche fuori dalle frasi di
  appaiamento (PMID 43223826, viroma orale: 223 controlli → 269).
- **Campione dichiarato come analizzato** («The analysis included 89 patients», «N were included in
  the final analysis») vale come campione analizzato, come l'appaiamento; il massimo resta `n_totale`
  (PMID 43216042: 110 → 89, ora `piccola_serie`).
- **Cascata di interventi**: «N patients underwent X. Of these, …, and M (p%) underwent Y» prende
  l'ultimo anello (PMID 43216477, citoriduzione secondaria: 362 → 35, ora `piccola_serie`). È più
  stretta del pattern «Of N …, M (x%)» scartato il 03/12: serve «underwent» in entrambe le frasi.
- **Consensi su dataset minimi** (`consenso_metrica_titolo`: minimum/core dataset, data set,
  reporting standards/items): il Delphi ANZ sulla chirurgia antireflusso (PMID 43193832, 17 e 20/12)
  passa da `linea_guida_da_titolo` (peso 1,2) a `consenso_metrica`.
- **HPB con scalino a 21 giorni** (`scalini: [3, 7, 10, 14, 21]`) e query supplementare HPB per i
  giorni 15-28. Lo scalino scatta solo se a 14 giorni il motore trova meno di 3 selezionabili: il
  22/12 ne trovava 3 (2 poi esclusi in redazione), quindi su quell'edizione non avrebbe cambiato nulla.
- **Colon-retto con scalino a 21 giorni** e query supplementare colon-retto, sullo stesso schema
  (il 21/12 l'area era al tetto dei 14 giorni con 1 solo lavoro: 70 in finestra, 54 già usciti).
- **Non applicata**: la pipeline NLP sulle colecistectomie (PMID 43211407, n = 9.339 del sistema,
  metriche su un sottoinsieme revisionato di dimensione non riportata): l'abstract non dichiara il
  sottoinsieme, non c'è un numero corretto da estrarre.
- **Impatto** su 798 record reali (pool del 22/12 e casi citati): cambiano 15 valori, tutti nella
  direzione della nota; l'ordine delle top-7 del 22/12 non cambia. Test: 9 nuovi (`test_*` del 22/12),
  fra cui il controllo che ogni area con scalini oltre 14 giorni abbia la query supplementare.

## Rassegne senza Review, frequenze «1 su N», commenti (25/12/2026)

Nell'edizione del 25/12 il redattore ha segnalato tre errori del motore:

- **Rassegna senza PublicationType Review né abstract strutturato** (`revisione_narrativa_riassunto`):
  «We summarize several existing qualitative research studies» (PMID 43240275, Surgery) era rank 1
  del colon-retto a 53,9 senza segnali; ora `revisione_narrativa` (45,8). Vale solo con abstract non
  strutturato e nessun campione leggibile («we reviewed 120 patients» resta uno studio).
- **Frequenze e stime di popolazione nella numerosità**: «1 in 20,000 women with an ostomy» dava
  n_pazienti = 20.000 e `grande_coorte` (PMID 43237062, Am Surg, NIS). Tolta la frequenza emergeva un
  secondo errore: «1 million people» valeva 1 (moltiplicatore non letto) e dava `piccola_serie`.
  «1 in N» e «N million/billion» non sono più candidati: per questo lavoro n_pazienti è nullo.
- **Commento senza dati** (segnale `commento`, × 0,85 come le revisioni narrative): abstract non
  strutturato, fra 40 e `commento_abstract_max` (800) caratteri, senza cifre né sezioni, fuori dai
  tipi già riconosciuti. PMID 43235034 (Colorectal Dis, «Innovation or White Noise?»): 47,3 → 40,2.
- **Impatto**: sul pool del 25/12 cambiano solo i tre lavori citati; sui pool del 18 e del 21/12
  (89 record in top-7 e riserve) nessun segnale cambia. Test: 3 nuovi (`test_*` del 25/12).

## Quasi-randomizzati e scalino eso-gastrico a 21 giorni (26/12/2026)

Dall'edizione del 26/12:

- **Studi quasi-randomizzati** (`quasi_randomizzato_testo`): PMID 43130814 (Hernia, chiusura
  far-near-near-far dopo laparotomia d'urgenza) era indicizzato come Randomized Controlled Trial e
  prendeva il segnale `rct`, ma è un «prospective quasi-randomized study» con allocazione alternata.
  Se titolo o abstract dichiarano quasi/pseudo-randomizzazione o allocazione alternata, il segnale
  diventa `quasi_randomizzato`. Lo score non cambia (il segnale `rct` non ha mai avuto un peso): il
  segnale serve al riordino editoriale e, come `rct`, esenta da `piccola_serie` e `preclinico`.
  Le metanalisi che includono studi quasi-randomizzati non prendono il segnale.
- **Eso-gastrico con scalino a 21 giorni** e query supplementare eso-gastrica, sullo schema di HPB
  e colon-retto: il 26/12 l'area era vuota al tetto dei 14 giorni (78 in finestra, 13 scarti, 65 già
  usciti). Rilanciato sul pool del 26/12 il motore allarga a 21 giorni ma resta a 0 selezionabili
  (119 in finestra, 17 scarti, 102 già usciti): nel periodo festivo il pool è esaurito anche a 21 giorni.
- Test: 2 nuovi (`test_quasi_randomizzato_non_e_rct`, `test_eso_gastrico_scalino_a_21_giorni`).
