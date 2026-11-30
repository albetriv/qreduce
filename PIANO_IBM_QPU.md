# Piano: portafoglio media-varianza su QPU IBM

## Obiettivo e riferimento

Ripetere il problema della run `outputs/portfolio_mv/ptf_12_reduce_aer`
su hardware IBM, scegliendo la QPU compatibile più libera al momento
dell'invio. La QPU risolve euristicamente il problema MWIS ausiliario per
la riduzione; CPLEX risolve poi il portafoglio ridotto.

La run di riferimento usa 12 asset, seed di generazione 42, 120 osservazioni,
avversione al rischio 0.1, limiti individuali 0.04 e 0.3, cardinalità tra
4 e 7, grafo `correlation_only` con soglia 0.88 e 1.000 shot. La QAOA Aer
usa due livelli e fino a 100 valutazioni COBYLA.

## Fase 1: prova iniziale su hardware — riuscita

1. Verificare dipendenze, credenziali e accesso all'istanza IBM, senza
   esporre o registrare il token. Verificare quota e costi prima dell'invio.
2. Interrogare i dispositivi accessibili e scegliere quello con meno job in
   attesa fra le QPU operative e compatibili con circuito e numero di shot.
   La coda è una fotografia del momento, non una garanzia di attesa minima.
3. Usare il nome selezionato con `--ibm-device`: la CLI richiede un
   dispositivo esplicito e non seleziona automaticamente la QPU più libera.
4. Riprodurre dati e configurazione della run di riferimento con un nuovo
   `run-id`, `ibm_cloud_qpu` e 1.000 shot. Non passare il seed Aer né le
   opzioni QAOA locali, non supportati dal backend QPU della fase 1.
5. Inviare un solo job, conservando journal e file di lock. Un timeout locale
   non annulla il job remoto: usare `recover-ibm` per recuperarne i campioni,
   senza reinviare. Il recupero non riavvia la pipeline del portafoglio.
   Se l'invio è incerto, riconciliare tramite il tag di correlazione prima
   di qualsiasi eventuale nuovo invio.
6. Verificare che i dati del problema coincidano e confrontare campioni,
   dominio selezionato, fattibilità e obiettivo finale con la run Aer.

La fase 1 ha usato un circuito a un livello con gamma e beta fissati, non una
QAOA variazionale né un confronto a parità di algoritmo con Aer. È già riuscita
su hardware reale nella run `ptf_12_reduce_ibm_qpu`, job
`dc6s39uq4uuc73ac3cj0` sul dispositivo `ibm_marrakesh`, con 1000 shot. I problemi
Aer e QPU sono identici; gli obiettivi finali del portafoglio sono:

- Aer: `-0.12650455010750242`.
- QPU: `-0.11897876290435219`.

I campioni e la riduzione sono euristici e non certificano l'ottimo. Questa
prova storica non valida il nuovo ciclo variazionale della fase 2.

## Fase 2: QAOA variazionale su QPU

L'implementazione sostituisce i parametri fissi di `ibm_cloud_qpu` con
un ciclo QAOA variazionale e COBYLA. Il contratto documentato è:

1. `--ibm-qaoa-reps`: intero positivo, default `2`.
2. `--ibm-qaoa-maxiter`: intero positivo obbligatorio esplicito, senza default
   QPU. Le 100 valutazioni predefinite di Aer non sono un budget QPU implicito.
3. Ogni livello parte da gamma `0.8` e beta `0.4`, con tutti i gamma prima dei
   beta. Inizializzazione e scala del circuito non sono dichiarate equivalenti
   ad Aer, anche usando stessa profondità e stesso ottimizzatore.
4. Ogni valutazione usa gli shot configurati; il campionamento finale separato
   usa gli stessi shot al miglior punto effettivamente valutato, non a un punto
   non valutato restituito da COBYLA. I limiti superiori per round sono:

   ```text
   jobs <= maxiter + 1
   total_shots <= shots * (maxiter + 1)
   ```

5. Il journal riserva il round una sola volta e registra le identità
   `<round>/qaoa/eval:N` e `<round>/qaoa/final`, con parametri, shot, device,
   identificativi dei job e artefatti esatti dell'invio, senza credenziali.
   Non conserva conteggi durevoli: i risultati sono letti dal job remoto in
   sola lettura durante il recupero. La
   prenotazione impedisce il riavvio automatico o il rilancio di COBYLA per lo
   stesso run/round, anche dopo un'interruzione o un invio incerto.
6. `recover-ibm --evaluation-index N` recupera una valutazione con indice da
   zero; `--final`, mutuamente esclusivo, seleziona il finale ed è il default
   per i round variazionali. Il recupero legacy a singolo job per round resta
   disponibile senza selettori. Il recupero non invia nuovi job, non crea un
   finale assente, non riprende COBYLA e non riavvia la pipeline. Gli invii
   incerti richiedono riconciliazione tramite tag e ID del job selezionato.

L'implementazione e la validazione offline della fase 2 sono complete, con
test mirati IBM e documentazione superati. Prima di qualsiasi prova hardware
occorre concordare un budget massimo esplicito per job e shot, oltre ai budget
temporali. Il timeout locale non annulla i job remoti.

## Stato

- **Fase 1:** riuscita su hardware, con job e risultati riportati sopra.
- **Fase 2:** implementazione e validazione offline complete; specifiche,
  guide ed esempi CLI allineati. Hardware variazionale non ancora eseguito:
  prova pendente, subordinata a un budget esplicito.
- **Verifiche finali:** 216 test mirati IBM, TLS, documentazione e preferiti
  superati; Ruff, controllo Poetry e verifica dei diff superati. Suite completa:
  1723 passati, 8 saltati e 5 failure preesistenti, riprodotte anche su HEAD
  (quattro test legati ai notebook rinominati e un vecchio mock Aer).
- **Compatibilità reale:** recuperato nuovamente il job storico
  `dc6s39uq4uuc73ac3cj0` su `ibm_marrakesh`, con tutti i 1000 shot, senza
  nuovi invii. Nessun job hardware variazionale avviato.