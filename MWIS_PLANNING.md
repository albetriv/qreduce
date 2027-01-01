# QReduce — Pianificazione certificabile della MWIS in funzione del solver

**Stato: proposta di progetto.** Questo piano descrive requisiti e criteri di
accettazione, non funzionalità già disponibili. I nomi delle nuove opzioni e
degli stati sono proposti, non costituiscono un'interfaccia pubblica.

## Obiettivo e perimetro

La **MWIS originale** è il problema ausiliario definito dal grafo pesato
`ReductionGraph` all'ingresso del pianificatore, prima di ogni trasformazione.
Il **grafo residuo** è ciò che resta dopo una o più riduzioni. Una **foglia**
è un sottoproblema logico terminale; un **task fisico** è un invio al backend.
Non esiste necessariamente una corrispondenza uno a uno tra foglie e task.

Dato il solver scelto dall'utente, individuare il miglior piano tra quelli
esplorati e verificati. Non minimizzare il numero di nodi come fine a sé
stesso. Una decomposizione deve risolvere un problema di compatibilità o
offrire un beneficio rispetto agli obiettivi dichiarati.

Il pianificatore opera tra la costruzione del grafo e la compilazione per il
backend. Non dipende dal dominio applicativo. L'ottimalità della MWIS non
implica l'ottimalità del problema a valle.

```text
ReductionGraph + solver + politica + budget
  -> analisi e generazione dei piani candidati
  -> verifica matematica, tecnica ed economica
  -> confronto dei piani e autorizzazione
  -> esecuzione dei task necessari
  -> ricostruzione e verifica sulla MWIS originale
  -> risultato e rapporto di esecuzione
```

## S1. Scelta del solver

Conservare il meccanismo di selezione esistente. Con pianificazione disattivata
il flusso non cambia. Distinguere algoritmo, provider, backend, dispositivo,
modalità di esecuzione e modalità commerciale. Non sostituire il solver senza
autorizzazione. Separare le alternative suggerite da quelle eseguite.

| Politica | Regola |
|---|---|
| `solver_required` | Richiedere almeno una foglia non banale sul solver scelto. |
| `solver_preferred` | Usare il solver scelto per le foglie non risolte analiticamente. |
| `cost_optimal` | Ammettere anche risolutori classici esplicitamente autorizzati. |

Se il presolve risolve tutto, riportare `SOLVED_BY_PRESOLVE` e zero task.
Con `solver_required` segnalare anche il requisito non soddisfatto: non
generare un invio artificiale per soddisfarlo.

## S2. Profili versionati del solver

Estendere il registro e i contratti di compilazione esistenti, evitando due
fonti di verità per la stessa capacità. Separare i dati per ciclo di vita.

| Profilo logico | Contenuto |
|---|---|
| `capabilities.json` | Formulazioni, pesi, connettività, limiti strutturali, semantica dei risultati e versione del compilatore. |
| `mapping_policy.json` | Strategie implementate, ausiliari, embedding, accorpamento e verificatori disponibili. |
| `runtime_snapshot.json` | Risorse attive, topologia, geometria, precisione, intervalli, shot, accesso, disponibilità e scadenza. |
| `pricing.json` | Modello tariffario, valuta, unità, minimi fatturabili, fonte, data di verifica e validità. |
| `performance_model.json` | Stime empiriche di qualità, tempi e affidabilità, con provenienza, numerosità e incertezza. |

La capacità effettiva è l'intersezione tra ciò che il dispositivo offre,
ciò che l'account può usare e ciò che l'adapter sa compilare e verificare.
Una proprietà mancante non equivale a una proprietà supportata. Aggiornare
i dati scaduti prima dell'invio; se cambiano vincoli o tariffe, rivalidare
il piano. Salvare per ogni esecuzione le versioni e le istantanee effettive,
senza credenziali.

Il modello empirico deve distinguere dimensione, densità, dispersione dei
pesi, strategia di mapping e numero di shot. Misurare campioni ammissibili,
gap quando noto, compilazione, coda, esecuzione e fallimenti. In assenza di
dati affidabili indicare stima non disponibile, non probabilità inventate.

## S3. Adattamento matematico e tecnico

### Riduzioni e ricostruzione

