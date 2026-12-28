# QReduce - Specifiche del framework

## 1. Scopo

L’esperimento Facility Location usa la baseline classica per default e ammette
la riduzione solo con D-Wave Simulated Annealing locale; non estende il
contratto del kernel.

Le CLI pubbliche degli esperimenti sono i moduli di famiglia `portfolio_mv`,
`portfolio_sr`, `facility_location` e `internal_audit` in `qreduce.experiments`.
Accettano solo opzioni nominate: `--action run` è il default e le due famiglie
OR-Library usano `--instance` per il percorso locale. In tutte le famiglie il default CLI è la baseline classica
(`--max-reduction-rounds 0`), che non accetta opzioni MIS; la riduzione richiede `--mis-solver-id`
esplicito. Fuori da Portfolio MV, CLI e API ammettono solo
`dwave_simulated_annealing` per il MIS. Solo i run remoti MV richiedono
`--confirm-remote-submit`; preflight, recupero e catalogazione non possono
avviare job. Il confronto non è un'azione CLI: si eseguono due run distinti,
poi si usa `--action catalog-runs` prima di selezionarli nella UIX. Vedi la
[guida CLI](experiments/README.md#prove-cli-locali).

Il confronto UIX di Facility Location ricava nodi, archi, densità percentuale,
grado medio e grado massimo dal grafo canonico MWIS salvato per ciascun round,
non dal modello classico residuo. Il grado medio include i nodi isolati. Per
la baseline il grafo non è applicabile; se il grafo del round è assente o non
valido, le metriche non sono disponibili.

I report UIX di Portfolio SR, Portfolio MV, Facility Location e Internal Audit presentano tre
assi separati, senza punteggio aggregato. I delta si calcolano solo per una
coppia con identità dell'istanza, metrica, verso e ruoli verificabili (baseline
senza riduzione e run con riduzione almeno tentata).

La tabella dei dettagli di Portfolio MV mostra, accanto alla cardinalità,
i limiti di investimento per asset selezionato letti da `problem.json`.
La differenza tra run è numerica solo per limiti uniformi registrati in entrambi.

Portfolio SR supporta una terza policy opzionale per gli archi MWIS,
`substitution_cliques`. Per ogni dominio corrente usa il rilassamento
continuo del modello classico con i fissaggi correnti e costruisce clique
disgiunte solo con coppie reciprocamente ammissibili. Il solver MWIS e i
pesi dei nodi restano invariati. I metadati della policy e le diagnostiche del
rilassamento e delle clique non sono richiesti agli artefatti storici.

I cataloghi dei run validano solo le cartelle visibili e non simboliche al
primo livello della root dell'esperimento che contengono `run_manifest.json`.
Non scansionano i contenitori annidati. I punti degli studi MV salvati in
`stability/` rimangono consultabili tramite i loader di analisi, ma non entrano
nel catalogo. Non esiste un comando pubblico dedicato agli sweep.

