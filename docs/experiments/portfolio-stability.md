# Stabilità dei portfolio rispetto alla soglia di correlazione

Esplorazione su istanze selezionate di portfolio MV e SR.
Le baseline sono esecuzioni senza riduzione; ogni confronto usa il medesimo
problema originale, inclusi dati e vincoli. Per MV varia la soglia sulla
correlazione assoluta, per SR quella sulla correlazione con segno: non sono
scale direttamente confrontabili. Entrambi gli studi MV includono anche
tetto, rendimenti, varianze e un'appendice sui seed. Lo sweep SR resta
esplorativo e non è esteso a un secondo asse.

## Configurazioni e criteri

Le tabelle riportano gli artefatti pubblicati. Entrambi gli studi MV usano
il [generatore sintetico giornaliero](portfolio-mv.md#origine-dei-dati) e
D-Wave locale. I precedenti sweep giornalieri MV da `0.84` a `0.92` avevano
zero archi e restano disponibili come controllo senza conflitti. I nuovi
studi usano ID distinti e riutilizzano soltanto le baseline centrali a
problema identico; non sovrascrivono i run di controllo. Le soglie dei preset
di stabilità non cambiano il default della CLI generale.

Nei 42 run ridotti di controllo il numero di archi è sempre zero. Per il
seed centrale, le correlazioni assolute massime sono `0.7577` (250 asset) e
`0.7494` (500 asset), entrambe sotto `0.84`. Raggiungere il tetto di asset
in quei run non dimostra che il MIS abbia risolto conflitti.

| Caso | Istanza e vincoli | Configurazione ridotta al centro | Soglie |
| --- | --- | --- | --- |
| MV 500 | 5000 sedute simulate, seed 42, avversione al rischio 1, pesi condizionati 0.01–0.25, almeno 50 asset selezionati, nessun massimo esplicito | `dwave_simulated_annealing` locale, 1000 letture e 1000 sweep, `near_duplicate`, tolleranze relative 0.30 per rendimento e varianza, cap 250 | 0.61, 0.63, **0.65**, 0.67, 0.69 |
| MV 250 | 2500 sedute simulate, seed 42, avversione al rischio 2.5, pesi condizionati 0.02–0.20, cardinalità 10–20 | `dwave_simulated_annealing` locale, 1000 letture e 1000 sweep, `near_duplicate`, tolleranze relative 0.30 per rendimento e varianza, cap 125 | 0.61, 0.63, **0.65**, 0.67, 0.69 |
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
tabella è firmato. In particolare, SCIP dichiara lo stato sul modello nativo
risolto: un piccolo delta negativo tra obiettivi ricalcolati non è prova di
un miglioramento dell'ottimo originale.

## Baseline e casi centrali

Le tre baseline hanno stato `success`, postcheck ammissibile, SCIP `optimal`
e gap 0 sul modello completo risolto. Anche i tre centri hanno stato `success`,
postcheck ammissibile, SCIP `optimal` e gap 0, ma sul rispettivo residuo.
La pipeline non pubblica una claim separata di ottimalità originale per questi
run; il gap del residuo non certifica l'ottimalità sul problema originale.

| Caso | Obiettivo baseline | Obiettivo ridotto | Variabili originali → residue (B/I/C) | Riduzione | Delta relativo | Passa |
| --- | ---: | ---: | --- | ---: | ---: | :---: |
| MV 500 | -0.00064134929 | -0.00063661630 | (500/0/500) → (250/0/250) | 50.00% | +0.737973% | Sì |
| MV 250 | 0.00037804549 | 0.00037865424 | (250/0/250) → (125/0/125) | 50.00% | +0.161025% | Sì |
| SR 250 | 0.38913704936 | 0.39492435897 | (250/0/251) → (130/0/131) | 47.90% | +1.487216% | No |

Negli studi MV passano i punti `0.65`, `0.67` e `0.69` per entrambe le taglie.
I punti `0.61` e `0.63` rendono i grafi più densi e superano il limite di
peggioramento dell'obiettivo. Gli archi, nello stesso ordine delle soglie in
tabella, sono 180, 99, 18, 6 e 3 a 250 asset e 2.281, 1.164, 32, 11 e 7 a
500 asset. Sono punti di taratura sulle stesse istanze, non repliche
indipendenti. Gli esiti degli altri assi si leggono dai notebook, che
distinguono il numero di archi dal numero di asset proposti e trattenuti.

Prima di fissare il preset, il costruttore del grafo ha verificato tutte le
cinque soglie sui seed 40–44 con tolleranze `0.30`, senza risolvere i
portafogli. Tutti i grafi sono non vuoti. Al centro `0.65` risultano
156, 19, 18, 41 e 45 archi a 250 asset e 27, 11, 32, 19 e 143 a 500 asset,
nell'ordine dei seed. Questa verifica riguarda la presenza di conflitti,
non il rispetto dei criteri di qualità su ogni seed.

In SR nessun punto passa entrambi i criteri:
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

La root predefinita è `outputs/portfolio_mv`. Tutti i nuovi run, compresi
i due riferimenti, sono pubblicati nella sottocartella `stability/`.
Il runner può ancora riusare i run storici presenti direttamente alla root.
Lo studio completo pubblica 26 manifest: cinque baseline SCIP senza riduzione né MIS (`ptf_250_daily_classic`
e `ptf_250_daily_graph_stability_classic_seed_<seed>`) e 21 run ridotti (`ptf_250_daily_graph_reduce`
e `ptf_250_daily_graph_stability_reduce_<asse>_<valore>`). I ridotti usano `dwave_simulated_annealing`
in locale, con 1.000 letture, 1.000 sweep e seed MIS 17, senza embedding,
QPU o Leap. Il budget di pipeline è di 120 secondi; nei ridotti il singolo
solve SCIP ha un limite di 60 secondi.

`corr`, `cap`, `return` e `variance` modificano un solo parametro di riduzione
sulla stessa istanza (avversione al rischio 2.5) rispetto a `ptf_250_daily_graph_reduce`.
Il centro usa correlazione 0.65, tolleranze relative 0.30 e tetto 125.
Lo sweep del tetto prova 75, 90, 100, 110 e 125 a correlazione 0.65 e riusa
il centro a 125. Gli assi modificano il grafo di riduzione o il tetto
post-MIS, non i parametri del sampler. La qualità è confrontata con
`ptf_250_daily_classic` nei quattro sweep.
L'appendice `seed` cambia i dati sintetici e associa a ogni seed la sua
baseline; per il seed 42 riusa la coppia centrale.

Il notebook legge e visualizza soltanto gli artefatti. La colonna
**Ottimo raggiunto** mostra «Sì» se SCIP riporta `optimal`, «No» se non lo
riporta e «—» se il solver non è stato eseguito o il dato non è disponibile.
L'indicatore e il gap riguardano il modello risolto: completo per le baseline,
residuo per i run ridotti. La baseline comune è ammissibile secondo il
postcheck e SCIP riporta `optimal` con gap zero sul modello completo.
Il runner riutilizza i run già pubblicati; per un ricalcolo da zero senza
modificare gli artefatti del notebook, usare `--output-root` con una radice
vuota. Il runner verifica le configurazioni già pubblicate rispetto al
preset corrente, anche quando non mancano punti.

### Notebook MV da 500 asset

Aprire [`ptf_500_stability.ipynb`](../../notebooks/experiments/portfolio_mv/ptf_500_stability.ipynb)
per tabelle e grafici. I quattro sweep a problema fisso condividono il
riferimento ridotto `ptf_500_daily_graph_reduce` e la baseline SCIP `ptf_500_daily_classic`.
Il grafo `near_duplicate` rende attive entrambe le tolleranze relative.
Cambiano soltanto i parametri del grafo o il tetto post-MIS, non il sampler:

- **Correlazione:** 0.61, 0.63, 0.65, 0.67 e 0.69.
- **Tetto del dominio residuo:** 150, 180, 200, 220 e 250, a correlazione 0.65.
  Sono le stesse proporzioni rispetto all'universo iniziale dello studio MV 250.
- **Rendimenti e varianze:** 0.10, 0.20, 0.30, 0.40 e 0.50, in due sweep distinti.

L'appendice usa i seed 40, 41, 42, 43 e 44 e abbina ciascuna istanza alla
sua baseline. Il seed 42 riusa la coppia comune. Dei 26 run dello studio completo,
cinque sono baseline SCIP senza MIS e 21 usano D-Wave locale (1.000 letture,
1.000 sweep, seed MIS 17), senza embedding, QPU o Leap. Gli ID non centrali
seguono `ptf_500_daily_graph_stability_classic_seed_<seed>` e
`ptf_500_daily_graph_stability_reduce_<asse>_<valore>`.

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
I loader dei notebook accettano solo punti degli studi giornalieri con
configurazione di generazione coerente. I punti nella sottocartella non
entrano nel catalogo di confronto UIX.

I risultati si riferiscono a
queste istanze e non dimostrano né robustezza generale né un vantaggio
temporale o quantistico.