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
  indipendentemente. Un minimo omesso equivale a $0$
  e un massimo omesso a $n$. La cardinalità conta le selezioni, non i pesi positivi.
- **Problema ridotto.** Per ogni asset escluso, sia il peso sia la selezione
  sono fissati a zero. CPLEX e SCIP sostituiscono questi valori dal manifest
  cumulativo prima di costruire il modello nativo e li reinseriscono prima
  del post-check. L'export è quello del modello compatto; l'audit del risultato
  distingue le sue dimensioni da quelle native (che in SCIP includono
  l'epigrafo quadratico). L'equivalenza vale a fissaggi invariati.

### Origine dei dati

La CLI genera dati sintetici e non usa dati di mercato storici. Il generatore
costruisce una matrice $R$ con $T$ osservazioni (righe) e $n$ asset (colonne).
Per l'asset $i$ all'osservazione $t$, il rendimento è:

$$
R_{ti} = \alpha_i + \beta_i^{\mathrm{m}} M_t
         + \beta_i^{\mathrm{c}} C_{g(i),t} + \varepsilon_{ti}.
$$

- $M_t$ è il fattore di mercato, condiviso da tutti gli asset;
  $C_{g(i),t}$ è il fattore del gruppo a cui appartiene l'asset $i$;
  $\varepsilon_{ti}$ è il rumore specifico dell'asset (rumore idiosincratico). Le tre componenti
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
colonna e la covarianza campionaria $\Sigma$ con denominatore $T-1$.

I notebook dei rendimenti sintetici usano come riferimento due run locali:

- [250 asset](../../notebooks/experiments/portfolio_mv/ptf_250_data.ipynb):
  `outputs/portfolio_mv/ptf_250_classic` (2.500 osservazioni, 50 cluster, seed 42).
- [500 asset](../../notebooks/experiments/portfolio_mv/ptf_500_data.ipynb):
  `outputs/portfolio_mv/ptf_500_classic` (5.000 osservazioni, 100 cluster, seed 42).

Entrambi leggono la politica salvata, rigenerano la matrice con lo stesso
generatore e verificano medie e covarianza contro `problem.json`, senza eseguire
il solver. Richiedono gli artefatti del rispettivo run e il gruppo Poetry `notebooks`.

Il generatore NumPy `PCG64` è inizializzato con `--generation-seed`. Per
rigenerare gli stessi dati con la stessa politica, si mantengono invariati
il seed, `--asset-count` e `--observation-count` (vedere [§ 5.1](#51-generali-e-generazione)).

**Scala temporale.** Con la parametrizzazione predefinita, ogni riga può essere
interpretata come uno scenario sintetico di rendimenti a un anno. L'orizzonte
annuale è una convenzione motivata dall'ordine di grandezza dei dati, non una
frequenza imposta dal generatore né una calibrazione su rendimenti storici.

Con i parametri di default (30 asset e 300 osservazioni) sono stati analizzati
1.000 seed, da 0 a 999 inclusi. Per ogni seed si è calcolata la media e la
deviazione standard campionaria dei rendimenti di ciascun asset, poi si è presa
la mediana tra i 30 asset per ciascuna statistica. La tabella riassume queste
mediane sui 1.000 seed, esprimendo i rendimenti in percentuale (`0.10` = 10%).

| Statistica per osservazione (mediana tra gli asset) | Mediana sui seed | Minimo–massimo sui seed |
|---|---:|---:|
| Rendimento medio | 9,95% | 6,75%–12,63% |
| Volatilità | 16,62% | 14,69%–18,83% |

**Esempio di profili di rischio.** I profili illustrano come cambia il
compromesso tra rendimento atteso e varianza al variare di `--risk-aversion`:
un valore maggiore penalizza di più la varianza.

| Profilo teorico | `--risk-aversion` | Esempio di rendimento atteso | Esempio di volatilità |
|---|---:|---:|---:|
| Conservativo | `8` | 7,18% | 13,14% |
| Moderatamente conservativo | `6` | 9,91% | 14,49% |
| Bilanciato | `4` | 13,75% | 16,86% |
| Dinamico | `2` | 14,89% | 17,85% |
| Aggressivo | `1` | 15,12% | 18,40% |

## 3. Costruzione del grafo di riduzione

### Nodi e pesi

Sia $I$ l'insieme iniziale degli asset e $I_r\subseteq I$ l'insieme degli
asset ancora disponibili al round $r$. Il grafo ha un nodo per ogni asset
in $I_r$. Per le istanze sintetiche il generatore calcola il punteggio di
ritenzione $s_i$ usando il rendimento atteso positivo e la **varianza**
$v_i=\Sigma_{ii}$:

$$
s_i = \frac{\max(\mu_i,0)}{v_i}, \qquad s_{\max}=\max_{k\in I}s_k.
$$

Il peso del nodo è:

$$
w_i = \begin{cases}
s_i/s_{\max}, & s_{\max}>10^{-12},\\
1, & s_{\max}\leq 10^{-12}.
\end{cases}
$$

Il massimo è calcolato sull'istanza iniziale: i pesi non sono rinormalizzati
quando il dominio si restringe.

### Criteri per gli archi

Un arco segnala una possibile ridondanza tra due asset. Per ogni coppia
distinta $i,j\in I_r$ si usano la correlazione $\rho_{ij}$ e, in modalità
`near_duplicate`, le differenze relative di rendimento e varianza
$d^\mu_{ij}$ e $d^v_{ij}$. Il termine $\epsilon=10^{-12}$ evita denominatori
troppo piccoli nelle differenze relative:

$$
\rho_{ij}=\frac{\Sigma_{ij}}{\sqrt{v_i v_j}}, \qquad
d^\mu_{ij}=\frac{|\mu_i-\mu_j|}{\max(|\mu_i|,|\mu_j|,\epsilon)}, \qquad
d^v_{ij}=\frac{|v_i-v_j|}{\max(v_i,v_j,\epsilon)}.
$$

Nel round $r$, l'arco $\{i,j\}$ è presente se e solo se vale la condizione
della modalità scelta:

$$
\begin{aligned}
\texttt{correlation\_only}:\quad & |\rho_{ij}|\geq \tau_\rho,\\
\texttt{near\_duplicate}:\quad & |\rho_{ij}|\geq \tau_\rho
\quad\text{e}\quad d^\mu_{ij}\leq \tau_\mu
\quad\text{e}\quad d^v_{ij}\leq \tau_v.
\end{aligned}
$$

- **$\tau_\rho$ (`--correlation-threshold`, default `0.90`)** è la soglia
  minima sulla correlazione **in valore assoluto**: sia `-0.95` sia `0.95`
  superano la soglia predefinita.
- **$\tau_\mu$ (`--near-duplicate-max-relative-return-difference`, default `0.10`)**
  è la differenza relativa massima di rendimento.
- **$\tau_v$ (`--near-duplicate-max-relative-variance-difference`, default `0.10`)**
  è la differenza relativa massima di varianza.

`near_duplicate` è la modalità predefinita.

### Ruolo del MWIS

Sia $E_r$ l'insieme degli archi del round. Il MWIS (*maximum-weight independent
set*) cerca un sottoinsieme $A$ di nodi senza archi interni:

$$
\max_{A\subseteq I_r}\ \sum_{i\in A}w_i
\qquad \text{soggetto a}\qquad
\{i,j\}\notin E_r\quad \forall i,j\in A,\ i\neq j.
$$

Il risultato orienta la scelta degli asset candidati al MIQP residuo, senza
imporne la selezione.
Gli archi non sono vincoli del portafoglio originale e la riduzione non
garantisce di conservarne l'ottimo. La baseline non usa il grafo.

## 4. CLI unificata

```bash
poetry run python -m qreduce.experiments.portfolio_mv --help
```

## 5. Parametri

### 5.1 Generali e generazione

| Opzione | Significato, valori e default |
|---|---|
| `-h`, `--help` | Mostra la guida ed esce. |
| `--run-id` | Identificatore non vuoto del run; obbligatorio. |
| `--log-config` | Percorso della configurazione YAML dei log; se omesso si usa `QREDUCE_LOG_CONFIG` oppure, se non impostata, `data/config/logging.yaml` se presente. |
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

### 5.4 Solver

| Opzione | Significato, valori e default |
|---|---|
| `--mis-solver-id` | Obbligatorio con riduzione attiva: `dwave_simulated_annealing`, `pasqal_local`, `pasqal_cloud_emulator`, `ibm_local_simulator`, `ibm_cloud_qpu`. Omettere per la baseline. Il sottocomando `braket` seleziona direttamente il proprio backend. |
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
| `--mis-chain-strength` | Override finito e maggiore di zero, ammesso soltanto con riduzione attiva, `dwave_simulated_annealing` e profilo `pegasus_p16` o `zephyr_z12`. Omesso: Auto bilanciato (`0.375 * lambda_edge` effettiva del QUBO); per riprodurre un run storico, usare il valore effettivo registrato. |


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

## 6. Directory degli artifact

La radice predefinita è `outputs/portfolio_mv`; `--output-root` la sostituisce.
Il manifest usa lo schema `1.1`. I run in formato dismesso vanno rigenerati.

Nel confronto UIX, l'asse qualità usa l'obiettivo ricalcolato dal post-check
nel verso registrato. Gli altri assi usano i conteggi finali delle variabili
logiche libere e il timer della fase classica finale, che include preparazione
e costruzione del modello. L'end-to-end è solo nei dettagli; i dati mancanti
non sono sostituiti da conteggi di ticker o da altre durate. Con solver classici
diversi o un timeout in almeno una fase classica, il confronto temporale è omesso.

## 7. Note specifiche

Portfolio MV formula il MIQP e fornisce l'adapter per grafo e fissaggi. Con
zero round risolve il modello completo.

La covarianza campionaria generata è semidefinita positiva per costruzione;
l'interpretazione dell'avversione al rischio dipende dalla scala temporale e
numerica dei dati.

## 8. Riferimenti

- H. Markowitz, [Portfolio Selection](https://doi.org/10.1111/j.1540-6261.1952.tb01525.x), 1952: formulazione media-varianza.
- R. Yalovetzky et al., [Quantum-Informed Portfolio Selection: An End-to-End Pipeline Validated on Trapped-Ion Hardware with Real Market Data](https://arxiv.org/abs/2607.01037), 2026: selezione di portafoglio tramite insiemi indipendenti su grafi di correlazione e riduzione ibrida quantistico-classica; approccio distinto dal modello media-varianza qui descritto.
- [SCIP Optimization Suite](https://www.scipopt.org/doc/html/): documentazione dei metodi di ottimizzazione intera e non lineare.
