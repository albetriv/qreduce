# Piano di refactor — Standardizzazione delle CLI degli esperimenti QReduce

**Stato:** piano di implementazione. I comandi illustrano il target, non attestano che il refactor sia già disponibile.

**Decisione Portfolio SR — Opzione A: selezione esplicita obbligatoria.**
Con riduzione attiva, Portfolio SR richiede `--mis-solver-id dwave_simulated_annealing`.
Non esiste un solver MIS implicito. Senza questa opzione il comando deve fallire
prima di avviare il calcolo. Con `--max-reduction-rounds 0` si esegue la baseline
classica e non si specificano né solver MIS né parametri MIS.

## 1. Obiettivi e perimetro

- Adottare la soluzione action: un solo comando pubblico per famiglia, solo opzioni nominate, nessun sottocomando o argomento posizionale.
- Uniformare nomi, significati, unità, ordine, validazioni e messaggi delle opzioni comuni. Esporre solo funzionalità supportate.
- Allineare CLI, API di esperimento, UIX, preferiti, help, specifiche, documentazione, notebook e test.
- Non prevedere alias, migrazioni o vincoli di retrocompatibilità.
- Non modificare la formulazione matematica né gli algoritmi di riduzione e risoluzione per effetto della standardizzazione.

## 2. Comandi e azioni

```text
poetry run python -m qreduce.experiments.<famiglia> --action <azione> [opzioni]
```

Il valore predefinito di `--action` è `run`. In tutte le CLI `--max-reduction-rounds` vale `0` per default: la riduzione richiede un valore positivo e il solver esplicito. La UIX esplicita sempre `--action`.

| Azione | portfolio_mv | portfolio_sr | facility_location | internal_audit |
|---|---|---|---|---|
| `run` | Sì | Sì | Sì | Sì |
| `catalog-runs` | Sì | Sì | Sì | Sì |
| `catalog-instances` | No | No | Sì | Sì |
| `preflight` | Sì | No | No | No |
| `recover` | Sì | No | No | No |
| `cancel` | Sì | No | No | No |

`run` esegue l'intero esperimento, inclusi solve classico, post-check e pubblicazione dei risultati.
Le azioni di catalogazione leggono dati esistenti. Le azioni remote operano solo sulle combinazioni previste nella sezione 5.
Le opzioni non applicabili all'azione selezionata vanno rifiutate, non ignorate.

## 3. Solver e parametri comuni

### Solver MIS e classici

| Esperimento | Solver MIS disponibili con riduzione attiva |
|---|---|
| Portfolio MV | `dwave_simulated_annealing`, `ibm_local_simulator`, `ibm_cloud_qpu`, `pasqal_local`, `pasqal_cloud_emulator`, `aws_braket_hybrid` |
| Portfolio SR | `dwave_simulated_annealing` |
| Facility Location | `dwave_simulated_annealing` |
| Internal Audit | `dwave_simulated_annealing` |

Richiedere `--mis-solver-id` con riduzione attiva. In particolare, in Portfolio SR
non ricavarlo automaticamente dal fatto che il solver ammesso sia uno solo.
Tutte le famiglie supportano anche la baseline senza riduzione e i solver classici `scip` (default) e `cplex`.

**Portfolio SR:** rimuovere da parser, API Python, configurazione, esecuzione, UIX e preferiti
le integrazioni IBM, Pasqal e Braket, comprese quelle locali. Eliminare opzioni, conferme,
validazioni e test non pertinenti. Non rimuovere i backend condivisi usati da Portfolio MV.

### Gruppi di opzioni, nell'ordine di presentazione

