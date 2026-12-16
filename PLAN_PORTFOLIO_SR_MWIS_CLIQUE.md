# Piano di implementazione — MWIS a clique per Portfolio SR

**Stato:** proposta da implementare. Il prototipo è stato eseguito in memoria; questa modalità non è ancora disponibile in pipeline o in UIX.

## Obiettivo e perimetro

Aggiungere `substitution_cliques` come terza politica opzionale di costruzione del grafo MWIS di `portfolio-sr`, accanto a `near_duplicate` (default invariato) e `correlation_only`. La nuova modalità deve essere selezionabile dall'API della pipeline, dalla CLI e dal configuratore UIX. Non è un nuovo backend MIS e non sostituisce MWIS con un sorting.

Il numero e l'ordine dei nodi, i pesi di Sharpe individuale normalizzato, la compilazione QUBO/Ising, il campionamento, l'aggregazione, il cap dei candidati, il MIQP residuo e il postcheck mantengono le regole esistenti. Gli archi sono euristici: non diventano vincoli del portafoglio originale e non garantiscono la conservazione del suo ottimo.

## 1. Contratto della policy

Estendere `EdgeMode`, `SharpeGraphPolicy` e le due factory usate da API e CLI. Parametri proposti (valori del prototipo, non nuovi default globali):

| Parametro API | Opzione CLI | Default per la nuova modalità | Validazione |
| --- | --- | --- | --- |
| `clique_max_distance` | `--clique-max-distance` | `0.48` | Numero finito in `[0, 2]` |
| `clique_max_size` | `--clique-max-size` | `8` | Intero maggiore o uguale a 2; internamente non serve superare il numero di nodi |

Parametri specifici delle clique attivi solo in `substitution_cliques`. In CLI distinguere flag omesso da flag esplicito (prima della risoluzione dei default): errore chiaro per parametri clique con un'altra policy o con riduzione disattivata, e per soglie di correlazione/near-duplicate passate esplicitamente con `substitution_cliques`. Non cambiare l'accettazione dei comandi storici. Documentare la cardinalità massima della clique come limite del **gruppo**, non del portafoglio né del dominio candidato.

## 2. Algoritmo di dominio

Mantenere la logica nel package `portfolio_sr`, con una funzione pura per costruire la partizione dato il vettore di riferimento. `build_sharpe_reduction_graph` seleziona il ramo della policy; i due rami storici restano invariati.

1. Usare solo i ticker disponibili nel round, nel loro ordine canonico. Calcolare `x_ref` con il rilassamento continuo del MIQP sul **dominio corrente**, mantenendo a zero le variabili già fissate. Rilassare le binarie a variabili continue in `[0, 1]`, senza eliminare budget, vincoli settoriali, cardinalità, limiti individuali o relative righe di collegamento. Ricostruire i pesi originali dividendo per `x_scale`. Non usare soluzioni della baseline o del residuo per scegliere i gruppi.
2. Per ogni coppia calcolare la distanza seguente, dove `mu` è il rendimento atteso positivo e `Sigma` è la covarianza. Proteggere il calcolo da denominatori non validi, valori non finiti e piccoli negativi da arrotondamento; non classificare una coppia con distanza non valida come sostituibile.

   ```text
   a_i  = Sigma_ii / mu_i^2
   a_j  = Sigma_jj / mu_j^2
   b_ij = Sigma_ij / (mu_i * mu_j)
   D_ij = max(a_i + a_j - 2 * b_ij, 0) / (a_i + a_j)
   ```

3. La coppia è ammissibile se `D_ij <= clique_max_distance`, se i due titoli sono dello stesso settore quando almeno uno dei settori ha un minimo positivo o un massimo inferiore a 1, e se valgono entrambi i controlli seguenti (tolleranza assoluta `1e-7` nel prototipo):

   ```text
   x_ref_i + x_ref_j * mu_j / mu_i <= u_i
   x_ref_j + x_ref_i * mu_i / mu_j <= u_j
   ```

   `u` è il limite superiore del titolo. Questi sono controlli locali di capacità al peso di riferimento, non prove di fattibilità dopo una sostituzione.
