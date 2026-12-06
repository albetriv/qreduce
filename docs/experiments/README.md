# Esperimenti interni

Gli esperimenti interni implementano il workflow end-to-end di QReduce per
famiglie specifiche. Ogni famiglia possiede la formulazione, l'adapter,
le policy di grafo e il post-check. L'orchestratore sperimentale gestisce
baseline, round, recovery e scelta del backend residuo in base alla
configurazione; il runner pubblica i risultati.

## Organizzazione per famiglia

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

## Solve del residuo e verifica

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

Writer, loader, cataloghi e confronto dei run usano solo lo schema `1.1`
del manifest degli artifact. Versioni non supportate sono rifiutate: gli
output storici restano invariati e i run in formato dismesso vanno rigenerati
per aprirli con gli strumenti correnti.

## Prove CLI locali

Installare il gruppo Poetry `experiments` e lanciare la pipeline relativa ad un determinato experiments.

```bash
poetry install --with experiments

poetry run python -m qreduce.experiments.portfolio_mv ...
poetry run python -m qreduce.experiments.portfolio_sr ...
```

## Infrastruttura condivisa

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

## Convenzioni degli artifact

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

Il comando è salvato come testo UTF-8 con quoting per shell POSIX e con il
relativo hash nel manifest. Registra l'invocazione Python, senza includere le
variabili d'ambiente. I run via API non includono il file, a meno che il
chiamante non fornisca esplicitamente `command_line`.
Quando il comando e` rappresentabile dal convertitore, viene salvato anche
`ui_favorite.json`, verificato tramite manifest e importabile con il pulsante
«Importa JSON» del configuratore corrispondente. Il convertitore non supporta
ancora tutti i comandi: in tal caso viene emesso un warning e il run viene
pubblicato senza il preferito.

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

## Famiglie disponibili

| Famiglia            | Stato         | Guida                                    |
|---------------------|---------------|------------------------------------------|
| portfolio_mv        | completo      | [portfolio-mv.md](./portfolio-mv.md)     |
| portfolio_sr        | completo      | [portfolio-sr.md](./portfolio-sr.md)     |
| facility_location   | sperimentale  | [facility-location.md](./facility-location.md) |

Le guide delle famiglie disponibili descrivono i modelli, i parametri CLI e le
directory degli artifact; il comando `--help` mostra le opzioni disponibili.

## Anteprime sperimentali non eseguibili

Queste guide descrivono proposte di esperimenti, senza configuratore né CLI:

- [Asset Liability Management (ALM)](./asset-liability-management.md)
- [Riassicurazione passiva](./riassicurazione-passiva.md)
- [Cessione di crediti deteriorati](./cessione-crediti-deteriorati.md)
- [Pianificazione degli audit interni](./pianificazione-audit-interni.md)

## Configuratori HTML

La directory [`uix/`](../../uix/) contiene configuratori HTML per generare
comandi CLI interattivamente. Le pagine sono statiche, apribili direttamente
da filesystem senza server.

| Configuratore                           | Famiglia          |
|-----------------------------------------|-------------------|
| [experiment_portfolio_mv.html](../../uix/experiment_portfolio_mv.html) | portfolio_mv |
| [experiment_portfolio_sr.html](../../uix/experiment_portfolio_sr.html) | portfolio_sr |
| [experiment_facility_location.html](../../uix/experiment_facility_location.html) | facility_location |

[Esempio locale e cataloghi Facility Location](#facility-location-esempio-locale-e-cataloghi).

La home [`uix/index.html`](../../uix/index.html) presenta in tre slide i
fondamenti di QReduce, il confronto grafico tra MIS e MWIS e lo schema operativo.
La scheda [Configuratore](../../uix/index.html#configuratore) raccoglie
i configuratori disponibili e le anteprime con la rispettiva documentazione.
I collegamenti alla documentazione aprono i file Markdown: a seconda del browser
e dell'ambiente possono mostrare il testo sorgente o scaricare il file, anziché
renderizzarlo. La vista Markdown di GitHub renderizza le formule; in locale usare
un visualizzatore Markdown compatibile con la sintassi matematica dei documenti.

I configuratori:
- generano comandi CLI con sintassi Bash/Zsh;
- supportano formato inline (una riga) e multilinea;
- includono solo i flag con valori diversi dai default;
- mostrano icone informative (ⓘ) con descrizioni dei parametri;
- non verificano la disponibilità dei solver o l'esistenza dei file.

Nei configuratori Portfolio, con D-Wave Simulated Annealing e riduzione attiva,
la scheda **Profilo di embedding attivo** mostra il numero di nodi, di
collegamenti e il massimo numero di vicini per nodo del grafo target locale
selezionato. Questi valori non misurano la capacità di una QPU reale né
garantiscono che l'embedding riesca. Con **None** la scheda non compare.

Nei configuratori **Portfolio SR** e **Portfolio MV**, accanto al profilo appare
**Forza delle catene** solo con riduzione attiva e con Pegasus o Zephyr. **Auto
bilanciato** non emette il flag: la pipeline usa `0.375 * lambda_edge` effettiva
del QUBO. **Manuale** richiede un numero finito maggiore di zero prima di
generare `--mis-chain-strength`. In **Confronto > Traccia per round** vengono
mostrati politica e valore effettivo registrati, anche se il MIS fallisce dopo
la compilazione. Gli artefatti storici non vengono ricalcolati.

### Facility Location: esempio locale e cataloghi

Dalla root del repository, con `cap41.txt` presente localmente:

```bash
instance=data/benchmarks/or_library/capacitated_facility_location/cap41.txt
poetry run python -m qreduce.experiments.facility_location.run "$instance" --run-id cap41_baseline
poetry run python -m qreduce.experiments.facility_location.run "$instance" --run-id cap41_reduced \
  --max-reduction-rounds 1 --mis-solver-id dwave_simulated_annealing --mis-num-reads 64 \
  --profile-fraction 0.03 --overlap-threshold 0.48
