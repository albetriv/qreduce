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

### Generazione dei dati sintetici

La CLI non usa dati di mercato storici. Il generatore costruisce una matrice $R$ con $T$ osservazioni (righe) e $n$ asset (colonne). Per l'asset $i$
all'osservazione $t$, il rendimento è:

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

Il generatore NumPy `PCG64` è inizializzato con `--generation-seed`. Per
rigenerare gli stessi dati con la stessa politica, si mantengono invariati
il seed, `--asset-count` e `--observation-count` (vedere [§ 5.1](#51-generali-e-generazione)).

## 3. Costruzione del grafo di riduzione

### Nodi e pesi

Ogni nodo rappresenta un asset ancora disponibile nel round. Per le istanze
sintetiche, il generatore calcola il punteggio di ritenzione di ciascun asset
come $\max(\mu_i,0)/\Sigma_{ii}$: a differenza di Portfolio SR, il denominatore
è la **varianza**, non la volatilità. I punteggi sono divisi per il massimo
sull'istanza iniziale, oppure posti tutti a 1 se il massimo non supera `1e-12`.
Il grafo usa questi punteggi come pesi, senza rinormalizzarli nei round successivi.

### Criteri per gli archi

Un arco segnala una possibile ridondanza tra due asset. In modalità
`correlation_only` basta che la correlazione **in valore assoluto** raggiunga la
soglia `--correlation-threshold` (default `0.90`). Per esempio, una correlazione
di `-0.95` supera la soglia predefinita, come una di `0.95`.

La modalità `near_duplicate` (default) richiede anche che le differenze
relative di rendimento e di varianza siano entrambe entro le rispettive soglie
(default `0.10` ciascuna). Per i rendimenti si divide la differenza assoluta
per il massimo tra i due valori assoluti e `1e-12`; per le varianze si divide
per il massimo tra le due varianze e `1e-12`. L'uguaglianza con le soglie è
ammessa.

### Ruolo del MWIS

Il MWIS (*maximum-weight independent set*) cerca un insieme di nodi senza
archi interni che massimizzi la somma dei pesi del grafo. Il risultato orienta
la scelta degli asset candidati al MIQP residuo, senza imporne la selezione.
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

## 7. Note specifiche

Portfolio MV formula il MIQP e fornisce l'adapter per grafo e fissaggi. Con
zero round risolve il modello completo.

La covarianza campionaria generata è semidefinita positiva per costruzione;
l'interpretazione dell'avversione al rischio dipende dalla scala temporale e
numerica dei dati.

Per i backend seguenti installare il gruppo `experiments` con
`poetry install --with experiments`. Il preflight qui descritto è specifico
di Braket: per IBM e Pasqal si seleziona il backend nel comando MV ordinario,
che con riduzione attiva può inviare lavoro remoto.

### 7.1 IBM Quantum

`ibm_local_simulator` non richiede credenziali. Per la QPU attivare la riduzione
e usare `--mis-solver-id ibm_cloud_qpu`, `--ibm-device` e un limite positivo
esplicito `--ibm-qaoa-maxiter`. Prima del lancio, verificare accesso al dispositivo,
quote e budget: il tetto per round è `maxiter + 1` job e
`ibm_shots * (maxiter + 1)` shot, incluso il campionamento finale. Per un tetto
sul run, moltiplicare per il numero massimo di round.

Per la CLI o i comandi generati dalla UIX configurare `IBM_QUANTUM_TOKEN` e
`IBM_QUANTUM_INSTANCE`, oppure il file privato `~/.ibm/credentials` (sezione INI
`[default]`, chiavi `token` e `instance`, permessi `600`). Una fonte incompleta
non viene integrata con un'altra. Il formato non è quello dell'account SDK IBM;
non committare il file. La verifica TLS resta attiva: un bundle esplicito
(`REQUESTS_CA_BUNDLE` o `CURL_CA_BUNDLE`) ha precedenza; altrimenti, se presente,
`~/.cato/cato-ca.pem` viene aggiunto temporaneamente alle CA pubbliche.

La scadenza dell'attesa locale non cancella il job. Conservare il journal in
`<output-root>/.ibm-qpu-jobs/` e non rilanciare lo stesso run/round per ottenere i
risultati. Per leggere il campionamento finale di un round variazionale già inviato:

```bash
poetry run python -m qreduce.experiments.portfolio_mv recover-ibm \
  --run-id "$RUN_ID" --round-index 0 --final
```

Usare l'indice del round a partire da zero e, se necessario, l'`--output-root`
originale o `--journal`. Al posto di `--final`, `--evaluation-index N` legge una
valutazione (indice da zero); per un job storico a parametri fissi omettere il
selettore. In caso di invio incerto, `--reconcile-job-id` verifica e registra un ID
remoto candidato senza polling. Il recupero non invia job né riprende il workflow.

### 7.2 Pasqal

Con riduzione attiva, `pasqal_local` non richiede credenziali e richiede
`--max-end-to-end-runtime-seconds=0`. Per inviare all'emulatore remoto selezionare
`--mis-solver-id pasqal_cloud_emulator --pasqal-emulator-service emu_free`.
Non sono supportati nuovi invii su QPU Pasqal.

Per il cloud usare `PASQAL_USERNAME`, `PASQAL_PASSWORD`, `PASQAL_PROJECT_ID`
oppure il file privato `~/.pasqual/credentials`, con `username`, `password` e
`project_id` nella sezione `[default]`. Proteggere il file e non committarlo.
Un timeout locale non annulla il batch: conservare il riferimento in
`<output-root>/.pasqal-cloud-jobs/<run-id>/` e leggere il batch già inviato con:

```bash
poetry run python -m qreduce.experiments.portfolio_mv recover-pasqal --reference "$REFERENCE"
```

Senza riferimento, `--batch-id` e `--project-id` devono essere forniti insieme:
si ottengono solo i conteggi grezzi e l'ordine degli atomi. Il recupero è in sola
lettura anche per i batch hardware storici. La [nota d'integrazione Pasqal](../implementation/pasqal-integration.md)
descrive verifica del payload, TLS e persistenza.

### 7.3 Amazon Braket

Il sottocomando `portfolio_mv braket` seleziona il backend e richiede riduzione
attiva e `--asset-count` esplicito per preflight, invio e recupero. Scegliere
ARN e regione e configurare un profilo AWS (oppure usare la catena credenziali
SDK) con accesso appropriato a Braket, STS, IAM e S3. CLI e UIX usano ruolo e
bucket predefiniti risolti dall'SDK. Il percorso ammette SV1 o una QPU a porte
compatibile. La UIX MV genera il preflight e, dopo conferma, il comando di invio;
non contatta AWS, non conferma l'accesso al target e non sceglie un fallback.

Esempio Bash, con `BRAKET_REGION` e `BRAKET_PROFILE` già impostate:

```bash
braket_args=(
  --run-id portfolio_20_sv1 --asset-count 20 --max-reduction-rounds 3
  --classical-solver-id scip --max-end-to-end-runtime-seconds 1800
  --device-arn arn:aws:braket:::device/quantum-simulator/amazon/sv1
  --region "$BRAKET_REGION" --profile "$BRAKET_PROFILE"
  --reps 1 --max-evaluations 12 --evaluation-shots 128 --final-shots 1024
  --local-wait-seconds 180 --remote-runtime-seconds 600
)
poetry run python -m qreduce.experiments.portfolio_mv braket preflight "${braket_args[@]}"
```

Il preflight fa chiamate in sola lettura: verifica le capacità pubblicate per il
problema del primo round e stima il tetto di task e shot. Non verifica la
compilazione sul dispositivo, le quote, i costi o la scrittura nel bucket
predefinito. Dopo aver verificato accesso, disponibilità e budget, inviare con:

```bash
poetry run python -m qreduce.experiments.portfolio_mv braket submit "${braket_args[@]}" --confirm-budget
```

`--local-wait-seconds` limita l'attesa locale per round, entro il tempo residuo
end-to-end. `--remote-runtime-seconds` limita il job remoto. Il timeout locale
non cancella il job. Conservare opzioni e journal in
`<output-root>/.braket-jobs/<run-id>/`: il recupero ripete il workflow con i
risultati correlati, senza invii, e si ferma se manca il risultato di un round.
Si può aumentare l'attesa locale o usare un ID di pubblicazione diverso.
La cancellazione è esplicita e riferita a un round, numerato da zero:

```bash
poetry run python -m qreduce.experiments.portfolio_mv braket recover "${braket_args[@]}" \
  --publish-run-id portfolio_20_sv1_recovered
poetry run python -m qreduce.experiments.portfolio_mv braket cancel "${braket_args[@]}" --round-index 0
```

Un `submit` rappresentabile in UIX può pubblicare un preferito: importarlo
rigenera il preflight, non l'invio; il consenso di spesa non viene salvato.
`recover` non produce il preferito. Per un invio incerto vedere il
[contratto del client Braket](../aws_braket_client.md#recovery).

## 8. Riferimenti

- H. Markowitz, [Portfolio Selection](https://doi.org/10.1111/j.1540-6261.1952.tb01525.x), 1952: formulazione media-varianza.
- R. Yalovetzky et al., [Quantum-Informed Portfolio Selection: An End-to-End Pipeline Validated on Trapped-Ion Hardware with Real Market Data](https://arxiv.org/abs/2607.01037), 2026: selezione di portafoglio tramite insiemi indipendenti su grafi di correlazione e riduzione ibrida quantistico-classica; approccio distinto dal modello media-varianza qui descritto.
- [SCIP Optimization Suite](https://www.scipopt.org/doc/html/): documentazione dei metodi di ottimizzazione intera e non lineare.