4. Inizializzare un gruppo per ticker. Visitare le coppie ammissibili per `(D_ij, ticker_min, ticker_max)`. Fondere i due gruppi solo se sono distinti, la dimensione risultante rispetta `clique_max_size` e **ogni coppia tra i gruppi** risulta ammissibile. Precalcolare l'ammissibilità per evitare di rifare i calcoli durante le fusioni. Un titolo senza fusioni resta isolato.
5. Emettere tutti e soli gli archi interni alle clique, ordinati in modo canonico. Popolare `edge_reasons` con il criterio di policy e i dati necessari a spiegare l'arco; usare id/versione della policy distinguibili da quelli storici. Preservare la stessa normalizzazione dello Sharpe dei rami esistenti anche ai round successivi.

## 3. Integrazione pipeline, CLI e osservabilità

- **API.** Riutilizzare `graph_policy` di `run_sharpe_portfolio_experiment` e la policy in `SharpePortfolioInputs` per `run_sharpe_portfolio_from_inputs`; collegare il ramo attraverso `SharpePortfolioAdapter.build_conflict_graph`. Non introdurre un nuovo `mis_solver_id` e non limitare la modalità a un backend MIS specifico.
- **Rilassamento.** Usare il modello classico generico esistente, con una vista che cambia tipo alle binarie senza modificare i vincoli né i fissaggi. Riutilizzare la selezione del solver classico della run (`scip` o `cplex`), con un'interfaccia iniettabile nei test; verificare esplicitamente entrambi i percorsi prima di dichiarare la modalità disponibile. Non importare CPLEX nella policy pura e non introdurre una dipendenza obbligatoria nuova. Eseguire il QP solo a riduzione attiva, prima di compilare/inviare il job MIS e senza export. Far rientrare il solve del QP nel budget end-to-end residuo e nel limite per solve; se serve propagare la deadline al punto di costruzione del grafo, mantenere compatibili gli altri adapter. Se il backend non è disponibile o non restituisce in tempo una soluzione ottima e validabile, terminare con diagnostica esplicita di costruzione grafo, senza ripiegare silenziosamente su un'altra policy.
- **CLI.** Estendere `--edge-mode` in `portfolio_sr/__main__.py`. Esempio del contratto da rendere eseguibile dopo l'implementazione:

  ```bash
  poetry run python -m qreduce.experiments.portfolio_sr --run-id ptf250_cliques --asset-count 250 --max-reduction-rounds 1 --mis-solver-id dwave_simulated_annealing --edge-mode substitution_cliques --clique-max-distance 0.48 --clique-max-size 8
  ```

  L'esempio mostra la selezione della modalità, non riproduce da solo l'istanza del benchmark.
- **Artifact.** Registrare modalità, parametri effettivi e versione nei metadati `graph_policy`, già emessi da `execution.py`. Verificare che identità/hash della run rendano distinguibili policy/configurazioni diverse come previsto dal contratto corrente; evitare cambi di serializzazione/hash per configurazioni legacy se non necessari. Registrare per round stato/tempo del rilassamento, tempo di costruzione, numero e distribuzione delle dimensioni delle clique e statistiche del grafo con i punti di estensione esistenti. Non invalidare artifact storici privi dei campi nuovi e non rigenerare gli output storici.

## 4. Integrazione UIX

Nel configuratore `uix/experiment_portfolio_sr.html` (che include il proprio JavaScript), aggiungere l'opzione **Clique di sostituibilità** nel selettore della semantica degli archi, nel tab Riduzione. Mostrare e validare solo in questa modalità la soglia `0.48` e la dimensione massima `8`. Disabilitare i campi di correlazione e near-duplicate senza cancellarne i valori quando si cambia modalità. Con modalità baseline, disabilitare i controlli del grafo ed escludere tutti i flag clique dal comando.

