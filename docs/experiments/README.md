# Esperimenti interni

Gli esperimenti interni implementano il workflow end-to-end di QReduce per
famiglie specifiche. Ogni famiglia possiede la formulazione, l'adapter,
le policy di grafo e il post-check. L'orchestratore sperimentale gestisce
baseline, round, recovery e scelta del backend residuo in base alla
configurazione; il runner pubblica i risultati.

## 1. Organizzazione per famiglia

Ogni famiglia di problemi occupa una struttura dedicata:

```text
src/qreduce/experiments/<famiglia>/    # adapter, policy, parser, analisi
notebooks/experiments/<famiglia>/      # notebook di visualizzazione
outputs/<famiglia>/<run_id>/           # artifact serializzati
```

Le famiglie sono indipendenti. Il `ReductionAdapter` fornisce al core grafo,
protezioni, controlli preliminari e manifest. L'adapter applicativo costruisce
il residuo dal manifest e verifica la soluzione sul problema originale; una
classe concreta può implementare entrambi i ruoli.
Parser e loader sono separati dagli adapter; non si deduce un adapter
universale da modelli MIP generici. Gli esperimenti restano nel repository e
sono esclusi dal wheel. I benchmark del solo core MWIS sono distinti dagli
esperimenti end-to-end.

## 2. Solve del residuo e verifica

La baseline risolve il modello completo senza chiamare `run_reduction` e
senza backend MWIS. Nei run ridotti, ogni round produce un dominio candidato
e un manifest. Gli esperimenti applicano i fissaggi e passano al solver
classico il residuo, mantenendo obiettivo e vincoli originali. CPLEX e SCIP
compattano il modello sostituendo esattamente i fissaggi espliciti prima della
traduzione nativa. L'export contiene il modello nativo compatto; il risultato
conserva dimensioni e mappa di ricostruzione. I valori eliminati sono
ricostruiti prima del post-check contro vincoli originali e fissaggi cumulativi.
Un ottimo sul residuo non certifica l'ottimo originale. Le QPU sono usate per
il MWIS, non per il solve residuo.

Se configurato, il recovery amplia nello stesso round un dominio troppo
piccolo o un residuo dichiarato inammissibile, usando il ranking esistente
senza nuovo campionamento MWIS. Timeout ed errori del solver non dimostrano
inammissibilità. Il budget end-to-end è condiviso da tutti i round e tentativi.

<a name="prove-cli-locali"></a>

## 3. Prove CLI locali

Installare il gruppo Poetry `experiments` per eseguire le pipeline. I quattro
comandi pubblici, uno per famiglia, sono:

```bash
poetry install --with experiments

poetry run python -m qreduce.experiments.portfolio_mv --help
poetry run python -m qreduce.experiments.portfolio_sr --help
poetry run python -m qreduce.experiments.facility_location --help
poetry run python -m qreduce.experiments.internal_audit --help
```

La CLI accetta solo opzioni nominate: `--action run` (predefinita) esegue il
workflow e pubblica il risultato; per Facility Location e Internal Audit il
file numerico si indica con `--instance`. La baseline è predefinita per tutte le famiglie e usa
`--max-reduction-rounds 0` senza opzioni MIS. Per la riduzione occorre specificare
un numero positivo di round e `--mis-solver-id`; l'unica scelta fuori da Portfolio MV è
`dwave_simulated_annealing`.

| Azione | Famiglie | Opzioni di catalogazione |
|---|---|---|
| `catalog-runs` | Tutte | `--output-root` per leggere una radice diversa; `--catalog` per cambiare il file di destinazione. |
| `catalog-instances` | Facility Location, Internal Audit | `--repository-root` per leggere le istanze da un'altra copia del repository; `--catalog` per cambiare il file di destinazione. |