1. Operazione: `--action`.
2. Generali: `--run-id`, `--output-root`, `--log-config`.
3. Dati di ingresso: generazione sintetica, CSV oppure `--instance` per Facility Location e Internal Audit.
4. Modello: parametri specifici, ad esempio `--risk-aversion` per MV e `--risk-free-rate` per SR.
5. Grafo: modalità e soglie coerenti con il problema.
6. Riduzione: `--max-reduction-rounds`, `--candidate-domain-min-items`, `--candidate-domain-max-items`, `--num-source-mis-candidates`, `--min-reduction-ratio`, `--target-binary-variables`, `--max-end-to-end-runtime-seconds`.
7. Solver MIS: `--mis-solver-id` e opzioni del backend selezionato.
8. Solver classico: `--classical-solver-id`, `--classical-time-limit-seconds`.
9. Recupero interno alla riduzione: `--recovery-policy-on-domain-too-small`, `--recovery-policy-on-infeasible`, `--max-recovery-attempts`. È distinto dal recupero di job remoti.
10. Certificazione Lean: solo Portfolio MV, per i percorsi compatibili, un round e nessun export del modello residuo.
11. Export: `--model-export`, `--model-export-path`.
12. Operazioni remote: provider, opzioni dedicate e conferma di invio.
13. Catalogazione: sorgente e destinazione dei cataloghi.

Verificare il supporto effettivo dei parametri per famiglia. Mostrare solo i gruppi pertinenti.
Uniformare la semantica dei limiti temporali, incluso lo zero. Documentare i default specifici quando giustificati dal modello.

### D-Wave locale

Condividere parser e validazione delle seguenti opzioni tra tutte le famiglie:

| Opzione | Regola |
|---|---|
| `--mis-num-reads` | Intero positivo |
| `--mis-num-sweeps` | Intero positivo |
| `--mis-embedding-profile` | `none`, `pegasus_p16` o `zephyr_z12` |
| `--mis-chain-strength` | Numero finito positivo, solo con embedding attivo |

Usare il simulatore locale e i profili di embedding QReduce. Rifiutare i parametri D-Wave con altri solver e tutti i parametri MIS nella baseline.

## 4. Esempi di esecuzione target

Negli esempi Bash, `CSV_PATH` e `INSTANCE` identificano file compatibili con la famiglia selezionata. Usare ID di run nuovi.

```bash
poetry run python -m qreduce.experiments.portfolio_mv \
  --action run --run-id mv_classic_001 --asset-count 100 \
  --max-reduction-rounds 0 --classical-solver-id scip

poetry run python -m qreduce.experiments.portfolio_mv \
  --action run --run-id mv_reduce_001 --asset-count 100 \
  --max-reduction-rounds 1 --mis-solver-id dwave_simulated_annealing \
  --mis-num-reads 100 --mis-num-sweeps 1000 \
  --mis-embedding-profile pegasus_p16 --classical-solver-id scip

poetry run python -m qreduce.experiments.portfolio_sr \
  --action run --run-id sr_reduce_001 --csv-path "$CSV_PATH" --asset-count 100 \
  --max-reduction-rounds 1 --mis-solver-id dwave_simulated_annealing \
  --mis-num-reads 100 --mis-num-sweeps 1000 \
  --mis-embedding-profile pegasus_p16 --classical-solver-id scip

poetry run python -m qreduce.experiments.facility_location \
  --action run --run-id fl_reduce_001 --instance "$INSTANCE" \
  --max-reduction-rounds 1 --mis-solver-id dwave_simulated_annealing \
  --mis-num-reads 100 --mis-num-sweeps 1000 \
  --mis-embedding-profile pegasus_p16 --classical-solver-id scip

poetry run python -m qreduce.experiments.internal_audit \
  --action run --run-id ia_reduce_001 --instance "$INSTANCE" \
  --max-reduction-rounds 1 --mis-solver-id dwave_simulated_annealing \
  --mis-num-reads 100 --mis-num-sweeps 1000 \
  --mis-embedding-profile pegasus_p16 --classical-solver-id scip
```

## 5. Operazioni remote di Portfolio MV

| Destinazione | Azioni supportate |
|---|---|
| AWS Braket | `run`, `preflight`, `recover`, `cancel` |
| IBM QPU | `run`, `recover` |
| Emulatore cloud Pasqal | `run` |
| Batch Pasqal esistente | `recover` |

- Usare `--mis-solver-id` per `run` e `preflight`, `--provider` per `recover` e `cancel`. Non chiedere entrambi.
- Usare prefissi `--ibm-`, `--pasqal-` e `--braket-` per i parametri specifici, inclusi dispositivo, regione, profilo, shot, iterazioni e timeout.
- Richiedere `--confirm-remote-submit` per ogni nuovo invio remoto. Per Braket include la conferma di budget. Rifiutarlo nelle altre azioni e nei run locali.
- Validare l'intera configurazione prima dell'invio. Preflight e recupero non possono creare job. L'annullamento opera solo su un job identificato.
- Non ripristinare l'autorizzazione all'invio caricando un preferito.