Aggiornare default/reset, validazione, generatori dei comandi e gestione dei preferiti attraverso i meccanismi esistenti. Verificare un ciclo salva → esporta → importa → ricarica su storage pulito, con comando identico, e l'import di preferiti legacy senza nuovi campi. Inserire help sintetico che distingua policy del grafo e backend MIS; rendere leggibili i nuovi parametri e le statistiche disponibili anche nel confronto delle run (`uix/assets/run_comparison_ui_sr.js`), senza renderli obbligatori per artifact storici. Non cambiare i configuratori degli altri esperimenti.

## 5. Test, benchmark e documentazione

- **Unit test Python:** formula e soglia, settori vincolati/non vincolati, capacità bidirezionale, catena A–B–C senza arco A–C, limite di dimensione e assenza di archi tra clique, determinismo con distanze uguali, singoletti, soli ticker del round, pesi invariati, parametri non validi. Verificare che API e CLI risolvano gli stessi default e che i grafi storici restino identici. Per un grafo di test a clique disgiunte, usare il massimo peso per clique come oracolo MWIS, non come sostituzione della pipeline.
- **Integrazione Python:** baseline senza esecuzione del QP, riduzione con entrambi i solver classici ove installati, fissaggi in multi-round, propagazione della deadline e fallimenti espliciti del rilassamento, salvataggio/lettura metadati, invocazione del backend MIS e solve residuo con postcheck sul problema originale. Usare doppi di test per verificare il flusso senza accessi cloud; segnalare eventuali integrazioni solver non eseguite.
- **Test UIX:** estendere `tests/uix_js_runner.js`, `tests/uix_favorites_runner.js` e i test Python UIX pertinenti. Verificare i passaggi tra tutte le modalità, i limiti numerici, la generazione del comando, il round-trip dei preferiti legacy e nuovi e la visualizzazione del confronto con e senza i nuovi metadati. Verificare anche la pagina reale nel browser dopo l'implementazione.
- **Benchmark di accettazione:** partire dallo stesso problema `outputs/portfolio_sr/ptf_250_classic/problem.json` e confrontare con `correlation_only` a `0.70`. Tenere fissi pesi, solver, penalità, taglio, budget e seed (`17`, `29`, `43`; 256 letture, 2.000 sweep); cap effettivi 124, 100 e 80, senza riempire artificialmente i domini. Riportare distribuzione dello Sharpe, obiettivo trasformato ricalcolato, postcheck, gap, variabili logiche residue, dimensione del campione prima del cap e tempi per fase/end-to-end. Rifare il confronto prima sul grafo logico e poi con `zephyr_z12` separatamente; non inferire vantaggi di embedding dal solo grado massimo. Provare altre istanze prima di proporre un cambio di default.
- **Riferimento empirico, non soglia di unit test:** sul prototipo in memoria a cap 100 lo Sharpe mediano era `3.648721` contro `3.610029` del grafo a correlazione, con 201 variabili libere su 501. Il tempo era `1.53 s` contro `1.02 s` sul grafo logico. L'implementazione deve confermare il risultato prima di dichiarare un vantaggio; eventuali differenze di solve/embedding vanno riportate, non mascherate con soglie troppo strette sui decimali.
- **Documentazione da allineare a implementazione verificata:** aggiornare `docs/experiments/portfolio-sr.md` e le sezioni pertinenti di `README.md` e `docs/specifications.md`; controllare esempi e notebook, aggiornandoli solo se impattati. Tenere algoritmo e validazioni nei moduli Python, non nei notebook.

### Criterio di completamento

La stessa policy è selezionabile e identificabile in API, CLI e UIX; un comando generato dal configuratore attraversa il flusso di riduzione standard, produce un grafo a clique verificabile e restituisce un residuo con postcheck positivo sul caso di integrazione. Le modalità precedenti e i preferiti storici continuano a funzionare. Il benchmark a pari condizioni documenta qualità, dimensione e costo senza presentare la policy come nuovo default né come vantaggio quantistico.