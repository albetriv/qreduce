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

Portfolio MV usa un **generatore sintetico di rendimenti giornalieri**. La matrice
$R$ contiene $T$ sedute simulate (righe) e $n$ asset (colonne). Per il titolo
$i$ alla seduta $t$, il rendimento semplice in unità decimali è:

$$
R_{ti} = \alpha_i + \beta_i^{\mathrm{m}} M_t
         + \beta_{g(i)}^{\mathrm{c}} C_{g(i),t} + \varepsilon_{ti}.
$$

**Termini della formula.** Gli indici dei titoli e dei gruppi partono da zero.
Con $G$ gruppi, la posizione relativa del titolo è $p_i=i/(n-1)$ e quella
del gruppo è $q_g=g/(G-1)$, sostituita da $1/2$ quando $G=1$.
I valori in tabella sono arrotondati per leggibilità; il generatore usa la precisione originale.

| Termine | Valore o distribuzione | Frequenza o condivisione |
|---|---|---|
| $G$ — numero di gruppi | `max(1, n // 5)`, dove `//` è la divisione intera: **20** gruppi con 100 asset, **50** con 250, **100** con 500 | Fisso per istanza |
| $g(i)$ — gruppo del titolo | Assegnazione ciclica: resto di $i$ diviso per $G$ | Fisso per titolo |
| $\alpha_i$ — drift | $-0.0014 + 0.0028\,p_i$ | Fisso per titolo |
| $\beta_i^{\mathrm{m}}$ — beta di mercato | $0.3616 + 1.3533\,p_i$ | Fisso per titolo |
| $M_t$ — fattore di mercato | Normale: media $0$, deviazione standard $0.0127$ | Una estrazione per seduta, comune a tutti i titoli |
| $\beta_{g(i)}^{\mathrm{c}}$ — beta di gruppo | $0.4051 + 0.7031\,q_{g(i)}$ | Fisso per gruppo |
| $C_{g(i),t}$ — fattore di gruppo | Normale: media $0$, deviazione standard $0.01$ | Una estrazione per gruppo e seduta, comune ai titoli del gruppo |
| $\varepsilon_{ti}$ — rumore specifico | Normale: media $0$, deviazione standard $0.0133$ | Una estrazione per titolo e seduta |

**Statistiche di riferimento.** Calcolate per i seed da 0
a 999 inclusi, con 100 asset e 1.000 sedute a ogni seed. Per ciascun seed
si prendono le mediane delle medie e delle deviazioni standard campionarie
tra i 100 titoli. Correlazioni e quantili delle covarianze usano
le 4.950 coppie distinte, ciascuna una volta (diagonale esclusa). La tabella
riassume le statistiche così ottenute sui 1.000 seed; le covarianze sono
moltiplicate per 10.000 solo per leggibilità.

| Statistica giornaliera | Mediana sui seed | Minimo–massimo sui seed |
|---|---:|---:|
| Rendimento medio (mediana tra gli asset) | −0,0022% | −0,1595% – 0,1668% |
| Volatilità (mediana tra gli asset) | 2,0449% | 1,9848% – 2,1218% |
| Correlazione mediana tra gli asset | 0,3844 | 0,3499 – 0,4165 |
| Covarianza × 10.000, 50° percentile | 1,566 | 1,359 – 1,791 |
| Covarianza × 10.000, 95° percentile | 3,685 | 3,201 – 4,257 |
| Covarianza × 10.000, 99° percentile | 4,324 | 3,739 – 4,904 |

**Esempio di profili di rischio.** Un valore maggiore di `--risk-aversion`
penalizza di più la varianza. I profili usano la stessa istanza: 30 asset,
300 sedute simulate, seed di generazione 42, 5–15 titoli selezionati e peso
del 2–20% per ciascun titolo selezionato. SCIP (PySCIPOpt 5.7.1) è stato
eseguito senza riduzione: tutte le soluzioni hanno stato `optimal`, gap zero
e postcheck ammissibile sul problema originale.