- **Qualità della soluzione verificata**: Sharpe registrato da massimizzare
  (adimensionale), obiettivo MV ricalcolato nel verso dichiarato (unità
  dell'obiettivo) o costo Facility Location/Internal Audit ricalcolato da
  minimizzare (unità di costo dell'istanza). Servono due post-check superati. Il delta è
  confronto meno baseline; l'equivalenza numerica usa la stessa tolleranza
  relativa `1e-6` e assoluta `1e-8` per le tre metriche, senza soglie di degrado.
  La soglia è il massimo fra la tolleranza assoluta e quella relativa
  moltiplicata per il maggiore dei valori assoluti. Il delta percentuale usa
  il valore assoluto della baseline e non compare se questo è entro la soglia.
- **Riduzione delle variabili logiche libere**: dai conteggi originali e
  residui finali del run ridotto. Il totale somma binarie, intere e continue
  libere, tutte obbligatorie e intere non negative. La percentuale è la
  differenza tra totale originale e residuo divisa per il totale originale
  positivo. Un totale invariato dà `0%`; un totale maggiore è un aumento.
- **Tempo fase solver classico**: `classical_result.runtime_seconds` finale,
  in secondi, incluso il tempo di preparazione e costruzione in SCIP e CPLEX.
  Il rapporto baseline/confronto richiede due durate positive. Solo un delta
  esattamente nullo indica la stessa durata registrata. Se i solver effettivi
  differiscono o almeno una fase raggiunge un limite temporale, l'asse riporta
  «Tempi non confrontabili», senza barra, durate affiancate, delta o rapporto.
  Quando i solver effettivi coincidono, il nome compare una sola volta.
  Limiti effettivi o impostazioni differenti, senza timeout, consentono di
  riassumere le durate osservate senza mostrare una nota dedicata nella scheda.
  Anche fasi non completate, condizioni classiche non documentate o percorsi
  di esecuzione diversi impediscono il giudizio complessivo.
  I dettagli distinguono limite configurato, limite effettivo e durata:
  lo zero configurato significa «illimitato», lo zero effettivo numerico
  resta `0 s`, e un limite non registrato non è inferito.

Barra e giudizio del singolo asse usano verde per un miglioramento e arancione
per un peggioramento; equivalenze, esiti non valutabili e conclusioni miste
sono neutri. Le barre partono da 0% e vanno da −100% a sinistra a +100% a
destra, senza cambiare il segno dei delta numerici. Il tooltip mostra la
percentuale rappresentata sulla scala: qualità normalizzata sul maggiore
valore assoluto (con la tolleranza assoluta come minimo, e 0% entro la soglia
di equivalenza), riduzione rispetto al totale originale e differenza di
durata normalizzata sulla durata più lunga. Oltre il fondoscala la barra si
ferma al 100% per lato; il dato numerico resta intero. La conclusione richiede
tre assi valutabili, riduzione effettiva e nessuna condizione bloccante.
L'end-to-end resta nei dettagli e non partecipa al giudizio. Durate, delta,
limiti temporali e rapporti tra durate sono mostrati con al massimo un decimale.
Anche le percentuali dei confronti, comprese le legende dei motivi di
esclusione e i tooltip, sono mostrate con al massimo un decimale. Una durata
o percentuale positiva che si arrotonderebbe a zero appare come `<0,1 s`
o `<0,1%`, rispettivamente.
I calcoli usano i dati non arrotondati; i dati storici mancanti non vengono inferiti.

QReduce riduce il dominio combinatorio di grandi problemi di ottimizzazione mista. Il core termina con una proposta, non con una soluzione finale. L'applicazione sceglie come risolvere il residuo indipendentemente dal backend MWIS; il core non fornisce né impone un solver per il residuo. Il workflow end-to-end del repository appartiene agli esperimenti.

Il framework usa Maximum Weight Independent Set (MWIS) come meccanismo di selezione strutturale. Il kernel costruisce una rappresentazione canonica del problema MWIS, comprensiva di grafo, QUBO e, quando utile, BQM o Ising. Un adapter di esecuzione la compila verso il formato richiesto dal backend configurato e ne normalizza gli esiti in sample binarie. Dopo validazione e possibile repair, tali sample diventano candidate di insiemi indipendenti da cui derivare un sottoinsieme di decisioni binarie da trattenere. Negli esperimenti, un backend classico risolve il residuo in una fase separata.

QReduce adotta uno schema di riduzione assimilabile a una **MIS invertita**: la MWIS non fissa direttamente la soluzione discreta finale del problema originale. Le candidate MWIS servono invece a costruire un dominio candidato ridotto; il solver scelto dall'applicazione determina i valori finali delle decisioni binarie ancora disponibili e delle eventuali variabili continue o discrete collegate, rispettando l'obiettivo e tutti i vincoli hard originali.

Il flusso principale e`:

```text
problema originale grande
  -> costruzione di un grafo di conflitto/ridondanza
  -> rappresentazione canonica MWIS: grafo, QUBO e/o BQM/Ising
  -> compilazione ed esecuzione con backend configurato
     (solver locale, simulatore, QPU annealing, gate-based, neutral-atom o hybrid)
  -> normalizzazione delle risposte in sample binarie canoniche
  -> repair, validazione e ranking delle candidate di insieme indipendente
  -> costruzione di un dominio combinatorio ridotto
  -> manifest validato con i fissaggi proposti e diagnostica (fine del core)
  -> applicazione: costruzione e solve del residuo, verifica e adozione
```

Il core esegue un round per chiamata; l'applicazione decide se iterare. Il budget del problema residuo indica i requisiti sulle risorse necessarie alla sua risoluzione: dimensioni, memoria, compatibilità hardware, tempo e costo possono essere combinati e, se obbligatori, devono essere rispettati congiuntamente. La valutazione generale di tale budget è prevista, non implementata come criterio generale di arresto. Il target dimensionale è distinto da una garanzia di successo.

Timeout end-to-end, delle fasi e delle singole invocazioni, numero di round, recovery, valutazioni, job e shot sono limiti di esecuzione o parametri operativi, non budget del problema. La loro scadenza non dimostra che il residuo soddisfi il budget; in particolare un timeout del solver non dimostra che il problema sia risolvibile entro quel tempo.

## 1.1 Ruolo del documento e stato di implementazione

Questo documento definisce la destinazione funzionale di QReduce: raccoglie le
feature previste per il progetto, i relativi requisiti, le garanzie, i
non-obiettivi e i criteri di accettazione. La presenza di un requisito in queste
specifiche non implica che esso sia gia` implementato nel repository.

## 2. Obiettivi

QReduce deve:

- accettare problemi di dominio con binarie riducibili tramite adapter; il
  percorso sperimentale di modellazione e solve rappresenta MILP e MIQP con
  vincoli lineari;
- usare MIS per proporre un dominio discreto piu` piccolo, non per sostituire automaticamente il problema originale ne` per fissare direttamente la selezione finale;
- mantenere il kernel indipendente da provider, SDK e modello computazionale del backend MIS;
- supportare backend MIS locali o remoti, classici o quantistici, tramite adapter che dichiarano capability e rappresentazioni accettate;
- consentire compilation da una rappresentazione MWIS canonica verso QUBO/BQM, Ising/Hamiltoniane, circuiti gate-based, rappresentazioni native di grafo o altri formati specifici del backend;
- lasciare all'applicazione il solve finale con i vincoli hard e l'obiettivo originali; negli esperimenti il solver residuo è classico;
- fornire un round indipendente, componibile in un workflow multi-round applicativo;
- distinguere in modo esplicito riduzione euristica, fixing sicuro e fixing imposto dall'utente;
- rendere disponibili risultati completi, deterministici quando possibile e auditabili; il runner interno del repository li persiste come artifact;
- consentire adapter per diversi domini applicativi senza incorporare logica di dominio nel kernel;
- accettare policy di riduzione esplicite e rendere osservabili, serializzabili e riproducibili i parametri e gli esiti necessari affinche` un'applicazione esterna possa confrontare policy differenti.

## 3. Non-obiettivi

QReduce non deve:

- interpretare modelli di ottimizzazione generici o configurare, importare o chiamare un solver del residuo dal core;
- dichiarare ottimalita` globale del problema originale quando ha applicato esclusioni euristiche;
- assumere che qualsiasi problema MIP possa essere trasformato utilmente in MIS;
- interpretare la MIS come il complemento del grafo o come un'inversione dei segni/degli obiettivi della QUBO: l'inversione riguarda il flusso decisionale, dalla MIS al dominio candidato e poi al solve del residuo da parte dell'applicazione;
- trasformare automaticamente tutti i vincoli hard in penalita` QUBO;
- usare il valore di energia QUBO come unico criterio di qualita` della soluzione finale;
- reimplementare implicitamente primitive, compiler, transpiler, embedding o algoritmi proprietari gia` forniti da un SDK o servizio selezionato;
- assumere che tutti i backend accettino BQM/QUBO, usino `num_reads`, restituiscano energia QUBO o dispongano di un simulatore locale equivalente;
- nascondere fallback, rilassamenti, failure o indisponibilita` di backend;
- dipendere da uno specifico dominio, dataset, benchmark o applicazione finanziaria;
- definire o imporre dataset di calibrazione, benchmark, riferimento classico, funzione di qualita`, soglie di accettazione o regole universali per scegliere una policy migliore;
- eseguire automaticamente tuning, calibrazione o selezione di policy in base a risultati di run precedenti.

### 3.1 Perimetro funzionale previsto

Il progetto prevede il percorso end-to-end con i componenti seguenti. Lo stato
effettivo di ciascun componente e` dichiarato soltanto nella roadmap di
implementazione.

| Componente | Priorita` nel perimetro |
|---|---|
| Adapter di dominio dimostrativo interno | obbligatorio: esempio end-to-end confinato negli esperimenti del repository; dimostra il contratto adapter senza rendere il kernel dipendente dal dominio ne` costituire una funzionalita` generale della distribuzione |
| Rappresentazione MWIS canonica: grafo, QUBO e conversione BQM/Ising quando applicabile; validazione, repair e candidate domain | obbligatorio |
| Backend MIS locale concreto, euristico o simulato | obbligatorio; non deve rendere il kernel dipendente da uno specifico provider o SDK |
| Cataloghi/factory built-in per solver MIS e classico | obbligatorio: il core risolve gli ID MWIS; gli esperimenti risolvono quelli residui |
| Backend MIS locale `dwave_simulated_annealing` | obbligatorio: integrazione lazy con Ocean `dimod` + `dwave-samplers`, QUBO e simulated annealing locale senza credenziali, QPU o embedding |
| Backend classici `cplex` e `scip` | obbligatorio: integrazioni lazy con failure esplicita se binding, runtime o licenza non sono disponibili |
| Adapter annealing/BQM D-Wave Ocean remoto | opzionale; Leap Hybrid o QPU restano adapter distinti con capability, credenziali, device ed embedding dichiarati |
| Backend MIS locale `ibm_local_simulator` | Implementato: QUBO canonica, QAOA variazionale con Qiskit Optimization e campionamento Aer locale opzionali. |
| Backend MIS `ibm_cloud_qpu` | opzionale; IBM Runtime per MV e SR, QAOA variazionale con COBYLA, device esplicito, journal obbligatorio. |
| AWS Braket Hybrid | opzionale; registro MWIS, CLI/API MV e SR, UIX MV |
| Adapter neutral-atom, ad esempio Pasqal/Pulser | opzionale; contratto predisposto |
| Backend MIS locale `pasqal_local` | Implementato: compilazione pesata DMM della QUBO canonica e simulazione locale. |
| Backend MIS `pasqal_cloud_emulator` | Implementato: compilazione pesata DMM e solo servizio `EMU_FREE`, senza fallback non pesato. |
| QPU remota, embedding o mapping fisico | non richiesti dal kernel; richiesti soltanto dagli adapter che li dichiarano necessari |

Il backend `ibm_local_simulator` usa `qiskit`, `qiskit-aer` e `qiskit-optimization` del gruppo `experiments`,
senza credenziali o rete. Compila QUBO non vuote fino a 20 variabili e
ottimizza i parametri del circuito QAOA con COBYLA e il sampler Aer a shot finiti;
il campionamento finale usa `AerSimulator`. Il default è due livelli e 100
valutazioni COBYLA. Gli shot sono interi da 1 a 100000 inclusi; se omessi al
livello del backend, il default è 1. Il seed è supportato; i campioni
sono riportati nell'ordine canonico e non garantiscono l'ottimo. Non sono
supportati limiti di tempo di compilazione o esecuzione, cancellazione o
esecuzione asincrona. Dipendenze mancanti e richieste incompatibili producono
failure esplicite. Una QUBO costante non richiede ottimizzazione e viene
campionata dallo stato uniforme; i run storici a parametri fissi non sono modificati.

Il backend `ibm_cloud_qpu` usa `qiskit-ibm-runtime` del gruppo `experiments` e
sostituisce il circuito a parametri fissi con QAOA variazionale e COBYLA.
La profondità `qaoa_reps` (CLI `--ibm-qaoa-reps`) ha default `2` e deve essere
un intero positivo. `qaoa_maxiter` (CLI `--ibm-qaoa-maxiter`) è obbligatorio
esplicitamente e intero positivo, senza default QPU. Ogni livello è inizializzato
con gamma `0.8` e beta `0.4`, ordinando tutti i gamma prima dei beta;
inizializzazione e scala del circuito non sono dichiarate equivalenti ad Aer.
Ogni valutazione invia un job misurato con gli shot configurati; il campionamento
finale è un job separato con gli stessi shot, al miglior punto effettivamente
valutato, non a un punto non valutato restituito dall'ottimizzatore.
I limiti superiori per round sono:

```text
jobs <= maxiter + 1
total_shots <= shots * (maxiter + 1)
```

Il journal riserva il round una sola volta per impedire riavvii automatici e
rilanci di COBYLA sullo stesso run/round. Le identità degli invii sono
`<round>/qaoa/eval:N` (indice da zero) e `<round>/qaoa/final`.
Prima di ciascun invio registra nel journal SQLite la QUBO
canonica con l'ordine dei nodi, il circuito transpilato in QPY e la mappa
delle misure, insieme ai parametri esatti dell'invio. Il journal non conserva
in modo durevole i conteggi dei risultati: questi vengono letti dal job remoto
in sola lettura. Il recupero verifica le impronte, legge il job senza
ricompilare e restituisce i campioni in ordine canonico. Il journal e il
file di lock devono rimanere sullo stesso filesystem locale, in un percorso
stabile e indipendente dalla pubblicazione degli artefatti dell'esperimento.
Il timeout locale include l'attesa del journal e non cancella il job remoto;
le chiamate SDK possono superarlo. Un invio incerto blocca nuovi invii per
lo stesso run e round. La riconciliazione può associare un ID soltanto dopo
aver verificato il job remoto con il tag di correlazione e il device.

La CLI Portfolio MV, con `--action recover --provider ibm`, accetta
`--ibm-evaluation-index N` oppure `--ibm-final`, mutuamente
esclusivi; il finale è il default per i round variazionali. Il singolo job
già inviato a parametri fissi si recupera senza selettori. Il recupero del
backend non invia job, non crea un finale assente, non riprende COBYLA e non
riavvia il workflow sperimentale.

Il resolver IBM predisposto per il cloud accetta credenziali esplicite, quindi
la coppia di variabili d'ambiente `IBM_QUANTUM_TOKEN` e
`IBM_QUANTUM_INSTANCE`, oppure un profilo INI isolato nel file privato
`~/.ibm/credentials`, con chiavi `token` e `instance`. Una fonte incompleta
fallisce senza combinarsi con altre fonti. Il formato è proprio di QReduce;
la disponibilità del resolver non surroga i requisiti del backend cloud.

La scelta del solver cambia la ricerca, non l'obiettivo MWIS:
la QUBO canonica del round e` la fonte di verita`. La compilazione Pasqal deve
codificare i pesi e verificare, a Rabi finale nulla, che tutti i minimi fisici
siano ottimi canonici; puo` favorire un sottoinsieme degli ottimi degeneri,
registrandolo. Entro una soglia esplicita la verifica enumera gli stati; oltre
la soglia la fedelta` non e` verificabile e l'esecuzione deve essere rifiutata.
Il presolve esatto dei grafi senza archi resta senza sequenza, shot o invio.
Il ranking comune e la validazione dei campioni restano necessari, ma non
sostituiscono la codifica dei pesi. Nessun fallback al percorso non pesato.

Per invio e recupero Pasqal Cloud, la verifica TLS resta obbligatoria. Se il
client non ha gia` un bundle CA esplicito, QReduce aggiunge la CA locale
`~/.cato/cato-ca.pem`, quando presente, alle CA pubbliche per la sola durata
dell'operazione. In assenza del file mantiene la configurazione standard.
Le dipendenze Pasqal/Pulser sono raccolte nel gruppo Poetry `experiments`.
L'installazione dell'SDK cloud non richiede credenziali; il backend locale
non lo usa a runtime.

La configurazione deve rifiutare esplicitamente un ID backend non noto. Un ID noto
ma non disponibile per binding, runtime o licenza deve produrre una failure
normalizzata del backend selezionato. Non sono ammessi fallback impliciti. Le
registry possono essere usate soltanto come meccanismo esplicito di estensione.

## 4. Classe di problemi supportata

Il core riceve un oggetto opaco con decisioni riducibili descritte dall'adapter. Non interpreta obiettivi o vincoli. Per il percorso applicativo, il problema originale ha la forma concettuale:

```text
minimize or maximize F(delta, x, y)

subject to:
    delta_i in {0, 1}                    for i in I
    x in X(delta)
    y in Y(delta, x)
    hard_constraints(delta, x, y) hold
```

dove:

- `delta` sono decisioni binarie di attivazione, selezione o inclusione;
- `x` sono eventuali variabili continue;
- `y` sono eventuali altre variabili discrete o continue;
- `I` e` il dominio delle decisioni binarie candidabili alla riduzione.

La QUBO/MWIS costruita da QReduce e` un problema ausiliario di riduzione: non
sostituisce, non modifica e non viene sommata alla funzione obiettivo
`F(delta, x, y)` del problema originale. Essa seleziona soltanto un dominio
candidato delle decisioni binarie; il problema residuo mantiene
l'obiettivo originale, salvo il fixing delle decisioni escluse e delle variabili
semanticamente collegate.

Il contratto dei solver classici usati negli esperimenti supporta:

```text
MILP:
    linear objective
    linear constraints

MIQP:
    linear objective + explicit quadratic objective terms
    linear constraints
```

Quindi un obiettivo originale lineare non e` richiesto. Un obiettivo quadratico
e` ammesso nel problema residuo ed e` distinto dai termini quadratici della
QUBO MWIS. Vincoli quadratici, conici, indicatori o non lineari non sono
rappresentati direttamente dal `ClassicalOptimizationModel` corrente: per
eseguirli end-to-end richiedono una riformulazione/linearizzazione oppure
un'estensione esplicita del contratto adapter/backend. Il riferimento a MIQCP
negli obiettivi del progetto indica questa destinazione architetturale, non una
capacita` gia` fornita dalla rappresentazione residuale corrente.

Per la riduzione servono le condizioni 1–3; le condizioni 4–5 riguardano il percorso sperimentale di solve residuo:

1. Esiste un insieme identificabile di decisioni binarie riducibili.
2. E` possibile assegnare a ogni decisione un punteggio di retention o utilita` locale.
3. E` possibile costruire una relazione utile di conflitto, incompatibilita`, ridondanza o sostituibilita` tra decisioni.
4. Fissare una decisione esclusa a zero produce un problema classico residuo semanticamente valido.
5. Il solver classico puo` ottimizzare il problema residuo con l'obiettivo e i vincoli originali.

Esempi potenziali comprendono selezione di progetti, facility/service selection, sparse optimization, feature selection con secondo stadio, network design, scheduling con incompatibilita` e modelli di allocazione con variabili di attivazione.

## 5. Principio metodologico

MIS non risolve automaticamente il problema originale. MIS produce una proposta di riduzione del suo dominio combinatorio.

```text
MIS result != final solution of the original optimization problem

MIS result -> retained decision domain -> application solves the residual problem
```

Questo distingue QReduce da una MIS diretta. In una MIS diretta, un supporto `S` prodotto dalla MIS sarebbe gia` la selezione discreta da rifinire; gli elementi esterni a `S` non potrebbero rientrare. In QReduce, invece, piu` supporti MWIS validati e classificati `S_1, ..., S_m` vengono aggregati in un dominio `C_effective`: la MIS determina dove cercare, mentre il solver del residuo decide quali elementi di `C_effective` attivare effettivamente. Il portafoglio, piano o altra soluzione finale non deve quindi coincidere con una singola candidate MWIS ne` con la loro unione.

Lo schema non costruisce il complemento del grafo e non inverte l'obiettivo della QUBO. Gli archi sono usati per produrre candidate di retention strutturalmente non conflittuali; il loro significato e la loro eventuale relazione con i vincoli hard restano di competenza dell'adapter di dominio.

Il solver del residuo resta responsabile di:

- valutare l'obiettivo originale;
- far rispettare tutti i vincoli hard del modello;
- scegliere i valori finali delle variabili non fissate;
- restituire status, bound, gap e prova di fattibilita` secondo le capacita` del backend.

### 5.1 Esempio concettuale di integrazione da parte di un'applicazione esterna

Un'applicazione esterna possiede un problema di dominio e usa QReduce come componente di riduzione, non come sostituto del proprio modello o del proprio solver.

```text
Applicazione esterna
  1. carica o costruisce il problema originale;
  2. seleziona una policy esplicita di grafo, MIS, repair e riduzione;
  3. configura l'adapter di riduzione e il backend MWIS;
  4. invoca run_reduction con problema, adapter e ReductionConfig;
  5. riceve dominio candidato, manifest dei fissaggi e diagnostica;
  6. se utilizzabile, applica il manifest, risolve il residuo con il solver
     scelto dall'applicazione, verifica la soluzione e decide se adottarla.

Adapter di riduzione
  - identifica le decisioni binarie riducibili;
  - costruisce il grafo con pesi e ragioni degli archi;
  - traduce il candidate domain in una proposta di fixing del problema originale.

QReduce
  - orchestra la pipeline MWIS e la riduzione;
  - seleziona il candidate domain secondo la policy ricevuta;
  - non interpreta il significato di dominio di nodi, pesi e archi;
  - non sceglie la policy migliore;
  - non dichiara che il fixing euristico preservi l'ottimo originale.

Solver del residuo scelto dall'applicazione
  - risolve il problema ristretto;
  - mantiene objective e vincoli hard originali;
  - restituisce risultato, bound/gap e stato secondo le sue capability.
```

Il flusso concettuale di una singola richiesta e`:

```text
original_problem
  + domain_adapter
  + reduction_policy
  + mis_solver_id
  + run_identity
  -> qreduce.reduction.run_reduction(problem, adapter, config)
  -> ReductionResult

reduction_result
  -> candidate_domain
  -> fixing_manifest
  -> stato e motivo di arresto della riduzione, metriche e diagnostica
  -> risultato in memoria senza effetti su filesystem
```

Il chiamante può fornire `mis_solver_registry` come argomento keyword-only. Non serve un registro dei solver residui.

La scelta della policy appartiene al chiamante. Per esempio, il chiamante puo` passare una policy fornita manualmente, sperimentale o calibrata da un workflow esterno. QReduce serializza i relativi metadata di provenance, ma non confronta run precedenti e non modifica la policy durante il run.

L'applicazione verifica la soluzione contro i vincoli originali e i fissaggi prima di decidere se adottarla. Il core conserva metriche, dati intermedi e motivi di arresto della riduzione; non restituisce esiti del solve o del post-check.

## 6. Modello MIS

### 6.1 Grafo di riduzione

Per ogni round di riduzione il framework costruisce un grafo non orientato:

```text
G_t = (V_t, E_t)
```

dove:

- ogni nodo `i in V_t` rappresenta una decisione binaria ancora attivabile ed e` identificato da un `item_id` canonico e stabile nel run;
- un peso finito e non negativo `w_i` rappresenta la priorita` di retention del nodo;
- un arco `(i, j) in E_t` indica che le decisioni non dovrebbero essere trattenute insieme nella stessa candidate di insieme indipendente.

Il significato esatto di peso e arco appartiene all'adapter di dominio. Il framework impone soltanto che sia esplicito, riproducibile e serializzato negli artifact. L'ordine dei nodi deve essere dichiarato una sola volta per round; ogni vettore `delta` usa quell'ordine. Ogni arco deve essere normalizzato come coppia non ordinata senza self-loop ne` duplicati, con endpoint ordinati lessicograficamente per `item_id`.

Un arco puo` rappresentare, ad esempio:

- incompatibilita` logica gia` presente nel modello;
- ridondanza tecnica o statistica;
- competizione per una risorsa scarsa;
- sovrapposizione eccessiva di copertura;
- dominanza euristica;
- correlazione o similarita` oltre una soglia;
- una relazione di mutua esclusione stimata dal dominio.

Il grafo e` una struttura di riduzione, non necessariamente una codifica completa del modello originale. In particolare, dopo l'aggregazione di piu` candidate indipendenti, il candidate domain puo` contenere endpoint di uno stesso arco provenienti da candidate diverse. Il solve del residuo non deve quindi assumere che `C_effective` sia a sua volta un insieme indipendente; deve mantenere l'obiettivo e i vincoli originali applicabili.

### 6.2 QUBO weighted MIS

La formulazione QUBO di base deve essere:

```text
minimize Q(delta)

Q(delta) =
    - sum_i w_i * delta_i
    + lambda_edge * sum_(i,j) in E delta_i * delta_j

delta_i in {0, 1}
lambda_edge > max_i(w_i), for non-empty V
```

Il modello QUBO deve contenere esclusivamente:

- un termine lineare `-w_i * delta_i` per ogni nodo;
- un termine quadratico positivo `lambda_edge * delta_i * delta_j` per ogni arco.

Questi termini appartengono esclusivamente al problema ausiliario MWIS. Non
sono sommati, trasferiti o reinterpretati come termini dell'obiettivo originale:
un eventuale obiettivo lineare o quadratico del problema di dominio rimane nel
modello residuo. La QUBO MWIS serve soltanto a proporre quali decisioni
binarie lasciare disponibili al solver del residuo.

Con pesi finiti e non negativi e con `lambda_edge > max_i(w_i)`, ogni minimizzatore globale della QUBO corrisponde a un insieme indipendente: se una selezione contiene un arco violato, rimuovere uno dei suoi endpoint diminuisce strettamente l'energia. Il sampling euristico puo` comunque produrre sample non indipendenti e deve quindi passare dalla validazione strutturale.

Il problema MWIS e gli esiti di un backend MWIS devono essere distinti. Un solver exact puo` restituire un solo optimum globale, oppure piu` optimum se e` configurato per enumerarli e ne esistono diversi con lo stesso peso massimo. Un backend euristico o stocastico puo` invece restituire molte sample distinte nella stessa esecuzione o in esecuzioni con seed diversi; tali sample possono essere subottimali, non massimali o persino non indipendenti prima del repair. Anche un backend deterministico puo` restituire piu` esiti se supporta l'enumerazione di soluzioni ottime o near-optimal. In tutti i casi, QReduce normalizza ogni esito come `RawMISSample`: il nome non certifica che la sample sia un MWIS globale.

`lambda_edge_policy` deve essere serializzata e dichiarare almeno:

```text
policy identifier and version
weight normalization, if any
formula used to derive lambda_edge
effective lambda_edge
proof condition satisfied: true | false
intended behavior when the proof condition is false
```

QReduce deve rifiutare una configurazione standard MWIS in cui `lambda_edge <= max_i(w_i)`, salvo una policy sperimentale esplicitamente marcata `allow_noncertifying_penalty=true`; quest'ultima non puo` dichiarare la garanzia strutturale sopra descritta.

La cardinalita` non deve entrare nella QUBO standard tramite penalita` quadrate, hinge penalties o termini equivalenti. Eventuali requisiti di cardinalita` del problema originale devono essere gestiti nel problema residuo e, se necessario, da filtri o repair post-sampling espliciti.

### 6.3 Convenzioni delle variabili

```text
x       variabile continua
delta   variabile binaria in {0, 1}
z       spin Ising in {-1, +1}
```

Se e` necessaria una conversione tra QUBO binaria e Ising, deve essere dichiarata:

```text
delta = (1 + z) / 2
z = 2 * delta - 1
```

## 7. Round di riduzione

`run_reduction` deve seguire questi stadi in un solo round. Il termine `RawMISSample` indica solo una sample binaria prodotta dal backend: non implica che sia indipendente, massimale o di peso massimo. Piu` `RawMISSample` distinte possono provenire da sampling euristico/stocastico, da esecuzioni con seed diversi oppure da un backend deterministico configurato per enumerare piu` soluzioni; il framework non assume una sola di tali origini.

```text
1. Validare il problema e identificare le decisioni binarie riducibili.
2. Costruire il grafo G = (V, E) e i pesi nodali w.
3. Costruire la rappresentazione canonica MWIS: grafo, QUBO e, quando richiesto dalla compilation, BQM e/o Ising.
4. Validare la configurazione rispetto alle capability del backend MIS configurato.
5. Compilare la rappresentazione canonica nel formato del backend e registrare il tempo residuo disponibile.
6. Eseguire il job MIS tramite il backend configurato. Normalizzare gli esiti in `RawMISSample` secondo il `node_order` canonico, ricalcolare le metriche canoniche e verificare l'indipendenza rispetto al grafo.
7. Deduplicare le sample binarie per vettore delta, sommando le occorrenze.
8. Ordinare tutte le bitstring distinte con il ranking canonico, dando priorita` agli insiemi indipendenti.
9. Elaborare tutte le bitstring distinte: riparare quelle non indipendenti e completare gli insiemi validi quando le rispettive opzioni sono abilitate.
10. Deduplicare gli esiti validi dopo l'elaborazione e ordinarli per la selezione delle candidate.
11. Selezionare fino a `num_source_mis_candidates` `RankedRetentionCandidate`, soggette alla policy di diversita`.
12. Aggregare le candidate, applicare la protezione dichiarata, il precheck e il cap per ottenere il candidate domain effettivo `C_effective`; tale dominio e` una proposta di ricerca e non una selezione finale.
13. Costruire e validare il manifest con i fissaggi proposti per le decisioni escluse.
14. Restituire dominio, manifest utilizzabile quando disponibile, provenance, metriche e motivo di arresto anche in caso di terminazione anticipata.
```

Un risultato utilizzabile non implica ammissibilità del residuo né preservazione dell'ottimo originale. L'applicazione decide se applicare il manifest; un manifest assente o non valido non è applicabile.

## 8. Candidate domain e riduzione

### 8.1 Candidate domain

Il candidate domain effettivo `C_effective` e` un insieme di decisioni che restano disponibili nel problema residuo:

```text
C_effective subseteq V
```

La costruzione standard ha due fasi:

```text
C_raw = union(S_1, S_2, ..., S_m)
C_effective = apply_protection_and_cap(C_raw, protected_items, V)
```

dove `S_1, ..., S_m` sono `RankedRetentionCandidate` riparate se necessario, validate, ordinate e selezionate secondo la policy di diversita`.

Usare l'unione di piu` candidate e` preferibile al fissaggio del singolo MIS migliore, poiche` riduce la sensibilita` al sampling stocastico e preserva alternative combinatorie per il solve del residuo. Questa e` la realizzazione operativa dello schema MIS invertita: `C_effective` delimita il dominio di ricerca, ma non impone di selezionare tutti i suoi item e non richiede che la soluzione finale coincida con una candidate MIS sorgente.

Ogni candidate deve essere serializzata come `CandidateRecord` con almeno:

```text
candidate_id
raw_sample_id
selected_item_ids in canonical order
raw_energy
energy_recomputed_after_repair, if repaired
selection_weight
num_selected
num_violated_edges_before_repair
repair_status
repair_actions
adapter_domain_score, if supplied
candidate_rank_key
```

### 8.2 Ranking degli elementi

Gli elementi del candidate domain devono essere ordinati con una policy dichiarata. La policy standard usa solo candidate selezionate dopo deduplicazione, validazione, repair e filtro di diversita`. Per ogni item, `selection_frequency` e` il numero di candidate selezionate che lo contengono; `mean_candidate_quality` e` la media aritmetica del `candidate_quality_score` delle candidate selezionate che lo contengono.

Salvo una policy dell'adapter esplicitamente versionata, `candidate_quality_score` e` il valore scalare `selection_weight`. La `candidate_rank_key`, usata per ordinare e selezionare le candidate, e` invece la tupla lessicografica:

```text
1. selection_weight decrescente;
2. num_selected decrescente;
3. energy_recomputed_after_repair crescente;
4. candidate_id crescente.
```

Il ranking degli item usa la chiave lessicografica seguente:

```text
1. selection_frequency decrescente;
2. mean_candidate_quality decrescente;
3. node_weight decrescente;
4. item_id crescente.
```

Il framework deve consentire ad adapter e policy di definire score ulteriori, senza rendere tali score universali o impliciti. La policy deve registrare la formula, i dati di input, la direzione di ordinamento, i tie-breaker e la relativa versione.

### 8.3 Cap e dominio minimo

La policy deve definire:

```text
candidate_domain_max_items
candidate_domain_min_items
num_source_mis_candidates
```

Gli item protetti devono appartenere al dominio di input `V`. Non e` ammesso riattivare un item fissato a zero in un round precedente senza una policy esplicita di rollback e ricostruzione del modello; il rollback non e` supportato.

Gli item `mandatory_items`, `user_locked_items` e `safe_retained_items` hanno precedenza sul cap. Se il loro numero supera `candidate_domain_max_items`, il round fallisce con `protected_items_exceed_candidate_domain_cap`; il framework non deve scartare silenziosamente un item protetto. Gli `incumbent_supported_items` seguono la politica configurata `incumbent_protection_mode: required | best_effort`: nel primo caso producono lo stesso failure, nel secondo possono essere scartati solo secondo il ranking e con reason code esplicita.

Se il dominio effettivo supera il cap, vengono mantenuti prima tutti gli item protetti che ne hanno precedenza e poi gli altri item secondo il ranking dichiarato. Se `C_effective` e` inferiore alla dimensione minima globale o a quella richiesta dal precheck dell'adapter, il round fallisce con stato esplicito e non deve applicare fixing parziale silenzioso.

### 8.4 Fissaggio delle decisioni escluse

Data una riduzione da dominio `V` a dominio `C_effective`, il problema residuo deve imporre:

```text
delta_i = 0    for every i in V \ C_effective
```

Le eventuali variabili collegate a `delta_i` devono essere fissate o vincolate coerentemente dall'adapter di dominio. Per esempio, se `x_i` e` una variabile continua attiva solo quando `delta_i = 1`, il modello residuo deve assicurare:

```text
x_i = 0        for every i in V \ C_effective
```

Il modello deve mantenere l'obiettivo originale e tutti i vincoli globali applicabili. La riduzione non autorizza a omettere vincoli che coinvolgono elementi esclusi, come bilanci, demand satisfaction, costi di switching o condizioni di stato iniziale. Nel residuo si puo` pertanto scegliere qualsiasi combinazione fattibile degli item in `C_effective`, incluse combinazioni che non coincidono con una singola candidate MWIS, purche` rispetti il modello originale e il fixing manifest.

## 9. Iterazione negli esperimenti

### 9.1 Stato iniziale

```text
P_0 = problema originale
V_0 = dominio completo delle decisioni riducibili
```

Il budget del round di riduzione è distinto dalla deadline end-to-end degli esperimenti. Quest'ultima include riduzione, solve e post-check, non si azzera a ogni round o tentativo e non include la pubblicazione degli artifact.

### 9.2 Round t

Per ogni round `t`, il core produce il dominio e il relativo manifest; l'applicazione costruisce `P_(t+1)` e decide, anche in base all'esito del solve, se avviare un nuovo round:

```text
G_t = build_graph(P_t, V_t)
samples_t = solve_mis(G_t)
C_t_raw = build_candidate_domain(samples_t, G_t)
C_t_effective = apply_protection_and_cap(C_t_raw, protected_items_t, V_t)
P_(t+1) = restrict(P_t, C_t_effective)
V_(t+1) = C_t_effective
```

L'implementazione deve registrare la relazione tra domini:

```text
original domain V_0
input domain V_t
raw retained domain C_t_raw
effective retained domain C_t_effective
excluded items V_t \ C_t_effective
cumulative retained domain V_(t+1)
```

Esempio di un singolo round seguito da una possibile iterazione. Se il dominio iniziale e`:

```text
V_0 = {A, B, C, D, E, F}
```

le candidate di insieme indipendente ottenute da un backend MWIS e selezionate nel solo round `0` possono essere, ad esempio:

```text
S_1 = {A, C}
S_2 = {A, D}
S_3 = {B, D, E}
```

I tre set dell'esempio non sono necessariamente tre MWIS globali. Nel caso usuale di un backend euristico o stocastico rappresentano sample/candidate distinte, ad esempio generate nella stessa esecuzione o con seed diversi, poi validate, eventualmente riparate e classificate. Con un backend exact potrebbero invece rappresentare piu` optimum di pari peso soltanto se il backend e` configurato per enumerarli. In entrambi i casi, la pluralita` di candidate serve a preservare alternative per il dominio del solve classico, non a dichiarare che ogni candidate sia ottima per MWIS.

L'aggregazione interna allo stesso round produce:

```text
C_0_raw = {A, B, C, D, E}
```

Se protezioni e cap determinano `C_0_effective = {A, B, C, D}`, gli item `E` e `F` sono esclusi e il problema `P_1` impone `delta_E = 0` e `delta_F = 0`. Se il processo termina dopo questo round, il solver classico sceglie una combinazione fattibile di `A`, `B`, `C` e `D`. Se invece viene avviato il round `1`, il suo dominio di input e` soltanto:

```text
V_1 = C_0_effective = {A, B, C, D}
```

Il grafo e le candidate MWIS del round `1` possono quindi contenere solo `A`, `B`, `C` e `D`; `E` e `F` non possono rientrare. L'unione di piu` candidate avviene dunque prima del fixing, all'interno di ciascun round, mentre la riduzione tra round e` monotona.

Vale l'invariante di monotonicita`:

```text
V_(t+1) subseteq V_t
protected_items_t subseteq V_t
```

Gli insiemi protetti devono essere applicati prima del fixing del round. Un item non puo` essere reinserito dopo essere stato escluso e fissato in un round precedente.

### 9.3 Criteri di stop

Il processo iterativo deve arrestarsi quando si verifica almeno una condizione:

```text
- il problema residuo soddisfa il budget di complessita` classica;
- il numero di variabili binarie residue e` <= target_binary_variables;
- e` raggiunto il numero massimo di round;
- la riduzione marginale e` inferiore a min_reduction_ratio;
- il candidate domain e` troppo piccolo per un precheck del problema;
- non e` prodotta alcuna candidate di insieme indipendente valida;
- viene superato il limite temporale end-to-end;
- una policy di sicurezza richiede di non applicare ulteriori fixing euristici.
```

Il budget di complessita` classica previsto non deve basarsi solo sul numero di nodi. La valutazione generale seguente e` una specifica futura, non una funzionalita` gia` implementata:

```text
number of binary variables
number of integer variables
number of continuous variables
number and type of quadratic constraints
model density or non-zero count
estimated memory
estimated classical solve time
optional probe-solve diagnostics
```

Per un round con `|V_t| > 0`, la riduzione marginale e` definita come:

```text
round_reduction_ratio_t = (|V_t| - |C_t_effective|) / |V_t|
```

Il controllo contro `min_reduction_ratio` usa il valore non negativo sopra definito dopo protezioni e cap. Se `|V_t| = 0`, non viene avviato un nuovo round MIS e il processo passa direttamente al solve classico, senza implicare una valutazione generale del budget.

### 9.4 Politiche di conservazione

Prima del fixing, `C_t_raw` puo` essere unito a insiemi protetti espliciti appartenenti a `V_t`:

```text
C_t_effective =
    C_t_raw
    union mandatory_items
    union user_locked_items
    union safe_retained_items
    union incumbent_supported_items, if configured
```

Ogni elemento aggiunto deve riportare una reason code. Il framework non puo` aggiungere elementi protetti in modo implicito.

### 9.5 Policy di recovery

L'esperimento decide se ampliare il dominio nello stesso round. Il core può proporre un ampliamento riusando ranking e campioni, rispettando cap e protezioni e rivalidando dominio e manifest, senza rilanciare MWIS. Non riattiva item esclusi in round precedenti. Le policy di recovery degli esperimenti sono esplicite:

```text
recovery_policy_on_domain_too_small:
    fail
    retry_with_larger_domain

recovery_policy_on_infeasible:
    fail
    retry_with_larger_domain

max_recovery_attempts >= 0
```

I tentativi ricostruiscono il problema a partire da `P_t`. L'orchestratore registra motivo, durata e dominio per tentativo. Timeout senza incumbent, errori di costruzione o di solve e backend indisponibili sono distinti dall'inammissibilità dichiarata dal solver. Con policy `fail`, l'inammissibilità termina il run senza fallback silenzioso.

## 10. Tipi di fixing e garanzie

### 10.1 Origine del fixing e livello di garanzia

Ogni entry del fixing manifest deve distinguere `fixing_origin` da `guarantee_level`:

```text
fixing_origin:
    mis_heuristic
    certified_rule
    user_mandated

guarantee_level:
    heuristic
    safe
    user_imposed
```

`user_imposed` significa che la restrizione e` stata richiesta esplicitamente dall'utente; non implica, da sola, una prova di sicurezza o una garanzia di ottimalita` rispetto al problema originale. Un fixing utente puo` avere `guarantee_level = safe` solo se possiede anche una prova o regola certificata separatamente registrata.

### 10.2 Fixing euristico

Una esclusione derivata da MIS e` per default euristica:

```text
fixing_reason = mis_heuristic_exclusion
fixing_origin = mis_heuristic
guarantee_level = heuristic
```

Un solve su un problema ridotto euristicamente non certifica l'ottimalita` rispetto al problema originale, anche se il solver certifica l'ottimalita` del problema residuo.

### 10.3 Fixing sicuro

Un fixing puo` essere marcato come sicuro solo se supportato da una prova o da una regola formalmente valida, ad esempio:

```text
- implication from model logic;
- certified dominance rule;
- valid reduced-cost fixing;
- solver presolve certificate;
- domain-specific proof accepted by the adapter.
```

```text
fixing_reason = one of the declared certified reasons
fixing_origin = certified_rule
guarantee_level = safe
```

MIS da sola non costituisce un certificato di fixing sicuro.

### 10.4 Bound e dichiarazioni ammesse

Ogni risultato deve indicare almeno:

```text
objective_sense:
    minimize
    maximize

original_primal_bound:
    numeric value | unavailable

original_dual_bound:
    numeric value | unavailable

original_bound_provenance:
    full_domain_classical_solve
    valid_relaxation
    certified_domain_rule
    none

original_problem_optimality_claim:
    none
    certified

residual_problem_optimality_claim:
    unavailable
    feasible_incumbent
    gap_bounded
    certified_optimal
```

Una soluzione feasible del problema ridotto e` anche una soluzione feasible del problema originale con i fixing applicati. Pertanto fornisce un bound primale sull'originale: un upper bound per minimizzazione e un lower bound per massimizzazione. Un dual bound o una certificazione di ottimalita` del problema ridotto non si trasferiscono automaticamente al problema originale dopo fixing euristico o user-imposed.

Un risultato puo` dichiarare `original_problem_optimality_claim = certified` soltanto se una procedura separata, un full-domain solve o una regola certificata dimostra la corrispondente garanzia rispetto al problema originale. In assenza di tale procedura, il risultato deve riportare la qualita` soltanto rispetto al problema residuo.

Il contratto residuale corrente e` di minimizzazione. Nel single-pass il bound
primale originale e` riportato solo per una soluzione adottata con obiettivo
ricomputato dall'adapter; dual bound e ottimalita` originali restano non
disponibili/non certificati. La dichiarazione sul residuo proviene dallo status
del solver e non e` una certificazione sul problema originale.

## 11. Backend MIS, compilation e adapter di provider

### 11.1 Principio di indipendenza dal provider

Il kernel QReduce non deve dipendere direttamente da classi, SDK, formati serializzati o semantiche operative di un provider specifico. La rappresentazione canonica del problema MWIS appartiene al kernel; la conversione verso BQM di uno specifico SDK, Hamiltoniane di Pauli, circuiti gate-based, sequenze neutral-atom, embedding hardware o job remoti appartiene esclusivamente a un adapter di compilation/esecuzione selezionato esplicitamente dalla configurazione.

Il framework non assume che ogni backend accetti un BQM, produca energia QUBO, supporti `num_reads`, richieda embedding, sia stocastico, sia remoto o restituisca risultati completi. Queste proprieta` devono essere dichiarate come capability dell'adapter. QUBO, BQM e Ising restano rappresentazioni canoniche utili per il modello MWIS, ma non costituiscono l'unica interfaccia di esecuzione ammessa.

Il termine MWIS identifica il problema di riduzione, non la tecnologia impiegata
per risolverlo. Il relativo backend puo` quindi essere classico, simulato o
quantistico. Questo backend e` distinto dal solver scelto dall'applicazione
per ottimizzare il problema originale dopo l'applicazione dei fixing. La
sezione 14 descrive i backend classici usati a tale scopo negli esperimenti.

### 11.2 Rappresentazione canonica e interfacce uniformi

Il framework deve esporre una rappresentazione serializzabile e indipendente dal provider, contenente almeno il grafo MWIS, il `node_order` canonico, la QUBO e le conversioni BQM/Ising quando applicabili. Gli oggetti canonici non possono essere oggetti runtime proprietari di un SDK.

```python
class MISExecutionAdapter:
    def capabilities(self) -> MISBackendCapabilities:
        ...

    def compile(
        self,
        problem: CanonicalMISProblem,
        request: MISCompilationRequest,
    ) -> CompiledMISJob:
        ...

    def solve(
        self,
        compiled_job: CompiledMISJob,
        request: MISBackendRequest,
    ) -> MISBackendResult:
        ...
```

La separazione tra `compile` e `solve` e` obbligatoria a livello contrattuale anche quando un adapter implementa internamente entrambe le fasi in una sola chiamata. Essa consente di distinguere in modo auditabile la costruzione di un BQM, Hamiltoniana, circuito, sequenza fisica, mapping geometrico, embedding o job remoto dalla sua esecuzione.

`MISCompilationRequest` deve includere almeno `run_id`, `round_index`, `node_order`, il tempo residuo, il backend richiesto, la forma canonica richiesta e i parametri specifici di compilation. `MISBackendRequest` deve includere almeno `run_id`, `round_index`, `node_order`, `random_seed` se supportato, il tempo residuo, i parametri specifici di esecuzione e l'identificatore del job compilato. Non richiede un numero di soluzioni. `num_reads`, `shots`, numero di ripetizioni, profondita` QAOA, optimizer classico, transpilation, embedding, mapping geometrico e opzioni di simulazione sono parametri opzionali, validi soltanto se supportati dall'adapter selezionato.

La pipeline single-pass sceglie una sola forma dichiarata supportata dal backend,
con ordine deterministico `mis_graph`, `qubo`, `bqm`, `ising`. Non converte
silenziosamente una forma rifiutata dal backend: se nessuna forma canonica e`
supportata, termina con `mis_problem_representation_unsupported`. Per esempio,
`dwave_simulated_annealing` riceve
`qubo` e costruisce il BQM Ocean soltanto nel proprio adapter.

Per il simulated annealing D-Wave locale con riduzione attiva e profilo
`pegasus_p16` o `zephyr_z12`, `mis_execution.compilation_parameters.chain_strength`
ammette un override numerico finito e strettamente positivo, esclusi i booleani.
Le altre combinazioni rifiutano l'override prima della ricerca dell'embedding.
In sua assenza la politica `balanced_v1` usa `0.375 * qubo.lambda_edge`, dove
`qubo.lambda_edge` è la penalità effettiva del QUBO canonico del round. L'override
seleziona la politica `manual`. Il valore risolto modifica gli accoppiamenti di
catena del BQM embedded, non il QUBO logico, il decoding o il repair. I parametri
effettivi di compilazione registrano `chain_strength` se richiesto, `_chain_strength`
e `_chain_strength_policy` dopo l'embedding; non si applica il nuovo default agli
artefatti storici.

`MISBackendResult` deve includere almeno `samples`, `requested_backend`, `effective_backend`, `requested_provider`, `effective_provider`, `backend_family`, `execution_location`, `capability_status`, `runtime_seconds`, `effective_parameters`, `completion_status` e, in caso di failure, un `terminal_reason` normalizzato. Il backend non puo` restituire risultati parziali senza dichiarare se l'esecuzione e` completa, time-limited, cancellata o fallita.

Per un campionamento finale completato, l'adapter restituisce una `RawMISSample`
per ogni bitstring logica distinta osservata, in `node_order` canonico, con le
occorrenze aggregate. La completezza dei conteggi non è garantita per esiti
parziali, annullati o falliti, che devono dichiarare il proprio stato.
L'adapter non taglia i risultati per energia e non scarta
le bitstring che violano gli archi: la pipeline ne valuta la validità. Con
embedding, D-Wave aggrega dopo la decodifica delle catene e conserva le
statistiche sulle catene separatamente. Per IBM e Braket i conteggi finali
sono separati dagli shot di ottimizzazione. Il presolve esatto Pasqal, quando
applicato, restituisce invece un esito deterministico con `effective_shots=0`:
non è una misura del dispositivo.

### 11.3 Capability e compatibilita`

Ogni adapter deve dichiarare almeno:

```text
provider identifier
backend identifier
backend family: classical_exact | classical_heuristic | annealing | gate_based | neutral_atom | hybrid
execution location: local | remote
supported problem forms: mis_graph | qubo | bqm | ising
supports local simulator
supports remote QPU
supports random seed
supports num_reads
supports shots
supports asynchronous execution and cancellation
requires or supports embedding, transpilation, geometric mapping or device-specific compilation
size, topology, geometry or other resource limits, when known
```

Prima della compilation, il framework deve validare che il problema, i parametri e la modalita` di esecuzione richiesta siano compatibili con le capability dichiarate. Un parametro non supportato deve essere rifiutato per default; puo` essere ignorato solo se la configurazione imposta esplicitamente una policy versionata `unsupported_backend_parameter_policy = ignore_with_warning` e l'adapter registra il warning. Non e` ammesso trasformare implicitamente una richiesta di QPU remota in simulazione locale, o viceversa.

Il budget di campionamento e la selezione delle candidate sono indipendenti:

- Il budget finale (`num_reads` per D-Wave, `shots` per IBM e Pasqal,
  `final_shots` per Braket) controlla le letture del backend, non il numero
  di bitstring distinte. A basso livello, in assenza di un budget fornito
  dall'esperimento, i default sono 1 per D-Wave, IBM Aer e Pasqal, 1024 per
  IBM QPU. Le CLI degli esperimenti impostano di norma 100 shot per IBM Aer
  e Pasqal e 1024 per IBM QPU; Portfolio MV con Braket richiede
  `--braket-final-shots` esplicito, distinto da `--braket-evaluation-shots`.
- `num_source_mis_candidates` controlla quante candidate selezionate
  contribuiscono al dominio ridotto. Il valore 1 non limita l'output del
  backend e non introduce un retry sulla seconda bitstring se il dominio
  scelto è inammissibile. La pipeline elabora tutte le bitstring distinte
  ricevute e conserva gli esiti grezzi.

### 11.4 Normalizzazione dei risultati

Ogni adapter deve normalizzare gli esiti in `RawMISSample` con almeno:

```text
raw_sample_id stabile nel run
node order
delta vector
num occurrences, probability o count, if available
backend-reported score e score kind, if available
canonical QUBO energy, if computable
canonical Ising energy, if computable
runtime o timestamp disponibile
backend and provider identifiers
backend/version and SDK/version, if available
effective compilation and execution parameters
redacted raw backend metadata, if serializable
```

`backend_reported_score_kind` deve distinguere almeno `qubo_energy`, `ising_energy`, `hamiltonian_expectation`, `probability`, `objective_estimate`, `provider_specific` e `unavailable`. Uno score nativo non deve essere interpretato automaticamente come energia QUBO o come criterio universale di ranking. Il framework deve ricalcolare, quando le informazioni sono disponibili, la QUBO/Ising energy canonica, il peso di selezione, il numero di nodi selezionati e la validita` strutturale del set rispetto al `ReductionGraph`.

Il vettore binario deve essere validato rispetto al `node_order` serializzato nel `ReductionGraph`; un adapter deve dichiarare e applicare esplicitamente ogni convenzione di endianess, ordine dei bit, spin/binary conversion o decoding provider-specifico. I metadata grezzi non devono contenere credenziali, token, segreti, endpoint con parametri sensibili o dati personali.

### 11.5 Backend previsti e adapter opzionali

Il progetto prevede almeno:

```text
backend MIS built-in, tra cui dwave_simulated_annealing e pasqal_local,
selezionati esplicitamente quando la riduzione è attiva
un exact MIS/QUBO solver per diagnostica su istanze piccole
la rappresentazione e i contratti provider-agnostic definiti in questa sezione
```

L'exact solver deve rifiutare input oltre `exact_solver_max_variables`, senza tentare enumerazioni parziali o degradare silenziosamente a un altro backend.

I contratti possono supportare adapter operativi o futuri, inclusi ma non limitati a:

```text
local classical heuristic or simulated annealing solver
D-Wave Ocean local simulated annealing sampler (built-in ID dwave_simulated_annealing), Leap Hybrid sampler or QPU sampler with embedding management
IBM Qiskit local simulator or IBM Quantum gate-based QPU
AWS Braket local/managed simulator, gate-based QPU or annealing target when disponibile
Pasqal/Pulser local emulator or EMU_FREE service
```

L'elenco non impone l'adozione di un provider, non dichiara disponibili gli adapter non implementati e non implica che tutti gli adapter abbiano le stesse capability. L'assenza di credenziali, pacchetti, accesso remoto, topologia, geometria, quota o device compatibile deve produrre un errore o stato esplicito.

`aws_braket_hybrid` accetta la QUBO canonica e invia un job remoto con QAOA
variazionale e campionamento finale separato. Gli indici del payload JSON v1
seguono `node_order`; il worker usa `measured_qubits` per riordinare i bit.
Il workflow Braket usa gli stessi input di generazione, grafo, riduzione e
solve classico della CLI Portfolio MV. Verifica le capacità del dispositivo
sulla QUBO del primo round durante il preflight e prima di ogni invio sui dati
del round corrente. Può inviare un job per round; il recupero rilegge soltanto
i job correlati e si ferma se manca il job del round corrente.
La UIX Portfolio MV genera solo comandi: `--action preflight` come impostazione
iniziale per Braket e `--action run` con `--confirm-remote-submit` dopo conferma
per quella configurazione. Il consenso non si conserva nei preferiti.
UIX e CLI non espongono il ruolo IAM o il bucket S3 come parametri: usano i
default dell'SDK Braket. Il preflight risolve il ruolo in sola lettura e non
verifica il bucket, che l'SDK può creare al submit confermato. Un journal lega
l'ID alla configurazione effettiva del run; il journal di ciascun round
registra ruolo e bucket prima della creazione del job e collega il recupero
alla stessa richiesta senza nuova creazione. Il limite di attesa
locale non cancella il job e non sostituisce il limite remoto. Un run hardware
richiede un ARN QPU esplicito; non è previsto un fallback.
Il worker conserva su S3 un checkpoint JSON incrementale delle valutazioni
completate, separato dal risultato finale. Nel recupero dei job `FAILED` o
`CANCELLED`, la traccia è associata al payload e pubblicata solo come diagnostica:
non genera campioni MWIS, solve residuo o post-check. Gli errori del polling
sono classificati senza salvare i messaggi grezzi dell'SDK.

### 11.6 Selezione del backend, fallback e limiti temporali

La configurazione deve distinguere:

```text
requested provider and backend
available adapter and runtime capability
requested execution mode and device
effective provider, backend and device used
effective compilation and execution parameters
completion status
failure and fallback policy
```

Il backend effettivo e` una capacita` runtime e non un semplice valore dichiarativo di configurazione. QReduce adotta `fallback_policy = fail`: un fallback a un provider, backend, device o modalita` differente e` vietato, salvo una policy esplicita, auditabile, versionata e disabilitata per default. Il limite temporale end-to-end include validazione delle capability, compilation, submission, attesa attribuibile, recupero, normalizzazione e validazione dei risultati; eventuali attese esterne non attribuibili devono essere separate e registrate quando misurabili.

## 12. Repair, validazione e diversita`

La semantica di validazione e riduzione appartiene all'adapter di dominio:
esperimenti e origini di dati diverse possono riutilizzare lo stesso adapter
quando condividono tale semantica, senza dedurla automaticamente da MIP generici.

### 12.1 Validazione strutturale

Una `RawMISSample` o una `IndependentSetCandidate` e` strutturalmente valida se:

```text
for every (i, j) in E:
    not (delta_i = 1 and delta_j = 1)
```

Il validatore deve produrre:

```text
is_independent_set
violated_edges
num_violated_edges
selection_weight
num_selected
node_order_version
```

### 12.2 Repair deterministico

Il repair puo` essere abilitato per trasformare sample strutturalmente infeasible in candidate indipendenti. Repair, trim e augment sono fasi distinte: il repair rimuove conflitti; il trim riduce la cardinalita` secondo policy; l'augment aggiunge solo nodi non in conflitto con il set corrente. Ogni fase deve restare osservabile nel risultato in memoria e, quando il runner la persiste, nei relativi artifact.

La policy standard per il repair e`:

```text
1. identificare gli archi violati;
2. scegliere l'arco violato con endpoint lessicograficamente minimi;
3. rimuovere l'endpoint con peso minore;
4. a parita` di peso, rimuovere l'endpoint con grado corrente maggiore nel sottografo indotto dai nodi selezionati;
5. a ulteriore parita`, rimuovere l'endpoint con item_id lessicograficamente maggiore;
6. ripetere fino a eliminare i conflitti o raggiungere repair_max_iterations;
7. rieseguire il validatore strutturale;
8. applicare eventuale trim o augment dichiarato e rieseguire il validatore dopo ogni fase;
9. registrare tutte le azioni, i tie-breaker e gli stati intermedi.
```

Il repair non puo` essere usato per nascondere una failure. Lo stato finale deve distinguere almeno:

```text
raw_valid
repaired_valid
repaired_but_domain_too_small
repair_limit_reached
invalid
```

### 12.3 Diversita`

Il framework deve poter selezionare candidate diverse, non solo quelle con energia minore. La distanza Jaccard e` una metrica iniziale raccomandata:

```text
JaccardDistance(A, B) = 1 - |A intersection B| / |A union B|
```

Per `A = B = empty set`, la distanza e` definita come `0`. La diversita` deve essere applicata dopo la validazione strutturale e prima dell'aggregazione del candidate domain, con policy e soglia registrate. La policy iniziale considera le candidate nel loro `candidate_rank_key` crescente e accetta una candidate soltanto se la sua distanza da ogni candidate gia` accettata e` maggiore o uguale a `minimum_candidate_jaccard_distance`; in caso contrario registra il motivo di scarto.

## 13. Adapter di dominio

Il core QReduce dipende da `ReductionAdapter`, non da formule specifiche di una singola applicazione. `problem` è un oggetto opaco. Il core non richiede un `reduced_problem`, non importa moduli del residuo e non dipende da una rappresentazione matematica universale.

I contratti minimi serializzabili sono:

```python
@dataclass(frozen=True)
class ReductionGraph:
    node_ids: tuple[str, ...]  # ordine canonico e stabile del round
    node_weights: Mapping[str, float]
    edges: tuple[tuple[str, str], ...]  # endpoint normalizzati: left < right
    edge_reasons: Mapping[tuple[str, str], str]
    graph_policy_id: str
    graph_policy_version: str


@dataclass(frozen=True)
class DomainValidationResult:
    is_valid: bool
    minimum_required_items: int | None
    failure_reasons: tuple[str, ...]


```

Un adapter deve fornire almeno:

```python
class ReductionAdapter:
    def identify_reducible_items(self, problem) -> list[str]:
        ...

    def build_conflict_graph(self, problem, state) -> ReductionGraph:
        ...

    def declare_protected_items(self, problem) -> tuple[str, ...] | ProtectionDeclaration:
        ...

    def validate_candidate_domain(
        self,
        problem,
        retained_item_ids: tuple[str, ...],
    ) -> DomainValidationResult:
        ...

    def build_fixing_manifest(
        self,
        problem,
        retained_item_ids: tuple[str, ...],
    ) -> FixingManifest:
        ...
```

Il contratto sperimentale `ExperimentAdapter` aggiunge i conteggi logici,
`restrict_problem` per applicare il manifest e materializzare il residuo,
e `validate_final_solution` per il post-check. Una classe concreta può
implementare entrambi i ruoli. I risultati della verifica riportano
conformità ai fissaggi e ai vincoli originali, obiettivo ricomputato quando
disponibile, tolleranze e motivi di errore.

La risoluzione classica appartiene al `ClassicalBackend`. L'adapter compila il
proprio problema residuale in un modello solver-agnostico e non deve importare o
configurare binding di solver. Il backend selezionato traduce quel modello nel
runtime nativo senza conoscere il tipo concreto del dominio.

I due ruoli dell'adapter sono responsabili di:

- definire la semantica di nodi, archi e pesi;
- preservare semantica, objective e vincoli del problema originale durante il fixing;
- eseguire precheck dominio-specifici;
- fornire mapping completi e stabili tra `item_id`, variabili binarie fissate e tutte le variabili collegate da fissare o vincolare;
- serializzare informazioni di dominio necessarie all'audit;
- validare la soluzione finale rispetto al problema originale.

L'adapter portfolio media-varianza incluso nel repository e` un adapter
dimostrativo interno, usato da un esperimento sintetico e confinato in
`qreduce.experiments`. Tratta ogni asset come item riducibile, costruisce il
grafo da retention score e correlazioni, fissa `delta_i = 0` e `x_i = 0` per
gli asset esclusi, compila un MIQP residuo e ne esegue il post-check. Non e` una
policy finanziaria raccomandata, un benchmark, un adapter universale o una
dipendenza del kernel/distribuzione della libreria. Altri domini devono fornire
un adapter che implementi lo stesso contratto con pesi, archi, fixing e
validazioni coerenti con la propria semantica.

Ogni `item_id` restituito dall'adapter deve essere unico, serializzabile e stabile almeno per tutta la durata del run. Il framework deve rifiutare item duplicati, pesi non finiti, archi con endpoint assenti e reason mancanti per archi o fixing.

L'adapter sperimentale deve descrivere i conteggi delle variabili logiche libere del problema
originale e residuo con `LogicalVariableCounts(binary_free, integer_free,
continuous_free)`, tre interi non negativi obbligatori e disgiunti. Le variabili
fissate esplicitamente da bounds coincidenti o fixing noti all'adapter sono
escluse, anche se fisicamente presenti nel modello; non e` richiesta inferenza
esaustiva dai vincoli o un solve aggiuntivo. Le ausiliarie introdotte dal backend
non sono incluse. Il metodo e` obbligatorio: assenza, eccezione o risultato non
valido producono `adapter_failure` normalizzata. I conteggi originali validi
restano disponibili nelle failure successive; quelli residui sono assenti fino
alla costruzione e descrizione del residuo. Gli adapter preesistenti devono
essere aggiornati a questo contratto incompatibile.

## 14. Backend classici degli esperimenti

La risoluzione del residuo appartiene all'applicazione. Gli esperimenti usano
`qreduce.solving.residual` come integrazione opzionale per CPLEX e SCIP; tale
modulo non è una dipendenza del core. Le integrazioni QPU riguardano il MWIS.

QReduce deve avere un'interfaccia uniforme per la risoluzione residuale:

```python
class ClassicalBackend:
    def solve(
        self,
        reduced_problem,
        request: ClassicalSolveRequest,
    ) -> ClassicalSolveResult:
        ...
```

Il confine minimo tra adapter e backend e` un `ClassicalModelProvider` che espone
un `ClassicalOptimizationModel` di minimizzazione, composto da variabili tipate,
obiettivo lineare, termini quadratici espansi e vincoli lineari. Il coefficiente
di ogni termine quadratico rappresenta il polinomio effettivo, non la matrice
quadratica di una API specifica. La conversione alle convenzioni native,
incluse forme quadratiche con coefficienti diagonali in convenzione dimezzata,
e` responsabilita` del backend.

Di conseguenza, il contratto corrente rappresenta direttamente MILP e MIQP con
vincoli lineari. Non rappresenta direttamente vincoli quadratici, conici,
indicatori o non lineari; il loro supporto richiede una riformulazione nel
contratto corrente oppure un'estensione esplicita e verificata del modello e dei
backend classici.

I solver ID classici built-in iniziali sono `cplex` e `scip`. Entrambi usano
import lazy e non possono importare moduli di dominio sperimentali. Il backend
deve rifiutare un residual problem che non fornisce il contratto del modello
generico con `unsupported_problem_structure`.

`ClassicalSolveRequest` deve includere almeno `run_id`, `round_index`, `time_limit_seconds`, `remaining_end_to_end_seconds`, `mip_gap_tolerance`, `random_seed`, `threads` e le opzioni di export. Il tempo effettivo assegnato al backend e` il minimo positivo tra `time_limit_seconds` e `remaining_end_to_end_seconds`; se non esiste tempo residuo positivo il backend non deve essere invocato e il run termina con `end_to_end_time_limit_exhausted`.

Il risultato deve includere almeno:

```text
solver status
feasibility status
objective value
best bound, if available
relative or absolute gap, if available
is optimal
is time limited
runtime
variable counts
constraint counts
effective solver parameters
model export path, if requested
remaining time at solve start
```

L'infrastruttura sperimentale definisce il contratto per il backend classico
ma non impone ne` distribuisce un solver specifico. Il chiamante registra il
backend coerente con il proprio `classical_solver_id`; un esperimento interno
puo` registrare integrazioni concrete per il proprio solo scopo.
L'indisponibilita` del backend richiesto deve produrre failure esplicita;
non e` ammesso fallback silenzioso verso un solver differente.

### 14.1 Compattazione esatta del residuo

CPLEX e SCIP condividono un preparatore indipendente dal solver. Il dominio
continua a costruire il modello esteso con `build_classical_model()` e può
esporre i fissaggi già imposti tramite `classical_fixings()`. Senza questa
estensione, o senza assegnazioni, il modello è tradotto invariato. Il preparatore
non deduce fissaggi dai nomi delle righe, dai bounds o da altre relazioni.

Il preparatore valida nomi, valori finiti, tipi, bounds e concordanza fra
assegnazioni ripetute. Dati di fixing non validi sono un errore di contratto
(`unsupported_problem_structure`), non una prova di inammissibilità.
Sostituisce i valori fissati nelle righe e nel polinomio obiettivo, senza
scartare coefficienti in base a una soglia. Solo per le righe divenute
costanti, confronta la violazione assoluta con `primal_feasibility_tolerance`
della richiesta, condivisa con il post-check della pipeline (default `1e-6`
per chiamate dirette). Elimina le righe costanti soddisfatte entro tolleranza;
una violazione oltre tolleranza produce `infeasible` con il nome della riga.
L'obiettivo riscritto include la costante nel modello
nativo, sulla stessa scala di obiettivo, best bound e gap.

Il tempo di preparazione, traduzione ed export riduce il budget end-to-end
disponibile al solve. Se non ci sono variabili libere e tutte le righe sono
soddisfatte, il preparatore determina soluzione e obiettivo senza invocare
il solver. CPLEX e SCIP caricano il binding solo se la preparazione non ha
già determinato un esito terminale. Il risultato completamente fissato è
`optimal`, con `solution_determined_by_preparation`
vero e `solver_claimed_feasible` falso. Non viene scritto un modello nativo
vuoto. Con un incumbent nativo, il backend ricostruisce i valori fissati solo
se sono presenti tutti i valori delle variabili libere. Il post-check riceve
sempre problema originale, soluzione completa e manifest cumulativo.

Negli artifact, `preparation` contiene stato, `fixed_values`,
`objective_offset`, `violated_row` e dimensioni `before`/`after` (colonne,
righe e termini quadratici del modello indipendente dal solver).
`preparation_runtime_seconds` misura costruzione e compattazione in Python.
`native_columns_before_presolve` e `native_rows_before_presolve` contano
anche eventuali ausiliarie, come l'epigrafo SCIP; sono distinti dai conteggi
logici di dominio e non cambiano la semantica dei campi legacy
`variable_count` e `constraint_count`. L'export contiene il modello nativo
compatto; la mappa di ricostruzione e l'offset restano nel risultato per l'audit.

L'equivalenza riguarda esclusivamente il residuo con lo stesso insieme di
fissaggi, non l'ottimo originale. Un futuro compilatore QPU può riusare
modello compatto e mappa; questa trasformazione non introduce QUBO,
discretizzazioni, penalità né embedding.

## 15. Post-check della soluzione finale

Il post-check è responsabilità del workflow sperimentale (o del chiamante
esterno). Si esegue soltanto quando il solver restituisce una soluzione
utilizzabile, anche dopo un timeout con incumbent, e verifica la soluzione
ricostruita rispetto al problema originale e ai fissaggi cumulativi.

Ogni soluzione restituita dal backend classico deve essere verificata indipendentemente attraverso l'adapter di dominio.

Il post-check deve distinguere:

```text
solver_claimed_feasible
postcheck_feasible
postcheck_failure_reasons
objective_recomputed, if supported
fixed_variable_compliance
original_constraint_compliance
integrality_compliance
tolerances_used
```

Se il metodo di post-check dell'adapter solleva un'eccezione o restituisce un
tipo non valido, il run termina con `adapter_failure`, senza adottare la
soluzione; il risultato classico e gli altri dati intermedi gia` ottenuti
rimangono disponibili. Il post-check non ha prodotto un risultato valido.

Le tolleranze devono essere configurate e serializzate:

```text
primal_feasibility_tolerance
integrality_tolerance
objective_recomputation_absolute_tolerance
objective_recomputation_relative_tolerance
postcheck_mode: strict | solver_tolerance_aligned
```

Una variabile binaria o intera e` conforme soltanto se la sua distanza dal valore intero/fissato richiesto non supera `integrality_tolerance`. Se l'adapter supporta la ricomputazione dell'obiettivo, la differenza tra obiettivo del solver e obiettivo ricomputato deve rispettare entrambe le tolleranze di ricomputazione.

Una soluzione e` adottabile soltanto se:

```text
classical result is feasible
and postcheck_feasible is true
and fixed variables respect the fixing manifest
```

Un solve time-limited con incumbent feasible puo` essere adottato se supera il post-check. In questo caso il run deve riportare `run_status = partial_success`, `classical_solver_status = time_limit_with_feasible_incumbent` e `residual_problem_optimality_claim = feasible_incumbent` o `gap_bounded` se il backend fornisce un gap valido.

## 16. Osservabilita` delle policy e supporto alla valutazione esterna

### 16.1 Confine di responsabilita`

QReduce esegue una riduzione usando la configurazione e le policy fornite dall'applicazione chiamante. Il kernel non seleziona, ottimizza o dichiara migliore una policy graph/MIS/reduction e non include un workflow obbligatorio di calibrazione.

La definizione di una benchmark suite, la disponibilita` di un riferimento classico, la metrica di qualita` della soluzione originale, le soglie di accettazione e l'eventuale split fra calibration, validation e final evaluation appartengono all'applicazione o all'adapter di dominio.

Se un'applicazione dichiara una policy come calibrata, raccomandata, congelata o adatta a una classe di istanze, tale dichiarazione deve essere supportata da un protocollo esterno riproducibile. QReduce deve consentire di registrarne identita` e provenance, ma non ne certifica la validita` metodologica.

### 16.2 Metriche tecniche minime per ogni run

Il risultato del core rende disponibili configurazione e provenance, identità
del round, dominio, manifest e diagnostica MWIS fino allo stadio raggiunto.
Le metriche di solve, post-check e adozione non fanno parte del risultato
della sola riduzione. Il risultato end-to-end degli esperimenti e i relativi
artifact raccolgono almeno:

```text
original binary variable count
residual binary variable count
residual continuous/integer variable counts
per-round and cumulative reduction ratio
MIS runtime
MIS provider, backend family, execution mode and effective device, if applicable
MIS compilation runtime and execution runtime, when separable
classical residual runtime
end-to-end runtime
raw sample count
unique sample count
valid and repaired candidate counts
candidate-domain size
classical residual feasibility
postcheck feasibility
objective value, when supplied by the ClassicalBackend or adapter
best bound and solver gap, when available
stability-relevant seed and stochastic-execution metadata
domain-specific evaluation metrics supplied by the adapter or caller, with metric identifiers, units, comparison convention and provenance
run status and terminal reason
```

Il solo ingresso pubblico di esecuzione della riduzione è `run_reduction`.
Negli esperimenti, la modalità baseline senza riduzione è richiesta soltanto
quando `max_reduction_rounds` è l'intero zero; non chiama `run_reduction`.
Il runner usa un orchestratore interno distinto dall'API della libreria;
il numero di round effettivamente eseguiti resta distinto dalla modalita`
richiesta. Con zero round la configurazione risolta non contiene un backend
MIS né opzioni di esecuzione MIS; con round positivi il backend deve essere
esplicito, anche se la famiglia ne ammette uno solo. Per un run su Braket
si usa `--mis-solver-id aws_braket_hybrid`.
Ogni risultato di round conserva la dichiarazione delle protezioni
quando disponibile, la durata del round inclusi i tentativi di recovery e la
ratio di riduzione del dominio di quel round. Il limite temporale end-to-end rimane globale.

Nel single-pass i campioni normalizzati vengono prima deduplicati per vettore
binario, sommando le occorrenze. Il core ordina i vettori distinti dando
precedenza agli insiemi indipendenti.
All'interno di ciascun gruppo usa, nell'ordine, il peso di selezione decrescente,
il numero di nodi selezionati decrescente, l'energia QUBO canonica crescente
(se assente, dopo quelle disponibili) e `raw_sample_id` crescente. Il numero
di occorrenze non influisce sul ranking.

Tutti i campioni distinti passano alla post-elaborazione e compaiono nei
`candidate_records`, anche se non diventano candidate valide. `unique_sample_count`
conta i vettori distinti ricevuti; `processed_unique_sample_count` conta quelli
per cui il core ha prodotto un record. `repaired_candidate_count` conta
i record riparati con successo, anche se successivamente non selezionati.
Le metriche persistite per round distinguono `effective_mis_reads` (letture
finali effettive, quando dichiarate, zero per il presolve),
`received_distinct_sample_count` (vettori distinti ricevuti),
`processed_unique_sample_count` (vettori elaborati) e
`aggregated_candidate_count` (candidate selezionate come sorgenti). Le
metriche a livello di run riflettono l'ultimo round; l'assenza del dato non
va interpretata come zero. Le ratio
del round e cumulativa coincidono per un singolo round e misurano gli item del
grafo dopo protezioni e cap, non il numero di variabili logiche. Sono assenti
prima della costruzione del dominio. Il tempo end-to-end nel risultato comprende
validazione, riduzione, solve e valutazione di dominio fino al ritorno del
risultato sperimentale.

Nel workflow sperimentale l'adapter applicativo implementa
`evaluate_domain_metrics(problem, classical_result, postcheck_result)`. Il metodo
e` invocato dopo un post-check eseguito, anche se negativo; se il post-check non
e` raggiunto, le metriche di dominio sono `None`. Una sequenza vuota indica invece
che la valutazione e` stata eseguita senza metriche. Ogni metrica ha identificatore
unico, valore numerico finito oppure `None`, unita`, convenzione di confronto e
provenance testuali non vuote. Assenza del metodo, eccezione o risultato non
valido producono `adapter_failure` senza scartare solve e post-check gia` ottenuti
e senza adottare la soluzione. L'adapter non deve includere segreti o dati
personali nei valori o metadati; la redazione automatica e` una protezione
aggiuntiva, non una garanzia di individuazione di ogni dato sensibile.

### 16.3 Provenance di policy fornita dall'esterno

La configurazione risolta deve poter includere metadata opzionali di provenance della policy, senza attribuire al kernel responsabilita` di calibrazione:

```text
policy_id
policy_version
policy_source
policy_hash
policy_selection_status
external_policy_selection_reference
external_evaluation_reference
declared_instance_class
declared_validity_scope
```

`policy_selection_status` e` informativo e puo` assumere valori quali `user_supplied`, `externally_calibrated`, `externally_validated`, `experimental` o `unknown`.

QReduce deve serializzare tali valori, ma non deve modificarli, verificarne il contenuto metodologico o dedurre che una policy sia superiore a un'altra.

### 16.4 Regole per workflow esterni di calibrazione

Quando un'applicazione esterna usa QReduce in un workflow di calibrazione o benchmarking, deve:

```text
1. fissare e serializzare prima dell'esecuzione policy candidate, limiti di esecuzione, seed, classe di istanze e regole di confronto;
2. non usare dati di valutazione finale o informazioni future per scegliere una policy;
3. includere failure, infeasibility e post-check failed nelle metriche aggregate;
4. definire nel dominio dell'applicazione il riferimento e la convenzione dell'eventuale objective gap;
5. distinguere fra policy candidate, policy selezionata esternamente e policy usata in una final evaluation;
6. collegare gli artifact esterni alla configurazione e al run QReduce tramite identificatori e hash.
```

## 17. Risultato in memoria, esperimenti interni e riproducibilita`

Gli esperimenti interni sono organizzati per famiglia di problemi; origini dei
dati e configurazioni sperimentali restano distinte dagli adapter. Runner e
lettura generica degli artifact non dipendono da famiglie concrete. I benchmark
del solo core MWIS sono distinti dagli esperimenti end-to-end.
Notebook e directory di output predefinite degli esperimenti sono organizzati
per famiglia; il runner generico continua a rispettare `output_root` esplicito.

Portfolio MV usa un unico generatore sintetico giornaliero deterministico:
drift per titolo, fattore gaussiano di mercato, fattore gaussiano di gruppo e
rumore gaussiano specifico. Ogni riga è una seduta simulata. Medie, covarianza
campionaria e volatilità non sono annualizzate. Gli shock gaussiani non
garantiscono il limite teorico di −100% per i rendimenti semplici. La CLI
locale e Braket configurabile rifiutano il selettore rimosso; API e UIX non lo
espongono. I nuovi preferiti non salvano il campo. La UIX usa archivi dei
preferiti in versione 2 e non migra quelli precedenti. Il consenso all'invio
remoto non viene salvato né ripristinato dal caricamento di un preferito.

La `generation_policy` dei nuovi artefatti registra seed, dimensioni e
costanti effettive, senza un campo che selezioni l'algoritmo. I notebook
Portfolio MV rigenerano i rendimenti non persistiti solo se la configurazione
salvata descrive il generatore corrente. Il replay non legge dataset e
verifica medie e covarianza campionaria (denominatore `T - 1`) contro il
problema salvato, senza rieseguire la pipeline né modificare gli artefatti.
Gli sweep giornalieri non riusano i run storici come punti. Il caso speciale
Braket PTF12 riusa problema, grafo e QUBO congelati, non il generatore.

Per Portfolio SR, il notebook dei rendimenti storici ricalcola le serie dal
CSV locale con il preprocessing registrato. Verifica SHA-256 del CSV,
ordine dei ticker e statistiche annualizzate contro gli artefatti. La serie
giornaliera è distinta dalle statistiche annualizzate del modello. Il replay
non riesegue l'ottimizzazione e non modifica gli artefatti.

La diagnostica di presentazione dei campioni raw del portfolio MV distingue
l'indipendenza nel grafo di riduzione dalla fattibilità del portafoglio
originale a selezione fissata. Quest'ultima verifica cardinalità e possibilità
di soddisfare il budget di investimento con i limiti degli asset selezionati. Non modifica il
ranking, il dominio ridotto né il postcheck dell'allocazione finale.

Le CLI di esecuzione degli esperimenti, dopo aver configurato il logging,
registrano a livello `DEBUG` il comando del processo Python associato al `run_id`,
prima di preparare ed eseguire il run. Gli argomenti sono quotati per una shell
POSIX; wrapper esterni e variabili d'ambiente non fanno parte del comando
registrato. Le chiamate via API non registrano la riga di comando del processo.

`ReductionResult` è il risultato in memoria di un round, con identità,
configurazione risolta, esito e motivo di arresto, dati intermedi, metriche e
diagnostica. Quando `is_usable` è vero, contiene un manifest applicabile,
non una soluzione finale. Il core non pubblica artifact. Il runner riceve un
`ExperimentWorkflowResult`, che per il percorso end-to-end registra anche
esito del solve, post-check, metriche e adozione.

Per input opachi l'adapter puo` esporre `describe_input(problem)` con una
rappresentazione canonica priva di dati sensibili. Se disponibile e serializzabile,
il kernel registra `input_hash` come SHA-256 del JSON canonico redatto; altrimenti
il valore e` `None`, senza dedurre identita` dall'hash di file. La redazione puo`
rendere identici input diversi e non sostituisce l'esclusione dei dati sensibili.

L'export del modello residuo e` una scrittura esplicitamente richiesta tramite
`model_export_enabled`, disabilitata per default nell'esperimento. Un
override può fornire `model_export_path`, percorso
completo del file; un percorso mancante o gia` esistente produce failure di
configurazione. Il runner interno, quando l'export e` abilitato senza override,
risolve il percorso a `{output_root}/{run_id}/residual_model.lp`,
rispettando `output_root`. L'override indica un file `.lp` o `.mps`. Il runner
non sovrascrive file esistenti, registra percorso, formato e hash dell'export
effettivamente prodotto e pubblica il file predefinito insieme agli artifact.
Un export esterno viene preparato nella directory di destinazione e pubblicato
senza sovrascrittura; in caso di errore di pubblicazione il runner tenta di
rimuoverlo. I due percorsi non costituiscono una transazione atomica unica.

Il chiamante della libreria puo` persistere, trasmettere o scartare il risultato in memoria secondo le proprie esigenze; il kernel non fornisce un exporter pubblico. Il repository include un runner interno, non distribuito con la libreria, che esegue esperimenti e salva obbligatoriamente artifact JSON per l'analisi successiva nei notebook. Ogni artifact strutturato prodotto dal runner deve dichiarare, direttamente o nel relativo manifest, `artifact_schema_version`, `producer_version`, `run_id`, `created_at`, `config_hash` e un content hash per ciascun file pubblicato.

L'unico schema attivo del manifest degli artifact è `1.1`. I consumer
rifiutano le versioni non supportate senza lettura parziale o conversione.
Gli output storici non sono riscritti: i run in formato dismesso vanno
rigenerati per essere aperti con i consumer correnti.

Per ogni run pubblicato dal runner interno, la struttura minima e`:

```text
{output_root}/{run_id}/
  config_used.json
  experiment_metadata.json
  problem.json
  run_result.json
  run_manifest.json
  round_00_result.json              # un file per round registrato, a partire da 00
  recovery_attempts.json            # presente se ci sono tentativi di recovery
  command_line.txt                  # opzionale, se il comando di avvio e` noto
  ui_favorite.json                  # opzionale, se il comando e` rappresentabile
```

Quando la compilazione MWIS produce un job, il problema canonico è salvato
nel risultato del round, in `mis_compilation_result.compiled_job.compiled_problem`.
Il loader verifica che `round_count` coincida con il numero dei file di round
elencati nel manifest, che gli indici siano consecutivi da zero e che quelli
nei contenuti coincidano con quelli nei nomi dei file. `is_classical_only`
indica la baseline richiesta dalla configurazione, non l'assenza di round:
anche un run con riduzione richiesta può terminare prima del primo round.
`has_reduction`, se presente, deve coincidere con il fatto che il conteggio
sia positivo. Una baseline non ha file di round.

Quando disponibile, il comando di avvio viene salvato in `command_line.txt`
come testo UTF-8 con quoting per shell POSIX. Il manifest ne registra l'hash
SHA-256 dei byte. Senza un comando noto, il runner non crea il file e il
loader non lo richiede. Se il convertitore UI supporta il comando, il runner
pubblica anche `ui_favorite.json` e il manifest ne registra l'hash JSON canonico;
il loader verifica integrita` e presenza quando elencato. Il convertitore e`
parziale: un comando non rappresentabile produce un warning, non interrompe il
run e non produce il favorite. Errori di scrittura restano errori di pubblicazione.

Il `run_id` identifica univocamente la directory entro `output_root`, anche
tra esperimenti diversi; una directory gia` presente non deve essere sovrascritta.
I run associati ai notebook di esperimento usano il relativo prefisso numerico
a tre cifre seguito da `_` e da un nome distinto.

Il fixing manifest deve includere almeno:

```text
round index
item identifier
fixed variable name or names
fixed value
fixing reason
fixing origin
guarantee level
source candidate IDs
policy version
proof or user-request reference, if applicable
```

Il risultato in memoria deve preservare failure e candidate non adottate fino allo stage raggiunto; non e` ammesso eliminare risultati negativi per produrre statistiche apparentemente migliori. I formati concreti degli artifact provider-specifici devono essere registrati nel manifest; un consumer non puo` dedurli dall'estensione del file. Per ogni esecuzione MIS esportata devono essere disponibili provider e backend richiesti/effettivi, famiglia del backend, modalita` locale/remota, device se applicabile, capability risolte, rappresentazione compilata, mapping/embedding/transpilation se applicabili, parametri effettivi, stato di completion e decisione di fallback. I metadata serializzati devono essere redatti da credenziali, token, segreti e dati personali.

Riferimenti a benchmark, calibration run, validation run o policy selection eseguiti esternamente possono essere registrati nel risultato in memoria e nel `run_manifest.json` come provenance opaca. Il kernel li conserva e li collega a `config_hash` e `policy_hash`, ma non legge dataset esterni, non aggrega risultati di piu` run e non determina la policy migliore. I notebook di esperimento devono leggere gli artifact pubblicati dal filesystem e non rieseguire la pipeline.

## 18. Configurazione

`ReductionConfig` contiene solo policy, opzioni e ID del backend MWIS,
identità del run e del round, budget di riduzione e provenance.
`ExperimentConfig` configura il workflow end-to-end: aggiunge iterazione,
baseline, recovery, solver residuo, tolleranze e export. In particolare il
round non richiede una configurazione classica fittizia.

Le responsabilità di configurazione sono divise concettualmente in:

```text
problem adapter configuration
graph construction configuration
MIS/QUBO configuration
MIS backend selection and capability configuration
MIS compilation and execution configuration
provider-specific backend configuration
candidate and repair configuration
candidate-domain reduction configuration
iteration and stopping configuration
classical backend configuration
run identity and reproducibility configuration
internal experiment artifact configuration
```

Parametri della policy di un round:

```text
candidate_domain_min_items
candidate_domain_max_items
num_source_mis_candidates
```

Parametri di iterazione e recupero negli esperimenti:

```text
max_reduction_rounds
min_reduction_ratio
target_binary_variables
max_end_to_end_runtime_seconds
recovery_policy_on_domain_too_small
recovery_policy_on_infeasible
max_recovery_attempts
```

Parametri minimi MIS:

```text
lambda_edge
lambda_edge_policy
allow_noncertifying_penalty
mis_provider_id
mis_backend_id
mis_backend_family
execution_mode
device_id, if applicable
fallback_policy
unsupported_backend_parameter_policy
random_seed
repair_enabled
repair_max_iterations
minimum_candidate_jaccard_distance
exact_solver_max_variables
```

Parametri di execution comuni e parametri condizionali per famiglia di backend:

```text
execution_time_limit_seconds
compilation_policy
provider_parameters

# annealing/BQM, se supportati
num_reads
annealing_time
embedding_policy

# gate-based, se supportati
shots
algorithm
qaoa_repetitions
classical_optimizer
optimizer_max_iterations
transpiler_options
noise_model

# neutral-atom, se supportati
geometric_mapping_policy
device_constraints_policy
sequence_parameters
emulator_noise_model
```

Parametri minimi solver classico:

```text
classical_solver_id
time_limit_seconds
mip_gap_tolerance
random_seed
threads
model_export_enabled
primal_feasibility_tolerance
integrality_tolerance
objective_recomputation_absolute_tolerance
objective_recomputation_relative_tolerance
postcheck_mode
```

### 18.1 Semantica dei timeout

I parametri di timeout seguono una convenzione uniforme:

- **Valore positivo**: limite esplicito in secondi. Il backend o la fase
  corrispondente applica il limite secondo le proprie capacita`; timeout cooperativi e chiamate SDK possono superarlo e non cancellano automaticamente job remoti.
- **Valore zero (`0`)**: nessun limite. L'esecuzione prosegue fino al
  completamento naturale o all'esaurimento di risorse esterne.
- **Valori negativi, NaN, infinito, booleani**: rifiutati alla validazione
  con errore esplicito.

Parametri interessati:

- `max_reduction_runtime_seconds`: limite del singolo round nell'API di
  riduzione, inclusa la costruzione del manifest dei fissaggi. Se una proposta
  altrimenti valida raggiunge o supera la scadenza, non viene restituito un
  manifest utilizzabile: il risultato indica `REDUCTION_TIME_LIMIT_EXHAUSTED`
  e conserva la diagnostica MWIS. Il controllo non interrompe forzatamente
  l'adapter. Il workflow sperimentale passa il tempo residuo disponibile.
- `max_end_to_end_runtime_seconds`: limite globale degli esperimenti, condiviso
  da tutti i round e tentativi. Con `0` non si applica un limite end-to-end.
- `time_limit_seconds` (classical solve): limite per ogni invocazione del
  solver classico. Con `0` ogni solve prosegue fino al completamento o
  all'esaurimento del limite temporale end-to-end (se finito).
- `execution_time_limit_seconds` (MIS): limite per l'esecuzione MIS. Con `0`
  l'esecuzione prosegue senza limite di fase.
- `compilation_time_limit_seconds` (MIS): limite per la compilazione MIS.
  Con `0` la compilazione prosegue senza limite di fase.

Il timeout effettivo di ogni fase e` il minimo tra il limite di fase
configurato e il tempo residuo del budget pertinente (round per MWIS,
end-to-end per il solve residuo). Se entrambi sono `0` (illimitati),
la fase non ha limite temporale. Se il limite temporale end-to-end e` finito ma il
limite di fase e` `0`, la fase usa il tempo residuo come limite. Se il limite
di fase e` finito ma il limite temporale end-to-end e` `0`, la fase usa il limite di
fase.

Il limite temporale "esaurito" (residuo ≤ 0 con configurazione finita) e` distinto da
"illimitato" (configurazione = 0). Un limite esaurito interrompe la fase
interessata e registra il motivo applicabile; un limite illimitato non
impone un vincolo temporale aggiuntivo.

Sono supportati esclusivamente i nomi target dei campi temporali, delle API e
dei reason code. Non sono previsti alias o conversioni dei nomi precedenti.

I default sono 60 secondi sia per `max_end_to_end_runtime_seconds` sia per
`time_limit_seconds` (classical). Le CLI degli esperimenti documentano i
default nei rispettivi help.

Parametri minimi di identita` del run e riproducibilita`:

```text
run_id or run_id_generation_policy
resolved_config_hash
policy_id
policy_version
policy_source
policy_hash
policy_selection_status
external_policy_selection_reference
external_evaluation_reference
```

`artifact_schema_version`, `producer_version`, `created_at`, content hash e redazione sono responsabilita` del runner interno e del relativo formato di file, non opzioni della configurazione pubblica del kernel.

I riferimenti esterni di policy sono metadata di provenance e non abilitano comportamenti adattivi. Una run QReduce non puo` modificare la configurazione risolta ne` selezionare una policy differente in base ai propri risultati, salvo futura funzionalita` esplicita, versionata e disabilitata per default.

## 19. Stati e failure reason

La sola riduzione registra `stage` e `terminal_reason`; `is_usable` indica
una proposta utilizzabile, non un esito del solver. Il workflow sperimentale
distingue `run_status`, `stage`, `terminal_reason`, `classical_solver_status`,
`postcheck_status` e `adoption_status`. `run_status` non sostituisce il motivo
specifico di terminazione. Le fasi `restriction`, `classical` e `postcheck`
appartengono solo al workflow sperimentale.

```text
run_status:
    success
    partial_success
    failed

stage:
    validation
    graph
    mis
    candidate_domain
    restriction
    classical
    postcheck
    certification

adoption_status:
    adopted
    not_adopted
    unavailable
```

`terminal_reason` deve usare almeno i seguenti valori normalizzati:

```text
invalid_configuration
adapter_failure
graph_construction_failed
mis_backend_unavailable
mis_provider_unavailable
mis_backend_capability_mismatch
mis_problem_representation_unsupported
mis_sdk_dependency_unavailable
mis_credentials_unavailable
mis_compilation_failed
mis_embedding_failed
mis_transpilation_failed
mis_device_mapping_failed
mis_remote_submission_failed
mis_execution_failed
mis_result_normalization_failed
mis_execution_time_limit_exhausted
no_valid_mis_candidate
candidate_domain_too_small
candidate_domain_no_meaningful_reduction
protected_items_exceed_candidate_domain_cap
reduction_round_limit_reached
end_to_end_time_limit_exhausted
classical_backend_unavailable
classical_solver_failed
classical_solver_infeasible
classical_solver_time_limited
postcheck_failed
certification_failed
unsupported_problem_structure
```

Uno stato `success` richiede un risultato classico post-check feasible senza time limit e con adozione della soluzione. Uno stato `partial_success` deve descrivere precisamente quale parte del workflow ha prodotto un risultato valido e quale garanzia manca; include almeno il caso di incumbent feasible adottato dopo time limit. Uno stato `failed` richiede `adoption_status = not_adopted` o `unavailable`. Un errore di serializzazione degli artifact e` un errore globale del runner interno: il risultato in memoria resta disponibile al runner, ma nessuna directory finale incompleta viene pubblicata.

In Portfolio MV `--max-absolute-loss` richiede una certificazione con una soglia
decimale finita e strettamente positiva, nelle unità dell'obiettivo. La modalità
richiede un solo round senza tentativi di recovery. Lean verifica un testimone
razionale ammissibile con valore esatto `U` e un limite inferiore globale `L`
per il problema originale. La regola di adozione è `U - L <= soglia`, inclusa
l'uguaglianza. Da `L <= ottimo_originale <= ottimo_ridotto <= U` segue anche un
limite sulla perdita del dominio, senza un secondo target né un secondo solve.
Un bound insufficiente non dimostra che la perdita effettiva superi la soglia.
Senza soglia non è ammesso `--certification-time-limit-seconds`; la modalità
ordinaria non avvia Lean.

Il timeout del solve non impedisce di verificare un incumbent utilizzabile che
ha superato il post-check; il motivo di arresto resta registrato. Una scadenza
complessiva esaurita impedisce l'adozione; il cap opzionale della certificazione
copre generazione e verifica senza riservare tempo nel budget complessivo.
Per certificare dopo il timeout del solver deve restare tempo dopo il solve e
il post-check numerico. In caso di mancata adozione non ci sono
reinserimenti, secondo solve o ripiego euristico. L'esito usa lo stage
`certification` e `certification_failed`, con diagnostica distinta in
`metrics.certification.verification_status` e audit numerico nei risultati dei
round. `metrics.certification.adopted` è il verdetto; `upper_bound`,
`lower_bound` e `gap` sono stringhe razionali se verificate. Al massimo un
`certificate.json` è indicizzato nel manifest. Solo se adottato, il testimone
ufficiale è `metrics.certification.witness`; `classical_result` contiene la
proiezione numerica, che non eredita la garanzia esatta. Se la proiezione non
supera il proprio post-check, `classical_result` e `postcheck_result` sono nulli;
il testimone resta adottato, lo stato è `partial_success` con `postcheck_status`
pari a `unavailable` e `metrics.float_projection_failure_reasons` riporta i motivi.

## 20. Requisiti di test

### 20.1 QUBO e BQM

- Ogni nodo produce un termine lineare corretto.
- Ogni arco produce esattamente un termine quadratico corretto.
- La QUBO non contiene penalita` di cardinalita`.
- La configurazione standard rifiuta `lambda_edge <= max_i(w_i)` e registra la policy effettiva.
- Su grafi piccoli enumerabili, con `lambda_edge > max_i(w_i)`, ogni minimizzatore globale della QUBO corrisponde a un insieme indipendente di peso massimo.
- I test distinguono un optimum MWIS certificato da una `RawMISSample`: una sample restituita da un backend euristico, stocastico o deterministico con enumerazione non e` trattata automaticamente come soluzione di peso massimo.
- Una policy non certificante richiede `allow_noncertifying_penalty=true` e non dichiara la garanzia strutturale del modello standard.
- La conversione QUBO -> BQM preserva termini e domini.
- L'energia calcolata localmente coincide con il modello esportato su casi piccoli.

### 20.2 Backend MIS provider-agnostic

- Ogni adapter dichiara provider, backend, famiglia, modalita` di esecuzione, capability e rappresentazioni supportate.
- Il framework rifiuta prima della compilation un problema, una modalita` di esecuzione o un parametro incompatibile con le capability dichiarate.
- Un backend locale concreto restituisce sample binarie con ordine nodo stabile.
- Il framework accetta e normalizza piu` sample distinte sia da backend stocastici/euristici sia da backend deterministici configurati per enumerare piu` soluzioni, senza assumere che tutte siano MWIS globali.
- Il backend exact e` rifiutato sopra una soglia esplicita di variabili.
- Ogni adapter normalizza le risposte in `RawMISSample` e preserva `node_order`, `delta`, identificatore stabile e metadata redatti.
- Il framework ricalcola, quando possibile, energia canonica, peso di selezione e validita` strutturale; uno score nativo provider-specifico non viene trattato automaticamente come energia QUBO.
- Indisponibilita` di SDK, credenziali, pacchetti, device, topologia, geometria o accesso remoto produce failure esplicita.
- I metadata dichiarano provider/backend richiesti ed effettivi, device/modalita`, capability, parametri di compilation ed esecuzione e stato di completion.
- Metadata e artifact non serializzano credenziali, token o segreti.
- Uno adapter dichiarato ma non implementato o non disponibile e` rifiutato esplicitamente; non e` ammesso fallback silenzioso verso provider, device, simulatore o QPU differente.

### 20.3 Compilation per famiglie di backend

- La conversione dalla QUBO/BQM/Ising canonica al formato di un adapter annealing conserva termini, offset e convenzioni dichiarate.
- Per un adapter gate-based, la conversione QUBO/Ising -> Hamiltoniana e il decoding delle bitstring preservano la semantica e il `node_order` canonico.
- Per un adapter gate-based, `shots`, optimizer, profondita` dell'algoritmo e opzioni di transpilation sono validati e serializzati solo quando supportati.
- Per un adapter neutral-atom, il mapping del grafo o della formulazione canonica verso geometria/sequenza fisica e` auditabile; l'impossibilita` di mapping produce failure esplicita.
- Per un adapter che richiede embedding, il mapping e i failure di embedding sono serializzati e non attivano fallback impliciti.

### 20.4 Candidate e repair

- La validazione rileva correttamente archi violati.
- Il repair elimina conflitti secondo tie-breaker deterministici.
- Un repair non puo` introdurre nuovi conflitti.
- Il repair usa nell'ordine peso, grado indotto e `item_id` come tie-breaker e registra ogni rimozione.
- Trim e augment sono verificati separatamente; l'augment non puo` aggiungere un nodo in conflitto.
- La diversita` Jaccard e` simmetrica e ha diagonale zero.
- La distanza Jaccard dell'insieme vuoto con se stesso e` zero.
- Candidate duplicate sono aggregate in modo deterministico.

### 20.5 Candidate domain e fixing

- L'unione delle candidate selezionate produce il dominio atteso.
- Il candidate domain aggregato e` trattato come dominio di ricerca e non come selezione finale: la soluzione del residuo puo` attivare un sottoinsieme fattibile di `C_effective` che non coincide con alcuna candidate MIS sorgente.
- L'aggregazione di candidate MIS non induce l'assunzione che `C_effective` sia un insieme indipendente o che il grafo sostituisca i vincoli hard del problema originale.
- Il ranking di cap e` stabile.
- Il framework fallisce esplicitamente se il dominio e` sotto il minimo richiesto.
- Gli item protetti non sono scartati silenziosamente quando eccedono il cap.
- Gli item user-mandated, safe e mandatory devono appartenere al dominio del round prima del fixing.
- Tutte le decisioni fuori dominio sono fissate nel modello residuo.
- Tutte le variabili collegate rispettano il fixing tramite adapter.
- Ogni fixing ha reason, origin e guarantee level.

### 20.6 Iterazione

- La baseline non chiama MWIS. Un ampliamento nello stesso round non
  sottomette nuovi job; un nuovo round ha identità distinta. Verificare
  offline preflight, journal, recovery e assenza di doppie submission.

- I domini sono monotoni: `V_(t+1)` deve essere sottoinsieme di `V_t`; gli elementi protetti sono applicati prima del fixing e devono appartenere a `V_t`.
- Il processo si arresta su target dimension, riduzione marginale insufficiente, limite di round e limite temporale.
- Il recovery con dominio maggiore ricostruisce da `P_t`, rispetta `max_recovery_attempts` e non riattiva item fissati in round precedenti.
- Un futuro runner multi-round deve pubblicare artifact completi per ogni round, incluse failure.

### 20.7 Solver classico e post-check

- Il risultato classico espone status, objective, bound/gap quando disponibili e runtime.
- Un risultato post-check infeasible non puo` essere adottato.
- Il post-check verifica il fixing manifest e i vincoli originali delegati all'adapter.
- Il post-check applica e registra tolleranze di fattibilita`, integrality e ricomputazione dell'obiettivo.
- Un incumbent feasible dopo time limit puo` essere adottato solo con `partial_success` e post-check positivo.

### 20.8 Provenance della policy e valutazione esterna

- La configurazione risolta serializza `policy_id`, `policy_version`, `policy_hash`, `policy_source` e `policy_selection_status` quando sono forniti dal chiamante.
- Gli stessi metadata di policy sono riportati nel `run_manifest.json` e collegabili agli artifact del run.
- QReduce esegue la stessa policy risolta in modo riproducibile a parita` di input, seed, capability e backend effettivo.
- Il core conserva gli errori di riduzione. Il workflow conserva anche
  inammissibilità e post-check negativi; il runner pubblica i run falliti.
- Writer, loader, cataloghi e notebook verificano il round trip dello schema
  `1.1` e rifiutano gli schemi dismessi.
- Le metriche tecniche obbligatorie sono disponibili anche quando il chiamante non fornisce riferimento classico, objective gap o metriche di dominio.
- QReduce non espone una funzione che scelga automaticamente una policy migliore sulla base di benchmark o risultati di run precedenti.

## 21. Criteri di accettazione

QReduce soddisfa i criteri di accettazione quando:

1. Da un wheel installato senza esperimenti e senza CPLEX/SCIP, `run_reduction` esegue un round con un backend MWIS di test e un `ReductionAdapter` privo di `restrict_problem` e `validate_final_solution`, senza importare il residuo.
2. Solo gli esperimenti orchestrano nel repository il percorso completo `graph -> MWIS -> candidate domain + manifest -> restricted solve -> post-check`, con baseline separata, round e recovery. Il core non chiama il solve, la restrizione o il post-check.
3. Il kernel non dipende da SDK, provider, QPU, simulatore o formato di job specifico e la rappresentazione MWIS canonica e` serializzabile.
4. Il core risolve senza registry del chiamante i backend built-in MIS,
   tra cui `dwave_simulated_annealing` e `pasqal_local`; accetta inoltre registry MIS
   espliciti per estendere il catalogo con backend compatibili, senza rendere i
   relativi SDK una dipendenza core.
5. Il backend exact e` disponibile solo per test diagnostici piccoli.
6. La configurazione valida capability, rappresentazione, parametri e modalita` di esecuzione prima della compilation e rifiuta esplicitamente adapter o capability non disponibili.
7. Il framework normalizza i risultati del backend in sample binarie canoniche e ricalcola le metriche strutturali necessarie all'audit.
8. Il workflow sperimentale risolve senza registry del chiamante i cataloghi classici built-in
   `cplex` e `scip`; accetta inoltre un registry classico esplicito per estendere
   il catalogo con solver compatibili senza renderli un requisito della libreria.
9. La riduzione valida e restituisce un manifest serializzabile; è l'applicazione a imporre i fissaggi. Manifest incoerenti e assegnazioni cumulative contraddittorie sono rifiutati.
10. Il framework distingue origine e garanzia di fixing euristico, sicuro e imposto dall'utente.
11. La configurazione standard impone la condizione certificante `lambda_edge > max_i(w_i)` e i test piccoli ne verificano la proprieta`.
12. Un round restituisce in memoria configurazione, provenance, dati MWIS, manifest quando valido, metriche e failure fino allo stadio raggiunto. Il runner persiste gli artifact degli esperimenti. Non restano alias per la vecchia pipeline né lettori dedicati agli schemi dismessi.
13. Il framework serializza la provenance opzionale della policy fornita dal chiamante e le metriche tecniche necessarie per confronti esterni, senza implementare o imporre un workflow di calibrazione o selezione automatica della policy.
14. I test unitari e di integrazione elencati nelle sezioni rilevanti passano.
15. La documentazione dichiara chiaramente che il solve ottimo del problema residuo non implica ottimalita` del problema originale dopo fixing euristico o user-imposed.

## 22. Idee per possibili estensioni future

Le idee seguenti non sono requisiti di QReduce, non sono comprese nei criteri di
accettazione e non devono essere pianificate come milestone obbligatorie. Sono
spunti che possono essere promossi a requisiti soltanto con una decisione
esplicita, seguita dall'aggiornamento di queste specifiche e della roadmap.

Tra queste idee rientrano:

- implementazione di ulteriori adapter per D-Wave Leap Hybrid e QPU, IBM Quantum/Qiskit, AWS Braket, altri provider;
- ulteriori esperimenti di portfolio o di altri domini, oltre agli esperimenti dimostrativi gia` previsti, e selezione automatica di backend, device e simulatori compatibili per classe di istanze;
- politiche di graph construction apprese o data-driven;
- integrazione con certificate di presolve e reduced-cost fixing;
- adaptive selection del numero di round e della dimensione di `C`;
- package opzionale o applicazione esterna per benchmark, tuning e selezione di portfolio di policy MIS per classi di istanze dichiarate;
- utility opzionali per orchestrare in parallelo run QReduce richieste da un workflow esterno di valutazione delle policy;
- supporto a decomposizione per blocchi e piu` grafi nello stesso round;
- integrazione di warm start classici tra round;
- bound globali per quantificare la perdita introdotta dalla riduzione euristica;
- fallback espliciti e auditabili tra backend, se richiesti da una policy esplicita;
- rollback cross-round e riattivazione controllata di item gia` fissati.

### 22.1 Nice to have: benchmark suite pubblica esterna

Una benchmark suite pubblica deve restare un package opzionale o un'applicazione
esterna al kernel. Non deve introdurre loader, dataset, policy di grafo, soglie
di accettazione o selezione automatica della policy come dipendenze obbligatorie
di QReduce. Ogni adapter benchmark deve dichiarare la propria semantica di item,
pesi, archi, fixing, precheck di fattibilita` e post-check, senza assumere che
una struttura di vincolo generica rappresenti automaticamente un conflitto MWIS.

La suite puo` essere articolata nei livelli seguenti:

| Livello | Famiglie suggerite | Scopo | Compatibilita` e cautele |
|---|---|---|---|
| Core MWIS | Collezioni pubbliche di maximum-weight independent set o maximum-weight clique in formato DIMACS-like | Verificare grafo, QUBO/Ising, backend MIS, normalizzazione, repair e diagnostica exact su istanze piccole | Non valuta fixing, solve residuo o post-check di un problema di dominio; non e` una valutazione end-to-end della riduzione. |
| Primo end-to-end MILP | OR-Library set packing | Implementare un adapter semplice: una colonna/set e` un item binario, il profitto e` un peso naturale e la condivisione di un vincolo at-most-one definisce conflitti pairwise | Utile per validare il percorso completo, ma il problema e` vicino a MWIS e quindi non dimostra da solo il beneficio della riduzione su modelli piu` ricchi. |
| End-to-end con variabili collegate | OR-Library facility location, capacitated o uncapacitated | Ridurre le binarie di apertura e lasciare al MILP residuo assegnazioni, domanda e capacita` | Pesi e archi devono rappresentare una policy esplicita, per esempio sovrapposizione di copertura o ridondanza di facility; non possono essere dedotti automaticamente da ogni co-occorrenza nei vincoli. |
| Stress di fattibilita` | OR-Library set covering | Valutare precheck, protezioni e failure esplicite quando l'esclusione di colonne puo` impedire la copertura | L'adapter deve verificare che ogni riga rimanga copribile, oppure applicare protezioni equivalenti, prima del fixing. |
| MIQP con obiettivo quadratico | QPLIB filtrata | Verificare che la QUBO MWIS ausiliaria resti separata dall'obiettivo quadratico originale | Selezionare istanze binarie o mixed-binary con obiettivo quadratico e soli vincoli lineari; escludere vincoli quadratici finche` il contratto residuale non viene esteso. |
| MIP realistici | MIPLIB 2017 filtrata | Valutare robustezza e scalabilita` su modelli pubblici eterogenei | Richiede parser e adapter per una famiglia strutturale dichiarata, per esempio set packing, set partitioning o knapsack; non e` corretto creare archi solo perche` due variabili compaiono nello stesso vincolo. |

Una prima sequenza consigliata e`:

```text
1. benchmark MWIS DIMACS-like per il nucleo;
2. OR-Library set packing per il primo adapter end-to-end;
3. OR-Library facility location per un dominio con variabili collegate;
4. QPLIB filtrata a MIQP con vincoli lineari;
5. MIPLIB 2017 filtrata per famiglie strutturali dichiarate.
```

Il protocollo esterno deve confrontare almeno il solve completo e il solve
ridotto con la stessa istanza e lo stesso backend classico quando possibile. Per
ogni run deve registrare configurazione e policy, dimensione originale e
residua, tempo di graph construction, tempo MIS, tempo di solve classico,
tempo end-to-end, status, fattibilita` e post-check, obiettivo/bound/gap quando
disponibili e misura della perdita rispetto a un riferimento classico. Gli esiti
infeasible, failure e post-check failed devono essere conservati e inclusi nella
valutazione.
### Tracciamento di repair e completamento MWIS

Il completamento classico è disabilitato per default. Per abilitarlo occorrono
`completion_enabled=true` e una policy esplicita: `greedy_by_weight`,
`greedy_by_degree` o `greedy_weight_degree`. Policy sconosciute e combinazioni
incoerenti del flag con `disabled` sono errori di configurazione.

Il repair rimuove nodi in conflitto; il completamento aggiunge nodi compatibili.
I candidate record distinguono `raw_delta`, `repaired_delta`, `completed_delta`,
le azioni e le energie delle due trasformazioni. `repair_status` non descrive
il completamento. Quest'ultimo non è una certificazione di ottimalità MWIS.

Dopo le trasformazioni, vettori uguali costituiscono un unico candidato per
la selezione diversificata, anche con distanza minima zero. Le occorrenze
vengono sommate e `source_raw_sample_ids` conserva l'unione delle sorgenti.
I record delle sorgenti non rappresentative riportano
`duplicate_after_processing`; non occupano ulteriori slot. Le occorrenze di
un risultato trasformato non sono nuove misure del backend.
