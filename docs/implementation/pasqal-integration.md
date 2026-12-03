# Integrazione Pasqal: stato e limiti

Questa pagina descrive il codice presente nel workspace. Il [piano di migrazione](../../PIANO-MIGRAZIONE-PASQAL-MWIS.md) documenta obiettivi e motivazioni, non costituisce di per sé una prova remota del backend.

I backend registrati sono `pasqal_local` e `pasqal_cloud_emulator`, quest'ultimo solo con `EMU_FREE`. Non sono disponibili nuovi invii QPU o fallback non pesati; il recupero dei riferimenti storici rimane in lettura. Il gruppo Poetry `experiments` installa Pulser e l'SDK cloud; il backend locale non richiede credenziali. La disponibilità dipende dalle versioni installate e dall'accesso al servizio.

## Compilazione pesata e fedeltà

La QUBO di `CanonicalMWISProblem` è l'obiettivo canonico del round. I backend
condividono `dmm_compiler.compile_dmm` e il profilo Pulser
`WeightedAnalogDevice`. Il compilatore traduce i coefficienti lineari in
detuning per atomo, combinando il canale globale con una mappa DMM quando i
valori differiscono. I backend usano scala 2 e ampiezza 3; l'ampiezza finale è
zero. Pulser verifica i limiti del dispositivo; il compilatore controlla anche
sincronizzazione, durata e precisione effettivamente programmata della mappa.
La rampa DMM parte da zero se valida. Altrimenti, per rispettare il detuning
medio minimo, il compilatore può adattarne soltanto il valore iniziale, senza
modificare il detuning finale. Se la rampa non rispetta i limiti per sito o
totali, la compilazione fallisce. Al controllo del detuning finale si aggiunge
solo il margine dovuto all'arrotondamento dei pesi della mappa in Pulser; la
verifica di fedeltà usa i detuning effettivamente programmati e mantiene la
propria tolleranza invariata. Non si applicano saturazioni né fallback a
sequenze non pesate.

La verifica esatta enumera tutti gli stati binari fino a 12 nodi e confronta
la QUBO con l'energia diagonale finale, includendo le interazioni fisiche di
tutte le coppie, anche non-archi. Certifica solo se il minimo degli stati non
ottimi canonici è separato dal minimo degli ottimi oltre la tolleranza. Sono
registrati gap, distorsioni e degenerazioni canonica e fisica, inclusi gli
ottimi canonici ammessi. Una riduzione della degenerazione è possibile; una
fedeltà non verificabile o non certificata impedisce l'esecuzione.

La certificazione riguarda l'endpoint diagonale, non la dinamica: non garantisce
che un numero finito di shot misuri un ottimo o un independent set.
Validazione, eventuale repair e ranking classico dei campioni restano distinti
dalla codifica fisica pesata.

## Backend locale `pasqal_local` e mapping

Il backend esegue localmente la sequenza con Pulser e `QutipBackendV2`. La
ricerca geometrica, condivisa con il cloud, posiziona i nodi vicino ai vicini
già collocati e verifica archi e non-archi con raggio 10 e margine 1
micrometro, oltre ai vincoli del dispositivo e alla fedeltà QUBO. La ricerca è
limitata: il suo esaurimento non dimostra che un grafo sia irrappresentabile.
La sola soglia geometrica è un'approssimazione e non certifica la fisica.

Sono accettati `layout_attempts` e `layout_seed` in compilazione, `shots` in
esecuzione. Le vecchie opzioni `use_legacy_pulse` e
`allow_unfaithful_physics` non sono supportate. Il default a basso livello
è uno shot. L'adapter restituisce tutte le bitstring logiche distinte del
campionamento finale con le relative occorrenze, inclusi gli esiti con conflitti.
Nelle CLI portfolio MV e SR `--pasqal-shots` imposta le misure (default 100);
`--max-distinct-samples` sovrascrive il limite di elaborazione, che per
default coincide con gli shot richiesti. Il limite locale di 12
atomi è distinto dal limite fisico del dispositivo. Il seed del layout non
controlla il sampling. Il backend non supporta seed di sampling, timeout o
cancellazione; nelle CLI portfolio MV e SR la riduzione locale richiede
`--max-end-to-end-runtime-seconds=0`.