| Profilo teorico | `--risk-aversion` | Rendimento atteso giornaliero | Volatilità giornaliera |
|---|---:|---:|---:|
| Conservativo | `8` | 0,0045% | 1,1020% |
| Moderatamente conservativo | `6` | 0,0227% | 1,2149% |
| Bilanciato | `4` | 0,0434% | 1,3757% |
| Dinamico | `2` | 0,0645% | 1,5927% |
| Aggressivo | `1` | 0,0645% | 1,5927% |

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
poetry run python -m qreduce.experiments.portfolio_mv --action run --help
poetry run python -m qreduce.experiments.portfolio_mv --action catalog-runs
```

Esempio classico a 500 asset con rendimenti giornalieri e un ID distinto
dalla baseline dello studio di stabilità:

```bash
poetry run python -m qreduce.experiments.portfolio_mv --action run \
  --run-id ptf_500_daily_example --asset-count 500 \
  --max-reduction-rounds 0
```

### Azioni remote

Per un nuovo run remoto specificare un numero positivo di round, ad esempio
`--max-reduction-rounds 1`. Un `--action run` con `--mis-solver-id ibm_cloud_qpu`,
`pasqal_cloud_emulator` o `aws_braket_hybrid` richiede il consenso esplicito
`--confirm-remote-submit`, ammesso solo per questi run. L'attesa locale
non cancella i job remoti.

Per Braket esiste anche `--action preflight --mis-solver-id aws_braket_hybrid`:
verifica la configurazione senza inviare job e non accetta ID del run,
consenso remoto, export o certificazione Lean. Usare l'aiuto contestuale per
preparare preflight, recupero o cancellazione senza contattare i provider:

```bash
poetry run python -m qreduce.experiments.portfolio_mv --action preflight --mis-solver-id aws_braket_hybrid --help
poetry run python -m qreduce.experiments.portfolio_mv --action recover --provider braket --help
poetry run python -m qreduce.experiments.portfolio_mv --action recover --provider ibm --help
poetry run python -m qreduce.experiments.portfolio_mv --action recover --provider pasqal --help
poetry run python -m qreduce.experiments.portfolio_mv --action cancel --provider braket --help
```

Per run, preflight e recupero Braket specificare `--asset-count`,
`--max-reduction-rounds` positivo e
le seguenti opzioni:

| Opzioni Braket | Significato |
|---|---|
| `--braket-device-arn`, `--braket-region` | ARN esplicito del dispositivo e regione AWS. |
| `--braket-remote-runtime-seconds`, `--braket-local-wait-seconds` | Limiti dell'esecuzione remota e dell'attesa locale. |
| `--braket-reps`, `--braket-max-evaluations` | Profondità QAOA e limite delle valutazioni (almeno `2 * reps + 2`). |
| `--braket-evaluation-shots`, `--braket-final-shots` | Shot per valutazione e campionamento finale. |

| Opzioni Braket facoltative | Significato |
|---|---|
| `--braket-profile` | Profilo AWS; se omesso si usa la catena credenziali dell’SDK. |
| `--braket-instance-type` | Tipo di istanza del job; default `ml.m5.large`. |
| `--braket-s3-prefix` | Prefisso degli artifact remoti; default `qreduce/braket`. |

- **Braket:** `recover` riusa l'ID e le impostazioni del run originale,
  incluse le opzioni di export se usate. Non richiede il consenso e non
  invia job. `--braket-publish-run-id` permette di pubblicare con un ID distinto.
  `cancel` è disponibile solo per Braket e richiede `--run-id`,
  `--braket-round-index` (da zero), `--braket-device-arn`, `--braket-region`
  e `--braket-remote-runtime-seconds` del run originale. Riutilizzare anche
  le eventuali opzioni non predefinite di profilo, istanza, prefisso S3 e radice.
- **IBM:** `recover` richiede `--run-id` e legge il journal sotto
  `--output-root` o da `--ibm-journal`. Si possono specificare
  `--ibm-round-index` (default 0), `--ibm-evaluation-index` oppure
  `--ibm-final`, e `--ibm-wait-timeout-seconds` (default 60).
  `--ibm-reconcile-job-id` riconcilia un invio incerto senza crearne uno nuovo.
- **Pasqal:** `recover` usa `--pasqal-reference` oppure `--pasqal-batch-id`
  con `--pasqal-project-id`, senza `--run-id`. Sono facoltativi
  `--pasqal-profile` e `--pasqal-timeout-seconds` (default 0: una sola lettura).

## 5. Parametri

### 5.1 Generali e generazione

| Opzione | Significato, valori e default |
|---|---|
| `--action` | Operazione da eseguire; default `run`. |
| `--confirm-remote-submit` | Consenso obbligatorio per un nuovo run remoto; vietato nelle altre azioni e nei run locali. |
| `-h`, `--help` | Mostra la guida ed esce. |
| `--run-id` | Identificatore non vuoto del run; obbligatorio. |
| `--log-config` | Percorso della configurazione YAML dei log; se omesso si usa `QREDUCE_LOG_CONFIG` oppure, se non impostata, `data/config/logging.yaml` se presente. |
| `--output-root` | Radice degli artifact; default `outputs/portfolio_mv`. |
| `--model-export` | Abilita l'export del modello; default disabilitato. |
| `--model-export-path` | Percorso esterno opzionale con estensione `.lp` o `.mps`; richiede `--model-export`, directory padre esistente e file non preesistente. |
| `--asset-count` | Intero almeno 6; default 30. |
| `--risk-aversion` | Reale finito strettamente positivo; default 1.0. |
| `--generation-seed` | Seed intero non negativo della generazione; default 42. |
| `--observation-count` | Numero di sedute simulate; intero almeno 10 volte il numero di asset, default il massimo tra 100 e 10 volte il numero di asset. |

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
| `--mis-solver-id` | Obbligatorio per un run con riduzione attiva: `dwave_simulated_annealing`, `pasqal_local`, `pasqal_cloud_emulator`, `ibm_local_simulator`, `ibm_cloud_qpu` o `aws_braket_hybrid`. Omettere per la baseline. |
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

La politica di riduzione controlla come QReduce seleziona gli asset da mantenere
nel dominio candidato a partire dai risultati del backend MIS.

Con `--num-source-mis-candidates`, QReduce ordina i candidati validi per
**peso MIS totale** decrescente (la somma dei pesi dei nodi inclusi, non dei
pesi di investimento). A parità contano, nell'ordine, il maggior numero di
nodi, la minore energia QUBO canonica e l'ID del campione in ordine crescente.
Ne seleziona fino al limite, rispettando la distanza minima di Jaccard se
configurata.

Ogni candidato selezionato (una delle soluzione MIS restituite e considerate, sono num-source-mis-candidates) dà un voto (+1) a ciascun asset che contiene,
indipendentemente da quante volte il backend ha restituito tale candidato. Gli asset
sono ordinati per numero di voti, poi per peso MIS totale medio dei candidati
in cui compaiono, peso del singolo nodo (tutti decrescenti) e ID dell'asset
(crescente). Con tale modalità di selezione, il voto premia gli asset presenti in più
combinazioni distinte, senza dare più peso ai candidati restituiti ripetutamente
dal backend. Rispetto all'uso di un solo MIS, può far emergere asset alternativi
senza aumentare il tetto del dominio. L'ordine fisso dei criteri rende la
classifica verificabile senza dover calibrare un punteggio composito. Il solver
classico resta libero di combinare gli asset mantenuti e di assegnare loro le
quote secondo l'obiettivo media-varianza. Resta il fatto che il consenso è però un criterio
euristico: un asset poco votato può essere utile al portafoglio, e la riduzione
non garantisce di conservare l'ottimo del problema originale. 
Qreduce tiene conto delle eventuali protezioni e applica
`--candidate-domain-max-items` all'unico dominio passato al solver classico:
aumentare il numero di candidati può cambiare quali asset entrano senza
aumentare il tetto.

| Opzione | Significato, valori e default |
|---|---|
| `--max-reduction-rounds` | Intero non negativo; default `0`. Zero disabilita la riduzione, valori maggiori di 1 consentono più round. |
| `--candidate-domain-min-items` | Minimo di elementi nel dominio candidato, intero non negativo; default 1. |
| `--candidate-domain-max-items` | Massimo di elementi nel dominio candidato, intero non negativo non inferiore al minimo; default il massimo tra 3 e la parte intera inferiore dei tre quinti del numero di asset. |
| `--num-source-mis-candidates` | Numero massimo di candidati MIS validi da aggregare in un unico dominio per round, intero almeno 1; default 1. Non modifica il numero di letture del backend. |
| `--min-reduction-ratio` | Rapporto minimo di riduzione, reale finito tra 0 e 1; default 0.1. |
| `--target-binary-variables` | Obiettivo sul numero di variabili binarie, intero non negativo; default 3. |
| `--max-end-to-end-runtime-seconds` | Limite temporale complessivo condiviso, reale finito non negativo; default 60.0 secondi, 0 senza limite complessivo. |
| `--recovery-policy-on-domain-too-small` | Politica per dominio troppo piccolo: `fail` (default) o `retry_with_larger_domain`. |
| `--recovery-policy-on-infeasible` | Politica per problema non fattibile: `fail` (default) o `retry_with_larger_domain`. |
| `--max-recovery-attempts` | Numero massimo di tentativi, intero non negativo; default 0. Se positivo richiede almeno una politica diversa da `fail`. |

### Certificazione Lean

Con `--max-absolute-loss`, QReduce adotta solo il **testimone razionale verificato**
del portafoglio. Per il problema di minimizzazione, Lean ricava `U` dal testimone
ammissibile nel dominio ridotto e verifica un limite inferiore globale `L` per
il problema originale:

```text
L <= ottimo_originale <= ottimo_ridotto <= U
adozione se U - L <= soglia
```

La stessa prova limita anche la perdita del dominio. Non occorre risolvere il
problema originale né dimostrare l'ottimalità sul residuo. Se il divario supera
la soglia, il limite è **insufficiente per certificare**: non dimostra che la
perdita effettiva sia fuori soglia.

#### Flusso Python / Lean

[Apri il diagramma di flusso dettagliato QReduce–Lean (SVG)](./portfolio-mv-qreduce-lean.svg)

1. Python riduce il dominio e avvia un solo solve residuo. Controlla fattibilità
   numerica e corrispondenza con i fixing, poi ricostruisce un portafoglio esatto.
2. Il REPL Lean verifica il testimone, il rispetto delle esclusioni e l'evidenza
   duale riferita al modello originale. Il percorso di produzione verifica la
   covarianza con il controllo Gram scalato. Lean calcola `U`, `L` e il divario
   in aritmetica razionale esatta e confronta il divario con la soglia (inclusa
   l'uguaglianza).
3. Python adotta il testimone se la verifica lo autorizza entro la scadenza.
   Non ci sono reinserimenti, altri solve o adozione euristica di ripiego.

Il payload contiene il modello originale (ordine degli asset, covarianza,
rendimenti, avversione al rischio, vincoli), le esclusioni, i pesi `x`, le
selezioni `delta`, la soglia ed evidenza duale (fattore Gram, minorante affine,
moltiplicatori e offset). Non contiene bound o perdite dichiarati dal chiamante.
I razionali del REPL sono stringhe `numeratore/denominatore`. La verifica usa i
valori esatti dei coefficienti binari di Python, non i decimali prima della
conversione. Estrazione, parser, trasporto, compilatore e runtime restano
fidati; il solver numerico non costituisce la prova.

Un timeout del solver non impedisce l'adozione se c'è un incumbent utilizzabile
che supera post-check, ricostruzione e verifica entro le scadenze. Il motivo di
arresto resta registrato e la certificazione non rende il portafoglio ottimo.
Un timeout senza candidato, una ricostruzione fallita, una scadenza complessiva
esaurita e un errore del verificatore hanno diagnosi distinte.
I limiti del solver e del run sono entrambi di 60 secondi per default: se il
solver usa tutto il tempo residuo, Lean non può certificare l'incumbent. Imposta
un limite del solver più breve del budget complessivo, lasciando margine anche
per la riduzione. Il cap della certificazione limita la fase, ma non le riserva tempo.

#### CLI e UIX

| Opzione | Significato |
|---|---|
| `--max-absolute-loss` | Attiva la certificazione con una soglia decimale finita e strettamente positiva, nelle unità dell'obiettivo MV (non in percentuale). |
| `--certification-time-limit-seconds` | Cap facoltativo per generazione e verifica, incluso l'avvio del REPL ma escluso il solve. Richiede la soglia; zero o omissione non aggiungono un limite. La scadenza complessiva resta applicabile. |

La certificazione è disponibile nell'azione `run` con un solo round, senza
recovery, export del modello residuo o Braket. Senza richiesta il run non avvia
Lean. Nella UIX, aprire **02 · Riduzione**, attivare **Abilita certificazione
matematica** e impostare la soglia. Con la casella disattivata il comando non
include opzioni di certificazione.

Preparare la venv con il gruppo `experiments` e Lean 4.37.1 con `lake` nel
PATH. Se si dispone già di un REPL compilato con Lean 4.24.0, ricompilarlo
prima di usare la certificazione. Il run non esegue build o download. Per
usare una build fidata alternativa, impostare `QREDUCE_LEAN_PROJECT` sulla
directory assoluta del progetto Lean.

```powershell
Push-Location lean
lake build
Pop-Location
```

Esempio nella venv attiva, con un identificatore di run nuovo:

```powershell
python -m qreduce.experiments.portfolio_mv --action run --run-id mv_lean_01 --asset-count 12 `
  --mis-solver-id dwave_simulated_annealing --max-reduction-rounds 1 `
  --classical-time-limit-seconds 10 --max-end-to-end-runtime-seconds 60 `
  --max-absolute-loss 1 --certification-time-limit-seconds 30
python -m qreduce.experiments.portfolio_mv --action catalog-runs
```

