# Amazon Braket Hybrid Jobs per Portfolio MV

Installare l'SDK con `poetry install --with experiments`. In Portfolio MV,
con almeno un round di riduzione, selezionare **AWS Braket Hybrid** nella scheda
Solver. La UIX passa gli stessi parametri di problema, grafo, riduzione e solve
classico degli altri backend. Non contatta AWS. Il dispositivo è esplicito:
SV1, il preset IonQ con ARN e regione fissi, oppure una QPU gate-based compatibile.
Il flusso non sostituisce il problema né seleziona un dispositivo di fallback.
Il sottocomando `braket` è già una scelta esplicita di backend MIS.
Ricopiare i comandi eventualmente salvati prima di questo aggiornamento:
il flusso generico richiede `--asset-count` esplicito e non accetta comandi
storici privi di questo parametro.

## Preflight e invio

`--evaluation-shots` imposta le letture di ciascuna valutazione QAOA;
`--final-shots` imposta separatamente il budget di campionamento finale.
Solo quest'ultimo produce gli esiti MIS: tutte le bitstring logiche distinte
con le occorrenze. Il core di riduzione le elabora tutte prima di scegliere le candidate.

Esempio CLI con 20 asset, al massimo tre round e SCIP per il solve residuo:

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

Il preflight è in sola lettura. Usa lo stesso costruttore MWIS canonico della
riduzione per la QUBO del primo round, controlla le capacità pubblicate del
dispositivo e mostra il carico massimo per job e
per run. Non dimostra che il circuito compili sulla QPU, né verifica quote,
prezzi o accesso in scrittura a S3. Il ruolo IAM predefinito viene risolto
dal preflight; il bucket S3 viene risolto solo durante l'invio.

Ogni round che esegue MWIS può creare un job a pagamento. Il limite di round
è un massimo: il workflow sperimentale può fermarsi prima. Un ampliamento
nel round corrente riusa i campioni senza inviare un nuovo job. L'attesa
locale per round è limitata anche dal tempo residuo end-to-end; scadere non
cancella il job.
Dopo aver verificato compatibilità e budget, confermare nella UIX oppure usare:

```bash
poetry run python -m qreduce.experiments.portfolio_mv braket submit "${braket_args[@]}" --confirm-budget
```

Le pubblicazioni del flusso generico salvano l'invocazione in
`command_line.txt`. Per un `submit` rappresentabile nel configuratore Portfolio MV,
il runner pubblica anche `ui_favorite.json`: importandolo si ripristinano i
parametri e si ottiene un comando `braket preflight`. Il consenso di spesa non
viene salvato nel preferito e va confermato di nuovo per l'invio. Un `recover`
registra il proprio comando, ma non genera un preferito.

## Recupero e cancellazione

Conservare la configurazione originale e i journal in
`<output-root>/.braket-jobs/<run-id>/`. Il recupero ripete il workflow usando i
risultati dei job già inviati; non invia nuovi job e si ferma se raggiunge un
round senza job correlato. È possibile aumentare `--local-wait-seconds` e
pubblicare i risultati con un ID diverso senza cambiare l'ID del journal:

```bash
poetry run python -m qreduce.experiments.portfolio_mv braket recover "${braket_args[@]}" \
  --publish-run-id portfolio_20_sv1_recovered
poetry run python -m qreduce.experiments.portfolio_mv braket cancel "${braket_args[@]}" --round-index 0
```

La cancellazione è esplicita e riguarda un singolo round, numerato da 0.
Per i job precedenti al workflow generico usare `braket ptf12 recover` o
`braket ptf12 cancel`, come nella [guida del benchmark storico](aws_braket_ptf12.md).
Per i dettagli operativi, vedere la [guida del client](aws_braket_client.md).