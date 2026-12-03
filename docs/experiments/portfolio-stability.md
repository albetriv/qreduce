# Stabilità dei portfolio rispetto alla soglia di correlazione

Esplorazione su casi selezionati a partire dalla coppia MV da 500 asset.
Le baseline sono esecuzioni senza riduzione; ogni confronto usa il medesimo
problema originale, inclusi dati e vincoli. Per MV varia la soglia sulla
correlazione assoluta, per SR quella sulla correlazione con segno: non sono
scale direttamente confrontabili. Per MV 500, il notebook dedicato aggiunge
uno sweep del tetto del residuo e un'appendice sui seed. Lo sweep SR resta
esplorativo e non è esteso a un secondo asse.

## Configurazioni storiche e criteri

Le tabelle riportano gli artefatti già pubblicati. I due centri MV usavano
un backend storico non più disponibile; i valori non sono misure di nuovi
run D-Wave e non attestano la conformità al contratto MIS corrente.

| Caso | Istanza e vincoli | Configurazione ridotta al centro | Soglie |
| --- | --- | --- | --- |
| MV 500 | 5000 osservazioni sintetiche, seed 42, avversione al rischio 1, pesi condizionati 0.05–0.25, cardinalità 15–30 | `correlation_only`, cap 500 asset | 0.88, 0.89, **0.90**, 0.91, 0.92 |
| MV 250 | 2500 osservazioni sintetiche, seed 42, avversione al rischio 2.5, pesi condizionati 0.02–0.20, cardinalità 10–20 | `near_duplicate`, tolleranze relative 0.30 per rendimento e varianza, cap 125 | 0.84, 0.86, **0.88**, 0.90, 0.92 |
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
A 0.91 e 0.92 la riduzione scende al 49.2% e al 23.4%, con postcheck
positivo. Il punto 0.92, inizialmente interrotto dal watchdog, è stato
riprodotto dopo aver velocizzato la costruzione delle espressioni SCIP,
senza modificare la formulazione.
In MV 250 passano quattro soglie su cinque; a 0.84 la riduzione è del 72%,
ma il peggioramento è del 18.02%. In SR nessun punto passa entrambi i criteri:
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

Servono le coppie `ptf_500_{classic,reduce}` e `ptf_250_{classic,reduce}`
per il caso corrispondente. Il comando usa il `command_line.txt` del centro,
cambiando soltanto soglia, ID e root di pubblicazione. Per calcolare punti
mancanti, la configurazione risolta dalla CLI corrente deve coincidere con quella
del centro, escluso l'ID del run. Il runner verifica tutti i nuovi comandi prima
di avviare qualunque punto. In caso di incompatibilità, usare una radice separata
con ancore prodotte dalla CLI corrente. Non sostituisce il backend e non modifica
gli artefatti esistenti, che restano consultabili.
Il watchdog esterno predefinito
è 150 secondi per nuovo punto (`--timeout`); non modifica i limiti impostati
nel solver. MV 250 riusa run con limite di pipeline di 120 secondi e limite
SCIP di 60 secondi nei ridotti. Non servono servizi cloud o QPU.
Le ripetizioni SR sono coerenti rispetto ai criteri, ma possono differire
nelle ultime cifre dell'obiettivo ricalcolato; non si assume riproducibilità
bit per bit.

### Notebook MV da 250 asset

Aprire [il notebook a 250 asset](../../notebooks/experiments/portfolio_mv/ptf_250_stability.ipynb).
Dalla radice del repository, il runner permette di riprodurre tutti gli assi
del notebook o un sottoinsieme con `--axis` ripetibile:

```bash
poetry run python -m qreduce.experiments.portfolio_mv.stability \
  --output-root .cline-tmp/mv250-stability --axis corr --axis cap --axis return --axis variance --axis seed
poetry run python -m qreduce.experiments.portfolio_mv.stability \
  --output-root .cline-tmp/mv250-stability --axis cap --axis variance
```

Per i nuovi comandi costruiti da questo runner, il percorso ridotto usa
esplicitamente `dwave_simulated_annealing` con 1.000 letture e 1.000 sweep;
quello classico non usa MIS. Prima di scrivere punti mancanti, il runner
confronta le configurazioni esistenti con quelle del preset corrente. Se
sono incompatibili, usare una radice separata con `--output-root`: il runner
non aggiorna gli artefatti storici, che restano consultabili dal notebook.

### Notebook MV da 500 asset

Aprire [`ptf_500_stability.ipynb`](../../notebooks/experiments/portfolio_mv/ptf_500_stability.ipynb)
per tabelle e grafici. Il notebook riusa lo sweep di correlazione e aggiunge:

- **Tetto del dominio residuo:** 100, 125, 150, 175 e 500 asset, con soglia 0.90
  e stessa baseline `ptf_500_classic`. Tutti i punti superano i criteri;
  la riduzione va dal 69.4% all'80%.
- **Seed di generazione:** 40, 41, 42, 43 e 44, con soglia 0.90, tetto 500 e
  baseline classica abbinata ai dati di ciascun seed. Il seed 42 riusa la
  coppia originale. La riduzione va dal 63.2% al 71.2%; le quattro nuove
  baseline sono riferimenti empirici con incumbent ammissibile e gap non
  nullo, non ottimi certificati.

Le tolleranze relative su rendimenti e varianze non cambiano il grafo
`correlation_only` e non sono oggetto di sweep. Per eseguire tutti e tre gli
assi, oppure soltanto quelli selezionati, dalla radice del repository:

```bash
poetry run python -m qreduce.experiments.portfolio_mv.stability_500
poetry run python -m qreduce.experiments.portfolio_mv.stability_500 --axis cap --axis seed
```

Il runner rilegge i comandi dagli artefatti pubblicati e verifica la compatibilità
delle configurazioni con le rispettive ancore prima di lanciare i punti mancanti.
Le sole differenze ammesse sono quelle previste dallo sweep, incluso il limite
SCIP indicato sotto. Il runner non sostituisce il backend e registra i tentativi
senza risultato. Il limite esterno è di 150 s per la correlazione e di 240 s per
gli altri assi, modificabile con `--timeout`. Per i nuovi punti di tetto e
seed SCIP ha un limite interno di 90 s, così da poter pubblicare un
incumbent se presente; la coppia originale e la correlazione non cambiano.
Lo scostamento di un incumbent misura la qualità ottenuta entro il budget,
non necessariamente lo scostamento tra ottimi.

Il notebook non esegue solver. I punti mancanti,
falliti o senza postcheck valido non ricevono un delta numerico fittizio.
Gli artifact sono locali e ignorati da Git. I risultati si riferiscono a
queste istanze e non dimostrano né robustezza generale né un vantaggio
temporale o quantistico.