poetry run python -m qreduce.experiments.facility_location.catalog instances
poetry run python -m qreduce.experiments.facility_location.catalog runs
```

Aprire `uix/experiment_facility_location.html` direttamente da filesystem; non
serve un server. Il primo catalogo elenca i file locali accettati dal parser e
il numero di sedi, mostrato come massimo implicito del dominio candidato.
Rigenerarlo dopo ogni aggiunta o rimozione e ricaricare la pagina. L'icona **ⓘ**
accanto a **Percorso istanza** ricorda il comando di aggiornamento. Senza
istanze catalogate la generazione del comando è bloccata. Il secondo catalogo
legge gli artifact verificati e alimenta la scheda **Confronto**, senza invocare
solver. Rigenerarlo dopo nuovi run o rimozioni; per indicizzare una radice
diversa usare `catalog runs --output-root <directory>`. Entrambi gli snapshot
sono salvati in `outputs/facility_location`.

Il giudizio richiede una baseline e un run effettivamente ridotto, stesso hash
dell'istanza, stessa formulazione, post-check superato e metriche complete. Il
costo e le altre metriche restano consultabili per i run senza una riduzione
verificata delle variabili libere, etichettati **riduzione tentata**. Il
costo verificato è da minimizzare; il riferimento OR-Library è riportato a
parte. Per entrambi si usa il tempo end-to-end della pipeline, non il tempo del
solo solve finale.

### Comandi preferiti

Nel pannello destro di ciascun configuratore, **Comandi preferiti** offre:

- nome obbligatorio, proposto dall'ID del run, e **Salva** per
  configurazioni valide; un nome gia presente richiede conferma di sovrascrittura;
- elenco alfabetico (con ordinamento naturale dei numeri), **Carica** e
  **Cancella**, con conferma di cancellazione;
- **Esporta JSON** e **Importa JSON**, relativi al configuratore corrente.

Il salvataggio conserva campi, checkbox, valori temporaneamente disabilitati,
formato inline/multilinea e comando. Carica ripristina la configurazione e
rigenera il comando con validazione, riepilogo e formule correnti: non esegue
comandi. Nessun preferito e caricato automaticamente; Ripristina default non
cancella l'archivio.

Il campo JSON `command` è uno snapshot storico, informativo e non autorevole:
importazione ed esportazione lo conservano anche se differisce dai campi o usa
opzioni obsolete. Carica non lo esegue né lo usa per ricostruire i campi: genera
invece l'anteprima dalle impostazioni salvate con le regole correnti. Per
aggiornare lo snapshot occorre salvare nuovamente il preferito. La validazione
dell'archivio controlla che `command` sia una stringa, non la sua equivalenza
con i campi; non considerarlo un comando verificato o sicuro da eseguire.

Il nome segue le modifiche all'ID del run finché non è personalizzato.
Svuotandolo, la proposta automatica riprende alla successiva modifica dell'ID.
Carica ripristina il nome salvato come esplicito, anche se il campo del nome è
stato modificato dopo la selezione; successive modifiche all'ID non lo cambiano.
Ripristina default riallinea il nome all'ID ripristinato nelle tre famiglie.

Nel portfolio MV, **Candidati MIS da aggregare** accetta un intero positivo
e aggiunge `--num-source-mis-candidates`. Vuoto omette il flag e conserva il
default CLI 1; in baseline il controllo è disabilitato e il flag omesso.
Si selezionano fino al numero richiesto di candidati validi e distinti secondo
ranking MWIS e filtro di diversità, non necessariamente i campioni più frequenti.
Gli asset vengono uniti prima di applicare protezioni e cap del dominio;
**Max item dominio** è un limite separato. I candidati disponibili possono
essere meno di quelli richiesti: il campo non controlla la generazione degli shot.
Il valore è incluso nei preferiti e negli archivi JSON. Caricare un vecchio
preferito senza questo campo lo ripristina a vuoto, senza ereditare il valore
della configurazione precedente.

La persistenza usa `localStorage`, non cookie, server o file nel workspace.
Non e sincronizzata tra Chrome, Firefox, profili o macchine. Su `file://`
il comportamento dipende dal browser: mantenere una copia esportata, anche
prima di spostare gli HTML o cancellare i dati del browser.
Il test iniziale di scrittura/rilettura non garantisce persistenza tra sessioni.
Se lo storage e indisponibile o una scrittura fallisce, un avviso indica che
le modifiche restano solo in memoria fino a chiusura/ricaricamento: esportarle.
Archivi illeggibili/incompatibili non vengono sovrascritti; modifiche rilevate
da un'altra finestra richiedono di riaprire la pagina prima di salvare.