Esempi di sintassi target. Il primo autorizza un invio remoto; nei test usare client simulati.

```bash
poetry run python -m qreduce.experiments.portfolio_mv \
  --action run --run-id mv_ibm_001 --asset-count 12 \
  --max-reduction-rounds 1 --mis-solver-id ibm_cloud_qpu \
  --ibm-device "$IBM_DEVICE" --ibm-qaoa-maxiter 10 \
  --classical-solver-id scip --confirm-remote-submit

poetry run python -m qreduce.experiments.portfolio_mv \
  --action recover --provider ibm --run-id mv_ibm_001
```

## 6. Cataloghi e confronti nella UIX

```bash
poetry run python -m qreduce.experiments.portfolio_mv --action catalog-runs
poetry run python -m qreduce.experiments.portfolio_sr --action catalog-runs
poetry run python -m qreduce.experiments.facility_location --action catalog-runs
poetry run python -m qreduce.experiments.internal_audit --action catalog-runs

poetry run python -m qreduce.experiments.facility_location --action catalog-instances
poetry run python -m qreduce.experiments.internal_audit --action catalog-instances
```

`catalog-runs` legge e valida i risultati disponibili, aggiorna il catalogo UIX e segnala i run non indicizzabili.
`catalog-instances` indicizza gli input locali. Nessuna delle due azioni richiede `--run-id`, solver o credenziali cloud.

Per il confronto, eseguire separatamente la baseline e il run ridotto, aggiornare il catalogo,
ricaricarlo nella UIX e selezionare due run. La UIX genera il report. Non introdurre export HTML o JSON da terminale.

Eliminare i comandi applicativi di benchmark, i relativi punti di ingresso, esempi e controlli UIX.
Rimuovere il codice inutilizzato, mantenendo le verifiche interne necessarie alla correttezza.

## 7. Architettura e help

Realizzare con `argparse` una componente condivisa per azioni, gruppi di opzioni, validazione,
conferme remote, errori, catalogazione e help contestuale. Ciascuna famiglia dichiara capacità,
parametri specifici, acquisizione dati e funzioni di esecuzione. Evitare quattro implementazioni delle stesse regole.

- `--help`: sintassi, azioni, solver, esempi validi e accesso agli help dettagliati.
- `--action catalog-runs --help`: sole opzioni di catalogazione dei run.
- `--action run --mis-solver-id dwave_simulated_annealing --help`: opzioni di esecuzione compatibili con D-Wave.
- `--action recover --provider ibm --help`: sole opzioni pertinenti al recupero IBM.

Per ogni opzione indicare significato, tipo, valori, default, unità, obbligatorietà, incompatibilità e comportamento in caso di omissione.
L'help deve funzionare senza file di input, solver installati, credenziali o parametri obbligatori dell'esecuzione.

## 8. UIX, preferiti e notebook

- Allineare tutti e quattro i configuratori: ordine delle opzioni, default, validazioni, tooltip, comandi inline e multilinea.
- Esplicitare sempre `--action` e il solver MIS nei run ridotti, anche in Portfolio SR. Non emettere opzioni MIS nelle baseline.
- Uniformare i controlli D-Wave locali e rimuovere da SR ogni controllo associato agli altri backend.
- Aggiornare salvataggio, caricamento, importazione, esportazione e generazione automatica dei preferiti senza conversioni storiche.
- Uniformare istruzioni e comandi di aggiornamento dei cataloghi; verificare selezione dei run e visualizzazione del confronto.
- Mantenere la logica applicativa nei moduli Python; nei notebook solo configurazione minima, lettura, analisi tramite funzioni importate e presentazione.

## 9. Artefatti e documentazione

Nella directory di progetto `outputs/` identificare i risultati incompatibili e verificare le dipendenze di test e notebook.
Distinguere i registri dei job remoti attivi o recuperabili dai risultati eliminabili. Eliminare solo gli artefatti incompatibili
e i cataloghi obsoleti. Dove possibile rigenerare esempi locali e cataloghi, senza invii remoti.

