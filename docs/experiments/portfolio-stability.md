# Stabilità dei portfolio rispetto alla soglia di correlazione

Esplorazione su istanze selezionate di portfolio MV e SR.
Le baseline sono esecuzioni senza riduzione; ogni confronto usa il medesimo
problema originale, inclusi dati e vincoli. Per MV varia la soglia sulla
correlazione assoluta, per SR quella sulla correlazione con segno: non sono
scale direttamente confrontabili. Entrambi gli studi MV includono anche
tetto, rendimenti, varianze e un'appendice sui seed. Lo sweep SR resta
esplorativo e non è esteso a un secondo asse.

## Configurazioni e criteri

Le tabelle riportano gli artefatti pubblicati. Entrambi gli studi MV sono
stati ricalcolati con D-Wave locale.

| Caso | Istanza e vincoli | Configurazione ridotta al centro | Soglie |
| --- | --- | --- | --- |
| MV 500 | 5000 osservazioni sintetiche, seed 42, avversione al rischio 1, pesi condizionati 0.01–0.25, almeno 50 asset selezionati, nessun massimo esplicito | `dwave_simulated_annealing` locale, 1000 letture e 1000 sweep, `near_duplicate`, tolleranze relative 0.30 per rendimento e varianza, cap 250 | 0.84, 0.86, **0.88**, 0.90, 0.92 |
| MV 250 | 2500 osservazioni sintetiche, seed 42, avversione al rischio 2.5, pesi condizionati 0.02–0.20, cardinalità 10–20 | `dwave_simulated_annealing` locale, 1000 letture e 1000 sweep, `near_duplicate`, tolleranze relative 0.30 per rendimento e varianza, cap 125 | 0.84, 0.86, **0.88**, 0.90, 0.92 |
| SR 250 (esplorativo) | `data/yahoo/SP500.csv`, 250 asset selezionati casualmente (seed 42), pesi condizionati 0.01–0.20, cardinalità 11–25, quote settoriali 0.02–0.25, rendimenti log annualizzati a 252, tasso privo di rischio 0 | `dwave_simulated_annealing` locale, 1000 letture e 1000 sweep, `near_duplicate`, tolleranze 0.70 per rendimento e 0.30 per varianza, cap 250 | 0.51, 0.52, **0.53**, 0.54, 0.55 |

I casi usano SCIP (seed configurato 7, un thread), un round di riduzione e
seed MIS configurato 17. SHA-256 del CSV SR usato:
`75e17c01e4a0a222ea2dbb2a01f109c22d6093b39dbdfb49701c008b9b6ba053`.
Ambiente locale: PySCIPOpt 5.7.1, NumPy 2.5.4, SciPy 1.18.1 e
`dwave-samplers` 1.8.0.
I quindici punti non sono repliche indipendenti: i cinque di ogni caso
condividono la baseline della rispettiva istanza.

Si usano l'obiettivo ricalcolato dal postcheck (per SR l'obiettivo della
formulazione di minimizzazione, non lo Sharpe) e i conteggi finali delle
variabili logiche libere binarie, intere e continue. Passano soltanto i punti
con postcheck ammissibile, almeno il 50% di riduzione e peggioramento non
superiore all'1% del valore assoluto della baseline più `1e-8`; se la baseline
ha valore assoluto non superiore a `1e-8`, si usa solo `1e-8`. Il delta in
tabella è firmato; un valore negativo molto piccolo non prova un miglioramento.

## Baseline e casi centrali

Le tre baseline hanno stato `success`, postcheck ammissibile, SCIP `optimal`
e gap 0 sul modello completo risolto. Anche i tre centri hanno stato `success`,
postcheck ammissibile, SCIP `optimal` e gap 0, ma sul rispettivo residuo.
La pipeline non pubblica una claim separata di ottimalità originale per questi
run; il gap del residuo non certifica l'ottimalità sul problema originale.