## Audit delle trasformazioni e presolve

Il presolve ricontrolla versione, ordine dei nodi, valori binari, peso,
cardinalità e certificazione confrontandoli con il risultato esatto ricalcolato.
Il backend locale verifica anche la coerenza del presolve con la QUBO canonica;
entrambi verificano il payload di presolve confrontandolo con il risultato del
grafo. Le opzioni di compilazione sono validate anche quando non viene costruito
un impulso.
Provider effettivo e sorgente del risultato sono `qreduce`, backend
`presolve_exact`; il backend richiesto resta registrato. Gli shot richiesti sono
conservati ma `effective_shots=0`: viene prodotto un solo risultato deterministico
(`deterministic_result_count=1`, `occurrence_count=1`), non una misura fisica.
Il presolve è per ora attivato nel backend Pasqal, non è un bypass universale
delle verifiche di disponibilità/capacità della pipeline per tutti i solver.

Il completamento è disabilitato per default e richiede flag e policy coerenti.
Il candidate record conserva vettori raw, dopo repair e dopo completamento,
energie distinte, nodi rimossi/aggiunti, policy e tempo di completamento.
La deduplicazione dopo le trasformazioni somma le occorrenze e unisce gli ID
delle sorgenti prima di occupare gli slot di selezione.
Il confronto UI mostra presolve, codifica dei pesi, strategia, esito del controllo
di indipendenza e aggiunte classiche; negli artefatti precedenti i dati assenti
restano non disponibili, senza ricostruzioni arbitrarie.

I payload compilati correnti usano versione 4 per il locale e versione 2
per il cloud. Le sequenze di versioni precedenti non sono eseguite
implicitamente: vanno ricompilate. Questo non impedisce la lettura degli
artefatti e dei riferimenti storici supportati.


## Emulatore cloud `pasqal_cloud_emulator`

QReduce implementa l'esecuzione remota su emulatori Pasqal Cloud tramite il
backend `pasqal_cloud_emulator`. Questo backend è separato da `pasqal_local` e
richiede:
- Le dipendenze del gruppo Poetry `experiments`
- Credenziali Pasqal Cloud configurate
- Selezione esplicita del servizio emulatore

### Installazione

```bash
# Pulser/QuTiP e SDK Pasqal Cloud
poetry install --with experiments
```

### Backend `pasqal_cloud_emulator`

Il backend `pasqal_cloud_emulator` compila localmente con Pulser ed esegue
remotamente su Pasqal Cloud. Caratteristiche:

- **Compilazione locale**: usa Pulser/WeightedAnalogDevice e il compilatore DMM condiviso con il locale
- **Presolve**: grafi senza archi sono risolti esattamente senza invio cloud
- **Servizio esplicito**: richiede `_emulator_service` (solo `emu_free` supportato)
- **Solo servizio gratuito**: nessun consenso sintetico e nessun fallback a servizi a pagamento
- **Verifica prima del POST**: ricostruisce e ricompila la sequenza, verificando
  binding, coordinate, detuning e fedeltà del payload
- **Persistenza pre-polling**: il batch ID viene salvato atomicamente prima della prima lettura

### Architettura invio/polling

L'architettura separa esplicitamente:
1. **Invio** (`submit_sequence`): usa il formato e il trasporto di `pasqal-cloud`
   0.24.0 senza passare da `submit()` o dai retry del POST; non segue redirect.
   Accetta solo gli endpoint batch HTTPS predefiniti globale e `sa` dell'SDK,
   verifica TLS attiva e `HTTPAdapter` standard con retry totali pari a zero.
   Endpoint personalizzati, adapter diversi o retry abilitati sono rifiutati
   prima di ottenere il token: possono quindi impedire l'invio anche se legittimi.
   Il vincolo dipende dai dettagli interni della versione 0.24.0; aggiornare
   l'SDK richiede una nuova verifica di compatibilità prima dell'abilitazione.
