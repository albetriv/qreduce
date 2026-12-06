# QReduce

QReduce propone come ridurre il dominio combinatorio di grandi problemi di
ottimizzazione mista.

**QReduce usa la QUBO per scegliere dove cercare, non per ridefinire cosa
rende buona una soluzione.** Il problema ausiliario di **Maximum Weight
Independent Set (MWIS)** propone quali decisioni binarie lasciare disponibili.
Le penalità della sua QUBO restano nel MWIS: non vengono sommate all'obiettivo
di dominio e non sostituiscono i vincoli del modello originale.

L'applicazione può applicare i fissaggi proposti e risolvere il residuo con lo
stesso obiettivo e nel rispetto dei vincoli originali. Cambia lo spazio di
ricerca, non il criterio con cui si valuta una soluzione. Un fissaggio
euristico può però escludere tutte le soluzioni ottime del problema originale:
un ottimo sul residuo non certifica l'ottimo globale.

## Punti di forza

- **Le euristiche non diventano obiettivi o vincoli.** Per esempio, la
  correlazione tra titoli può guidare la scelta degli asset candidati senza
  introdurre una nuova penalità nella funzione obiettivo del portafoglio.
- **Il MWIS propone, il solver decide.** Lasciare disponibile un asset non
  obbliga a includerlo: il solver può ancora decidere se selezionarlo e quanto
  investirvi, nel rispetto del modello originale.
- **La riduzione è tracciabile e confrontabile.** Il manifest elenca i
  fissaggi proposti e l'applicazione decide se adottarli. Negli esperimenti,
  il post-check verifica la soluzione rispetto ai fissaggi e ai vincoli
  originali; una baseline senza riduzione permette di confrontare la qualità
  della soluzione e le dimensioni del problema. Un residuo più piccolo non
  implica da solo un risparmio di tempo.
- **Il backend MWIS è sostituibile.** Si può usare un backend classico, un
  simulatore o una QPU, secondo le capacità disponibili, senza cambiare il
  modello di dominio né il solver del residuo.

## Core di riduzione

```text
applicazione esterna
  -> problema originale + policy esplicita
  -> adapter di riduzione + backend MWIS configurato
  -> QReduce
  -> dominio candidato + manifest dei fissaggi + diagnostica
```

**Flusso interno:**

```text
problema di dominio con variabili binarie riducibili
  -> grafo di conflitto/ridondanza
  -> MWIS canonico (QUBO e/o BQM/Ising)
  -> esecuzione del MIS solver
  -> validazione, repair e candidate domain
  -> manifest validato con i fissaggi proposti
```

**Quali problemi può ridurre QReduce?** Il core riceve un problema di dominio
tramite adapter: non legge né compila modelli di ottimizzazione. Il percorso
documentato di modellazione e solve negli esperimenti usa MILP (obiettivo
lineare) o MIQP (obiettivo quadratico), in entrambi i casi con vincoli lineari.
L'obiettivo può includere variabili binarie, intere non binarie e continue. Per
esempio, il termine `10 * δ_attiva` è lineare e può rappresentare il costo
fisso di attivazione. Per eseguire la riduzione, l'adapter individua nel modello
le variabili binarie di attivazione o selezione che ha senso poter fissare a zero.
Vincoli quadratici, conici, indicatori o non lineari richiedono una riformulazione
o un'estensione esplicita del contratto. Per i dettagli, vedi le
[specifiche](./docs/specifications.md).

**Che cosa rappresenta il grafo?** Ogni nodo rappresenta una decisione binaria
riducibile; il suo peso indica la priorità con cui lasciarla disponibile. Un arco
indica che due decisioni non vanno mantenute insieme nella stessa candidata
MWIS. Può riflettere un'incompatibilità del modello oppure una regola euristica,
come la ridondanza tra due titoli molto correlati. L'arco non aggiunge un vincolo
al modello originale: se si combinano più candidate, i due nodi possono restare
entrambi disponibili nel residuo.

