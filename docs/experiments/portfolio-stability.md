# Stabilità dei portfolio rispetto alla soglia di correlazione

Esplorazione su casi selezionati a partire dalla coppia MV da 500 asset.
Le baseline sono esecuzioni senza riduzione; ogni confronto usa il medesimo
problema originale, inclusi dati e vincoli. Per MV varia la soglia sulla
correlazione assoluta, per SR quella sulla correlazione con segno: non sono
scale direttamente confrontabili. Non è stato aggiunto un secondo asse per
MV 500 o SR: prima di estendere l'analisi si è privilegiata la copertura dei
casi e la verifica delle mancate promozioni in SR.

## Configurazioni e criteri

| Caso | Istanza e vincoli | Configurazione ridotta al centro | Soglie |
| --- | --- | --- | --- |
| MV 500 | 5000 osservazioni sintetiche, seed 42, avversione al rischio 1, pesi condizionati 0.05–0.25, cardinalità 15–30 | `local_greedy`, `correlation_only`, cap 500 asset | 0.88, 0.89, **0.90**, 0.91, 0.92 |
| MV 250 | 2500 osservazioni sintetiche, seed 42, avversione al rischio 2.5, pesi condizionati 0.02–0.20, cardinalità 10–20 | `local_greedy`, `near_duplicate`, tolleranze relative 0.30 per rendimento e varianza, cap 125 | 0.84, 0.86, **0.88**, 0.90, 0.92 |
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
| MV 500 | -0.11309883895 | -0.11309872884 | (500/0/500) → (153/0/153) | 69.40% | +0.000097% | Sì |
| MV 250 | -0.05921403889 | -0.05921412927 | (250/0/250) → (116/0/116) | 53.60% | -0.000153% | Sì |
| SR 250 | 0.38913704936 | 0.39492435897 | (250/0/251) → (130/0/131) | 47.90% | +1.487216% | No |

In MV 500 passano 0.88, 0.89 e 0.90 (riduzioni del 78.8%, 77.4% e 69.4%).
A 0.91 la riduzione scende al 49.2%, con postcheck positivo; a 0.92 il
watchdog di 150 secondi interrompe il run senza pubblicare un risultato.
In MV 250 passano quattro soglie su cinque; a 0.84 la riduzione è del 72%,
ma il peggioramento è del 18.02%. In SR nessun punto passa entrambi i criteri:
a 0.51 e 0.52 la riduzione supera il 50%, ma il peggioramento è rispettivamente
del 2.73% e del 3.77%. Il centro è il punto con il minor peggioramento nello
sweep. Due precedenti tentativi SR con embedding Pegasus e Zephyr, entrambi
simulati, non hanno prodotto candidati MIS validi e non sono usati come centri.
Non sono quindi disponibili due configurazioni SR favorevoli per questo piano.

## Riproduzione e visualizzazione

Dalla radice del repository, con i gruppi Poetry `experiments` e `notebooks`,
usare i seguenti comandi (la prima coppia di artifact è un input, non viene
sovrascritta):

```bash
poetry run python -m qreduce.experiments.portfolio_stability mv500
poetry run python -m qreduce.experiments.portfolio_stability mv250
poetry run python -m qreduce.experiments.portfolio_stability sr250
```

Servono le coppie `ptf_500_{classic,reduce}` e `ptf_250_{classic,reduce}`
nella famiglia corrispondente; con `--outputs` è possibile puntare a un'altra
radice contenente queste coppie. Il comando usa il `command_line.txt` del
centro, cambiando soltanto soglia, ID e root di pubblicazione. Conserva gli
artifact pubblicati e verifica che problema, provenienza e impostazioni
rispettino lo sweep. I nuovi punti sono in `outputs/portfolio_mv/stability_500/`
e `outputs/portfolio_sr/stability_250/`; per MV 250 si riusano i run
`004_ptf_250_corr_*` nella radice di famiglia. Il watchdog esterno predefinito
è 150 secondi per nuovo punto (`--timeout`); non modifica i limiti impostati
nel solver. MV 250 riusa run con limite di pipeline di 120 secondi e limite
SCIP di 60 secondi nei ridotti. Non servono servizi cloud o QPU.
Le ripetizioni SR sono coerenti rispetto ai criteri, ma possono differire
nelle ultime cifre dell'obiettivo ricalcolato; non si assume riproducibilità
bit per bit.

Aprire [`005_portfolio_correlation_stability.ipynb`](../../notebooks/experiments/portfolio_mv/005_portfolio_correlation_stability.ipynb)
per tabelle e grafici; il notebook non esegue solver. I punti mancanti,
falliti o senza postcheck valido non ricevono un delta numerico fittizio.
Gli artifact sono locali e ignorati da Git. I risultati si riferiscono a
queste istanze e non dimostrano né robustezza generale né un vantaggio
temporale o quantistico.