Le azioni di catalogazione leggono dati esistenti, senza inizializzare solver.
Per il confronto, eseguire due run con ID distinti e usare `catalog-runs`:
non esiste un comando applicativo di benchmark. Solo Portfolio MV espone
azioni remote; vedi la [guida MV](portfolio-mv.md#azioni-remote).
Per l'aiuto contestuale, aggiungere `--help` dopo i selettori dell'azione e
del solver MIS o provider, se applicabili.

## 4. Infrastruttura condivisa

Runner, lettura degli artifact e loader sono condivisi tra tutte le famiglie:

- `qreduce.experiments.runner`: invoca il workflow e pubblica gli artifact;
- `qreduce.experiments.workflow`: coordina riduzione, solve e post-check;
- `qreduce.experiments.artifacts`: legge e valida run esistenti;
- `qreduce.experiments.load_experiment_run`: entry point per i notebook.

La pubblicazione è atomica: una directory viene creata solo al completamento.
Un run con esito `failed` (failure normalizzata del workflow) è comunque
pubblicato come risultato analizzabile.

**Errori non pubblicati:**
- Errori di preparazione (parsing, configurazione) prima dell'invocazione del
  runner non producono artifact.
- Errori di serializzazione o pubblicazione causano l'eccezione e nessuna
  directory finale; il cleanup rimuove i file temporanei.

## 5. Convenzioni degli artifact

Ogni run produce una directory `{output_root}/{run_id}/` contenente:

| File                      | Contenuto                                    | Presenza      |
|---------------------------|----------------------------------------------|---------------|
| `run_result.json`         | Risultato completo del workflow              | sempre        |
| `config_used.json`        | Configurazione effettiva                     | sempre        |
| `problem.json`            | Problema serializzato                        | sempre        |
| `experiment_metadata.json`| Metadati del run (timestamp, family, etc.)   | sempre        |
| `run_manifest.json`       | Indice degli artifact con hash               | sempre        |
| `command_line.txt`        | Comando di avvio del run                     | se disponibile |
| `ui_favorite.json`        | Preferito importabile nel configuratore UI  | se supportato |
| `round_NN_result.json`    | Risultato di ogni round di riduzione         | se riduzione  |
| `recovery_attempts.json`  | Tentativi di recovery eseguiti               | se recovery   |
| `residual_model.lp`       | Export del modello residuo (interno)         | se prodotto   |

Il comando è salvato come testo UTF-8 e quando e` rappresentabile dal convertitore, viene salvato anche
`ui_favorite.json`, verificato tramite manifest e importabile con il pulsante
«Importa JSON» del configuratore corrispondente.

**Model export:**
- **Interno** (default quando `--model-export` senza `--model-export-path`):
  il file viene scritto nella run directory. Compare in tabella solo se il
  backend ha effettivamente prodotto il file.
- **Esterno** (`--model-export-path` con path fuori dalla run directory):
  il runner usa uno staging temporaneo, poi sposta il file al path finale
  *prima* di pubblicare la directory del run. Se la pubblicazione successiva
  fallisce, il file esterno può rimanere presente senza una directory finale.

Il runner verifica l'avvenuta scrittura: `residual_model.lp` compare solo
se il backend ha prodotto il file, non semplicemente perché l'export era
richiesto.

**Default di output_root:**
- API runner (`run_experiment`): `outputs`
- CLI delle famiglie (convenzione): `outputs/<famiglia>` (es. `outputs/portfolio_mv`)

L'opzione `--output-root` sostituisce questo default: il runner usa
`{output_root}/{run_id}/` senza aggiungere automaticamente la famiglia.

Il `run_id` deve essere unico nella root di output; directory esistenti non
vengono sovrascritte.

## 6. Famiglie disponibili

| Famiglia            | Stato         | Guida                                    |
|---------------------|---------------|------------------------------------------|
| portfolio_mv        | completo      | [portfolio-mv.md](./portfolio-mv.md)     |
| portfolio_sr        | completo      | [portfolio-sr.md](./portfolio-sr.md)     |
| facility_location   | sperimentale  | [facility-location.md](./facility-location.md) |

Le guide delle famiglie disponibili descrivono i modelli, i parametri CLI e le
directory degli artifact; il comando `--help` mostra le opzioni disponibili.

## 7. Anteprime sperimentali non eseguibili

Queste guide descrivono proposte di esperimenti, senza configuratore né CLI:

- [Asset Liability Management (ALM)](./asset-liability-management.md)
- [Riassicurazione passiva](./riassicurazione-passiva.md)
- [Cessione di crediti deteriorati](./cessione-crediti-deteriorati.md)
- [Pianificazione degli audit interni](./pianificazione-audit-interni.md)

## 8. Configuratori HTML

La directory [`uix/`](../../uix/) contiene configuratori HTML per generare
comandi CLI interattivamente. Le pagine sono statiche, apribili direttamente
da filesystem senza server.

| Configuratore                           | Famiglia          |
|-----------------------------------------|-------------------|
| [experiment_portfolio_mv.html](../../uix/experiment_portfolio_mv.html) | portfolio_mv |
| [experiment_portfolio_sr.html](../../uix/experiment_portfolio_sr.html) | portfolio_sr |
| [experiment_facility_location.html](../../uix/experiment_facility_location.html) | facility_location |


La home [`uix/index.html`](../../uix/index.html) presenta i
fondamenti di QReduce, il confronto grafico tra MIS e MWIS e lo schema operativo.
La presentazione si apre con un indice che permette di saltare alla slide desiderata.
La scheda [Configuratore](../../uix/index.html#configuratore) raccoglie
i configuratori disponibili e le anteprime con la rispettiva documentazione.

I configuratori:
- generano comandi CLI con sintassi Bash/Zsh (formto inline o multilinea);
- includono solo i flag con valori diversi dai default;
- mostrano icone informative (ⓘ) con descrizioni dei parametri;
- non verificano la disponibilità dei solver o l'esistenza dei file.

Nei report **Confronto**, durate e differenze di tempo sono arrotondate al
secondo. Densità del grafo MWIS, grado medio e variazione percentuale
dell'obiettivo sono visualizzati con al massimo due decimali. I valori
originali restano invariati negli artefatti e nei calcoli.

<a name="comandi-preferiti"></a>

### 8.1 Comandi preferiti

Nel pannello destro di ciascun configuratore, **Comandi preferiti** offre:

- nome obbligatorio, proposto dall'ID del run, e **Salva** per
  configurazioni valide; un nome gia presente richiede conferma di sovrascrittura;
- elenco alfabetico (con ordinamento naturale dei numeri), **Carica** e
  **Cancella**, con conferma di cancellazione;
- **Esporta JSON** e **Importa JSON**, relativi al configuratore corrente.

Il salvataggio conserva campi, checkbox, valori temporaneamente disabilitati,
formato inline/multilinea e comando. Carica ripristina la configurazione e
rigenera il comando con validazione, riepilogo e formule correnti: non esegue
comandi. Il consenso all'invio remoto non viene salvato né ripristinato.
Nessun preferito è caricato automaticamente; Ripristina default non
cancella l'archivio.

La persistenza usa `localStorage`, non cookie, server o file nel workspace.

Il JSON include identificatore applicazione, versione (2), famiglia e preferiti.
L'import valida tutti i dati prima di applicarli e rifiuta versioni/famiglie,
campi o opzioni incompatibili senza modifiche parziali. I preferiti con sintassi
CLI precedente non vengono migrati: ricreare il comando con la UIX corrente.
I duplicati vengono
rinominati con suffissi `(2)`, `(3)`, ecc., senza eliminare quelli esistenti.
In **Facility Location**, un percorso assoluto POSIX è accettato se termina
con il percorso relativo completo di una sola voce del catalogo, a partire
da un separatore di directory. Viene salvato il percorso del catalogo; il
comando storico nel JSON resta invariato. Dopo l'importazione, seleziona il
preferito e premi **Carica** per applicarlo.
Limiti: nomi di 160 caratteri, 1000 preferiti, archivio e file importati di 5 MiB.
Se la scrittura non e disponibile ma i dati sono leggibili, i preferiti esistenti
restano consultabili ed esportabili.

## 9. QPU, simulatori e backend MWIS

### 9.1 Panoramica di tecnologie, paradigmi e fornitori di quantum computing

La panoramica descrive il settore, non l'elenco dei backend supportati da QReduce.

| Tecnologia Fisica | Paradigma di Calcolo | Fornitore | Casi d'Uso e Note Architetturali |
| :--- | :--- | :--- | :--- |
| **Superconduttori** (*Superconducting*) | **Gate-Based** (Universale) | **IBM** | Algoritmi universali (Shor, Grover, QAOA, VQE, QML). Alta velocità di gate (ns), richiede criogenia a ~10-15 mK. |
| **Superconduttori** (*Superconducting*) | **Gate-Based** (Universale) | **Google** *(Quantum AI)* | Algoritmi universali e forte focus su correzione degli errori (QEC) e qubit logici. |
| **Superconduttori** (*Superconducting*) | **Gate-Based** (Universale) | **Rigetti** | Architetture modulari multi-chiplet (*gate-based* universale). |
| **Superconduttori** (*Superconducting*) | **Quantum Annealing** + **Gate-Based** *(dual-rail)* | **D-Wave** | Storico leader nell'ottimizzazione combinatoria (QUBO/Ising su migliaia di qubit) con sviluppo parallelo di architettura *gate-based*. |
| **Ioni Intrappolati** (*Trapped Ions*) | **Gate-Based** (Universale) + **Simulazione Analogica** | **Quantinuum** | Riferimento per fedeltà dei gate (>99,9%), qubit logici e architettura QCCD; connettività *all-to-all*. |
| **Ioni Intrappolati** (*Trapped Ions*) | **Gate-Based** (Universale) | **IonQ** | Sistemi scalabili e modulari (*Forte*, *Tempo*) con lunga coerenza e connettività *all-to-all*. |
| **Ioni Intrappolati** (*Trapped Ions*) | **Gate-Based** (Universale) | **AQT** *(Alpine Quantum Technologies)* | Principale player europeo su ioni intrappolati con sistemi installabili in rack standard. |
| **Atomi Neutri** (*Neutral Atoms*) | **Gate-Based** (Universale) + **Simulazione Analogica** (*Rydberg*) | **Pasqal** | Array riconfigurabili di atomi neutri; eccellenti sia per simulazione di Hamiltoniane sia per esecuzione digitale *gate-based*. |
| **Atomi Neutri** (*Neutral Atoms*) | **Simulazione Analogica** (*AHS, Rydberg*) | **QuEra** (*Aquila*) | Si programmano la disposizione degli atomi e i controlli laser nel tempo, non un circuito a porte. |
| **Qubit Topologici** (*Majorana*) | **Gate-Based** (Universale protetto) | **Microsoft** *(Azure Quantum)* | Protezione topologica intrinseca contro il rumore locale tramite quasiparticelle di Majorana. |

#### Nota sugli aggregatori cloud

Molti di questi sistemi (e di altri fornitori del settore) sono accessibili senza dover stipulare contratti diretti con ciascun produttore tramite aggregatori cloud multi-piattaforma, tra cui:

- **Amazon Braket:** offre accesso a simulatori e a QPU di più fornitori.
  A seconda del dispositivo si invia un **circuito digitale a porte**
  (per esempio IonQ Forte-1, IQM Garnet o Rigetti Cepheus-1-108Q) oppure
  un **programma analogico AHS** (*Analog Hamiltonian Simulation*, per
  esempio QuEra Aquila).
- **Microsoft Azure Quantum:** funge sia da piattaforma per l'hardware proprietario di **Microsoft**, sia da aggregatore per sistemi di terze parti (tra cui **Pasqal**, **Rigetti**, **Quantinuum**, **IonQ**, Atom Computing).

*(Nota: **IBM** e **Google** operano principalmente tramite i propri ambienti dedicati — rispettivamente **IBM Quantum Platform** e accesso riservato/partnership su **Google Cloud** — mentre **D-Wave** utilizza il proprio portale cloud **D-Wave Leap**).*

### 9.2 Risorse per fornitore

- [IBM Quantum](../QPU_IBM.md)
- [AWS / Amazon Braket](../QPU_AWS.md)
- [D-Wave](../QPU_DWAVE.md)
- [Pasqal](../QPU_PASQAL.md)
