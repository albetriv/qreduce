# Esperimento portfolio Sharpe ratio

## 1. Descrizione del problema

Si scelgono i pesi long-only di un portafoglio a partire da prezzi adjusted
close, ticker e settori. Si massimizza il rapporto tra rendimento atteso e
volatilità, rispettando il budget di investimento unitario e i limiti di peso condizionati a
una selezione binaria per asset. Il minimo per titolo è nullo per default;
cardinalità minima, cardinalità massima e limiti settoriali sono facoltativi.
Le medie e la covarianza sono stimate dai rendimenti e
annualizzate. Il tasso privo di rischio è fissato a zero.

## 2. Formulazione matematica

Sia $I=\{1,\ldots,n\}$ l'insieme degli asset e $S$ l'insieme dei settori
con limiti configurati. Per ciascun settore $s\in S$, $I_s$ è l'insieme dei
suoi asset e $L_s$ e $H_s$ sono i limiti di esposizione. Per il titolo $i$,
$x_i$ è il peso, $\delta_i$ la selezione e $0\leq l_i\leq u_i$ i limiti di
investimento. I rendimenti attesi $\mu_i>0$ e le covarianze $\Sigma_{ij}$
sono annualizzati; $\Sigma$ è semidefinita positiva. $K_{\min}$ e $K_{\max}$
sono i limiti di cardinalità.

Per portafogli a varianza positiva, con tasso privo di rischio nullo:

$$
\begin{alignedat}{2}
\max_{x,\delta}\quad & \frac{\mu^T x}{\sqrt{x^T\Sigma x}} \\
\text{soggetto a}\quad & \sum_{i\in I}x_i = 1, \\
& l_i\delta_i \leq x_i \leq u_i\delta_i, &&\qquad i\in I, \\
& K_{\min} \leq \sum_{i\in I}\delta_i \leq K_{\max}, &&\qquad \text{(limiti facoltativi)}, \\
& L_s \leq \sum_{i\in I_s}x_i \leq H_s, &&\qquad s\in S, \\
& x_i\geq 0,\quad \delta_i\in\{0,1\}, &&\qquad i\in I.
\end{alignedat}
$$

- **Limiti per titolo.** Con $\delta_i=0$ il peso è nullo; con $\delta_i=1$
  valgono i limiti del titolo. La CLI imposta limiti uniformi: minimo
  predefinito $0$, massimo $1$.
- **Cardinalità.** Ogni asset ha una binaria anche in assenza di vincoli di
  cardinalità. Con $l_i=0$ si può selezionare un titolo a peso zero: la
  cardinalità conta le selezioni, non le posizioni investite. I due limiti sono
  indipendenti; nella formula, gli estremi omessi valgono implicitamente $0$
  e $n$. Minimo e massimo uguali impongono una cardinalità esatta.
- **Settori.** Il minimo e il massimo di esposizione si applicano alla somma
  dei pesi del settore. Un estremo omesso vale $0$ per il minimo o $1$ per
  il massimo. Se non sono configurati limiti settoriali, $S$ è vuoto.

### Modello trasformato

Si applica una trasformazione del problema originale riscalando tutti i pesi con lo stesso fattore, in modo che il numeratore dello Sharpe diventi 1, e portare la varianza dal denominatore al numeratore cambiando la ricerca dell'ottimo da max a min. 
Ponendo $x_{\mathrm{scale}}=1/(\sum_{i\in I}\mu_i x_i)>0$ e
$x_{\mathrm{scaled},i}=x_{\mathrm{scale}}x_i$, si ottiene il MIQP seguente.
Indichiamo con $\mu_{\min}$ e $\mu_{\max}$ il minimo e il massimo dei
rendimenti attesi e con $x_{\mathrm{scale},\max}=1/\mu_{\min}$ il limite
superiore del fattore di scala.