2. **Callback persistenza**: chiamato tra invio e polling, scrive atomicamente
   il job reference su file
3. **Polling** (`wait_for_completion`): attende completamento con limite temporale monotono
4. **Lettura** (`read_batch_results`): recupera i risultati dal batch completato
5. **Decodifica** (`decode_results_to_samples`): converte a RawMISSample,
   condivisa tra esecuzione diretta e recupero

Questo design garantisce che:
- Non partano letture del batch prima della scrittura durevole dell'ID
- Se la persistenza fallisce, l'errore include il batch_id per recupero manuale
- Il recupero usa la stessa logica di lettura/decodifica dell'esecuzione diretta

### Limite temporale monotono

Il timeout per il polling viene calcolato come tempo residuo:
```
tempo_residuo = limite_iniziale - tempo_gia_speso_in_solve()
```
Il limite temporale limita nuove letture e pause del polling. Non interrompe una chiamata
SDK già in corso, inclusi i retry delle letture: non è una deadline rigida.

### Verifica TLS

Il backend **rifiuta** la connessione se la variabile `PASQAL_SKIP_SSL_VERIFY`
è impostata. Questa è una protezione contro configurazioni insicure che
disabilitano la verifica TLS. Il check si applica sia a `solve()` che a
`recover_job_results()`.

Il modulo condiviso `qreduce.cloud_tls` può fornire a un SDK un bundle
temporaneo con le CA pubbliche di `certifi` e la CA di `~/.cato/cato-ca.pem`.
Pasqal lo applica tramite `REQUESTS_CA_BUNDLE` per tutta l'operazione cloud,
dall'autenticazione alla lettura dei risultati, anche in recupero. Se
`REQUESTS_CA_BUNDLE` o `CURL_CA_BUNDLE` sono già impostate a un valore non
vuoto, vengono rispettate. Se la CA locale manca si usa il comportamento
standard; se è presente ma non valida, il backend restituisce un errore.
Il bundle temporaneo viene rimosso e l'ambiente del processo ripristinato
al termine. Durante l'operazione la variabile è visibile a tutto il processo;
non vengono modificati il contesto `ssl` globale, la shell o i file di sistema.

### Uso dalla CLI

```bash
python -m qreduce.experiments.portfolio_mv \
  --run-id test-cloud \
  --asset-count 6 --graph-edge-mode correlation_only --correlation-threshold 0.9 \
  --mis-solver-id pasqal_cloud_emulator \
  --pasqal-emulator-service emu_free \
  --pasqal-shots 100
```

Questo comando invia un batch reale se il grafo richiede esecuzione remota.

Il configuratore Portfolio MV offre **Pasqal Cloud (EMU_FREE)** solo con la
riduzione attiva. Usa lo stesso campo Shot di Pasqal locale, ma accetta anche
un limite temporale globale positivo. La UIX genera il comando senza leggere credenziali, inviare
batch o recuperarli; per il recupero si usa il sottocomando CLI `recover-pasqal`.

### Credenziali

Le credenziali sono risolte in ordine:
1. Variabili d'ambiente: `PASQAL_USERNAME`, `PASQAL_PASSWORD`, `PASQAL_PROJECT_ID`
2. File profilo: `~/.pasqual/credentials`

Esempio di file profilo (da creare manualmente, NON committare):

```ini
[default]
username = <your-pasqal-email>
password = <your-pasqal-password>
project_id = <your-project-id>
```

Proteggere il file con ACL appropriati e non sincronizzarlo su cloud.

### Persistenza e recupero dei job

