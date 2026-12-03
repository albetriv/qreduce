# Esperimento portfolio media-varianza

## 1. Descrizione del problema

Si decide la quota di capitale da investire in ciascun asset, bilanciando rendimento atteso e varianza. La CLI genera rendimenti sintetici, da cui ricava medie e covarianza campionaria. Il capitale è interamente investito, senza posizioni corte; limiti individuali condizionati alla selezione sono sempre attivi, mentre la cardinalità minima e massima è facoltativa.

## 2. Formulazione matematica

Sia $I=\{1,\ldots,n\}$ l'insieme degli asset. Per il titolo $i$, $x_i$ è il
peso continuo, $\delta_i$ la selezione binaria, $\mu_i$ il rendimento atteso
e $0\leq l_i\leq u_i$ i limiti di investimento. $\Sigma_{ij}$ è la covarianza
tra i rendimenti dei titoli $i$ e $j$, $\lambda>0$ è l'avversione al rischio
e $K_{\min}$ e $K_{\max}$ sono i limiti di cardinalità.

$$
\begin{alignedat}{2}
\min_{x,\delta}\quad &
\lambda \sum_{i\in I}\sum_{j\in I}\Sigma_{ij}x_i x_j - \sum_{i\in I}\mu_i x_i \\
\text{soggetto a}\quad & \sum_{i\in I}x_i = 1, \\
& l_i\delta_i \leq x_i \leq u_i\delta_i, &&\qquad i\in I, \\
& K_{\min} \leq \sum_{i\in I}\delta_i \leq K_{\max}, &&\qquad \text{(limiti facoltativi)}, \\
& x_i\geq 0,\quad \delta_i\in\{0,1\}, &&\qquad i\in I.
\end{alignedat}
$$

- **Limiti per titolo.** La CLI usa gli stessi limiti per tutti gli asset.
  Con limite inferiore nullo, un titolo selezionato può avere peso zero.
- **Cardinalità.** Minimo e massimo sono facoltativi e si configurano
  indipendentemente. Nella formula compatta, un minimo omesso equivale a $0$
  e un massimo omesso a $n$: sono limiti impliciti, non righe aggiunte al
  modello. La cardinalità conta le selezioni, non i pesi positivi.
- **Problema ridotto.** Per ogni asset escluso, sia il peso sia la selezione
  sono fissati a zero.

## 3. Generazione dei dati sintetici

La CLI non usa dati di mercato storici. Il [generatore](../../src/qreduce/experiments/portfolio_mv/generator.py)
costruisce una matrice $R$ con $T$ osservazioni (righe) e $n$ asset (colonne),
usando la politica `synthetic_factor_model` (versione `1`). Per l'asset $i$
all'osservazione $t$, il rendimento è:

$$
R_{ti} = \alpha_i + \beta_i^{\mathrm{m}} M_t
         + \beta_i^{\mathrm{c}} C_{g(i),t} + \varepsilon_{ti}.
$$

- $M_t$ è il fattore di mercato, condiviso da tutti gli asset;
  $C_{g(i),t}$ è il fattore del gruppo a cui appartiene l'asset $i$;
  $\varepsilon_{ti}$ è il rumore specifico dell'asset. Le tre componenti
  sono campionate da distribuzioni normali a media zero, con deviazioni
  standard predefinite rispettivamente pari a `0.15`, `0.10` e `0.05`.
  I fattori condivisi introducono correlazione tra gli asset.
- Il numero di gruppi è `max(1, n // 5)` e gli asset vi sono assegnati
  ciclicamente, in ordine di indice. L'intercetta $\alpha_i$ e l'esposizione
  al mercato $\beta_i^{\mathrm{m}}$ variano linearmente con l'indice dell'asset,
  rispettivamente da `0.05` a `0.15` e da `0.8` a `1.2`. L'esposizione al
  gruppo $\beta_i^{\mathrm{c}}$ varia da `0.3` a `0.7` con l'indice del gruppo
  ed è `0.5` quando c'è un solo gruppo.