**Che cosa significa fissare una decisione?** Il *fixing* impone un valore prima
che il solver risolva il residuo. Il bit «tieni/escludi» del MWIS non è il valore
della binaria nel modello: se la decisione resta nel dominio candidato finale,
il solver può ancora scegliere 0 oppure 1; se resta fuori, la binaria viene
fissata a zero. La riduzione può agire anche indirettamente su altre variabili:
se una quantità intera non negativa può essere positiva solo quando la binaria
«produrre» vale 1, fissare quella binaria a zero impone di non produrre.
Lasciarla disponibile consente al solver di decidere se produrre e quanto.

L'entry point `qreduce.reduction.run_reduction` esegue un round con un
`ReductionAdapter` e una `ReductionConfig`. Non richiede un solver del
residuo. L'esempio assume che le funzioni applicative e la configurazione
del backend MWIS siano già definite:

```python
from qreduce.reduction import run_reduction

proposta = run_reduction(problema, adapter, config)
if proposta.is_usable and proposta.fixing_manifest is not None:
    residuo = applica_fissaggi(problema, proposta.fixing_manifest)
    soluzione = risolvi(residuo)
    if soluzione is not None and verifica(problema, soluzione, proposta.fixing_manifest):
        valuta_adozione(soluzione)
```

Una proposta utilizzabile non implica che il residuo sia ammissibile o che
l'ottimo originale sia preservato. Il backend MWIS può essere classico, un
simulatore o una QPU, secondo le capability del backend. Il backend restituisce
tutte le bitstring logiche distinte osservate nel campionamento finale, con le
occorrenze. Il core elabora tutte le bitstring distinte ricevute. La policy di
riduzione decide poi quante candidate usare per costruire il dominio residuo.

Per orientarsi tra mapping, campionamento e hardware, vedi le guide visuali
[D-Wave](docs/dwave-guida-visuale.md) e [Pasqal](docs/pasqal-guida-visuale.md).

### IBM Aer e IBM Runtime su QPU

Il solver MIS `ibm_local_simulator` campiona localmente la QUBO MWIS con
Qiskit Aer e Qiskit Optimization, senza credenziali o rete. QAOA ottimizza
i parametri con COBYLA (default due livelli e 100 valutazioni massime), poi
campiona il circuito finale. È un'euristica: non garantisce campioni ottimi né
un vantaggio quantistico. Accetta da 1 a 20 variabili; le valutazioni ripetute
e gli shot possono rendere la simulazione onerosa.
Non supporta limiti di tempo di compilazione o esecuzione, cancellazione o
esecuzione asincrona.

Portfolio MV espone anche `ibm_cloud_qpu`: richiede il gruppo `experiments`,
riduzione attiva e un dispositivo IBM Runtime esplicito. Il job esegue lavoro
remoto reale: verifica disponibilità, quota e costi del tuo piano. La scadenza
locale non annulla il job; i comandi e le modalità di recupero sono descritti
qui sotto.
Il percorso QPU usa ora QAOA variazionale con COBYLA, al posto dei parametri
fissi: `--ibm-qaoa-reps` ha default `2`; `--ibm-qaoa-maxiter` richiede un
intero positivo esplicito (nessun default QPU). Gli shot configurati sono usati
per ogni valutazione e per un campionamento finale separato al miglior punto
effettivamente valutato. Per round il limite superiore è:

```text
jobs <= maxiter + 1
total_shots <= shots * (maxiter + 1)
```

Ogni livello parte da gamma `0.8` e beta `0.4`: inizializzazione e scala del
circuito non sono dichiarate equivalenti ad Aer. Il journal riserva il round
una sola volta e distingue le identità `<round>/qaoa/eval:N` e
`<round>/qaoa/final`; impedisce il riavvio automatico o tramite nuova esecuzione
di COBYLA per lo stesso run/round. `recover-ibm --evaluation-index N` recupera
una valutazione; `--final` è il default per i round variazionali. Si possono
recuperare anche i job a parametri fissi già inviati: il recupero del backend
non invia nuovi job e non riavvia il workflow sperimentale.