La CLI restituisce un codice non nullo se non c'è adozione. La scheda UIX
**05 · Confronto** mostra un solo verdetto e separa i bound verificati dalla
differenza osservata rispetto alla baseline.

#### Artefatti e benchmark

In `run_result.json`, `metrics.certification.adopted` è il verdetto. I dettagli
includono `verification_status`, `diagnostic`, `solver_terminal_reason` e, se
verificati, `upper_bound`, `lower_bound` e `gap` come stringhe razionali esatte.
Solo se adottato, `metrics.certification.witness` contiene il portafoglio
ufficiale (`asset_ids`, `x`, `delta`). Il `classical_result` di primo livello è
una proiezione in virgola mobile per l'interoperabilità e non eredita la prova.
Se la proiezione non supera il post-check, viene omessa senza revocare l'adozione
del testimone esatto: il run è `partial_success`, il post-check della proiezione
pubblicabile è `unavailable` e `metrics.float_projection_failure_reasons`
riporta i motivi.
I dati numerici originari del solve restano nell'audit del round.

Viene salvato al massimo un `certificate.json`, indicizzato per SHA-256 nel
manifest. Un file può esistere anche per un bound verificato ma insufficiente:
la presenza non implica adozione. `certificate_bytes` è la dimensione del file;
`startup_seconds` è incluso nel tempo di verifica; `verifier_sha256` identifica
il binario locale, senza attestarne la provenienza.