Il backend salva le informazioni del job (batch_id, node_order, shots,
atom_to_node_map) **immediatamente dopo l'invio, prima di iniziare il polling**.
Questo consente il recupero dei risultati in una sessione successiva senza
reinviare il job.

Il riferimento si trova in `<output-root>/.pasqal-cloud-jobs/<run-id>/`,
fuori dagli artefatti pubblicati a fine run. Per recuperare campioni canonici:

```bash
poetry run python -m qreduce.experiments.portfolio_mv recover-pasqal \
  --reference "$OUTPUT_ROOT/.pasqal-cloud-jobs/$RUN_ID/pasqal_cloud_job_$BATCH_ID.json"
```

Senza riferimento, usare `--batch-id` e `--project-id` insieme: verranno
restituiti solo i conteggi grezzi e l'ordine degli atomi. Il progetto deve
coincidere con quello delle credenziali. Il comando restituisce JSON e usa
i codici `0` per successo, `2` per batch ancora pendente o attesa scaduta,
e `1` per errori di recupero o stati terminali non riusciti.

Funzioni di persistenza disponibili:
- `save_job_reference()`: salva prima del polling
- `load_job_reference()`: carica un riferimento salvato
- `recover_job_results()`: recupera risultati da batch_id senza reinvio
- `recover_job_to_samples()`: recupero completo con decodifica a RawMISSample
- `find_job_references()`: cerca riferimenti in una directory

Lo schema persistente corrente include versione del payload e binding; resta
supportata la lettura dei riferimenti storici compatibili. Include:
- batch_id e service
- project_id (non segreto, per audit)
- run_id, round_index, compiled_job_id
- node_order e atom_to_node_map per la decodifica risultati
- shots, timestamp, profilo e versione SDK

### Validazioni

Il backend valida:
- Disponibilità SDK (Pulser per compilazione, pasqal-cloud per esecuzione)
- Credenziali configurate
- Servizio emulatore supportato
- TLS non disabilitato
- Coerenza payload compilato vs esecuzione
- Target configurato vs compilato

### Limiti attuali

- Solo `emu_free` supportato (nessun MPS, SV, o QPU)
- Nessun fallback automatico tra servizi
- Il timeout locale non annulla il job remoto
- QReduce limita prudenzialmente l'invio a 12 atomi, come limite dell'integrazione QReduce. Il limite non si applica al presolve locale.
- Se la creazione fallisce senza ID e senza un rifiuto certo, l'esito è ignoto:
  riconciliare con Pasqal prima di qualsiasi nuovo invio.
- Lo smoke test su servizio reale richiede autorizzazione esplicita

### Test

I test cloud non richiedono credenziali reali: usano mock del provider oppure
classi SDK reali con richieste HTTP intercettate. Il flusso CLI verificato è
end-to-end solo nel processo di test, non verso Pasqal Cloud. Non è documentata
qui alcuna prova remota end-to-end del backend DMM QReduce su `EMU_FREE`; i
mock non dimostrano accettazione o esecuzione del payload da parte del servizio.
Le prove DMM su due istanze citate nel piano riguardano la compatibilità della
codifica, non questo backend. I test coprono:
- Validazioni di configurazione e parametri
- Presolve per grafi senza archi
- Persistenza e recupero job reference
- Sanitizzazione errori SDK (nessun segreto nei log)
- Tampering payload
- **End-to-end**: singola submission, persistenza pre-polling, recovery senza reinvio
- **Verifica TLS**: rifiuto connessione con TLS disabilitato

```bash
poetry run pytest tests/solving/mwis/test_pasqal_cloud_emulator_backend.py \
  tests/experiments/portfolio_mv/test_pasqal_cloud_flow.py \
  tests/solving/mwis/test_dmm_compiler.py \
  tests/solving/mwis/test_pasqal_local_weighted.py \
  tests/solving/mwis/test_qubo_fidelity.py -v
```
