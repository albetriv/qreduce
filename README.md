# QReduce

QReduce propone come ridurre il dominio combinatorio di grandi problemi di
ottimizzazione mista.

Per farlo, QReduce formula un problema ausiliario di **Maximum Weight
Independent Set (MWIS)** e lo traduce in una **QUBO** (*Quadratic Unconstrained
Binary Optimization*). Il backend configurato elabora il problema nel formato
che supporta: può usare la QUBO direttamente, richiedere una conversione
(ad esempio in Ising) oppure lavorare sul grafo MWIS. A seconda del backend,
l'elaborazione avviene su una QPU, su un simulatore locale o remoto, oppure
con un solver classico. Dai risultati QReduce ricava una proposta su quali
decisioni binarie lasciare disponibili.

**QReduce usa il MWIS per scegliere dove cercare, non per ridefinire cosa
rende buona una soluzione.** La QUBO codifica il MWIS, non il problema
originale: le sue penalità non vengono sommate all'obiettivo originale e non
sostituiscono i suoi vincoli.

Il core si ferma alla proposta di fissaggi. L'applicazione può applicarli e
risolvere il residuo con un metodo scelto indipendentemente dal backend MWIS.
QReduce non fornisce né impone un solver per questa fase. Nel residuo restano
validi lo stesso obiettivo e gli stessi vincoli: cambia lo spazio di ricerca,
non il criterio con cui si valuta una soluzione. I fissaggi euristici possono
però escludere tutte le soluzioni ottime originali: un ottimo sul residuo non
certifica l'ottimo globale.

## Punti di forza

- **Il MWIS propone dove cercare, non la soluzione finale.** Se la riduzione
  usa una QPU, questa elabora solo il MWIS ausiliario, senza dover codificare
  l'intero problema originale in QUBO/Ising. Le decisioni mantenute restano
  disponibili, non obbligatorie; l'applicazione sceglie come risolvere il
  residuo.
- **Obiettivo e vincoli originali restano invariati.** La riduzione non
  richiede di trasformare i vincoli originali in penalità né di calibrarle
  rispetto all'obiettivo. Per esempio, la correlazione tra titoli può guidare
  la scelta degli asset candidati senza diventare una nuova penalità
  nell'obiettivo del portafoglio.
- **La riduzione è tracciabile e confrontabile.** Il manifest elenca i
  fissaggi proposti e l'applicazione decide se adottarli. Negli esperimenti,
  il post-check verifica la soluzione rispetto ai fissaggi e ai vincoli
  originali; una baseline senza riduzione permette di confrontare la qualità
  della soluzione e le dimensioni del problema.
- **Il backend MWIS è sostituibile.** Si può usare un backend classico, un
  simulatore o una QPU, secondo le capacità disponibili, senza cambiare il
  modello di dominio né il metodo scelto dall'applicazione per il residuo.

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
  -> formulazione del MWIS e traduzione in QUBO canonica
  -> preparazione del formato richiesto dal backend
  -> esecuzione del backend MWIS (QPU, simulatore locale/remoto o solver classico)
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