Conservare il grafo originale immutabile. Per ogni trasformazione registrare
precondizioni, identificativi dei nodi, archi coinvolti, pesi prima e dopo,
offset e regola inversa. Applicare le riduzioni consentite fino a stabilità
o esaurimento del budget di pianificazione. Ripeterle dopo ogni branching.

- Trattare nodi isolati, pesi non positivi, coppie e clique isolate.
- Separare componenti disconnesse; non ignorare mai archi tra partizioni.
- Trasferire i pesi di foglie e clique periferiche; usare dominanza e
  contrazione di gemelli soltanto dopo averne verificato le condizioni.
- Per articolazioni e separatori conservare i valori condizionati alle scelte
  di frontiera, senza contare due volte i pesi condivisi.
- In alternativa, esplorare inclusione ed esclusione di un nodo. Riutilizzare
  sottoproblemi equivalenti solo a parità di pesi, vincoli e semantica.

Per un nodo `v`, `N[v]` comprende il nodo e tutti i suoi vicini. Le identità
principali per la ricomposizione sono:

```text
REDUCE: OPT(G) = offset + OPT(H)
AND:    OPT(G) = sum_i OPT(C_i)
OR:     OPT(G) = max(OPT(G - {v}), w(v) + OPT(G - N[v]))
```

Richiedere almeno la possibilità di ricostruire una soluzione ottima della
MWIS originale dagli ottimi locali. La sola uguaglianza dei valori non basta.
Specificare separatamente se occorre preservare tutti gli ottimi. Gestire in
modo deterministico pareggi e nodi a peso nullo; non presumere che una
riduzione esatta conservi la distribuzione dei campioni.

### Compatibilità delle foglie

Verificare ciascuna coppia dispositivo-strategia di mapping. Contare le
risorse fisiche dopo compilazione, inclusi ausiliari e connessioni. Verificare
connettività, geometria, rappresentabilità dei pesi, precisione, interazioni
residue e fedeltà richiesta. La sola dimensione logica non prova eseguibilità.

Per il mapping geometrico diretto nel piano con raggio uniforme, una stella
indotta `K1,6` è un testimone di incompatibilità: almeno due dei sei vicini
entro il raggio formano al centro un angolo di al più 60 gradi e devono essere
adiacenti. L'assenza di tale stella non prova la rappresentabilità. L'ostacolo
può guidare il branching, senza escludere encoding con ausiliari o altri piani.

## S4. Esiti e certificazione

Produrre esiti distinti per singola strategia e piano complessivo. Dichiarare
sempre il perimetro: solver, strategie ammesse, politica, budget e requisiti.

| Stato | Evidenza necessaria |
|---|---|
| `DIRECTLY_ADAPTABLE` | Mapping diretto verificato. |
| `ADAPTABLE_AFTER_REDUCTION` | Riduzioni valide e mapping residuo verificato. |
| `ADAPTABLE_AFTER_DECOMPOSITION` | Piano ricostruibile con tutte le foglie richieste compatibili. |
| `SOLVED_BY_PRESOLVE` | Soluzione ricostruita senza invii. |
| `PROVEN_INCOMPATIBLE` | Prova di impossibilità nell'intero perimetro dichiarato. |
| `PROVEN_OVER_BUDGET` | Limite inferiore valido per ogni piano ammesso superiore al budget. |
| `NO_PLAN_FOUND` | Nessun candidato valido nella ricerca effettuata. |
| `PLANNING_TIMEOUT` | Ricerca interrotta per limite di tempo. |
| `UNVERIFIED` | Verifica incompleta o evidenza insufficiente. |
| `CAPABILITIES_UNAVAILABLE` | Dati tecnici necessari assenti o scaduti. |
| `UNSUPPORTED_ENCODING` | Encoding non implementato dall'adapter. |
| `ACCESS_UNAVAILABLE` | Risorsa o funzione non abilitata. |

Un timeout, un mapping fallito o un preventivo troppo elevato per un singolo
piano non dimostrano impossibilità generale. Senza limiti alle trasformazioni
e al lavoro classico, la decomposizione fino a casi banali renderebbe poco
informativa la sola nozione di adattabilità.

### Quattro verifiche indipendenti

