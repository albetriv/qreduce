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

### Modello sui pesi originali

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
  predefinito $0$, massimo $1$. Un massimo maggiore di $1$ è ammesso ma
  ridondante. L'API Python consente anche minimi per ticker (`lower_bounds`),
  non configurabili da CLI.
- **Cardinalità.** Ogni asset ha una binaria anche in assenza di vincoli di
  cardinalità. Con $l_i=0$ si può selezionare un titolo a peso zero: la
  cardinalità conta le selezioni, non le posizioni investite. I due limiti sono
  indipendenti; nella formula, gli estremi omessi valgono implicitamente $0$
  e $n$. Minimo e massimo uguali impongono una cardinalità esatta.
- **Settori.** Il minimo e il massimo di esposizione si applicano alla somma
  dei pesi del settore. Un estremo omesso vale $0$ per il minimo o $1$ per
  il massimo. Se non sono configurati limiti settoriali, $S$ è vuoto.

### Modello trasformato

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
Un nuovo modello rifiuta un manifest di fixing incompleto o incoerente; questa
validazione non si applica alla lettura degli artefatti storici.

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

Per ripetere la regressione CPLEX 1016 senza rieseguire la riduzione, impostare
`QREDUCE_SR1016_RUN_DIR` alla directory della run storica (250 asset, 126
esclusioni, con `problem.json` e `run_result.json`) ed eseguire con pytest
`tests/experiments/portfolio_sr/test_compaction_1016.py`. Il test strutturale
non richiede CPLEX; lo smoke test usa il binding locale con un timeout di
2 secondi. Nessuno dei due verifica la soglia sperimentale dell'1% rispetto
alla baseline.

## 3. Costruzione del grafo di riduzione

### Nodi e pesi

Ogni nodo rappresenta un asset ancora disponibile nel round. Il suo peso è
lo Sharpe individuale, $\mu_i/\sqrt{\Sigma_{ii}}$, diviso per il massimo
calcolato sull'universo iniziale idoneo. I pesi non sono rinormalizzati quando
il dominio si restringe. Il punteggio valuta il titolo da solo: non è il suo
contributo allo Sharpe del portafoglio.

### Criteri per gli archi

Un arco segnala una possibile ridondanza tra due asset. In modalità
`correlation_only` basta che la correlazione **con segno** raggiunga la soglia
`--correlation-threshold` (default `0.80`). A differenza di Portfolio MV, una
correlazione negativa non crea un arco, anche se forte in valore assoluto.

La modalità `near_duplicate` (default) richiede anche che le differenze
relative di rendimento e di varianza siano entrambe entro le rispettive soglie
(default `0.15` ciascuna). Per i rendimenti si divide la differenza assoluta
per il massimo tra i due valori assoluti e `1e-12`; per le varianze si divide
per il massimo tra le due varianze e `1e-12`. L'uguaglianza con le soglie è
ammessa. L'appartenenza allo stesso settore non genera archi.

### Ruolo del MWIS

Il MWIS (*maximum-weight independent set*) cerca un insieme di nodi senza
archi interni che massimizzi la somma dei pesi del grafo. Il risultato orienta
la scelta degli asset candidati al MIQP residuo, senza imporne la selezione.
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
| `--edge-mode` | `correlation_only` oppure `near_duplicate` (default): criterio degli archi del grafo di riduzione. |
| `--correlation-threshold` | Soglia di correlazione con segno, finita tra 0 e 1; default 0.80. |
| `--near-duplicate-max-return-diff` | Massima differenza relativa di rendimento per `near_duplicate`, finita e non negativa; default 0.15. |
| `--near-duplicate-max-variance-diff` | Massima differenza relativa di varianza per `near_duplicate`, finita e non negativa; default 0.15. |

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

Per fissare la forza in una run embedded, aggiungere per esempio `--mis-chain-strength 0.75`. Per riprodurre una run storica, usare il suo `_chain_strength` registrato: le nuove run senza override usano `balanced_v1`, non la precedente politica `uniform_torque_compensation`. È un'euristica per il simulatore locale, non un default per QPU; non modifica il repair.

### 5.4 AWS Braket