$$
\begin{alignedat}{2}
\min_{x_{\mathrm{scaled}},x_{\mathrm{scale}},\delta}\quad
& x_{\mathrm{scaled}}^T\Sigma x_{\mathrm{scaled}} \\
\text{soggetto a}\quad & \mu^T x_{\mathrm{scaled}} = 1, \\
& \sum_{i\in I}x_{\mathrm{scaled},i} = x_{\mathrm{scale}}, \\
& 1/\mu_{\max} \leq x_{\mathrm{scale}} \leq x_{\mathrm{scale},\max}, \\
& 0 \leq x_{\mathrm{scaled},i} \leq u_i x_{\mathrm{scale}}, &&\qquad i\in I, \\
& x_{\mathrm{scaled},i} \leq u_i x_{\mathrm{scale},\max}\delta_i, &&\qquad i\in I, \\
& x_{\mathrm{scaled},i} \geq l_i\bigl(x_{\mathrm{scale}}-x_{\mathrm{scale},\max}(1-\delta_i)\bigr),
  &&\qquad i\in I,\ l_i>0, \\
& K_{\min} \leq \sum_{i\in I}\delta_i \leq K_{\max}, &&\qquad \text{(limiti facoltativi)}, \\
& L_s x_{\mathrm{scale}} \leq \sum_{i\in I_s}x_{\mathrm{scaled},i} \leq H_s x_{\mathrm{scale}}, &&\qquad s\in S, \\
& \delta_i\in\{0,1\}, &&\qquad i\in I.
\end{alignedat}
$$

Le binarie non sono scalate, quindi i vincoli di cardinalità non cambiano.
Il collegamento superiore con la binaria si applica anche con minimo nullo;
quello inferiore serve solo se il minimo del titolo è positivo. La
trasformazione preserva le coppie ammissibili di pesi e selezioni; il modello
risolto è un MIQP anche senza minimi o cardinalità. La baseline risolve il
modello completo. Dopo la riduzione, si risolve lo stesso MIQP con il peso
scalato e la binaria degli esclusi fissati a zero; i titoli trattenuti restano
candidati, non selezioni obbligatorie.

I pesi originali si ricavano come $x_i=x_{\mathrm{scaled},i}/x_{\mathrm{scale}}$.
Se il valore ottimo $v$ dell'obiettivo trasformato è positivo, lo Sharpe è
$1/\sqrt v$. Una covarianza semidefinita può
ammettere varianza nulla: in tal caso il rapporto e questa ricostruzione dello
Sharpe non sono matematicamente definiti. La metrica implementata restituisce
zero quando la volatilità calcolata non è positiva. Nei risultati, lo Sharpe
ricostruito, da massimizzare, è distinto dal gap del MIQP effettivamente risolto.
L'ottimalità del residuo non certifica quella del problema originale.

Prima della traduzione per CPLEX o SCIP, il preparatore sostituisce i pesi
scalati e le selezioni fissati dal manifest cumulativo. Le righe di asset
esclusi che dipendono ancora da `x_scale` restano nel modello. L'export
contiene il modello nativo compatto; gli artifact riportano dimensioni
prima/dopo e mappa per ricostruire la soluzione completa. Il risultato è
equivalente al MIQP con gli stessi fissaggi, non al problema senza riduzione.

Il riscalamento non cambia né il grafo né il problema MWIS, che rimangono impostato sulle variabili di selezione e non sui pesi dei titoli.

### Origine dei dati

L'esperimento usa prezzi giornalieri di chiusura rettificati dei singoli titoli
dell'S&P 500, provenienti da Yahoo Finance. Lo storico di riferimento va dal
2 gennaio 2020 al 30 giugno 2026 e può essere ristretto a una finestra di date.

Nella finestra scelta, i rendimenti sono calcolati tra sedute consecutive:
logaritmici per impostazione predefinita, oppure semplici. La media campionaria
e la covarianza sono annualizzate con un fattore pari a 252 per impostazione
predefinita. Il modello ammette solo i titoli con rendimento medio campionario
annualizzato superiore a `1e-12`: la positività riguarda la stima storica,
non il rendimento futuro.

## 3. Costruzione del grafo di riduzione

### Nodi e pesi