| Caso | Obiettivo baseline | Obiettivo ridotto | Variabili originali → residue (B/I/C) | Riduzione | Delta relativo | Passa |
| --- | ---: | ---: | --- | ---: | ---: | :---: |
| MV 500 | -0.11209853545 | -0.11094392738 | (500/0/500) → (234/0/234) | 53.20% | +1.029994% | No |
| MV 250 | -0.05921403889 | -0.05844221244 | (250/0/250) → (120/0/120) | 52.00% | +1.303452% | No |
| SR 250 | 0.38913704936 | 0.39492435897 | (250/0/251) → (130/0/131) | 47.90% | +1.487216% | No |

In MV 500 passa solo 0.90 nello sweep di correlazione. Nessun punto del
tetto passa entrambi i criteri: la riduzione va dal 53.2% al 70%, ma il
peggioramento è di circa l'1.03% in tutti e cinque i punti.
In MV 250 passano 0.90 e 0.92; a 0.84, 0.86 e 0.88 la riduzione supera
il 50%, ma il peggioramento supera l'1%. In SR nessun punto passa entrambi i criteri:
a 0.51 e 0.52 la riduzione supera il 50%, ma il peggioramento è rispettivamente
del 2.73% e del 3.77%. Il centro è il punto con il minor peggioramento nello
sweep. Due precedenti tentativi SR con embedding Pegasus e Zephyr, entrambi
simulati, non hanno prodotto candidati MIS validi e non sono usati come centri.
Non sono quindi disponibili due configurazioni SR favorevoli per questo piano.

## Riproduzione e visualizzazione

Dalla radice del repository, con i gruppi Poetry `experiments` e `notebooks`,
usare il runner di correlazione su una radice separata. Il centro e la
baseline sono input, non vengono sovrascritti:

```bash
poetry run python -m qreduce.experiments.portfolio_stability sr250 --outputs RADICE_SWEEP
```

Il runner di correlazione è riservato al caso SR 250.
Servono la baseline e il centro del caso corrispondente. Il comando usa il `command_line.txt` del centro,
cambiando soltanto soglia, ID e root di pubblicazione. Per calcolare punti
mancanti, la configurazione risolta dalla CLI corrente deve coincidere con quella
del centro, escluso l'ID del run. Il runner verifica tutti i nuovi comandi prima
di avviare qualunque punto. In caso di incompatibilità, usare una radice separata
con ancore prodotte dalla CLI corrente. Non sostituisce il backend e non modifica
gli artefatti esistenti, che restano consultabili.
Il watchdog esterno predefinito
è 150 secondi per nuovo punto (`--timeout`); non modifica i limiti impostati
nel solver. Non servono servizi cloud o QPU.
Le ripetizioni SR sono coerenti rispetto ai criteri, ma possono differire
nelle ultime cifre dell'obiettivo ricalcolato; non si assume riproducibilità
bit per bit.

### Notebook MV da 250 asset

Aprire [il notebook a 250 asset](../../notebooks/experiments/portfolio_mv/ptf_250_stability.ipynb).
Dalla radice del repository, il runner permette di riprodurre tutti gli assi
del notebook o un sottoinsieme con `--axis` ripetibile:

```bash
poetry run python -m qreduce.experiments.portfolio_mv.stability
poetry run python -m qreduce.experiments.portfolio_mv.stability --axis cap --axis variance
```

Il percorso predefinito è `outputs/portfolio_mv`. Lo studio completo pubblica
26 manifest: cinque baseline SCIP senza riduzione né MIS (`ptf_250_classic`
e `ptf_250_stability_classic_seed_<seed>`) e 21 run ridotti (`ptf_250_reduce`
e `ptf_250_stability_reduce_<asse>_<valore>`). I ridotti usano `dwave_simulated_annealing`
in locale, con 1.000 letture, 1.000 sweep e seed MIS 17, senza embedding,
QPU o Leap. Il budget di pipeline è di 120 secondi; nei ridotti il singolo
solve SCIP ha un limite di 60 secondi.