| Parametro | Significato, valori e default |
|---|---|
| `--braket-action`, `--confirm-budget` | `preflight` (esplicito in CLI, senza invio) oppure `submit`, che richiede la conferma esplicita di spesa. |
| `--device-arn`, `--region` | Target Braket e regione, entrambi espliciti. |
| `--profile`, `--instance-type`, `--s3-prefix` | Profilo AWS opzionale, tipo di istanza del job (default `ml.m5.large`) e prefisso S3 (default `qreduce/braket`). |
| `--remote-runtime-seconds`, `--local-wait-seconds` | Budget temporale positivo per il job remoto e per l'attesa locale; la scadenza locale non cancella il job. |
| `--reps`, `--max-evaluations` | Numero di livelli QAOA e massimo di valutazioni dell'ottimizzatore. |
| `--evaluation-shots`, `--final-shots` | Numero di shot per valutazione e per il campionamento finale. |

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

Le opzioni IBM e Pasqal usano in Python gli stessi nomi della CLI, con underscore
al posto dei trattini. Per Braket, eseguire prima un preflight: vedere
l'[esempio nel README tecnico](../../src/qreduce/experiments/portfolio_sr/README.md#braket-preflight).

Dopo aver esaminato la stima delle risorse e i costi, usare le stesse impostazioni
con `--braket-action submit --confirm-budget`. In Python passare
`braket=SharpeBraketOptions(...)` e `mis_solver_id="aws_braket_hybrid"`:
l'azione predefinita è `preflight` e restituisce il report come dizionario.
Il preflight usa la stessa costruzione canonica MWIS della riduzione.
`action="submit", confirm_budget=True` esegue il workflow sperimentale e
restituisce un `ExperimentRun`. Ogni round verifica il target prima di inviare; i journal
Braket di Sharpe sono separati da quelli di Portfolio MV (`.braket-jobs-sr/`).

## 6. Directory degli artifact

La radice predefinita è `outputs/portfolio_sr`; `--output-root` la sostituisce.
Il manifest usa lo schema `1.1`. I run in formato dismesso vanno rigenerati.
`problem.json` e il riepilogo di analisi registrano i vincoli configurati.
Il massimo rimane salvato come `max_positions`, anche con l'opzione canonica
`--max-selected-assets`. Le impostazioni inattive `min_selected_assets`,
`lower_bound` e `lower_bounds` sono omesse dal problema; negli artifact storici
l'assenza di questi campi significa che non è impostato alcun minimo.

`selected_count` conta le binarie valide attive, incluse quelle a peso zero;
è disponibile se il modello ha binarie di selezione e tutti i relativi valori
sono presenti e validi. `position_count` conta invece i pesi investiti sopra
la tolleranza. Un `selected_count` assente, anche nelle run storiche, non vale zero.
Negli artifact storici senza binarie la selezione non è registrata e non viene
dedotta dai pesi positivi. Selezioni a peso zero possono variare tra soluzioni
equivalenti, senza cambiare pesi o Sharpe. `problem.json` descrive il problema:
byte identici non dimostrano che run di versioni diverse abbiano risolto lo
stesso modello; export, mapping e fixing possono differire.

Per gli esempi CLI e Python, inclusi i minimi per ticker, consultare il
[README tecnico dell'esperimento](../../src/qreduce/experiments/portfolio_sr/README.md).

## 7. Note specifiche

[Esempi locali con riduzione e baseline](README.md#prove-cli-locali).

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
Il postcheck verifica i pesi ricostruiti, la validità delle binarie, i pesi degli
esclusi, i limiti individuali e la cardinalità, distinguendo integrità delle
binarie e violazioni dei vincoli con le tolleranze previste.

## 8. Riferimenti

- [Sharpe, The Sharpe Ratio (1994)](https://web.stanford.edu/~wfsharpe/art/sr/sr.htm): definizione e interpretazione del rapporto di Sharpe.
- M. Mattesi et al., [Diversifying Investments and Maximizing Sharpe Ratio: a novel QUBO formulation](https://arxiv.org/abs/2302.12291), 2023: formulazione QUBO distinta dal MIQP e dai vincoli settoriali qui descritti.
- [Cornuéjols e Tütüncü, Optimization Methods in Finance](https://doi.org/10.1017/CBO9780511754871): modelli e trasformazioni per l'ottimizzazione di portafoglio.
- [NumPy, `cov`](https://numpy.org/doc/stable/reference/generated/numpy.cov.html): stima della matrice di covarianza campionaria.