Una proposta utilizzabile non implica che il residuo sia ammissibile o che
l'ottimo originale sia preservato. Il backend MWIS può essere classico, un
simulatore o una QPU, secondo le capability del backend. Il backend restituisce
tutte le bitstring logiche distinte osservate nel campionamento finale, con le
occorrenze. Il core elabora tutte le bitstring distinte ricevute. La policy di
riduzione decide poi quante candidate usare per costruire il dominio residuo.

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
applicano i fissaggi, risolvono il residuo con un solver classico (CPLEX o
SCIP, secondo l'esperimento e la configurazione) e verificano la soluzione
contro i vincoli originali e i fissaggi. Nei workflow inclusi, le QPU sono
backend per il **MWIS**, non per il residuo. Questa è una scelta degli
esperimenti, non un requisito del core.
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
un confronto grafico tra MIS e MWIS e lo schema operativo. La slide finale
affianca i percorsi con e senza riduzione e presenta i tre esperimenti disponibili.
Le slide si sfogliano con **Precedente** e **Successiva**. La scheda
[Configuratore](./uix/index.html#configuratore) elenca i configuratori disponibili.

I configuratori offrono informazioni sui parametri e
comandi preferiti salvati nel browser, con import/export JSON. Non verificano
la disponibilita` di SDK o licenze. Dettagli sui preferiti nella
[guida agli esperimenti](docs/experiments/README.md#comandi-preferiti).

Nei configuratori **Portfolio MV**, **Portfolio SR** e **Facility Location**,
lo sfondo degli input e delle tendine distingue i parametri del **Core QReduce**
(blu-verdino) da quelli dell'**Esperimento** (blu). Il colore non indica lo
stato del campo; etichette, checkbox e controlli di confronto restano neutri.

In **Portfolio SR** e **Portfolio MV**, con riduzione attiva e simulated annealing
D-Wave su Pegasus o Zephyr, **Forza delle catene** usa **Auto bilanciato** per
default. Selezionare **Manuale** per emettere `--mis-chain-strength`. La scheda
**Confronto** mostra il valore effettivo e la politica registrati negli artefatti.

Nel configuratore **Portfolio Mean–Variance**, la scheda **05 · Confronto**
mostra indicatori e dettagli di una baseline e di un altro run, senza rilanciare
i solver. Le differenze descrivono i run osservati e non provano causalita`.
In **Dettagli tecnici**, la tabella della cardinalità riporta anche i limiti
di investimento minimo e massimo per asset selezionato.

In **Portfolio MV**, **Portfolio SR** e **Facility Location**, la sezione **Struttura del grafo MWIS**
mostra per ogni round nodi, archi, densità percentuale, grado medio (inclusi i
nodi isolati) e grado massimo, calcolati dal grafo registrato negli artefatti.
Le metriche riguardano il grafo della riduzione, non il modello risolto a
valle. La baseline senza riduzione mostra **Non applicabile**; un round senza grafo
registrato mostra **Non disponibile**. Non occorre rieseguire i round che hanno
già un grafo registrato.

Nei tre report, la scheda **Confronto con la baseline** mostra tre termometri:
qualità della soluzione verificata, riduzione delle variabili logiche libere
(binarie, intere e continue) e tempo del solve finale degli esperimenti. Il
timer di SCIP e CPLEX include preparazione e costruzione del modello, non
solo la chiamata nativa; la vista mostra tempi e percentuali con al massimo un decimale.
Le barre indicano gli esiti migliori in verde a destra e quelli peggiori in
arancione a sinistra, con zero al centro e fondoscala ±100%. Il tooltip
mostra il valore sulla scala della singola barra, non un punteggio complessivo.
L'end-to-end rimane nei dettagli e non entra nella conclusione. Con solver
classici diversi o un timeout, la scheda mostra «Tempi non confrontabili» e
omette il confronto temporale. Quando il solver coincide, la scheda ne mostra
il nome una sola volta. Limiti o impostazioni differenti, senza timeout, non
impediscono di riassumere le durate osservate. I calcoli usano la precisione
originale.

Per creare il catalogo locale o aggiornarlo dopo aver aggiunto, rimosso o
rigenerato dei run, eseguire dalla root del repository con l'ambiente del progetto
attivo, poi premere **↻** nella scheda **Confronto** per ricaricarlo:

```bash
python -m qreduce.experiments.portfolio_mv.run_catalog
```

Il comando legge gli output già pubblicati in `outputs/portfolio_mv` e genera
`outputs/portfolio_mv/run_catalog.js`, uno snapshot locale non tracciato da Git.
Per MV, SR e Facility Location, il catalogo dei run include solo cartelle
valide direttamente sotto la root dell'esperimento. Non entra nei contenitori:
ad esempio `outputs/portfolio_mv/stability/` conserva i punti degli studi
senza mostrarli nel confronto. Rigenerare il catalogo dopo aver spostato dei run;
non occorre rieseguire i solver.

### Portfolio MV: esempio con rendimenti giornalieri

Portfolio MV usa un unico generatore sintetico giornaliero: ogni riga è una
seduta simulata e le statistiche non sono annualizzate. Esempio senza riduzione:

```bash
poetry run python -m qreduce.experiments.portfolio_mv \
  --run-id ptf_30_daily_classic --max-reduction-rounds 0
```

Vedi [Origine dei dati](./docs/experiments/portfolio-mv.md#origine-dei-dati)
per il modello sintetico, le statistiche ricalcolate e gli esempi di rischio.

## Notebook di visualizzazione

I notebook in `notebooks/experiments/` visualizzano gli artifact degli
esperimenti utilizzando la logica dei moduli Python del progetto.

```bash
poetry install --with notebooks
```

I notebook dei rendimenti sintetici MV a [250 asset](./notebooks/experiments/portfolio_mv/ptf_250_data.ipynb)
e a [500 asset](./notebooks/experiments/portfolio_mv/ptf_500_data.ipynb)
rigenerano e visualizzano i dati di `ptf_250_daily_classic` e `ptf_500_daily_classic`
usando la politica salvata negli artefatti, senza rieseguire il solver.
Gli output MV precedenti restano consultabili come risultati salvati, ma non
sono input dei nuovi studi di stabilità.
Gli sweep giornalieri a soglia alta restano un controllo senza conflitti.
I preset di studio del grafo usano ID distinti e soglie da `0.61` a `0.69`,
con centro a `0.65` per entrambe le taglie.

I notebook dei rendimenti storici SR a [250 titoli](./notebooks/experiments/portfolio_sr/ptf_250_data.ipynb)
e a [473 titoli](./notebooks/experiments/portfolio_sr/ptf_473_data.ipynb)
ricalcolano i rendimenti di `ptf_250_classic` e `ptf_473_classic` dal CSV
locale S&P 500 e verificano le statistiche annualizzate con quelle dei rispettivi run.

Per il [notebook MV da 250 asset](./notebooks/experiments/portfolio_mv/ptf_250_stability.ipynb), la guida allo
[sweep di stabilità](./docs/experiments/portfolio-stability.md#notebook-mv-da-250-asset)
descrive come produrre e visualizzare gli artefatti per quattro assi di
taratura a problema fisso e per la verifica separata sui seed, con una
baseline abbinata a ogni istanza. I nuovi run, riferimenti inclusi, sono
pubblicati in `outputs/portfolio_mv/stability/`.

L'[analisi della soglia di correlazione per MV e SR](./docs/experiments/portfolio-stability.md)
documenta gli sweep sui casi selezionati. Il [notebook MV da 500 asset](./notebooks/experiments/portfolio_mv/ptf_500_stability.ipynb)
mostra anche lo sweep del tetto del residuo e l'appendice sui seed, senza
rieseguire solver dal notebook.

## Documentazione

Le fonti autorevoli sono:

- [`docs/specifications.md`](./docs/specifications.md): feature previste,
  requisiti e garanzie;
- [`docs/experiments/`](./docs/experiments/): guide operative degli esperimenti
  per famiglia;
- docstring nei moduli `src/qreduce/`: contratti operativi delle API.

Questo README riassume le capacita` utilizzabili e le istruzioni operative del
repository; non sostituisce le specifiche ne` la documentazione tecnica.