Allineare README, specifiche, guida generale, guide delle quattro famiglie, esempi, notebook e testi UIX.
La documentazione utente deve descrivere esclusivamente il target implementato e verificato:
nessuna guida di migrazione, sintassi dismessa, tabella di conversione o esempio non eseguibile.
Organizzare le guide per problema, formulazione, grafo, CLI, azioni, parametri, esempi, artefatti,
catalogazione e confronto, note specifiche e riferimenti.

## 10. Fasi di implementazione

1. Inventariare CLI, opzioni, valori predefiniti, dipendenze e capacità per famiglia.
2. Implementare la componente CLI condivisa con validazioni, help e test del contratto.
3. Adeguare Portfolio SR: solo D-Wave locale, selezione esplicita obbligatoria, baseline classica.
4. Adeguare Facility Location e Internal Audit: punto di ingresso della famiglia, `--instance`, cataloghi.
5. Adeguare Portfolio MV: azioni remote, autorizzazioni e certificazione Lean.
6. Eliminare i comandi applicativi di benchmark e i punti di ingresso duplicati.
7. Allineare le quattro UIX, i preferiti e i pannelli di confronto.
8. Pulire gli artefatti incompatibili, rigenerare i cataloghi e aggiornare documentazione e notebook.
9. Eseguire i test integrati e verificare la coerenza tra CLI, UIX, specifiche ed esempi.

## 11. Criteri di accettazione

- [x] Quattro punti di ingresso pubblici, solo opzioni nominate, nessun sottocomando o comando di benchmark.
- [x] Le opzioni comuni hanno semantica uniforme. Le combinazioni non supportate producono errori chiari.
- [x] Portfolio SR rifiuta un run ridotto senza `--mis-solver-id` e qualsiasi solver diverso da `dwave_simulated_annealing`.
- [x] Portfolio SR accetta la selezione esplicita di D-Wave e la baseline senza solver MIS. Nessun percorso SR può inviare job remoti.
- [x] Facility Location e Internal Audit usano esclusivamente D-Wave locale per il MIS. Profili e chain strength sono validati in tutte le famiglie.
- [x] Portfolio MV conserva i backend previsti e la certificazione Lean nei flussi compatibili.
- [x] Client simulati verificano assenza di invii senza conferma, durante preflight, recupero, help e catalogazione.
- [x] Gli help generali e contestuali funzionano senza dipendenze di esecuzione e descrivono soltanto capacità disponibili.
- [x] I comandi delle quattro UIX e i preferiti sono validi; nessun preferito riattiva il consenso remoto.
- [x] I cataloghi sono aggiornabili senza solver. La UIX confronta due run esistenti per ogni famiglia senza avviare nuovi calcoli.
- [ ] Nessun artefatto incompatibile è indicizzato. Documentazione, esempi e notebook sono verificati e coerenti con il target.
- [ ] I test automatici e i controlli di regressione confermano la correttezza della pipeline e dei risultati matematici.

## 12. Verifica del 27 dicembre 2026

- Otto run locali riusciti: baseline implicita e un round con solver esplicito per ciascuna famiglia.
- Cataloghi ricostruiti con `python -S` e sorgenti locali: 11 MV, 5 SR, 4 Facility Location, 4 Internal Audit; 16 e 5 istanze rispettivamente.
- Chrome: comandi baseline e ridotti, esportazione e importazione dei preferiti e confronti su tutte le famiglie; revoca del consenso MV al cambio del numero di asset. Nessun invio remoto.
- Node: 54 superati, 4 saltati. Python: 2389 superati, 25 saltati, 12 falliti prima della verifica mirata dei due casi di chain strength in baseline. Dopo la correzione del test, tutti i 16 casi di chain strength sono passati.
- Restano aperti quattro casi di identità storica PTF12 Braket (`problem_sha256` diverso), cinque casi legati al notebook IonQ assente e un caso relativo alle intestazioni del notebook IBM FEZ. Non alterare le identità attese né i registri dei job per aggirare i controlli.