Dalla stessa matrice si ricavano i rendimenti attesi $\mu_i$ come medie per
colonna e la covarianza campionaria $\Sigma$ con denominatore $T-1$. Per la
riduzione, il punteggio di conservazione di ciascun asset parte dal rapporto
$\max(\mu_i,0)/\Sigma_{ii}$ ed è normalizzato rispetto al massimo tra gli
asset; se tale massimo non supera `1e-12`, tutti i punteggi valgono `1`.

Il generatore NumPy `PCG64` è inizializzato con `--generation-seed`. Per
rigenerare gli stessi dati con la stessa politica, si mantengono invariati
il seed, `--asset-count` e `--observation-count` (vedere [§ 5.1](#51-generali-e-generazione)).
L'avversione al rischio, i limiti sui pesi e la cardinalità configurano il
problema di ottimizzazione, non la matrice dei rendimenti.

## 4. CLI unificata

```bash
poetry run python -m qreduce.experiments.portfolio_mv --help
```

[Esempi locali con riduzione e baseline](README.md#prove-cli-locali).

## 5. Parametri

### 5.1 Generali e generazione

| Opzione | Significato, valori e default |
|---|---|
| `-h`, `--help` | Mostra la guida ed esce. |
| `--run-id` | Identificatore non vuoto del run; obbligatorio. |
| `--log-config` | Percorso YAML; prevale sulla variabile `QREDUCE_LOG_CONFIG`, altrimenti si usa la configurazione predefinita del repository se disponibile. |
| `--output-root` | Radice degli artifact; default `outputs/portfolio_mv`. |
| `--model-export` | Abilita l'export del modello; default disabilitato. |
| `--model-export-path` | Percorso esterno opzionale con estensione `.lp` o `.mps`; richiede `--model-export`, directory padre esistente e file non preesistente. |
| `--asset-count` | Intero almeno 6; default 30. |
| `--risk-aversion` | Reale finito strettamente positivo; default 1.0. |
| `--generation-seed` | Seed intero non negativo della generazione; default 42. |
| `--observation-count` | Intero almeno 10 volte il numero di asset; default il massimo tra 100 e 10 volte il numero di asset. |

### 5.2 Limiti e cardinalità

| Opzione | Significato, valori e default |
|---|---|
| `--lower-bound` | Limite inferiore uniforme per asset selezionato, reale finito non negativo; default 0.0. |
| `--upper-bound` | Limite superiore uniforme, reale finito almeno pari al limite inferiore; default 0.7. |
| `--min-selected-assets` | Minimo di selezioni, intero tra 0 e il numero di asset; default assente. |
| `--max-selected-assets` | Massimo di selezioni, intero tra 1 e il numero di asset; default assente e non inferiore al minimo, se presente. |

I limiti e la cardinalità devono anche permettere di soddisfare il budget di investimento. Il numero di asset nel dominio candidato non coincide necessariamente con la cardinalità finale.

### 5.3 Grafo di riduzione

| Opzione | Significato, valori e default |
|---|---|
| `--graph-edge-mode` | `correlation_only` oppure `near_duplicate` (default). |
| `--correlation-threshold` | Soglia di correlazione assoluta, reale finito tra 0 e 1; default 0.90. |
| `--near-duplicate-max-relative-return-difference` | Differenza relativa massima dei rendimenti in modalità `near_duplicate`, finita e non negativa; default 0.10. |
| `--near-duplicate-max-relative-variance-difference` | Differenza relativa massima delle varianze in modalità `near_duplicate`, finita e non negativa; default 0.10. |

In entrambe le modalità la correlazione assoluta deve raggiungere la soglia. In `near_duplicate` devono inoltre essere rispettate entrambe le soglie relative: la differenza assoluta dei rendimenti è divisa per il massimo dei loro valori assoluti e `1e-12`; quella delle varianze per il massimo delle due varianze e `1e-12`.

### 5.4 Solver

Per il replay del caso fisso PTF12 con `aws_braket_hybrid` usare il sottocomando
`braket`, non il generatore sintetico: vedere la [guida PTF12](../aws_braket_ptf12.md).

| Opzione | Significato, valori e default |
|---|---|
| `--mis-solver-id` | Obbligatorio con riduzione attiva: `dwave_simulated_annealing`, `pasqal_local`, `pasqal_cloud_emulator`, `ibm_local_simulator`, `ibm_cloud_qpu`. Omettere per la baseline. Il sottocomando `braket` seleziona direttamente il proprio backend. |
| `--max-distinct-samples` | Intero positivo, solo con riduzione attiva. Limita le bitstring distinte elaborate dalla pipeline, non quelle restituite dal backend. Se omesso, usa il budget finale di campionamento. |
| `--classical-solver-id` | Solver classico: `scip` (default) o `cplex`. |
| `--classical-time-limit-seconds` | Limite per singola risoluzione classica, reale finito non negativo; default 60.0 secondi, 0 senza limite per singola risoluzione. Resta applicabile il limite temporale complessivo. |
| `--ibm-shots` | Numero intero da `1` a `100000` inclusi; default `100` per Aer, `1024` per QPU. Shot per ogni valutazione e, separatamente, per il campionamento finale. Il dispositivo può imporre limiti inferiori. |
| `--ibm-seed` | Seed IBM Aer, intero tra `0` e `4294967295`; default `17`. Ammesso solo con `ibm_local_simulator`. |
| `--ibm-qaoa-reps` | Numero intero positivo di livelli QAOA; default `2`. Per `ibm_local_simulator` e `ibm_cloud_qpu`. |
| `--ibm-qaoa-maxiter` | Limite intero positivo di valutazioni COBYLA. Default `100` per Aer; obbligatorio esplicitamente per `ibm_cloud_qpu`, senza default QPU. |
| `--ibm-device` | Nome esplicito del dispositivo IBM Runtime; obbligatorio e ammesso solo con `ibm_cloud_qpu`. |
| `--ibm-wait-timeout-seconds` | Timeout locale IBM QPU finito e non negativo; default `60`. `0` rimuove il limite MIS, ma non un eventuale limite temporale end-to-end. |
| `--pasqal-shots` | Numero intero positivo di shot, solo per solver Pasqal; default 100 per locale ed emulatore cloud. |
| `--pasqal-emulator-service` | Servizio cloud: `emu_free`; obbligatorio esplicitamente e ammesso solo con `pasqal_cloud_emulator`, che richiede riduzione attiva. |
| `--mis-num-reads` | Numero intero positivo di letture, opzionale e solo per `dwave_simulated_annealing`; se omesso si usa il default del backend. |
| `--mis-num-sweeps` | Numero intero positivo di sweep, opzionale e solo per `dwave_simulated_annealing`; se omesso si usa il default del backend. |
| `--mis-embedding-profile` | `none` (default), `pegasus_p16` o `zephyr_z12`; un profilo diverso da `none` richiede `dwave_simulated_annealing` e riduzione attiva. |
| `--mis-chain-strength` | Override finito e maggiore di zero, ammesso soltanto con riduzione attiva, `dwave_simulated_annealing` e profilo `pegasus_p16` o `zephyr_z12`. Omesso: Auto bilanciato (`0.375 * lambda_edge` effettiva del QUBO). |

Esempio: a una run embedded su Pegasus o Zephyr aggiungere `--mis-chain-strength 0.75` per fissare la forza. L'opzione modifica solo gli accoppiamenti delle catene, non il repair. Per riprodurre una run storica, usare il suo `_chain_strength` registrato: le nuove run senza override usano `balanced_v1`, non la precedente politica `uniform_torque_compensation`. È un'euristica per il simulatore locale, non un default per QPU.

Con `pasqal_local` e riduzione attiva occorre impostare esplicitamente `--max-end-to-end-runtime-seconds` a 0. Il cloud emulator richiede almeno un round.

Con `ibm_local_simulator`, Qiskit Optimization esegue QAOA con COBYLA e
il log INFO mostra le valutazioni dell'obiettivo, i parametri e il riepilogo
dei campioni finali. Ogni valutazione usa gli shot configurati, seguita da un
campionamento finale separato: il costo totale è quindi maggiore del solo numero
di shot finali. I messaggi sono emessi durante una nuova esecuzione; la lettura
di un run già salvato non li riproduce. La simulazione è senza rumore esplicito
e non certifica l'ottimo MWIS; il notebook ne mostra uno esatto per piccoli grafi.

### IBM Runtime su QPU

Per prerequisiti ed esempi di invio, recupero e riconciliazione, vedere la
[guida IBM Runtime su QPU](README.md#ibm-runtime-su-qpu).

`ibm_cloud_qpu` sostituisce il circuito a parametri fissi con QAOA variazionale
e COBYLA. Ogni livello parte da gamma `0.8` e beta `0.4` (ordine dei parametri:
prima tutti i gamma, poi tutti i beta). Inizializzazione e scala del circuito
non sono equivalenti per assunzione a quelle di Aer. Il campionamento finale
separato usa il miglior punto effettivamente valutato, non un punto non valutato
restituito dall'ottimizzatore. Usa gli stessi shot di ciascuna valutazione:

```text
jobs_per_round <= maxiter + 1
total_shots_per_round <= shots * (maxiter + 1)
```

Sono limiti superiori, non un numero garantito di invii. Il nuovo ciclo
variazionale è implementato e validato offline con test mirati IBM e
documentazione. La prova hardware variazionale resta da eseguire, previa
approvazione di limiti espliciti per job, shot e tempo; non si dichiara superata l'intera suite.

Alla scadenza del timeout locale, il job remoto non viene annullato. Il journal
`<output-root>/.ibm-qpu-jobs/<run-id>.sqlite3` è separato dagli artefatti del run
e può sopravvivere anche se la loro pubblicazione fallisce. Conserva il file e
il relativo file `.lock`. Con la stessa istanza IBM, `recover-ibm` legge il
risultato senza inviare un altro job o riavviare la pipeline.

Il journal conserva gli artefatti esatti di ciascun invio e i relativi
parametri, non i conteggi dei risultati in modo durevole. I risultati vengono
letti dal job remoto in sola lettura e normalizzati durante il recupero.

Il comando stampa i campioni MIS normalizzati in JSON, non la soluzione del
portafoglio. Gli indici di round partono da zero. Usa lo stesso `--output-root`
del run oppure indica il journal con `--journal`.

Il journal riserva ciascun round variazionale una sola volta: non consente
riavvii automatici né una nuova esecuzione di COBYLA sullo stesso run/round.
Ogni invio ha identità `<round>/qaoa/eval:N` oppure `<round>/qaoa/final`.
`recover-ibm --evaluation-index N` seleziona la valutazione con indice da zero;
`--final`, mutuamente esclusivo, seleziona il campionamento finale ed è il
default per i round variazionali. Se il finale non è stato inviato, il recupero
non lo crea e non riprende COBYLA. Il recupero dei journal legacy a singolo job
per round resta disponibile senza selettori. Nessun recupero riavvia la pipeline.

Se l'esito dell'invio è incerto, non inviare di nuovo il job. Cerca nell'istanza
IBM il tag di correlazione (`correlation_id`) riportato da `recover-ibm`. Se hai
trovato un ID candidato, aggiungi `--reconcile-job-id ID_CANDIDATO` al comando di
recupero per verificarlo e registrarlo senza aspettare i risultati. Poi esegui
il recupero senza quell'opzione. Se non trovi un ID, non riprovare l'invio.

I campioni QPU sono euristici; non certificano l'ottimalità. La fase 1 storica
a parametri fissi è riuscita nella run `ptf_12_reduce_ibm_qpu`: job
`dc6s39uq4uuc73ac3cj0`, dispositivo `ibm_marrakesh`, 1000 shot. I problemi Aer e
QPU sono identici; gli obiettivi finali del portafoglio sono rispettivamente
`-0.12650455010750242` e `-0.11897876290435219`. Non è una validazione del nuovo
percorso variazionale. Per la CA Cato e la precedenza delle variabili TLS,
vedere il [README](../../README.md#ibm-aer-e-ibm-runtime-su-qpu).

### 5.5 Politica di riduzione

| Opzione | Significato, valori e default |
|---|---|
| `--max-reduction-rounds` | Intero non negativo; default 1. Zero disabilita la riduzione, valori maggiori di 1 consentono più round. |
| `--candidate-domain-min-items` | Minimo di elementi nel dominio candidato, intero non negativo; default 1. |
| `--candidate-domain-max-items` | Massimo di elementi nel dominio candidato, intero non negativo non inferiore al minimo; default il massimo tra 3 e la parte intera inferiore dei tre quinti del numero di asset. |
| `--num-source-mis-candidates` | Numero di candidati MIS sorgente, intero almeno 1; default 1. |
| `--min-reduction-ratio` | Rapporto minimo di riduzione, reale finito tra 0 e 1; default 0.1. |
| `--target-binary-variables` | Obiettivo sul numero di variabili binarie, intero non negativo; default 3. |
| `--max-end-to-end-runtime-seconds` | Limite temporale complessivo condiviso, reale finito non negativo; default 60.0 secondi, 0 senza limite complessivo. |
| `--recovery-policy-on-domain-too-small` | Politica per dominio troppo piccolo: `fail` (default) o `retry_with_larger_domain`. |
| `--recovery-policy-on-infeasible` | Politica per problema non fattibile: `fail` (default) o `retry_with_larger_domain`. |
| `--max-recovery-attempts` | Numero massimo di tentativi, intero non negativo; default 0. Se positivo richiede almeno una politica diversa da `fail`. |

Il recovery richiede riduzione attiva. Il numero di round è un massimo, non una promessa che vengano tutti eseguiti.

## 6. Directory degli artifact

La radice predefinita è `outputs/portfolio_mv`; `--output-root` la sostituisce interamente.

### Sweep di stabilità del caso `ptf_250`

I [comandi di riproduzione](portfolio-stability.md#notebook-mv-da-250-asset) si eseguono dalla root, con il
gruppo Poetry `experiments` per l'esecuzione e `notebooks` per la visualizzazione.
Gli sweep coprono quattro assi di taratura a problema fisso e una verifica
separata sui seed. Il runner conserva gli artefatti già pubblicati e genera
solo i run mancanti.

Per rieseguire tutto, passare `--output-root` con una nuova directory. Il
notebook di stabilità a 250 asset, indicato nella [sezione Notebook del README](../../README.md#notebook-di-visualizzazione),
legge gli artefatti dalla radice predefinita; per analizzare la replica si può
modificare `output_root` nella cella di configurazione. Gli artefatti sono
locali e ignorati da Git.

- Baseline `ptf_250_classic`; centro `ptf_250_reduce`. In comune: 250 asset,
  2500 osservazioni, seed di generazione 42, avversione al rischio 2.5, pesi
  condizionati all'inclusione 0.02–0.20, cardinalità 10–20, SCIP (seed 7,
  un thread), limite di pipeline 120 s. Baseline senza limite separato per il
  solve, run ridotti con limite di 60 s per il solve.
- Configurazione ridotta storica (seed configurato 17), un round,
  `near_duplicate` con tolleranze relative 0.30 per rendimento e varianza,
  cap di 125 asset, riduzione minima configurata 0.50, nessun recovery.
  Quattro nuovi run `004_ptf_250_corr_*` più il centro; si varia solo la soglia
  di correlazione assoluta.
- Si confrontano i problemi originali salvati, non solo il seed. Il loader
  verifica che cambi soltanto il fattore dichiarato (e, per il seed, i dati
  generati). Se cambiano dati, obiettivo o vincoli non si riusa la baseline.
  Si misurano i conteggi logici originali e residui e gli obiettivi ricalcolati
  dal postcheck. Soltanto gli esiti ammissibili sul problema originale entrano
  nel confronto dell'obiettivo.

I numeri descrivono artefatti storici, non run con il backend D-Wave ora usato
dai nuovi comandi dello sweep. Nel caso osservato tutti e cinque i postcheck sono passati. La baseline ha
obiettivo `-0.05921403889`, status SCIP `optimal` e gap 0, ma nessuna claim
di certificazione originale nell'artefatto. Il conteggio originale è 500
(250 binarie e 250 continue, nessuna intera libera).

| Soglia | Variabili residue | Riduzione | Scostamento da baseline | Criteri superati |
| ---: | ---: | ---: | ---: | :---: |
| 0.84 | 140 | 72.0% | +18.020128% | No |
| 0.86 | 182 | 63.6% | +0.567167% | Sì |
| 0.88 | 232 | 53.6% | -0.000153% | Sì |
| 0.90 | 250 | 50.0% | +0.000211% | Sì |
| 0.92 | 250 | 50.0% | +0.000162% | Sì |

I criteri richiedono almeno il 50% di riduzione, con peggioramento al massimo
dell'1% più una tolleranza assoluta di `1e-8`; vicino a zero si applica la sola
tolleranza assoluta. Le differenze dell'ordine di `1e-7` sull'obiettivo non
provano un miglioramento. A 0.90 e 0.92 il cap è raggiunto; la riduzione
osservata non misura direttamente la sensibilità del grafo. Gli altri sweep:

| `--axis` | Valori | Condizioni fisse e baseline |
| --- | --- | --- |
| `cap` | 75, 100, 125, 150, 175 | Correlazione 0.90; stessa baseline, il valore 125 riusa il punto 0.90 |
| `return` | 0.10, 0.20, 0.30, 0.40, 0.50 | Correlazione 0.88, tolleranza varianza 0.30; stessa baseline |
| `variance` | 0.10, 0.20, 0.30, 0.40, 0.50 | Correlazione 0.88, tolleranza rendimento 0.30; stessa baseline |
| `seed` | 40, 41, 42, 43, 44 | Configurazione ridotta fissa, correlazione 0.88; baseline sugli stessi dati di ogni punto |

Nei run osservati il tetto di 75 asset riduce del 70% il numero di variabili
rispetto al problema originale, con uno scostamento di circa +0.00026%.
Le due tolleranze superano entrambi i criteri in tutti i valori provati;
da 0.30 a 0.50 per la varianza il dominio conserva gli stessi 116 asset.
In appendice, i cinque seed superano i criteri con riduzioni da 53.6% a 58.0%.
L'avversione al rischio resta fissa a 2.5: è un parametro dell'obiettivo, non
dell'euristica. Lo sweep storico `--axis risk` resta disponibile nel runner,
ma non è incluso nel notebook.

Il notebook mostra per ogni asse riduzione, scostamento e conteggi di asset
prima e dopo il tetto, oltre a status e gap di entrambe le soluzioni. Su dati
fissi mostra anche la percentuale di asset comuni sull'unione dei domini
residui rispetto al punto centrale dell'asse. Se una baseline abbinata non
è confrontabile non viene sostituita da quella del centro. I punti sotto
il 50% restano visibili. Non si misurano interazioni tra
assi, robustezza statistica, vantaggio temporale o quantistico; non si
generalizza a Portfolio SR.

## 7. Note specifiche

Il grafo è ausiliario: correlazione o quasi duplicazione sono criteri euristici di ridondanza, non vincoli di incompatibilità del portafoglio originario. La riduzione non garantisce la conservazione dell'ottimo. La covarianza campionaria generata è semidefinita positiva per costruzione; l'interpretazione dell'avversione al rischio dipende dalla scala temporale e numerica dei dati.

## 8. Riferimenti

- H. Markowitz, [Portfolio Selection](https://doi.org/10.1111/j.1540-6261.1952.tb01525.x), 1952: formulazione media-varianza.
- R. Yalovetzky et al., [Quantum-Informed Portfolio Selection: An End-to-End Pipeline Validated on Trapped-Ion Hardware with Real Market Data](https://arxiv.org/abs/2607.01037), 2026: selezione di portafoglio tramite insiemi indipendenti su grafi di correlazione e riduzione ibrida quantistico-classica; approccio distinto dal modello media-varianza qui descritto.
- [SCIP Optimization Suite](https://www.scipopt.org/doc/html/): documentazione dei metodi di ottimizzazione intera e non lineare.
