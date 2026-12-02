# PTF12 con Amazon Braket Hybrid Jobs

Installare le dipendenze nell'ambiente del repository con
`poetry install --with experiments,notebooks`. Il comando rilegge problema e policy
salvati di PTF12: 12 asset, 120 osservazioni, seed 42, avversione al rischio 0.1,
pesi tra 0.04 e 0.30 per gli asset selezionati, cardinalità da 4 a 7, soglia di
correlazione 0.88, un round con dominio residuo massimo di 7 e penalità QUBO 2.
Il solve residuo usa CPLEX. Preflight, invio e recupero richiedono i run locali
`ptf_12_reduce_aer`, `ptf_12_reduce_qpu`, `ptf_12_reduce_pulser` e `ptf_12_classic`
in `outputs/portfolio_mv`, o sotto `--reference-root`. Non serve rieseguirli.
Un riferimento assente o divergente blocca l'operazione prima di AWS.
I notebook SV1 e QPU sono in `notebooks/experiments/portfolio_mv/` e non accedono
ad AWS; con run assente o incompleto lo indicano esplicitamente.
I notebook verificano problema, grafo e QUBO rispetto all'identità salvata dal
job. Nei notebook `ptf_12_classic` è un benchmark opzionale per le allocazioni.

## Configurazione UIX

In Portfolio MV, con riduzione attiva, selezionare **AWS Braket Hybrid** nella
scheda Solver. Usare un nuovo ID nella scheda Esperimento. Scegliere esplicitamente
SV1, IonQ Forte Enterprise 1 o l'ARN di una QPU gate-based compatibile; per IonQ
ARN e regione sono fissi. Le altre impostazioni del portafoglio non entrano
nel comando. Compilare i campi AWS e QAOA, poi copiare `braket preflight` nel
terminale. La pagina non richiede credenziali e non contatta AWS. Dopo aver
esaminato il preflight e il budget per quella configurazione, spuntare la
conferma per copiare `braket submit` con `--confirm-budget`. Una modifica al
comando azzera la conferma; recupero e cancellazione restano operazioni CLI.

## Preflight SV1, poi invio

Impostare un profilo autorizzato e una regione. Ruolo IAM e bucket S3 non
sono parametri della CLI né della UIX: QReduce usa i default dell'SDK Braket.
Le credenziali locali non entrano nel container. L'override esplicito
`AWS_CA_BUNDLE` o `ca_bundle` del profilo
prevale sul bundle pubblico + Cato di QReduce.

```bash
braket_args=(
  --run-id ptf_12_aws_braket_sv1
  --device-arn arn:aws:braket:::device/quantum-simulator/amazon/sv1
  --region "$BRAKET_REGION" --profile "$BRAKET_PROFILE"
  --reps 1 --max-evaluations 12 --evaluation-shots 128 --final-shots 1024
  --local-wait-seconds 180 --remote-runtime-seconds 600
)
python -m qreduce.experiments.portfolio_mv braket preflight "${braket_args[@]}"
```