Sia $I$ l'insieme iniziale degli asset idonei del problema e $I_r\subseteq I$
l'insieme degli asset ancora disponibili al round $r$. Il grafo ha un nodo
per ogni asset in $I_r$. Con tasso privo di rischio nullo, il punteggio $s_i$
è lo Sharpe individuale: il rendimento atteso diviso per la **volatilità**
$\sqrt{v_i}$, dove $v_i=\Sigma_{ii}$ è la varianza. Poiché i rendimenti
attesi degli asset idonei sono positivi, i pesi sono:

$$
s_i = \frac{\mu_i}{\sqrt{v_i}}, \qquad
s_{\max}=\max_{k\in I}s_k, \qquad
w_i = \frac{s_i}{s_{\max}}.
$$

Il massimo è calcolato sull'insieme iniziale: i pesi non sono rinormalizzati
quando il dominio si restringe. Il punteggio valuta il titolo da solo: non è
il suo contributo allo Sharpe del portafoglio.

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

Nelle due modalità storiche, nel round $r$ l'arco $\{i,j\}$ è presente
se e solo se vale la condizione corrispondente:

$$
\begin{aligned}
\texttt{correlation\_only}:\quad & \rho_{ij}\geq \tau_\rho,\\
\texttt{near\_duplicate}:\quad & \rho_{ij}\geq \tau_\rho
\quad\text{e}\quad d^\mu_{ij}\leq \tau_\mu
\quad\text{e}\quad d^v_{ij}\leq \tau_v.
\end{aligned}
$$

- **$\tau_\rho$ (`--correlation-threshold`, default `0.80`)** è la soglia
  minima sulla correlazione **con segno**: una correlazione negativa non
  crea un arco, anche se forte in valore assoluto.
- **$\tau_\mu$ (`--near-duplicate-max-return-diff`, default `0.15`)**
  è la differenza relativa massima di rendimento.
- **$\tau_v$ (`--near-duplicate-max-variance-diff`, default `0.15`)**
  è la differenza relativa massima di varianza.

`near_duplicate` è la modalità predefinita.

#### Clique di sostituibilità (`substitution_cliques`)

Per una coppia con rendimenti attesi positivi `mu_i`, `mu_j`:

```text
a_i = Sigma_ii / mu_i^2
a_j = Sigma_jj / mu_j^2
b_ij = Sigma_ij / (mu_i * mu_j)
D_ij = max(a_i + a_j - 2 * b_ij, 0) / (a_i + a_j)
```

I due nodi possono stare nella stessa clique solo se distanza valida non superiore alla soglia,
dello stesso settore se almeno uno dei settori ha un minimo positivo o un
massimo inferiore a 1, e per cui valgono entrambi i controlli locali di
capacità (tolleranza assoluta `1e-7`):

```text
x_ref_i + x_ref_j * mu_j / mu_i <= u_i
x_ref_j + x_ref_i * mu_i / mu_j <= u_j
```