`corr`, `cap`, `return` e `variance` modificano un solo parametro di riduzione
sulla stessa istanza (avversione al rischio 2.5) rispetto a `ptf_250_reduce`.
Il centro usa correlazione 0.88, tolleranze relative 0.30 e tetto 125.
Lo sweep del tetto prova 75, 90, 100, 110 e 125 a correlazione 0.88 e riusa
il centro a 125. Gli assi modificano il grafo di riduzione o il tetto
post-MIS, non i parametri del sampler. La qualità è confrontata con
`ptf_250_classic` nei quattro sweep.
Nel nuovo sweep del tetto tutti i punti sono ammissibili e riducono le
variabili libere dal 52% al 70%, ma nessuno supera entrambi i criteri:
il peggioramento dell'obiettivo è di circa l'1.303% per tutti e cinque.
L'appendice `seed` cambia i dati sintetici e associa a ogni seed la sua
baseline; per il seed 42 riusa la coppia centrale.

Il notebook legge e visualizza soltanto gli artefatti. La baseline comune è
ammissibile secondo il postcheck; SCIP riporta `optimal` e gap zero sul
modello completo, mentre la certificazione separata sul problema originale
è `none`. Nei run ridotti, il gap è quello del residuo.
Il runner riutilizza i run già pubblicati; per un ricalcolo da zero senza
modificare gli artefatti del notebook, usare `--output-root` con una radice
vuota. Il runner verifica le configurazioni già pubblicate rispetto al
preset corrente, anche quando non mancano punti.

### Notebook MV da 500 asset

Aprire [`ptf_500_stability.ipynb`](../../notebooks/experiments/portfolio_mv/ptf_500_stability.ipynb)
per tabelle e grafici. I quattro sweep a problema fisso condividono il
riferimento ridotto `ptf_500_reduce` e la baseline SCIP `ptf_500_classic`.
Il grafo `near_duplicate` rende attive entrambe le tolleranze relative.
Cambiano soltanto i parametri del grafo o il tetto post-MIS, non il sampler:

- **Correlazione:** 0.84, 0.86, 0.88, 0.90 e 0.92.
- **Tetto del dominio residuo:** 150, 180, 200, 220 e 250, a correlazione 0.88.
  Sono le stesse proporzioni rispetto all'universo iniziale dello studio MV 250.
- **Rendimenti e varianze:** 0.10, 0.20, 0.30, 0.40 e 0.50, in due sweep distinti.

L'appendice usa i seed 40, 41, 42, 43 e 44 e abbina ciascuna istanza alla
sua baseline. Il seed 42 riusa la coppia comune. Dei 26 run pubblicati,
cinque sono baseline SCIP senza MIS e 21 usano D-Wave locale (1.000 letture,
1.000 sweep, seed MIS 17), senza embedding, QPU o Leap. Gli ID non centrali
seguono `ptf_500_stability_classic_seed_<seed>` e
`ptf_500_stability_reduce_<asse>_<valore>`.

Dalla radice del repository, per eseguire tutti gli assi o un sottoinsieme:

```bash
poetry run python -m qreduce.experiments.portfolio_mv.stability_500
poetry run python -m qreduce.experiments.portfolio_mv.stability_500 --axis cap --axis seed
poetry run python -m qreduce.experiments.portfolio_mv.stability_500 --output-root RADICE_VUOTA --jobs 3
```

Il runner non usa comandi storici: costruisce i run dal preset e controlla
la configurazione e gli input dei run già presenti prima di riusarli. La
root predefinita è `outputs/portfolio_mv`. Il budget di pipeline è di 360 s;
SCIP ha 300 s in ogni baseline e 120 s in ogni run ridotto. `--jobs` limita
i run locali in parallelo (uno per impostazione predefinita). Lo scostamento
da un incumbent misura la qualità entro il budget, non la distanza dall'ottimo.

Il notebook non esegue solver. I punti mancanti,
falliti o senza postcheck valido non ricevono un delta numerico fittizio.
Gli artifact sono locali e ignorati da Git. I runner MV per 250 e 500 asset
scrivono i nuovi punti degli sweep in `stability/` sotto la radice scelta con
`--output-root`; baseline e ridotto di riferimento restano nella radice.
I loader dei notebook leggono entrambi i livelli e, per compatibilità,
accettano anche punti storici ancora nella radice. I punti nella sottocartella
non entrano nel catalogo di confronto UIX.

I risultati si riferiscono a
queste istanze e non dimostrano né robustezza generale né un vantaggio
temporale o quantistico.