Preflight è in sola lettura: verifica identità PTF12, STS, device, capacità,
shot e visibilità del ruolo predefinito (`iam:ListRoles` e `iam:GetRole`).
Riporta `bucket_verified: false`: l'SDK risolve il bucket solo durante il
submit confermato e può crearlo se manca. Il preflight non dimostra
`iam:PassRole`, trust del ruolo, accesso S3, quota o compilazione sulla QPU.
Per prezzi aggiornati consultare la [pagina AWS](https://aws.amazon.com/braket/pricing/).
Per SV1, stimare separatamente il tempo fatturato del simulatore e dell'istanza
classica; il numero di shot da solo non determina il costo. Per la QPU verificare
anche oneri per task/shot, disponibilità e compilazione. Il report mostra il
massimo carico configurato e non deduce il prezzo effettivo.

Dopo la verifica operativa e di budget, inviare esplicitamente:

```bash
python -m qreduce.experiments.portfolio_mv braket submit "${braket_args[@]}" --confirm-budget
```

## Recupero e cancellazione

Conservare il journal sotto `--output-root/.braket-jobs/` e gli stessi parametri
di submit. Se la VPN cade o scade l'attesa, riprendere **lo stesso job**:

```bash
python -m qreduce.experiments.portfolio_mv braket recover "${braket_args[@]}" \
  --local-wait-seconds 900 --publish-run-id ptf_12_aws_braket_sv1_recovered
```

Il recupero può pubblicare in un ID diverso senza cambiare l'ID del journal.
In caso di intento incerto cerca il job per nome e correlazione; se non lo
trova, non crea un job nuovo. Consultare lo stato AWS prima di qualsiasi nuovo
invio. Per annullare esplicitamente usare `braket cancel` con lo stesso binding
AWS e lo stesso `--run-id`. Nessun timeout comporta cancellazione automatica.
Per un job `FAILED` o `CANCELLED`, `recover` pubblica le eventuali valutazioni
del checkpoint negli artefatti diagnostici del round. Il run non diventa un
successo e il comando restituisce esito non zero. Il ruolo del worker deve
poter scrivere (`s3:PutObject`) e il profilo locale deve poter leggere
(`s3:GetObject`) la chiave del checkpoint nel prefisso del job.

## Analisi e passaggio a QPU

Nel notebook SV1 selezionare l'ID effettivamente pubblicato, anche se recuperato.
Verificare traccia, task, conteggi, distanza dall'MWIS esatto e post-check del
portafoglio. Solo dopo un SV1 validato, impostare un ARN QPU gate-based esplicito
e `--sv1-run` con il percorso locale del run SV1. Conservare profondità e punto
iniziale; se cambiano budget di valutazioni o shot, spiegare il motivo con
`--qpu-budget-note`. Ripetere preflight e conferma budget; non c'è fallback.

Per il nuovo tentativo usare `--run-id ptf_12_aws_braket_ionq_forte_enterprise_1`,
`--device-arn arn:aws:braket:us-east-1::device/qpu/ionq/Forte-Enterprise-1`,
`--region us-east-1` e `--sv1-run outputs/portfolio_mv/ptf_12_aws_braket_sv1`.
L'SDK risolve il bucket dalla sessione del job. Il worker usa su IonQ una decomposizione
equivalente del circuito logico; il preflight controlla i gate dichiarati,
non l'esito della compilazione hardware. Verificare finestra, coda e budget
prima di autorizzare il submit. Nessun run IonQ è ancora documentato.

Con il budget di SV1 (12 valutazioni da 128 shot e un task finale da 1.024
shot) sono al massimo 13 task e 2.560 shot. Ai prezzi pubblici on-demand della
famiglia Forte (0,30 USD/task e 0,08 USD/shot), la sola componente QPU è stimata
in 208,70 USD. Verificare le tariffe applicabili all'account; l'istanza del job,
S3 e i log non sono inclusi. È una stima, non un costo sostenuto né un'approvazione.

Il [resoconto parziale del 2 dicembre 2026](experiments/evidence/ptf12_braket_qpu_2026-12-02.json)
registra che il job su AQT Ibex-Q1 è stato recuperato come `CANCELLED` e che due
task da 32 shot sono stati completati, senza evidenza di sampling finale o
post-check. Il notebook QPU preferisce l'artefatto locale del recupero se
corrisponde al job iniziale. Cambiare l'ID del notebook QPU solo dopo aver
pubblicato il run IonQ. Un run QPU validato è confrontato offline con SV1,
Aer, FEZ, Pulser e la baseline classica quando gli artefatti sono confrontabili.
Le metriche MWIS restano distinte dal post-check e dalla qualità del portafoglio. Per un
run incompleto, le valutazioni parziali disponibili sono mostrate in tabella e
in un grafico senza punto di campionamento finale. Il requisito `--sv1-run`
riguarda il comando QPU, non il notebook.
Prima di un altro submit, verificare compilazione e finestra del dispositivo
separatamente dal preflight. I due tempi osservati (circa 17 e 24 minuti da
creazione a completamento) non sono tempo puro di calcolo e non giustificano
da soli una stima di costo o durata. Rivedere limiti locali, durata remota e
budget hardware separatamente; il costo effettivo del tentativo non è noto.

Il JSON v1 inviato contiene ARN, QUBO binaria indicizzata (termini lineari,
quadratici e offset), e parametri QAOA. Nel container girano COBYLA, task di
valutazione e campionamento finale. Il manifest indicizza job, stato e identità;
il risultato del round conserva la traccia e il costo effettivo, se disponibile
(attualmente non rilevato). Dettagli: [client Braket](aws_braket_client.md).