1. **Matematica:** trasformazioni, copertura dei rami e ricostruzione.
2. **Tecnica:** vincoli fisici e fedeltà rispetto al modello dichiarato.
3. **Economica:** rispetto del budget per le voci e tariffe considerate.
4. **Qualitativa:** ammissibilità, limiti e possibilità di provare l'ottimo.

Python genera piano e testimoni. Lean verifica le proprietà formalizzate
usando pesi razionali con conversione dichiarata e importi monetari esatti.
Registrare per ogni verifica metodo, ipotesi, versione, stato ed evidenza.
Non etichettare come prova Lean un controllo numerico o una stima empirica.

Per la massimizzazione, una soluzione indipendente verificata dà un limite
inferiore `LB`. Un limite superiore `UB` può derivare da una partizione in
clique sommando il massimo tra zero e il peso maggiore di ciascuna clique.
Propagare entrambi i limiti con le stesse somme, massimi e offset del piano.
Potare un'alternativa solo se il suo limite superiore non può migliorare la
migliore soluzione ammissibile, rispettando la politica sui pareggi.

```text
LB <= OPT(G) <= UB
absolute_gap = UB - LB
```

Certificare l'ottimo quando i limiti verificati coincidono. In caso contrario
riportare il gap disponibile o il limite mancante. Un campione migliore prova
la non ottimalità del precedente, non la propria ottimalità. Non trasferire
automaticamente il gap al problema applicativo a valle.

## S5. Costi e autorizzazione

Usare il modello tariffario della modalità di accesso selezionata. Per una
tariffa con costo fisso `F` per task e costo `S` per shot, confrontare `N`
shot diretti con `k` task fisici da `n_i` shot ciascuno:

```text
C_direct = F + S * N
C_split  = k * F + S * sum_i n_i
C_split < C_direct  iff  S * (N - sum_i n_i) > (k - 1) * F
```

Un problema da 10 nodi e due problemi da 5 costano rispettivamente uno e due
task se inviati separatamente. A parità di shot **per task** il costo raddoppia
nel modello sopra. A parità di shot **totali** aumenta solo di `F`. Con un
unico invio accorpato non si aggiunge una seconda quota fissa. Confrontare
sempre piani che soddisfano la qualità globale richiesta, non soltanto locale.

Per fatturazione a tempo o prenotazione usare durata, minimi e arrotondamenti
applicabili. Separare costi di accesso, risorse classiche, compilazione,
verifica e nuovi tentativi. Distinguere costo minimo, atteso, massimo
autorizzato ed effettivo. Esplicitare le voci escluse e l'incertezza.

Imporre limiti a spesa, task, shot complessivi e per task, tentativi, tempo
di pianificazione, esecuzione e calcolo classico, profondità e nodi generati.
Prima di ogni invio riservare atomicamente il costo massimo del task:

```text
spent_cost + committed_cost + next_task_max_cost <= authorized_budget
```

Non contare due volte costi impegnati e già contabilizzati. Persistenza degli
identificativi e riconciliazione con il provider devono evitare reinvii dopo
interruzioni. Con budget vincolante bloccare invii a pagamento se il costo
massimo non è determinabile. La sola pianificazione non autorizza spese.

## S6. Separazione tra foglie logiche e task fisici

Rappresentare il piano con un grafo aciclico di dipendenze. Ai nodi `REDUCE`,
`AND` e `OR` aggiungere soluzioni analitiche o classiche autorizzate, invii,
accorpamenti, potature, riuso e ricostruzione. Registrare la corrispondenza
fra ogni foglia, le risorse fisiche assegnate e la decodifica dei risultati.

Consentire più foglie nello stesso task solo con controlli compatibili,
risorse sufficienti e verifica delle interazioni indesiderate. Contare
separatamente foglie logiche, task, shot fisici e campioni per foglia.
Non assumere indipendenza statistica delle osservazioni accorpate.

- **Piano statico:** costruire prima dell'invio tutte le dipendenze, verificare
  le foglie e presentare un preventivo. È la prima modalità da implementare.
- **Piano adattivo:** aggiornare limiti, rami attivi e budget dopo ogni esito.
  Verificare ogni nuova decisione prima dell'invio. Al raggiungimento di un
  limite restituire il miglior testimone disponibile e lo stato delle prove,
  senza dichiarare risolti rami inesplorati.

## S7. Confronto con l'esecuzione diretta