Il JSON include identificatore applicazione, versione (1), famiglia e preferiti.
L'import valida tutti i dati prima di applicarli e rifiuta versioni/famiglie,
campi o opzioni incompatibili senza modifiche parziali. I duplicati vengono
rinominati con suffissi `(2)`, `(3)`, ecc., senza eliminare quelli esistenti.
Limiti: nomi di 160 caratteri, 1000 preferiti, archivio e file importati di 5 MiB.
Se la scrittura non e disponibile ma i dati sono leggibili, i preferiti esistenti
restano consultabili ed esportabili.
L'export richiede un download del browser: scegliere una destinazione fuori
dal workspace, eventualmente sincronizzata. Il file puo contenere percorsi
locali e altri valori configurati; condividerlo consapevolmente.

**Verifica manuale in Chrome e Firefox**, separatamente, in profili normali:

1. Aprire lo stesso HTML via `file://`, salvare due configurazioni con nomi
   in ordine inverso e verificare l'elenco alfabetico.
2. Cambiare campi e formato, caricare un preferito e verificare comando,
   riepilogo, controlli dipendenti e formule. Annullare/confermare una cancellazione.
3. Chiudere completamente il browser, riaprire lo stesso HTML e verificare
   la presenza dei preferiti. Non confondere questa prova con il controllo iniziale.
4. Esportare fuori dal workspace, importare nell'altro browser e verificare
   il ripristino; importare nuovamente e controllare i suffissi dei duplicati.
5. Ripetere per tutti i configuratori; provare JSON errati e di altra famiglia.