Le coppie ammissibili sono visitate per distanza crescente, a parità per
ticker. Due gruppi distinti si fondono solo se ogni coppia incrociata è
ammissibile e la dimensione risultante non supera il limite. Si emettono
esclusivamente gli archi interni alle clique disgiunte. Il MWIS può quindi
selezionare al massimo un nodo per clique in ciascun campione indipendente.
Non è un vincolo del portafoglio originale, né una garanzia sull'ottimo.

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
poetry run python -m qreduce.experiments.portfolio_sr --help
```

## 5. Parametri

### 5.1 Esecuzione e dati

| Parametro | Significato, valori e default |
|---|---|
| `-h`, `--help` | Mostra l'aiuto ed esce. |
| `--run-id` | Identificativo della run; obbligatorio. |
| `--log-config` | Percorso della configurazione YAML dei log; se omesso si usa `QREDUCE_LOG_CONFIG` oppure, se non impostata, `data/config/logging.yaml` se presente. |
| `--output-root` | Radice degli artifact; default `outputs/portfolio_sr`. |
| `--model-export` | Abilita l'esportazione del modello classico residuo; disabilitata per default. |
| `--model-export-path` | Percorso personalizzato di export `.lp` o `.mps`; richiede `--model-export`. Se omesso si usa il percorso predefinito. |
| `--csv-path` | CSV dei prezzi; default `data/yahoo/SP500.csv`. |
| `--asset-count` | Numero intero positivo di asset; mutuamente esclusivo con `--explicit-tickers`. Se entrambi omessi, 50. |
| `--explicit-tickers` | Lista di ticker separati da virgola, non vuoti e senza duplicati; alternativa a `--asset-count`. |
| `--start-date`, `--end-date` | Estremi opzionali della finestra, date ISO `YYYY-MM-DD`. |
| `--return-convention` | Rendimento `simple` o `log`; default `log`. |
| `--annualization-factor` | Fattore intero positivo di annualizzazione; default 252. |
| `--selection-order` | Ordine di selezione: `alphabetical` (default), `sharpe_descending` o `random`. |
| `--random-seed` | Seed intero opzionale per la selezione casuale. |

### 5.2 Vincoli e grafo

| Parametro | Significato, valori e default |
|---|---|
| `--upper-bound` | Limite uniforme per asset, finito e positivo; default 1.0. Valori maggiori di 1 sono ammessi ma ridondanti. |
| `--lower-bound` | Peso minimo uniforme per titolo selezionato: finito, tra 0 e 1 e non superiore a ogni upper bound; default 0.0. Un peso è zero oppure almeno il minimo, anche senza cardinalità. |
| `--min-selected-assets` | Minimo di asset selezionati, intero tra 0 e il numero di asset idonei del problema. Zero equivale all'omissione. Non può superare il massimo, se presente. |
| `--max-selected-assets`, `--max-positions` | Massimo di asset selezionati, intero positivo non superiore al numero di asset del problema. Omesso: nessun massimo. `--max-positions` è l'alias di compatibilità; se si usano entrambe le opzioni i valori devono coincidere. |
| `--risk-free-rate` | Tasso privo di rischio; default 0.0, unico valore attualmente accettato. |
| `--sector-min`, `--sector-max` | Limiti opzionali come coppie `settore=valore` separate da virgole. Ogni valore è finito tra 0 e 1; per ogni settore minimo non superiore al massimo e somma dei minimi non superiore a 1. Un estremo omesso vale rispettivamente 0 o 1. Un minimo positivo richiede asset del settore nell'universo selezionato. |
| `--edge-mode` | `correlation_only`, `near_duplicate` (default) o `substitution_cliques`: criterio degli archi del grafo di riduzione. |
| `--correlation-threshold` | Soglia di correlazione con segno, finita tra 0 e 1; default 0.80. |
| `--near-duplicate-max-return-diff` | Massima differenza relativa di rendimento per `near_duplicate`, finita e non negativa; default 0.15. |
| `--near-duplicate-max-variance-diff` | Massima differenza relativa di varianza per `near_duplicate`, finita e non negativa; default 0.15. |
| `--clique-max-distance` | Soglia di sostituibilità finita in `[0, 2]`, default `0.48`. Solo con `substitution_cliques` e riduzione attiva. |
| `--clique-max-size` | Intero almeno `2`, default `8`. Limita la dimensione del gruppo, non del portafoglio o del dominio candidato. Solo con `substitution_cliques` e riduzione attiva. |

### 5.3 Solver e riduzione

| Parametro | Significato, valori e default |
|---|---|
| `--mis-solver-id` | Obbligatorio con riduzione attiva. CLI e API accettano tutti i backend del catalogo (vedi sotto). La baseline non accetta questo parametro né le altre opzioni MIS. |
| `--classical-solver-id` | Solver classico: `scip` (default) o `cplex`. |
| `--classical-time-limit-seconds` | Limite in secondi per solve classico; default 60.0, zero disabilita il limite. |
| `--ibm-shots` | Intero da `1` a `100000`; default `100` per Aer, `1024` per IBM QPU. |
| `--ibm-seed` | Seed IBM Aer, intero tra `0` e `4294967295`; default `17`. Ammesso solo con `ibm_local_simulator`. |
| `--ibm-qaoa-reps`, `--ibm-qaoa-maxiter` | Numero di livelli QAOA e limite delle valutazioni COBYLA; `--ibm-qaoa-maxiter` è obbligatorio per IBM QPU. |
| `--ibm-device`, `--ibm-wait-timeout-seconds` | Dispositivo esplicito, obbligatorio per IBM QPU, e limite di attesa locale (default 60 secondi). |
| `--pasqal-shots` | Intero positivo per Pasqal locale o cloud; default `100`. |
| `--pasqal-emulator-service` | Servizio `emu_free`, da indicare esplicitamente con `pasqal_cloud_emulator`. |
| `--mis-num-reads`, `--mis-num-sweeps` | Interi positivi opzionali per `dwave_simulated_annealing`; omessi usano i default del backend. |
| `--mis-embedding-profile` | `none`, `pegasus_p16` o `zephyr_z12`; omesso non impone un profilo. I profili diversi da `none` richiedono `dwave_simulated_annealing` e riduzione attiva (`--max-reduction-rounds` maggiore di zero). |
| `--mis-chain-strength` | Override finito e maggiore di zero, ammesso soltanto con riduzione attiva, `dwave_simulated_annealing` e profilo `pegasus_p16` o `zephyr_z12`. Omesso: Auto bilanciato (`0.375 * lambda_edge` effettiva del QUBO). |
| `--max-reduction-rounds` | Intero non negativo; default 1. Zero disattiva la riduzione, uno abilita un round, valori superiori più round. |
| `--candidate-domain-min-items` | Minimo di asset nel dominio candidato; default 1. La cardinalità minima alza la soglia effettiva: gli asset mantenuti sono candidati, non selezioni obbligatorie. |
| `--candidate-domain-max-items` | Massimo di asset nel dominio candidato; il default con riduzione è il maggiore tra 1, il minimo di selezioni richiesto e il 60% (arrotondato per difetto) della numerosità richiesta: numero di ticker espliciti, `--asset-count` oppure 50. Non è ricalcolato sugli asset effettivamente idonei. Con riduzione attiva, un valore esplicito non può essere inferiore a `--min-selected-assets`; nella baseline non limita le selezioni. |
| `--num-source-mis-candidates` | Numero di candidati MIS sorgente considerati; default 1. |
| `--min-reduction-ratio` | Rapporto minimo di riduzione; default 0.1. |
| `--target-binary-variables` | Target di binarie residue; default 3. |
| `--max-end-to-end-runtime-seconds` | Limite totale in secondi; default 120.0, zero disabilita il limite. |
| `--recovery-policy-on-domain-too-small` | Politica per dominio troppo piccolo: `fail` (default) o `retry_with_larger_domain`. |
| `--recovery-policy-on-infeasible` | Politica per problema non fattibile: `fail` (default) o `retry_with_larger_domain`. |
| `--max-recovery-attempts` | Numero massimo di tentativi di recovery; default 0. |

### Solver MIS: CLI e API

Con zero round il comando non contiene opzioni MIS. Il solver classico resta
selezionabile separatamente (`scip` o `cplex`).

La CLI e le API `run_sharpe_portfolio_experiment` e
`run_sharpe_portfolio_from_inputs` supportano tutti i backend registrati. La UIX espone solo D-Wave.
Le opzioni specifiche sono:

| Backend | Opzioni specifiche |
| --- | --- |
| `dwave_simulated_annealing` | Campionamento, profilo di embedding e forza delle catene. |
| `ibm_local_simulator` | Shot, seed, `--ibm-qaoa-reps` e `--ibm-qaoa-maxiter`. |
| `ibm_cloud_qpu` | Richiede `--ibm-device` e `--ibm-qaoa-maxiter`; ammette shot, `--ibm-qaoa-reps` e `--ibm-wait-timeout-seconds` (default `60`). Il journal si trova in `.ibm-qpu-jobs/` sotto la radice degli artifact. |
| `pasqal_local` | Shot; richiede `--max-end-to-end-runtime-seconds 0` (in Python, impostarlo nella policy di riduzione), perché l'emulatore locale non applica deadline. |
| `pasqal_cloud_emulator` | Shot e `--pasqal-emulator-service emu_free` esplicito. I riferimenti persistono in `.pasqal-cloud-jobs/`. |
| `aws_braket_hybrid` | Richiede target, regione e budget espliciti. Il preflight non invia job. |

| Opzione Braket | Significato |
| --- | --- |
| `--braket-action` | `preflight` per la verifica preliminare, `submit` per l'invio. |
| `--confirm-budget` | Conferma del budget, obbligatoria per `submit`. |
| `--device-arn`, `--region` | Dispositivo e regione AWS, obbligatori. |
| `--remote-runtime-seconds`, `--local-wait-seconds` | Limiti obbligatori per esecuzione remota e attesa locale. |
| `--reps`, `--max-evaluations` | Profondità QAOA e limite delle valutazioni, obbligatori. |
| `--evaluation-shots`, `--final-shots` | Shot per valutazione e campionamento finale, obbligatori. |
| `--profile`, `--instance-type`, `--s3-prefix` | Profilo AWS, tipo di istanza e prefisso S3 facoltativi. |

## 6. Directory degli artifact

La radice predefinita è `outputs/portfolio_sr`; `--output-root` la sostituisce.
Il manifest usa lo schema `1.1`. I run in formato dismesso vanno rigenerati.
`problem.json` e il riepilogo di analisi registrano i vincoli configurati.
Il massimo rimane salvato come `max_positions`, anche con l'opzione canonica
`--max-selected-assets`. Le impostazioni inattive `min_selected_assets`,
`lower_bound` e `lower_bounds` sono omesse dal problema; negli artifact storici
l'assenza di questi campi significa che non è impostato alcun minimo.

Nel confronto UIX, l'asse qualità usa lo Sharpe registrato, da massimizzare,
mai l'obiettivo della formulazione. Gli altri assi usano i conteggi finali
delle variabili logiche libere e il timer della fase classica finale, che
include preparazione e costruzione del modello. L'end-to-end rimane nei
dettagli; se lo Sharpe non è registrato, l'asse qualità non è valutabile. Con
solver classici diversi o un timeout, il confronto temporale è omesso.

## 7. Note specifiche

Portfolio SR possiede la formulazione, l'adapter e il post-check. La baseline
non chiama MWIS. Nei run ridotti il workflow applica il manifest, sceglie il
backend residuo classico dalla configurazione e verifica la soluzione sul
modello originale. Se abilitato, il recovery amplia nello stesso round usando
il ranking esistente, senza nuovo campionamento MWIS.

Servono almeno tre date di prezzo per la covarianza campionaria. Sono esclusi
i ticker con rendimento medio annualizzato non superiore a `1e-12`; la
covarianza è verificata per simmetria, diagonale positiva e semidefinitezza
positiva con tolleranza numerica. La selezione avviene sull'universo idoneo.

I controlli preliminari su universo iniziale e dominio ridotto rilevano capacità
insufficiente per il budget di investimento, alcuni conflitti settoriali evidenti e casi in cui
la cardinalità minima richiede troppi candidati o pesi minimi che eccedono il
budget di investimento. Non certificano la fattibilità complessiva, che resta al solver. Gli
asset mantenuti dalla riduzione sono solo candidati, non selezioni obbligatorie.
Il postcheck eseguito dalla applicazione/experiment verifica i pesi ricostruiti, la validità delle binarie, i pesi degli
esclusi, i limiti individuali e la cardinalità, distinguendo integrità delle
binarie e violazioni dei vincoli con le tolleranze previste.

## 8. Riferimenti

- [Sharpe, The Sharpe Ratio (1994)](https://web.stanford.edu/~wfsharpe/art/sr/sr.htm): definizione e interpretazione del rapporto di Sharpe.
- M. Mattesi et al., [Diversifying Investments and Maximizing Sharpe Ratio: A Novel Quadratic Unconstrained Binary Optimization Formulation](https://doi.org/10.3390/quantum6020018), *Quantum Reports*, 6(2), pp. 244–262, 2024: formulazione QUBO distinta dal MIQP e dai vincoli settoriali qui descritti.
- [Cornuéjols e Tütüncü, Optimization Methods in Finance](https://doi.org/10.1017/CBO9780511754871): modelli e trasformazioni per l'ottimizzazione di portafoglio.
- [NumPy, `cov`](https://numpy.org/doc/stable/reference/generated/numpy.cov.html): stima della matrice di covarianza campionaria.