Valutare sempre il piano diretto. Se non ammissibile, registrarne la ragione.
Confrontarlo con presolve, decomposizione, mapping ausiliari, accorpamento e
strategie ibride autorizzate. Escludere prima i piani che violano requisiti
obbligatori di correttezza, qualità, accesso o budget.

Tra i piani ammissibili minimizzare per default, in ordine, costo atteso,
tempo complessivo, task fisici e complessità di ricostruzione. A parità di
benefici preferire il piano diretto. Consentire priorità alternative per
tempo, task, qualità o gap certificato, e la visualizzazione delle opzioni
non dominate. Distinguere qualità stimata da garanzia dimostrata.
Documentare spazio esplorato, limiti della ricerca e motivazione della scelta.
Non dichiarare il piano globalmente ottimo senza una prova dedicata.

## Interfaccia e tracciabilità

Separare in UIX e nell'interfaccia di esecuzione **Analizza e pianifica** da
**Autorizza ed esegui**. Presentare alternative, dipendenze, trasformazioni,
compatibilità, costi, durata, incertezze e stato delle quattro verifiche.
L'autorizzazione riguarda il piano o i limiti espliciti del piano adattivo.

Conservare identificativo e impronta del grafo originale, politica, profili,
versioni, candidati scartati e motivi, piano scelto, certificati, limiti,
registro dei task, spesa e soluzione ricostruita. Controllare indipendenza
e peso sul grafo originale prima di restituire il risultato alla pipeline.

## Criteri di accettazione

Usare piccoli grafi sintetici con ottimo enumerabile, profili simulati e
tariffe fittizie. I test automatici non devono richiedere invii a pagamento.

| ID | Scenario e risultato atteso |
|---|---|
| AT-01 | Pianificazione disattivata: comportamento precedente invariato. |
| AT-02 | Grafo compatibile: il confronto contiene il piano diretto. |
| AT-03 | Due task con stessi shot per task e nessun beneficio: preferire il singolo invio meno costoso. |
| AT-04 | Accorpamento verificato: due foglie, un task e decodifica distinta. |
| AT-05 | Presolve completo: zero invii, anche con solver obbligatorio; segnalare l'eventuale requisito insoddisfatto. |
| AT-06 | Componenti disgiunte: ottimo ricostruito uguale all'enumerazione diretta. |
| AT-07 | Stella indotta `K1,6`: rifiutare il solo mapping geometrico diretto descritto in S3. |
| AT-08 | Timeout: nessuna dichiarazione d'impossibilità. |
| AT-09 | Budget insufficiente anche includendo impegni concorrenti: bloccare l'invio. |
| AT-10 | Prezzi scaduti e budget vincolante: aggiornare o bloccare. |
| AT-11 | Campione migliorabile: verificare il testimone migliore senza attribuirgli l'ottimalità. |
| AT-12 | Limiti verificati coincidenti: certificare l'ottimo anche con rami potati validamente. |
| AT-13 | Ripresa dopo interruzione: riconciliare il task senza duplicarlo. |
| AT-14 | Foglie, clique periferiche e pesi nulli: verificare offset, ricostruzione e gestione dei pareggi. |
| AT-15 | Separatore e branching: confrontare valore e soluzione ricostruita con enumerazione indipendente. |
| AT-16 | Pesi o interazioni alterati senza prova di fedeltà: non dichiarare equivalenza esatta. |
| AT-17 | Mapping diretto impossibile: valutare le alternative autorizzate. |

## Sequenza di implementazione

1. **Profili e tariffe:** registro, istantanee versionate, preventivo e budget.
2. **Riduzioni esatte:** regole, ricostruzione, miglioramento dei campioni e
   formato dei testimoni progettato insieme al verificatore.
3. **Diagnostica del mapping:** controlli per backend e motivazioni verificabili
   senza eseguire task.
4. **Pianificazione statica:** alternative, dipendenze, accorpamento, riuso e
   confronto con il piano diretto.
5. **Verifica Lean:** formalizzare prima riduzioni, branching, ricostruzione e
   limiti; estendere poi le prove a costi e ostacoli geometrici supportati.
6. **Esecuzione adattiva e UIX:** gestione dei task, ripresa, potature,
   misurazione dei risultati e confronto tra preventivo e consuntivo.