Su istanze piccole, il benchmark può risolvere separatamente il problema
originale come riferimento e distinguere perdita del dominio, perdita del
portafoglio e conservatività del bound. Queste misure non entrano nella
produzione. Per il contesto, si vedano i [riferimenti sulla certificazione e verifica formale](#certificazione-e-verifica-formale).

### Logging del verificatore Lean

Il verificatore Lean scrive eventi di fase su un file di log separato, indipendente
dal log Python di QReduce. Il logger è configurabile tramite JSON e non interferisce
con il protocollo JSON `stdin`/`stdout` del REPL.

**Configurazione.** Il REPL cerca la configurazione con questa precedenza:

1. Se la variabile d'ambiente `QREDUCE_LEAN_LOG_CONFIG` è impostata, carica il
   JSON dal percorso assoluto indicato. Se il file non esiste o non è valido,
   emette una diagnostica su `stderr` e procede senza logging.
2. Altrimenti cerca `data/config/lean-logging.json` nella radice del checkout
   relativa al binario. Se non disponibile, prosegue senza logging.

**File di configurazione.** La configurazione di default scrive su `logs/lean-verifier.log`:

```json
{
  "level": "info",
  "file": "../../logs/lean-verifier.log"
}
```

| Chiave | Significato |
|---|---|
| `level` | Livello minimo: `trace`, `debug`, `info`, `warn`, `error`. |
| `file` | Percorso del file di log. Se relativo, è interpretato rispetto alla directory del JSON. |

**Eventi registrati.** A livello `info` sono registrati: avvio e chiusura del REPL,
inizio del controllo matematico (`check_start`) e verdetto con durata. A livello
`debug` sono aggiunti: inizio e fine della decodifica del certificato, inizio e
fine della preparazione del fattore scalato. Ogni evento include timestamp monotono,
fase, operazione e, dove applicabile, ID richiesta e durata in millisecondi.

Il file è scritto in append con flush dopo ogni evento. Un evento di inizio controllo
è leggibile **prima** del verdetto, anche se il checker impiega minuti. Non sono
previsti aggiornamenti periodici durante il calcolo.

**Comportamento invariante.** Con logger attivo o disattivo, le stesse richieste
producono le stesse risposte JSON. Il log è distinto da `qreduce.log` e segue
una configurazione propria.

## 6. Directory degli artifact

La radice predefinita è `outputs/portfolio_mv`; `--output-root` la sostituisce.
Il manifest usa lo schema `1.1`. Per nuovi studi usare nuovi ID: non
sovrascrivere gli artefatti storici e non usarli come punti di uno sweep
giornaliero, anche se il loro schema è ancora leggibile.

Nel confronto UIX, l'asse qualità usa l'obiettivo ricalcolato dal post-check
nel verso registrato. Gli altri assi usano i conteggi finali delle variabili
logiche libere e il timer della fase classica finale, che include preparazione
e costruzione del modello. L'end-to-end è solo nei dettagli; i dati mancanti
non sono sostituiti da conteggi di ticker o da altre durate. Con solver classici
diversi o un timeout in almeno una fase classica, il confronto temporale è omesso.

Nei dettagli del confronto, accanto alla cardinalità del portafoglio, le righe
**Investimento minimo** e **Investimento massimo** mostrano i limiti di peso
per asset selezionato letti da `lower_bounds` e `upper_bounds` in `problem.json`.
Un limite uniforme è mostrato come valore singolo, con la differenza tra run
se entrambi i valori sono uniformi. Se varia per asset è mostrato come
intervallo; se non è disponibile è indicato come **Dato non registrato**.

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

### Certificazione e verifica formale

Questi lavori sono riferimenti di confronto, non dipendenze del checker di QReduce.

- C. Song et al., [LeanVIPR: A Formally Verified Certificate Checker for Exact Mixed-Integer Programming](https://hocdot.github.io/assets/papers/song2026leanvipr.pdf), 2026: separa la produzione dei certificati dal loro controllo in Lean 4. LeanVIPR verifica certificati VIPR per la programmazione lineare mista intera; QReduce usa evidenze proprie per il modello quadratico di Portfolio MV.
- A. Bentkamp, R. Fernández Mir e J. Avigad, [Verified Reductions for Optimization](https://arxiv.org/abs/2301.09347), 2023: formalizza in Lean la correttezza di riformulazioni di problemi di ottimizzazione. QReduce verifica invece un limite sulla perdita di obiettivo dovuta a una restrizione del dominio, senza richiedere che la perdita sia nulla.
- A. Hoen et al., [Certifying MIP-based Presolve Reductions for 0-1 Integer Linear Programs](https://arxiv.org/abs/2401.09277), 2024: usa VeriPB per certificare riduzioni di presolve che preservano il valore ottimo di programmi lineari binari. QReduce non usa VeriPB e può certificare una restrizione del MIQP anche con perdita ammessa positiva.