La fase 1 a parametri fissi è già riuscita su hardware reale: run
`ptf_12_reduce_ibm_qpu`, job `dc6s39uq4uuc73ac3cj0`, dispositivo `ibm_marrakesh`,
1000 shot. I problemi Aer e QPU sono identici; gli obiettivi finali del
portafoglio sono rispettivamente `-0.12650455010750242` e
`-0.11897876290435219`. Il nuovo ciclo variazionale è implementato e validato
offline con test mirati IBM e documentazione; non è ancora stato eseguito su
hardware e richiede limiti espliciti per job, shot e tempo prima della prova. Questo non implica
che l'intera suite sia verde: ulteriori test sono in corso e cinque failure
di baseline sono confermate anche su HEAD.

Per IBM Runtime, come per Pasqal, se presente viene usata la CA locale
`~/.cato/cato-ca.pem` insieme alle CA pubbliche, mantenendo attiva la verifica
TLS. Le impostazioni esplicite `REQUESTS_CA_BUNDLE` e `CURL_CA_BUNDLE` hanno
precedenza; in assenza della CA locale resta il comportamento standard. Una CA
locale non valida causa un errore. Il bundle è temporaneo e la configurazione
dell'ambiente viene ripristinata al termine dell'operazione cloud.

Il resolver del backend cloud IBM usa credenziali
esplicite, oppure le variabili `IBM_QUANTUM_TOKEN` e `IBM_QUANTUM_INSTANCE`,
oppure il profilo INI `default` nel file privato `~/.ibm/credentials`:

```ini
[default]
token =
instance =
```

Inserire entrambi i valori nel file, in chiaro, e proteggerlo con permessi
`600`; non condividerlo né inserirlo nel repository. Se anche una sola delle
due variabili d'ambiente è definita, entrambe devono essere valorizzate: non
vengono combinate con il file. I profili nominati sono supportati dal resolver
Python, non ancora da CLI o UI. Questo formato è di QReduce, non è dichiarato
compatibile con i file account dell'SDK IBM. Aer non usa queste credenziali.

Installare le dipendenze del gruppo con `poetry install --with experiments`.
Per opzioni e limiti dei tre esperimenti disponibili, vedere la
[documentazione esperimenti](docs/experiments/README.md#prove-cli-locali).

### Amazon Braket Hybrid Jobs per Portfolio MV

Il gruppo `experiments` include l'SDK necessario per `aws_braket_hybrid`.
Il comando `portfolio_mv braket` usa il problema, le policy di riduzione e il
solver classico configurati. Ogni round che arriva alla fase MWIS può inviare
un Hybrid Job QAOA. Nella UIX, **AWS Braket Hybrid** genera il preflight e,
dopo conferma esplicita del budget, il comando di invio. Recupero e cancellazione
sono operazioni distinte; il timeout locale non cancella il job.
Vedere la [guida operativa Portfolio MV](docs/aws_braket_portfolio_mv.md).
Il [benchmark storico PTF12](docs/aws_braket_ptf12.md) resta separato, con
notebook offline e comandi espliciti `braket ptf12`.

### Pasqal: stato attuale

I backend `pasqal_local` e `pasqal_cloud_emulator` implementano la
compilazione pesata DMM della QUBO canonica e la verifica della fedeltà dei
minimi fisici prima del campionamento. La verifica è limitata alle istanze
enumerabili e non garantisce campioni ottimi. Non è previsto un fallback non
pesato; il percorso hardware Pasqal è stato rimosso. Il cloud usa solo `EMU_FREE`.

Le prove di migrazione su due istanze non costituiscono una prova remota
end-to-end del backend QReduce. Per dettagli
si veda la [guida Pasqal](docs/pasqal-guida-visuale.md).

Negli esperimenti, `max_reduction_rounds` determina la modalità di esecuzione:
- `0`: classical-only baseline, senza riduzione;
- `1`: single-pass, un solo round di riduzione;
- `>1`: multi-round, arresto al primo successo o successo parziale.

## Garanzie e limiti

- MWIS propone una riduzione del dominio; non e` la soluzione finale del
  problema originale.
- Un fixing derivato euristicamente non certifica l'ottimalita` globale.
- Ogni soluzione residua deve superare un post-check rispetto ai fixing e ai
  vincoli del problema originale.
- Configuration, risultati intermedi, failure e provenance del backend sono
  disponibili nel risultato in memoria.
- Il kernel e` indipendente da QPU, simulatore e SDK specifici.
- Non e` previsto fallback silenzioso: un backend non disponibile produce un
  failure esplicito.

## Sviluppo

Il progetto usa [Poetry](https://python-poetry.org/) e adotta un layout `src/`.
La compatibilita` tecnica supportata e` Python `>=3.12,<3.13`; il valore in
`pyproject.toml` e` la fonte autorevole.

```bash
poetry lock
poetry install
poetry run pytest
poetry run ruff check .
```

I dependency groups `experiments` e `notebooks` sono definiti nel
`pyproject.toml` e vengono installati per default. Per escluderli:

```bash
poetry install --without experiments,notebooks
```

## Workflow end-to-end degli esperimenti

Portfolio MV, Portfolio SR e Facility Location formulano il problema,
applicano i fissaggi, scelgono il solver del residuo (CPLEX o SCIP, dove
previsto) e verificano la soluzione contro i vincoli originali e i fissaggi.
Negli esperimenti le QPU sono backend per il **MWIS**, non per il residuo.
L'orchestratore sperimentale gestisce round e recovery; la baseline non
chiama il core né richiede un backend MWIS. I dettagli sul residuo sono nella
[guida agli esperimenti](docs/experiments/README.md).

Per [Facility Location](docs/experiments/facility-location.md), la baseline è
predefinita e la riduzione usa esclusivamente D-Wave Local Simulated Annealing.
Per usare il configuratore HTML da filesystem, eseguire dalla root del
repository:

```bash
poetry run python -m qreduce.experiments.facility_location.catalog instances
poetry run python -m qreduce.experiments.facility_location.catalog runs
```

Il primo comando abilita la selezione delle istanze numeriche locali ed è
riportato nell'icona **ⓘ** accanto a **Percorso istanza**. Il secondo aggiorna
la scheda **Confronto** dagli artifact, senza avviare solver.

Gli esperimenti sono organizzati per famiglia di problemi:

```text
src/qreduce/experiments/<famiglia>/
notebooks/experiments/<famiglia>/
outputs/<famiglia>/<run_id>/
```

Runner e loader degli artifact sono condivisi; adapter e parametri appartengono
alle singole famiglie. I notebook caricano artifact gia` prodotti tramite
`load_experiment_run` e non eseguono direttamente il workflow sperimentale.

Un run con esito `failed` viene comunque salvato come risultato analizzabile.
I run avviati dalla CLI salvano il comando di avvio, quando disponibile, in
`command_line.txt` nella directory del run. Se il convertitore supporta il
comando, il runner pubblica anche `ui_favorite.json`, importabile nel
configuratore HTML e verificato tramite manifest. Il convertitore e` parziale:
per comandi non rappresentabili viene emesso un warning e il run viene comunque
pubblicato senza il JSON. I run senza comando non generano il favorite.
Modelli, parametri CLI e directory degli artifact sono descritti nelle guide
delle famiglie in [`docs/experiments/`](./docs/experiments/).

## Configuratori HTML

La directory [`uix/`](./uix/) contiene configuratori HTML per generare comandi
CLI. Le pagine sono statiche, apribili direttamente da filesystem senza server.
La home [`uix/index.html`](./uix/index.html) presenta i fondamenti di QReduce,
un confronto grafico tra MIS e MWIS e lo schema operativo. Le slide si sfogliano
con **Precedente** e **Successiva**. La scheda
[Configuratore](./uix/index.html#configuratore) elenca i configuratori disponibili.

I configuratori offrono informazioni sui parametri e
comandi preferiti salvati nel browser, con import/export JSON. Non verificano
la disponibilita` di SDK o licenze. Dettagli sui preferiti nella
[guida agli esperimenti](docs/experiments/README.md#comandi-preferiti).

In **Portfolio SR** e **Portfolio MV**, con riduzione attiva e simulated annealing
D-Wave su Pegasus o Zephyr, **Forza delle catene** usa **Auto bilanciato** per
default. Selezionare **Manuale** per emettere `--mis-chain-strength`. La scheda
**Confronto** mostra il valore effettivo e la politica registrati negli artefatti.

Nel configuratore **Portfolio Mean–Variance**, la scheda **05 · Confronto**
mostra indicatori e dettagli di una baseline e di un altro run, senza rilanciare
i solver. Le differenze descrivono i run osservati e non provano causalita`.

Per creare il catalogo locale o aggiornarlo dopo aver aggiunto, rimosso o
rigenerato dei run, eseguire dalla root del repository con l'ambiente del progetto
attivo, poi premere **↻** nella scheda **Confronto** per ricaricarlo:

```bash
python -m qreduce.experiments.portfolio_mv.run_catalog
```

Il comando legge gli output già pubblicati in `outputs/portfolio_mv` e genera
`outputs/portfolio_mv/run_catalog.js`, uno snapshot locale non tracciato da Git.

## Notebook di visualizzazione

I notebook in `notebooks/experiments/` visualizzano gli artifact degli
esperimenti utilizzando la logica dei moduli Python del progetto.

```bash
poetry install --with notebooks
```

Il [notebook Portfolio MV PTF12 classico](./notebooks/experiments/portfolio_mv/ptf_12_classic.ipynb)
legge il run locale `outputs/portfolio_mv/ptf_12_classic`: descrive gli input
sintetici, visualizza le serie e le distribuzioni dei rendimenti ricostruiti
dalla politica salvata e mostra la soluzione classica senza rieseguire solver.

Per il [notebook MV da 250 asset](./notebooks/experiments/portfolio_mv/ptf_250_stability.ipynb), la guida allo
[sweep di stabilità](./docs/experiments/portfolio-stability.md#notebook-mv-da-250-asset)
descrive come produrre e visualizzare gli artefatti per quattro assi di
taratura a problema fisso e per la verifica separata sui seed, con una
baseline abbinata a ogni istanza.

L'[analisi della soglia di correlazione per MV e SR](./docs/experiments/portfolio-stability.md)
documenta gli sweep sui casi selezionati. Il [notebook MV da 500 asset](./notebooks/experiments/portfolio_mv/ptf_500_stability.ipynb)
mostra anche lo sweep del tetto del residuo e l'appendice sui seed, senza
rieseguire solver dal notebook.

## Documentazione

Le fonti autorevoli sono:

- [`docs/specifications.md`](./docs/specifications.md): feature previste,
  requisiti e garanzie;
- [`docs/implementation/00-implementation-overview.md`](./docs/implementation/00-implementation-overview.md):
  sintesi dello stato di implementazione;
- [`docs/experiments/`](./docs/experiments/): guide operative degli esperimenti
  per famiglia;
- docstring nei moduli `src/qreduce/`: contratti operativi delle API.

Questo README riassume le capacita` utilizzabili e le istruzioni operative del
repository; non sostituisce le specifiche ne` la documentazione tecnica.
