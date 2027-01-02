# QReduce — Verifica di compatibilità della MWIS con il solver

**Stato: proposta di progetto.** Questo documento descrive la prima versione
del pianificatore, non funzionalità già disponibili.

I nomi dei nuovi campi, degli esiti e delle azioni UIX sono proposte, non
interfacce pubbliche. I contratti esistenti citati in S2 sono punti di
integrazione, non una garanzia che ogni adapter soddisfi già i requisiti.

## S1. Obiettivo, definizioni e perimetro

Dato un grafo pesato `ReductionGraph` e il solver scelto dall'utente, stabilire
se la MWIS può essere eseguita su quel solver con un mapping supportato,
direttamente o dopo un adattamento esatto. Basta trovare il primo piano
verificato: non serve cercare il migliore.

L'intervento deve rispondere a tre domande distinte:

1. **La MWIS può essere eseguita sul solver e sulla topologia scelti?**
   Prima del campionamento, verificare il mapping e le risorse necessarie
   per ogni sottoproblema, oppure spiegare cosa impedisce di concludere.
2. **Le trasformazioni necessarie per adattarla preservano matematicamente
   il problema MWIS?** Dimostrare che dagli ottimi locali si ricostruisce
   almeno un ottimo originale, tenendo conto dei pesi già fissati.
3. **La soluzione restituita dal solver è valida sul grafo MWIS originale?**
   Dopo la decodifica e la ricostruzione, controllare indipendenza e peso
   sull'originale. Se basta il presolve, effettuare il controllo già in analisi.

L'analisi non invia task e non sostituisce il solver. Disattivandola, il flusso
esistente resta invariato. La compatibilità non garantisce che il solver
troverà l'ottimo.

Il pianificatore opera sul `ReductionGraph` prodotto dalla pipeline, prima
dell'invio al backend, senza dipendere dal dominio applicativo. Distingue
il solver logico dal backend o dispositivo effettivo e dalla sua
configurazione. Il rapporto di analisi include il piano quando ne è stato
verificato uno.

La **MWIS originale** cerca un insieme di nodi a peso massimo senza due
estremi di uno stesso arco. Si riferisce al grafo in ingresso a questa
analisi, non al problema applicativo a valle né a eventuali round successivi.
Il **residuo** è il sottografo indotto dai nodi rimasti dopo il presolve.
Una **componente connessa** è un insieme massimale di nodi collegati da
cammini, con tutti gli archi interni.

**Ipotesi sui pesi.** Per ogni nodo della MWIS originale e dei sottografi
indotti il peso è finito e appartiene all'intervallo chiuso `[0, 1]`:

```text
0 <= w(v) <= 1
```

Il vincolo è individuale: non si richiede che la somma sia uno. Offset,
peso della soluzione e valore ottimo possono superare uno. I coefficienti
dell'encoding seguono i vincoli del backend (S4), non questo intervallo.

Un **sottoproblema logico** è una MWIS da risolvere; un **task fisico** è
un invio al backend. Compilare non equivale a inviare. Il **mapping** traduce
il sottoproblema nella rappresentazione del backend e stabilisce come leggere
le risposte. Il **piano** associa a ogni sottoproblema necessario un mapping
verificato e indica come ricomporre la soluzione.

```text
Grafo e selezione -> profili -> tentativo diretto
  se non verificato -> presolve -> residuo -> eventuali componenti
  primo piano completo o soluzione analitica -> verifica Lean se richiesta
  -> rapporto (anche in caso di arresto o verifica incompleta)
Solo su richiesta esplicita, con piano compatibile:
  rapporto + selezione corrente -> rivalidazione -> esecuzione
  -> decodifica -> ricostruzione -> controllo sull'originale e, se
     richiesta, verifica Lean della soluzione prima della restituzione
```

L'equivalenza matematica riguarda la conservazione di almeno un ottimo.
La compatibilità tecnica riguarda l'eseguibilità nella configurazione
verificata. L'ottimalità riguarda il risultato concreto e richiede evidenza
distinta. Nessuna di queste proprietà dimostra l'ottimalità a valle.

La prima versione include la certificazione Lean del nucleo matematico.
La modalità scelta stabilisce quando richiederla e quando la sua assenza
blocca l'uso del risultato. Non cambia il solver né estende la ricerca.

## S2. Selezione del solver e integrazione nella pipeline

Con analisi disattivata non richiedere nuovi profili, parametri o rapporti.
Con analisi attiva operare dopo la costruzione del grafo e prima di `solve()`:

1. Validare l'ingresso secondo `ReductionGraph`, che richiede pesi finiti
   non negativi. Il pianificatore verifica inoltre il limite superiore di
   S1, senza troncare o riscalare i pesi. Un grafo fuori dominio è un
   errore di input, non una prova di incompatibilità. Conservare il grafo
   immutabile e il suo ordine canonico per l'intera analisi.
2. Risolvere l'identificativo logico con `MISSolverRegistry`. Distinguere il
   provider che offre il servizio, il backend che implementa l'esecuzione,
   la famiglia, la modalità e il dispositivo concreto, se applicabile.
   Registrare separatamente richiesta e configurazione osservata. Risolvere
   i valori predefiniti e vincolare il piano alla selezione effettiva.
3. Usare `MISExecutionAdapter.capabilities()` e `RuntimeCapabilities` come
   base dei profili. Per ogni grafo da compilare preparare il relativo
   `CanonicalMWISProblem` e una `MISCompilationRequest` coerente con ordine
   locale, round, parametri, destinazione e tempo residuo.
4. Riutilizzare `validate_compilation_request` e ispezionare l'esito di
   `compile()` tramite `MISCompilationResult` e, in caso di successo,
   `CompiledMISJob`. Non invocare `solve()` né percorsi indiretti di invio.

Applicare lo stesso contratto agli adapter integrati e personalizzati. Se
una compilazione può avviare un task, non chiamarla in analisi. Annotare
la verifica mancante. Solver non risolto, dispositivo difforme o adapter
indisponibile non autorizzano sostituzioni. Se possibile proseguire con le
verifiche indipendenti dal backend, incluso il presolve.

Per Lean seguire il modello di Portfolio MV: Python prepara i dati e invoca
un verificatore locale precompilato, non la UIX. Valutare il riuso del
protocollo e della gestione dei tempi, mantenendo distinti i formati di
dominio. I teoremi generali di QReduce e il verificatore Portfolio MV non
costituiscono una formalizzazione della MWIS: servono teoremi e controlli
specifici per grafi pesati e massimizzazione.

## S3. Profili versionati del solver

Estendere il registro MWIS e i contratti di compilazione esistenti senza
duplicare le capacità in UIX. Distinguere tre gruppi di dati, senza imporre
file separati:

| Dati | Contenuto minimo |
|---|---|
| Capacità del backend | Formulazioni supportate, limiti strutturali, rappresentazione e precisione dei pesi, semantica dei risultati. |
| Strategie di mapping | Encoding e controlli implementati dall'adapter, eventuali ausiliari, regole di decodifica e versione dell'adapter e del compilatore. |
| Istantanea operativa | Dispositivo e risorse effettive, topologia o geometria dove rilevante, limiti operativi (inclusi gli shot se applicabili), disponibilità, accesso e validità temporale. |

Una capacità è utilizzabile solo se il backend la offre, l'account può
accedervi e l'adapter sa compilarla e verificarla. Il rapporto conserva gli
identificativi e le versioni dei profili e l'istantanea effettivamente usata,
anche tramite un riferimento immutabile, senza credenziali. Se un dato
necessario è mancante o scaduto, acquisirlo o aggiornarlo senza inviare task;
se non è possibile verificare un piano, motivare l'esito `INCONCLUSIVO`.

### S3.1. Capacità strutturali

Per ogni formulazione indicare quali limiti si applicano prima e dopo la
compilazione: variabili, interazioni, grado, coppie collegabili, intervalli
e risoluzione dei coefficienti. Distinguere limiti inderogabili da indicazioni
euristiche. Precisare se il risultato contiene assegnamenti decodificabili,
valori aggregati o soli punteggi. Un valore atteso da solo non identifica
un insieme indipendente.

### S3.2. Strategie di mapping

Associare a ogni strategia un identificativo stabile, versione, priorità,
formulazioni di ingresso e uscita, precondizioni, trasformazioni, ausiliari,
regole inverse ed evidenze che il verificatore sa controllare. Dichiarare
se la compilazione è possibile senza invii. Non dedurre il supporto di un
encoding dalla sola disponibilità della formulazione di destinazione.

### S3.3. Istantanea operativa

Registrare fonte, istante di acquisizione e scadenza in UTC, risorse attive,
collegamenti o posizioni utilizzabili, intervalli operativi, limiti sugli
shot e autorizzazioni pertinenti. Per proprietà statiche indicare la versione
che ne determina la validità. Non riusare dati di un dispositivo per un altro.

### S3.4. Capacità effettive

Intersecare i vincoli di backend, account, adapter e istantanea: per esempio,
un limite strutturale di 12 risorse e una disponibilità di 9 permettono al
massimo 9 risorse, non necessariamente collegate nel modo richiesto.

Per ogni requisito distinguere **supportato**, **non supportato** (con
evidenza), **sconosciuto**, **scaduto** e **non applicabile** (con motivo).
Un dato mancante blocca solo i controlli che ne dipendono. Se un aggiornamento
cambia un vincolo condiviso, ricontrollare anche le componenti già verificate:
il piano deve essere valido per una configurazione coerente.

## S4. Verifica tecnica del mapping

Valutare ogni coppia sottoproblema-strategia sul dispositivo selezionato.
Per ogni controllo registrare requisito, valore osservato, unità, metodo,
esito e riferimento all'evidenza. Una violazione necessaria può interrompere
il tentativo prima della compilazione.

1. **Precondizioni.** Controllare identità, accesso, modalità, formulazione,
   ordine dei nodi, limiti logici e parametri operativi, inclusi gli shot.
2. **Compilazione.** Verificare che l'artefatto corrisponda alla richiesta e
   al sottografo. Conservare le associazioni tra identificativi originali,
   variabili compilate, ausiliari, risorse fisiche e ordine dei risultati.
3. **Risorse fisiche.** Contare le risorse realmente occupate, incluse quelle
   ausiliarie. Controllare connessioni, geometria, interazioni indesiderate
   e coefficienti effettivi. Tre nodi logici che richiedono cinque risorse
   non entrano in un dispositivo da quattro con quel mapping.
4. **Fedeltà.** Documentare conversioni, scala, costanti, penalità e regola
   inversa. Verificare che gli ottimi compilati decodificabili secondo il
   contratto restituiscano ottimi locali e che non siano introdotti ottimi
   spuri. Distinguere le costanti dell'encoding dall'offset del presolve.
   Arrotondamenti o interazioni residue senza prova di conservazione non
   consentono di attestare equivalenza esatta. La compilazione riuscita
   da sola non basta.

**Esempio di esclusione circoscritta.** Nel piano euclideo, se due nodi sono
adiacenti se e solo se distano al massimo un raggio uniforme, una stella
indotta `K1,6` è impossibile. Fra sei raggi verso le foglie due formano un
angolo di al più 60 gradi. Per il teorema del coseno la distanza fra quelle
foglie non supera il maggiore dei due raggi, quindi le foglie sarebbero
adiacenti. Conservare gli identificativi del centro e delle sei foglie e
verificare l'assenza di archi fra queste. L'assenza della stella non prova
la rappresentabilità; la sua presenza non esclude encoding con ausiliari.

La verifica tecnica resta obbligatoria anche con Lean. Una futura prova
formale di un vincolo fisico varrebbe rispetto alla topologia, ai limiti e
al modello forniti. Non attesterebbe che il provider li abbia comunicati
correttamente, che il dispositivo sia disponibile o che l'account vi acceda.
Non attribuire a Lean la prova geometrica precedente senza formalizzarla.

## S5. Adattamenti matematici esatti

Indicare con `OPT(G)` il peso massimo di un insieme indipendente di `G`.
Operare sempre su sottografi indotti. Per ogni passo conservare regola,
precondizione verificata, impronte prima e dopo, nodi con pesi originali,
archi rimossi, variazione dell'offset e istruzione inversa. Le informazioni
derivabili possono essere riferimenti al grafo originale e ai passi precedenti.

### S5.1. Nodi a peso nullo

Escludere un nodo di peso zero anche se incidente ad archi. Eliminarlo da
qualsiasi soluzione non ne riduce il peso e non crea conflitti. Viceversa
ogni soluzione del residuo è valida senza reinserirlo.

```text
w(v) = 0  ->  OPT(G) = OPT(G - {v})
```

In caso di pareggio lasciare il nodo escluso. Non si preservano necessariamente
tutti gli ottimi né la distribuzione dei campioni. Solo lo zero esatto è
eliminabile con questa regola, non un peso positivo prossimo a zero.

### S5.2. Nodi isolati positivi

Verificare il grado nel grafo corrente, non solo nell'originale. Un isolato
positivo si può aggiungere senza conflitti e migliora ogni soluzione che lo
omette. Includerlo fra i nodi fissati, sommare il peso una sola volta e
reinserirlo nella ricostruzione.

```text
degree_G(v) = 0 and w(v) > 0  ->  OPT(G) = w(v) + OPT(G - {v})
```

Applicare S5.1 e poi S5.2 in ordine canonico fino a stabilità. Ogni passo
elimina almeno un nodo. Non tagliare archi per creare isolati.

### S5.3. Componenti disconnesse

Per il residuo `H` verificare copertura completa, disgiunzione dei nodi,
connessione interna e assenza di archi fra componenti. Conservare pesi e
ordine relativo dei nodi. Un insieme indipendente si restringe a insiemi
indipendenti locali; qualsiasi loro unione è indipendente in `H`. Ne segue:

```text
OPT(H) = sum_i OPT(C_i)
```

### S5.4. Ricostruzione

Siano `F` i nodi positivi fissati, `S_i` le soluzioni locali decodificate e
`W` la somma dei pesi originali. Nel piano non decomposto considerare un
solo sottoproblema; nel presolve completo la somma vuota vale zero.

```text
offset = W(F)
S_original = F union (union_i S_i)
W(S_original) = offset + sum_i W(S_i)
OPT(G) = offset + sum_i OPT(C_i)
```

L'unione di soluzioni ammissibili è ammissibile; servono ottimi locali per
dedurre l'ottimo globale con questa identità. Se il residuo è vuoto, verificare
`F` sull'originale e la catena delle riduzioni prima di dichiarare la soluzione.

### S5.5. Ricomposizione dei campioni in un unico candidato

Per il singolo round pianificato produrre **un solo candidato globale**,
anche quando il solver restituisce molti campioni per componente. Non serve
allineare le letture né generare tutte le combinazioni.

1. Per ogni sottoproblema decodificare i campioni di `MISBackendResult`
   secondo il mapping e ricondurre gli indici locali agli ID originali.
   Scartare con motivazione assegnamenti incompleti, non decodificabili,
   con ID estranei o con conflitti. Ricalcolare il peso dai nodi originali.
2. In una sola scansione per componente conservare il campione ammissibile
   di peso maggiore. A parità scegliere la lista di indici selezionati
   lessicograficamente minore nell'ordine canonico originale. Per copie della
   stessa scelta conservare come riferimento il minore `raw_sample_id`.
   Frequenza, probabilità ed energia locale non determinano il vincitore.
3. Se manca un campione valido per una componente necessaria, fermarsi come
   in S11. Un assegnamento completo con tutti i nodi esclusi è invece una
   soluzione vuota valida, non una risposta mancante.
4. Unire le scelte locali, reinserire una sola volta i nodi fissati e
   riordinare gli ID secondo il grafo originale. Applicare S5.4 e S12 prima
   di passare il candidato alla pipeline. Non aggiungere l'offset al peso
   già ricalcolato sull'unione completa.

Sia `A_i` l'insieme non vuoto dei campioni ammissibili disponibili per la
componente `i`. Poiché non esistono conflitti fra componenti, vale:

```text
max_{S_1 in A_1, ..., S_k in A_k} (offset + sum_i W(S_i))
    = offset + sum_i max_{S in A_i} W(S)
```

Ogni combinazione è limitata dalla somma dei massimi locali e l'unione dei
vincitori raggiunge tale somma. È quindi la migliore combinazione **fra i
campioni disponibili**, non necessariamente un ottimo della MWIS originale.

## S5 bis. Certificazione Lean del nucleo matematico

### Teoremi generali e verifica dell'istanza

Formalizzare una volta le regole di S5 su grafi finiti con pesi razionali
in `[0, 1]`. Dimostrare anche la correttezza del verificatore: se accetta
un testimone per un dato grafo, valgono le proprietà dichiarate per quel
grafo. Compilare il verificatore dai sorgenti verificati. Non considerare
una prova né un test Python né una funzione Lean che restituisce un booleano
senza un teorema che colleghi l'accettazione alla proprietà matematica.

Per ogni istanza fornire separatamente il grafo originale e il **testimone**,
ossia i dati che consentono di ricontrollare il piano. Lean ricostruisce i
residui dall'originale, non assume vere le precondizioni dichiarate da Python
e non cerca un altro piano né risolve nuovamente la MWIS.

| Livello e momento | Controllo sul testimone | Proprietà da dimostrare |
|---|---|---|
| L1, riduzione S5.1 | Nodo presente, peso esattamente nullo, rimozione dei soli archi incidenti, offset invariato. | Escludere il nodo conserva il valore ottimo e permette di sollevare un ottimo residuo. |
| L1, riduzione S5.2 | Nodo ancora presente, positivo e isolato nel residuo corrente; incremento pari al suo peso. | Reinserirlo conserva l'indipendenza e aggiunge esattamente il peso previsto. |
| L2, partizione S5.3 | Parti non vuote, connesse, disgiunte ed esaustive; pesi e archi indotti invariati, nessun arco trasversale. | L'unione delle soluzioni locali ammissibili è ammissibile; gli ottimi si sommano. |
| L2, composizione S5.4 | Ripetere i passi in ordine, confrontare residui, parti, nodi fissati, offset totale e regola inversa. | Valgono le identità di S5.4; dagli ottimi locali si ricostruisce almeno un ottimo originale. |
| L3, soluzione concreta | Controllare scelte locali, unione, ID, indipendenza e peso esatto sul grafo originale. | La soluzione è ammissibile e il peso è un limite inferiore per la MWIS originale. |
| L3, scelta fra campioni (S5.5) | Verificare che ogni vincitore appartenga alla lista locale valida fornita e che nessun altro elemento della lista pesi di più. | La ricomposizione massimizza il peso fra le combinazioni delle liste verificate, senza enumerarle. |

Per questo obbligo fornire le liste locali decodificate, non il prodotto
cartesiano. Lean ne verifica l'ammissibilità e ricalcola i pesi esatti.
La garanzia riguarda le liste ricevute: la completezza dell'estrazione dai
risultati del backend resta responsabilità di Python. Il controllo della
scelta non si applica al presolve completo, che non produce campioni.

Per un piano diretto verificare in L2 la trasformazione identità con offset
zero e un solo sottoproblema, anche se il grafo è disconnesso. Non imporre
il controllo di connessione a un residuo non decomposto. Per il presolve
completo, incluso il grafo vuoto, verificare già in analisi L2 con residuo
vuoto e L3 sulla soluzione ricostruita: l'ottimo del residuo è zero e la
catena dimostra l'ottimalità senza task. Negli altri casi L3 segue l'esecuzione.

**L4, estensione futura:** fedeltà degli encoding, vincoli tecnici formalizzati
e prove di incompatibilità come quella di S4. Nessuno di questi obblighi è
incluso nel certificato L1–L3 della prima versione, nemmeno in `required`.

### Pesi esatti e confine della verifica

Certificare il valore memorizzato nel `ReductionGraph`, non il decimale
arrotondato per la visualizzazione. Per la prima versione proporre la
convenzione versionata `exact_input_v1`: interi con denominatore uno, `float`
finiti convertiti con `as_integer_ratio()` senza arrotondare. Per esempio:

```text
float(0.1) -> 3602879701896397 / 36028797018963968
```

Trasmettere numeratore e denominatore come stringhe di interi decimali in
forma ridotta, denominatore positivo e zero canonico `0/1`. Ricalcolare in
aritmetica razionale offset e somme dai singoli pesi, non dal totale in
virgola mobile. Nessuna tolleranza può sostituire un'uguaglianza Lean.
Lean controlla per ogni peso individuale che il numeratore sia compreso
tra zero e il denominatore, estremi inclusi, prima di verificare i passi.

La CLI ricava nuovamente dal grafo corrente la tabella ordinata di ID, pesi
e archi e la confronta con l'ingresso certificato. Lean verifica la struttura
del grafo ricevuto e la corrispondenza dei passi con tale ingresso. Dichiarare
come assunzioni la fedeltà dell'estrazione e del trasporto dei dati e l'uso
del verificatore previsto. La prova non copre il codice Python che costruisce
il grafo dal dominio applicativo né recupera precisione già persa a monte.

## S6. Ordine di ricerca e arresto

1. Per un grafo vuoto verificare subito la soluzione vuota. Altrimenti
   tentare il grafo originale, senza presolve, in ordine di priorità delle
   strategie ammesse e poi per identificativo. Fermarsi al primo successo,
   anche se un presolve avrebbe potuto risolvere il grafo.
2. In assenza di successo applicare S5.1-S5.2. Se il residuo è vuoto,
   concludere come in S5.4. Se è cambiato, tentarlo intero. Non ripetere
   lo stesso tentativo su un grafo invariato a parità di configurazione.
3. Se resta un residuo con più componenti, tentarle nell'ordine del primo
   nodo canonico. Per ciascuna fermarsi al primo mapping verificato sullo
   stesso solver. Sono ammesse strategie diverse se compatibili con la
   configurazione comune. Non dividere ulteriormente una componente connessa.
4. Verificare la copertura e la ricostruzione. Restituire il primo piano
   completo; non confrontarne prestazioni o dimensioni. Se una componente
   è esclusa per tutte le strategie, il percorso decomposto è escluso.

Dichiarare durata massima e numero massimo di tentativi prima di iniziare.
Contare un tentativo per ogni coppia grafo-strategia avviata, anche se
respinta al controllo preliminare. Trasmettere il tempo residuo al compilatore.
Registrare ordine, parametri, eventuale seme, consumi e verifiche omesse.
All'esaurimento di un limite fermare la ricerca senza promuovere risultati
parziali. Un'eccezione o un insuccesso euristico lascia il tentativo incerto;
provare le alternative ancora possibili entro i limiti. Non promettere
riproducibilità numerica se il compilatore non è deterministico.

Durante la ricerca raccogliere il testimone dai passi effettivi. Al primo
piano completo o presolve risolutivo applicare la politica di S8 prima di
autorizzarne l'uso. Dichiarare il limite di tempo Lean per fase, rispettando
anche il tempo complessivo residuo. Non contare le verifiche Lean come
tentativi di mapping. Un blocco di certificazione non avvia una ricerca di
piani alternativi e non dimostra l'impossibilità di usare il solver.

## S7. Piano statico di esecuzione

Il piano è completo prima di qualsiasi invio. Deve contenere:

- identificativo, versione dello schema, riferimento all'analisi, impronta
  originale, selezione effettiva e versioni dei profili;
- tipo `diretto`, `ridotto` o `decomposto`; quest'ultimo può includere
  presolve. Per il diretto il registro è vuoto e l'offset è zero;
- registro ordinato di S5, nodi fissati ed esclusi, offset e partizione;
- per ogni sottoproblema: ID, impronta, ordine locale, strategia e versione,
  parametri, risorse assegnate, artefatto compilato o riferimento immutabile,
  decodifica e controlli superati;
- ordine di esecuzione e regola di unione con rimando agli ID originali;
- politica Lean, obblighi applicabili e riferimenti al testimone e alle
  evidenze di S9, se richiesti. Per il presolve senza piano associare le
  evidenze direttamente alla soluzione nel rapporto.

Ogni nodo originale deve essere fissato, escluso o assegnato a un solo
sottoproblema. Nessuna componente può mancare. Non accorpare sottoproblemi
in uno stesso invio. Registrare separatamente sottoproblemi, task effettivi
e campioni: un artefatto compilato non è una ricevuta di esecuzione.

## S8. Esiti ed evidenze

| Esito | Significato |
|---|---|
| `COMPATIBILE` | Esiste un piano verificato sul solver scelto. Indicare se è diretto o adattato. |
| `RISOLTA_DAL_PRESOLVE` | La soluzione ottima è ricostruibile senza task. Non attesta la compatibilità con il solver. |
| `INCOMPATIBILE` | L'impossibilità è dimostrata per tutte le strategie ammesse nel perimetro dichiarato. |
| `INCONCLUSIVO` | La verifica è incompleta: per esempio mancano dati o accesso, scade il tempo o non emerge un piano valido. |

Il fallimento del mapping diretto, da solo, non dimostra l'incompatibilità.

Per ogni percorso distinguere successo, esclusione dimostrata e verifica
incompleta. Per escludere un grafo occorre escludere tutte le strategie
ammesse, anche mediante un vincolo comune. Per escludere la decomposizione
basta una componente necessaria così esclusa. Per concludere `INCOMPATIBILE`
coprire **tutti** i percorsi applicabili di S6 e indicare perché gli altri
non si applicano. Una lista vuota di strategie per mancanza di informazioni
non costituisce prova. La conclusione non riguarda altri solver o riduzioni.

| Evidenza alla chiusura dell'analisi | Decisione |
|---|---|
| Una strategia fallisce, un'altra verifica l'intero grafo | `COMPATIBILE`, diretto. |
| Diretto incerto, residuo o tutte le componenti verificati | `COMPATIBILE`, adattato. |
| Backend non accessibile, presolve completato e verificato | `RISOLTA_DAL_PRESOLVE`. |
| Diretto incerto, decomposizione esclusa | `INCONCLUSIVO`: resta aperto il diretto. |
| Una componente senza mapping per timeout e nessun piano alternativo | `INCONCLUSIVO`, non restituire un piano parziale. |
| Vincolo necessario violato per ogni percorso applicabile | `INCOMPATIBILE`, allegare la copertura delle esclusioni. |

Usare codici diagnostici subordinati, non nuovi esiti. Per esempio
`LIMIT_EXCEEDED` richiede limite, valore e ambito; `SEARCH_TIMEOUT` richiede
tempo e passo interrotto; `ACCESS_UNAVAILABLE`, `PROFILE_EXPIRED`,
`COMPILATION_FAILED` e `FIDELITY_UNVERIFIED` identificano la verifica
mancante. Un codice non sostituisce la motivazione complessiva.

### S8.1. Politica Lean e autorizzazione

Distinguere l'esito di compatibilità, lo stato della certificazione per fase
e il permesso di usare il piano o la soluzione. La CLI determina gli obblighi
applicabili da S5 bis, **non** dalla sola lista ricevuta nel rapporto. Non
contare come mancanti i passi non eseguiti o la soluzione non ancora prodotta.

| Modalità | Regola quando i controlli ordinari sono superati |
|---|---|
| `off` | Non invocare Lean. Indicare `NOT_REQUESTED`, senza dichiarazioni di prova formale. |
| `optional` | Tentare la verifica. Con copertura incompleta, timeout o verificatore indisponibile consentire l'uso con avviso esplicito, salvo rifiuto o errore di integrità. |
| `required` | Consentire l'uso solo con `VERIFIED` per tutti gli obblighi della fase. Prima dell'invio non esigere L3 su campioni futuri. |

Registrare uno stato per obbligo e una sintesi per fase. Per la sintesi
applicare la prima riga pertinente, mantenendo le singole cause:

| Stato | Significato |
|---|---|
| `REJECTED` | Il verificatore ha respinto almeno un testimone matematico. |
| `ERROR` | Errore di integrazione, dati incoerenti o risposta non interpretabile. |
| `NOT_REQUESTED` | Modalità `off` o nessun oggetto da verificare nella fase, con motivo. |
| `VERIFIED` | Tutti gli obblighi richiesti per la fase sono stati dimostrati, con evidenze valide e non vuote. |
| `PARTIAL` | Solo alcuni obblighi sono verificati o manca la copertura di una regola richiesta. Specificare quali. |
| `TIMEOUT` | Nessun obbligo completato prima della scadenza per limite di tempo. |
| `UNAVAILABLE` | Non è stato possibile avviare il verificatore locale. |

Un rifiuto o un errore blocca l'uso anche in `optional`. Se emerge una
contraddizione matematica, scartare il candidato e riportare `INCONCLUSIVO`
senza piano eseguibile o soluzione adottabile, conservando il testimone
respinto per diagnosi. Non trasformare il rifiuto in `INCOMPATIBILE`.
Se manca soltanto la prova richiesta, mantenere l'esito ordinario e il
candidato per ispezione, ma in `required` bloccarne l'uso. Un esito storico
non viene modificato da un rifiuto in rivalidazione o dopo l'esecuzione.

## S9. Contratto del rapporto di analisi

La CLI salva `mwis-analysis.json` direttamente nella stessa cartella degli
altri output del run di analisi, anche quando non trova un piano. Riutilizzare
la directory standard dell'esperimento, senza sottocartelle dedicate alla MWIS.

Il documento JSON è versionato. I campi comuni
sono obbligatori: per un dato non acquisito indicare esplicitamente lo stato
e il motivo. Una lista di tentativi vuota deve essere spiegabile dal flusso.

| Campo proposto | Origine e vincolo |
|---|---|
| `schema_version`, `analysis_id`, `created_at` | Generati dalla CLI; versione leggibile, ID univoco e data UTC. |
| `original_graph` | ID, round, dimensioni, politica del grafo e impronta calcolata sui byte UTF-8 di `ReductionGraph.to_canonical_json()` con algoritmo dichiarato. |
| `solver_selection`, `effective_configuration` | Richiesta e risoluzione di S2, inclusi i parametri rilevanti e i valori predefiniti risolti. |
| `capability_profiles`, `runtime_snapshot` | Dati di S3 o riferimenti immutabili verificabili, con versioni, fonti e validità. |
| `allowed_strategies`, `search_limits` | Ordine ammesso, limiti configurati, consumi effettivi e causa di arresto. |
| `verification_attempts` | Sequenza dei tentativi: ID, grafo, strategia, stato, durata, diagnostica e riferimenti alle evidenze. |
| `transformations` | Passi di S5 effettivamente svolti, anche se non si raggiunge un piano. |
| `verification_evidence` | Per ciascun controllo: oggetto, metodo, versione, ipotesi, esito e dati per ripeterlo. |
| `lean_certification` | Modalità, fase, obblighi attesi e verificati, stati di S8.1, motivi e riferimenti alle evidenze. Presente anche in `off`. |
| `use_decision` | Oggetto, decisione di utilizzo e motivazione secondo S8.1. Non sostituisce il comando esplicito né la rivalidazione. |
| `outcome`, `diagnostics` | Un solo esito di S8, motivazione, codici e percorsi non verificati o esclusi. |
| `execution_plan` | Obbligatorio solo per `COMPATIBILE`; assente altrimenti. Deve riferirsi alle stesse evidenze e trasformazioni. |
| `presolve_solution` | Obbligatorio solo per `RISOLTA_DAL_PRESOLVE`; assente altrimenti. Contiene ID selezionati, peso e verifica di S5.4. |

Per `INCOMPATIBILE` la diagnostica deve collegare ogni percorso alle prove
di esclusione. Per `INCONCLUSIVO` indicare cosa resta da verificare. Non
serializzare credenziali, token, URL con segreti o eccezioni non filtrate.
Controllare anche metadati e riferimenti esterni. L'impronta identifica il
grafo, non garantisce da sola la correttezza del rapporto importato.

Per ogni invocazione Lean registrare versione dello schema del testimone,
convenzione numerica, versione di Lean e identificativo della build del
verificatore, teoremi applicati, ipotesi, limite temporale, durata e cause
di arresto. Collegare le evidenze alle impronte del grafo, dell'ingresso
razionale, del testimone e del contenuto matematico del piano o della
soluzione. Escludere dalla porzione improntata i riferimenti al certificato
stesso. Conservare i dati per ripetere la verifica, anche tramite riferimenti
immutabili. Per un verificatore assente motivare i campi non disponibili.
Riutilizzare lo stesso formato nel resoconto di esecuzione per rivalidazione
e L3, senza sovrascrivere l'analisi.

Esempi dei soli campi decisionali per i casi C-F di S13, nello stesso ordine.
I riferimenti sintetici rimandano al contenuto descritto nei casi; non sono
rapporti completi importabili.

```json
[
  {"outcome":"COMPATIBILE", "execution_plan":{"type":"decomposto", "parts":["ab","cd"]}},
  {"outcome":"RISOLTA_DAL_PRESOLVE", "presolve_solution":{"nodes":["a","c"], "weight":1.5}},
  {"outcome":"INCOMPATIBILE", "diagnostics":[{"code":"LIMIT_EXCEEDED", "required":3, "limit":2}]},
  {"outcome":"INCONCLUSIVO", "diagnostics":[{"code":"PROFILE_EXPIRED", "missing":"topology"}]}
]
```

## S10. Integrazione CLI e UIX

### S10.1. Contratto CLI proposto per Portfolio MV

Il primo caso di integrazione è `portfolio-mv` con il simulatore locale
`dwave_simulated_annealing`. I comandi seguenti **descrivono la proposta e
non sono ancora eseguibili**. Estendere la CLI dell'esperimento senza
introdurre un secondo generatore di istanze o un secondo registro di solver.

| Nuova azione o opzione | Uso previsto |
|---|---|
| `--action analyze-mwis` | Costruire l'istanza e il grafo, applicare S3–S8 e scrivere il rapporto S9. Fermarsi senza campionare, risolvere il MIQP o adottare un portafoglio. |
| `--mwis-analysis-report PERCORSO` | Solo con `--action run`: leggere il rapporto prodotto dall'analisi. Se il file non è valido, non ripiegare sul flusso ordinario. |
| `--mwis-lean-mode MODALITA` | In analisi e nel run con rapporto: `off`, `optional` o `required` secondo S8.1. La modalità effettiva deve coincidere nelle due fasi. |
| `--mwis-planning-time-limit-seconds N` | Solo in analisi: limite positivo e finito in secondi per la pianificazione. Registrare anche il limite effettivo di tentativi di S6. |
| `--mwis-certification-time-limit-seconds N` | Con Lean MWIS attivo: limite positivo e finito per ciascuna fase di verifica MWIS, entro il tempo complessivo residuo del comando. |

Un `run` senza rapporto né nuove opzioni mantiene il comportamento attuale,
compresa la baseline a zero round. Non attivare implicitamente la ricerca in
`run`. Rifiutare opzioni di pianificazione fuori contesto prima di avviare
il solver. Per la prima integrazione proporre un solo round e un solo
candidato globale (`--max-reduction-rounds 1`, `--num-source-mis-candidates 1`).
Rifiutare valori diversi nel nuovo flusso, senza ridurli silenziosamente:
un rapporto non copre grafi di round successivi e S12 ricostruisce un solo
candidato. Più componenti non comportano più round Portfolio MV.

### S10.2. Esempio PowerShell in due fasi

**Fase 1 — Analisi.** Fissare esplicitamente il seme di generazione e i
parametri MWIS. Con `pegasus_p16` verificare l'embedding senza eseguire il
sampler. Sono configurazioni distinte `none` (nessuna topologia imposta)
e `zephyr_z12`: non passare automaticamente da un profilo all'altro.

```powershell
poetry run python -m qreduce.experiments.portfolio_mv `
  --action analyze-mwis `
  --run-id mv_plan_500 `
  --asset-count 500 --generation-seed 42 `
  --max-reduction-rounds 1 --num-source-mis-candidates 1 `
  --mis-solver-id dwave_simulated_annealing `
  --mis-embedding-profile pegasus_p16 `
  --mis-num-reads 100 --mis-num-sweeps 1000 `
  --mwis-lean-mode required `
  --mwis-planning-time-limit-seconds 120 `
  --mwis-certification-time-limit-seconds 30 `
  --max-end-to-end-runtime-seconds 180
```

Per Portfolio MV la cartella del run è `<output-root>/<run-id>`. La radice
predefinita è `outputs/portfolio_mv`; `--output-root` la sostituisce per
tutti gli output, rapporto incluso. `--mwis-analysis-report` indica il file
da leggere nella seconda fase, non una destinazione di scrittura.

Stampare esito, decisione d'uso e percorso assoluto di `mwis-analysis.json`,
anche per un'analisi conclusa senza piano. Il rapporto deve rimandare agli
eventuali testimoni, certificati e artefatti compilati. Registrare parametri
di generazione risolti, identità dell'istanza, regole del grafo e parametri
di compilazione effettivi, inclusa la forza delle catene se applicabile.

`--mis-num-reads` indica le letture per chiamata al sampler, non il numero
di candidati da consegnare a Portfolio MV. Per tre componenti con una chiamata
ciascuna e 100 letture per chiamata, riportare 300 letture previste e zero
eseguite in analisi. Con presolve completo le letture previste sono zero.
Questi esempi non predicono l'esito dell'istanza a 500 asset.

**Fase 2 — Prosecuzione esplicita.** Usare il percorso restituito dalla
prima fase (qui illustrativo) e un nuovo ID di run. Il resoconto di esecuzione
deve riferirsi all'`analysis_id` senza sovrascrivere il rapporto originale.

```powershell
$report = 'D:\DATADIR\Programmazione\python\qreduce\outputs\portfolio_mv\mv_plan_500\mwis-analysis.json'
poetry run python -m qreduce.experiments.portfolio_mv `
  --action run `
  --run-id mv_certified_500 `
  --asset-count 500 --generation-seed 42 `
  --max-reduction-rounds 1 --num-source-mis-candidates 1 `
  --mis-solver-id dwave_simulated_annealing `
  --mis-embedding-profile pegasus_p16 `
  --mis-num-reads 100 --mis-num-sweeps 1000 `
  --mwis-analysis-report $report `
  --mwis-lean-mode required `
  --mwis-certification-time-limit-seconds 30 `
  --classical-solver-id scip `
  --classical-time-limit-seconds 60 `
  --max-end-to-end-runtime-seconds 240 `
  --max-absolute-loss 0.30 `
  --certification-time-limit-seconds 60
```

Un nuovo ID di run non implica una nuova istanza. Confrontare l'istanza
effettiva e l'impronta del grafo: numero di asset e seme da soli non bastano.
Applicare la decisione di S8.1 prima di proseguire:

| Rapporto corrente | Comportamento di `run` |
|---|---|
| `COMPATIBILE` e piano utilizzabile | Rivalidare secondo S11, campionare solo i sottoproblemi previsti e verificare il candidato globale secondo S12. |
| `RISOLTA_DAL_PRESOLVE` e soluzione utilizzabile | Ricontrollare istanza, grafo, passi, offset, soluzione e prove richieste. Proseguire senza compilare o inviare task MWIS, anche se il sampler non è disponibile. |
| Oggetto bloccato, rapporto obsoleto, `INCOMPATIBILE` o `INCONCLUSIVO` | Fermarsi con motivazione prima del sampler e del MIQP. Non cambiare piano, solver o politica. |

Nei primi due casi passare il candidato verificato alla politica di dominio
di Portfolio MV. I nodi fissati dal presolve MWIS non impongono investimenti
positivi. Applicare i controlli del dominio prima di risolvere il MIQP ridotto.

**Le due certificazioni sono indipendenti.** Nell'esempio, i 30 secondi
riguardano Lean MWIS. Le opzioni esistenti `--max-absolute-loss 0.30` e
`--certification-time-limit-seconds 60` riguardano il portafoglio finale:
la soglia è espressa nelle unità dell'obiettivo MV, non in percentuale.
Omettere entrambe per richiedere soltanto Lean MWIS. Un certificato MWIS
non garantisce la qualità del portafoglio e non autorizza da solo l'adozione.

### S10.3. Comandi e stati della UIX

- **Verifica compatibilità.** Nei configuratori che supportano il nuovo
  flusso, usare l'istanza e il solver già selezionati. La UIX prepara un
  comando CLI di sola analisi, distinto dal comando di esecuzione. L'utente
  esegue il comando e carica il rapporto strutturato prodotto dalla CLI:
  la UIX non replica i controlli del pianificatore e non invia task.
- **Mostra il risultato.** Visualizzare il solver e il backend verificati,
  l'esito e la motivazione. Per un piano compatibile, distinguere mapping
  diretto e adattato e riassumere trasformazioni e sottoproblemi. Per il
  presolve completo, mostrare che il solver non serve; per gli altri esiti
  senza piano, mostrare le ragioni, inclusi eventuali limiti di ricerca.
- **Esegui il piano.** Predisporre un comando di esecuzione separato ed
  esplicito solo per un piano `COMPATIBILE` riferito alla selezione corrente
  e utilizzabile secondo S8.1.
  Il comando riceve il rapporto di analisi e usa il piano in esso riportato.
  Una modifica dell'istanza, dei parametri rilevanti o del solver rende
  obsoleto l'esito mostrato in UIX. Prima dell'invio, la CLI controlla
  l'impronta del grafo e la configurazione del solver, e rivalida il piano
  se cambiano i profili o i vincoli operativi, oppure se l'istantanea scade.
  Se il piano non corrisponde più alla selezione o non è più verificabile,
  blocca l'invio e richiede una nuova analisi; non sostituisce automaticamente
  solver o piano.
- **Prosegui esperimento Portfolio MV.** Per `RISOLTA_DAL_PRESOLVE` con
  soluzione corrente e utilizzabile predisporre il `run` con rapporto di
  S10.2. Non mostrare «Esegui il piano»: non esiste un piano da inviare.

Distinguere in UIX gli stati di visualizzazione **non analizzato**, **in
attesa del rapporto**, **rapporto corrente**, **obsoleto** e **non valido**
dagli esiti di S8. Un file illeggibile, con versione ignota o campi incoerenti
non abilita l'esecuzione. Non lasciare attivo il comando di un rapporto
precedente dopo un'importazione fallita.

Mostrare dimensioni iniziali e residue, nodi fissati ed esclusi, offset,
strategia, risorse e controlli per componente. Rendere visibili scadenze e
incertezze. Invalidare il comando se cambiano istanza, round, pesi, archi,
solver, dispositivo, formulazione o parametri che incidono sul piano. Se
la UIX rileva una scadenza o un cambio di profilo, segnalare l'obsolescenza
e richiedere un rapporto aggiornato. Non delegare alla UIX la sicurezza
dell'invio: la CLI deve proteggere anche l'uso diretto di un vecchio comando.

Includere la modalità Lean nei comandi e invalidare il rapporto al cambio
di politica. Mostrare separatamente compatibilità, certificazione per fase,
controlli tecnici e possibilità di eseguire o adottare la soluzione. Esporre
obblighi scoperti, avvisi e ragione di un eventuale blocco. Prima dell'invio
indicare che la soluzione del solver non è ancora disponibile, non che sia
certificata. UIX non esegue Lean né deduce `VERIFIED` dal solo esito positivo.

## S11. Rivalidazione ed esecuzione del piano

Prima del primo invio verificare **l'intero piano**, non solo la prima parte:

1. Richiedere il comando esplicito di esecuzione, rapporto leggibile,
   schema supportato, esito `COMPATIBILE` e riferimenti risolvibili.
2. Ricostruire il grafo dalla selezione corrente e confrontare impronta,
   solver, dispositivo, modalità e parametri con il rapporto.
3. Ripetere le trasformazioni controllando precondizioni, partizione,
   offset, identificativi e istruzioni inverse. Non fidarsi dei soli campi
   che dichiarano superata una verifica.
4. Verificare identità e integrità degli artefatti, ordine delle variabili,
   risorse e decodifica. Aggiornare le informazioni scadute e ripetere i
   controlli di S4 interessati da variazioni. Procedere solo se rimane valido
   lo stesso piano, senza scegliere un mapping alternativo.
5. Confrontare la politica richiesta con quella del rapporto. Rifiutare
   cambi impliciti di modalità, riferimenti alterati e piani già bloccati.
   In `optional` e `required` rigenerare l'ingresso dall'originale e ripetere
   localmente la verifica del piano prima del primo invio. Applicare S8.1
   al nuovo esito: una stringa `VERIFIED` importata non autorizza nulla.
6. Prima di ogni invio successivo controllare ancora validità e disponibilità.
   Se un cambiamento invalida il piano, bloccare gli invii rimanenti e
   richiedere una nuova analisi.

Registrare in un resoconto di esecuzione separato l'ID del piano, le
istantanee rivalidate, gli ID dei task, gli esiti e i sottoproblemi non
eseguiti. In caso di errore del backend, risposta assente o nessun campione
locale valido, arrestare l'esecuzione e conservare i risultati parziali per
diagnosi. Non completare una componente mancante con l'insieme vuoto, non
restituire una soluzione globale completa e non riscrivere l'esito storico
di compatibilità. Nessun reinvio o cambio di solver implicito.

## S12. Verifica della soluzione finale

Tenere separati tre controlli nel resoconto:

- **Matematico:** validità delle riduzioni e della ricostruzione di S5.
- **Tecnico:** corrispondenza fra artefatti verificati, configurazione
  effettiva, task e ordine dei dati restituiti.
- **Qualitativo:** ammissibilità del campione ricostruito ed eventuale prova
  di ottimalità, con indicazione del metodo e delle ipotesi.

Applicare la selezione di S5.5. Nel resoconto di esecuzione identificare il
candidato ricostruito da più componenti con `candidate_origin: COMPOSED`.
Registrare ID selezionati, peso originale, nodi fissati, offset e, per ogni
scelta, ID della componente, del task e del campione sorgente. Non creare un
`RawMISSample` fittizio: le occorrenze appartengono ai campioni locali.
Omettere frequenza, probabilità e punteggio del backend per l'unione. Se la
pipeline richiede l'energia QUBO canonica, ricalcolarla sul modello originale
con l'assegnamento completo, senza sommare le energie locali.

Dopo l'unione controllare sull'originale appartenenza e unicità degli ID,
assenza di archi interni e peso ricalcolato. Confrontarlo con la somma di
S5.4 dichiarando metodo numerico e tolleranza; una tolleranza di confronto
non dimostra equivalenza esatta. Bloccare la restituzione alla pipeline se
il controllo fallisce. In assenza di prova dell'ottimo, dichiarare soltanto
che la soluzione è ammissibile, anche se è il miglior campione osservato.

Per L3 passare a Lean il grafo originale, il piano, le liste di campioni
di S5.5, le scelte locali, la soluzione ricostruita e il peso razionale dichiarato.
Verificare che l'unione coincida con la soluzione presentata. Un campione
ammissibile certificato fornisce un limite inferiore, non una prova che gli
ottimi locali siano stati raggiunti. In `required`, se L3 non è verificato,
conservare il risultato solo per diagnosi: non adottarlo né ripetere i task.
In `optional` applicare gli stessi blocchi e avvisi di S8.1. Una verifica
finale fallita non annulla gli invii già avvenuti.

## S13. Esempi numerici riproducibili

Usare un profilo simulato con una sola strategia: una risorsa per nodo,
nessun ausiliario, connettività completa, pesi in `[0, 1]` esattamente
rappresentabili in binario per gli esempi seguenti,
accesso e controlli validi salvo indicazione contraria. La capacità `L` è
un limite necessario, non una stima. La notazione `ab` indica l'arco tra
`a` e `b`. Le soluzioni locali ottime sono dati di test, non previsioni.

**A. Diretto.** Pesi `a:0.25, b:0.75, c:0.25`, archi `ab, bc`, `L=3`. Il compilatore
assegna tre risorse e verifica entrambi gli archi. Esito `COMPATIBILE`, un
sottoproblema, offset zero. Il campione `{a,c}` pesa 0.5 ed è ammissibile;
`{b}` pesa 0.75 e lo migliora. L'analisi non genera nessuno dei due campioni.

**B. Ridotto.** Pesi `a:0.25, b:0.75, c:0.5`, unico arco `ab`, `L=2`. Il diretto
richiede tre risorse. Fissare `c`, offset 0.5; il residuo `ab` entra in due
risorse. Esito `COMPATIBILE`, ridotto. Da `{b}` si ottiene `{b,c}` di peso 1.25.

**C. Decomposto.** Pesi `a:0.25, b:0.75, c:1, d:0.125`, archi `ab, cd`, `L=2`.
Il diretto richiede quattro risorse e il presolve non modifica il grafo.
Verificare separatamente `ab` e `cd` sullo stesso solver. Esito `COMPATIBILE`,
due sottoproblemi, offset zero. Da `{b}` e `{c}` si ottiene `{b,c}` di peso 1.75.

**D. Presolve completo.** Pesi `a:0.5, b:0, c:1`, archi `ab, bc`, `L=2`.
Dopo il rifiuto del diretto escludere `b`: entrambi i vicini diventano
isolati. Fissare `a,c`, offset 1.5. Residuo vuoto, `{a,c}` di peso 1.5 verificato,
`RISOLTA_DAL_PRESOLVE`, zero task e nessun piano da eseguire.

**E. Incompatibilità dimostrata.** Stesso grafo di A, `L=2`. Tre risorse
necessarie per l'unica strategia, nessun nodo eliminabile e una componente
connessa. Esito `INCOMPATIBILE` limitato a questo perimetro.

**F. Dato mancante.** Stesso grafo e limite di A, ma topologia scaduta e
non aggiornabile. Non si può verificare la disponibilità dei due collegamenti.
Nessun adattamento applicabile, `INCONCLUSIVO` e nessun piano.

**G. Rivalidazione.** Dopo il rapporto di C la capacità effettiva scende a
una risorsa. Entrambe le componenti richiedono due risorse. La CLI blocca
il primo invio e richiede una nuova analisi. Non trasforma retroattivamente
il precedente `COMPATIBILE` in `INCOMPATIBILE`.

**H. Piano certificato, campione non ottimo.** In C, con `required`, L2
verifica la partizione e la ricostruzione. Il solver simulato restituisce
`{a}` e `{d}`. L3 verifica `{a,d}` di peso 0.375. Il limite inferiore è 0.375;
`{b,c}` di peso 1.75 dimostra che il campione non è ottimo. Il certificato
del piano rimane valido.

**I. Testimone respinto.** In D dichiarare offset 1.75 anziché 1.5. Lean somma
0.5 e 1 dai nodi fissati e respinge il testimone. Anche in `optional` non
adottare la soluzione: `REJECTED` e analisi `INCONCLUSIVO`. Con offset 1.5
e tutti i passi verificati, L1–L3 certificano l'ottimo senza invii.

**J. Copertura parziale.** In B il verificatore conferma la rimozione di
`c` ma non copre la composizione. Il piano tecnicamente `COMPATIBILE` ha
stato `PARTIAL`: in `optional` mostrare un avviso, in `required` disabilitare
il comando di esecuzione. Non presentare l'intero piano come certificato.

**K. Più campioni per componente.** Aggiungere al grafo di C un isolato `e`
di peso 0.5. Con `L=2` il presolve fissa `e` e restano le due componenti di C.

| Componente | Campioni decodificati e occorrenze | Scelta |
|---|---|---|
| `ab` | `{a}` 90 volte, `{b}` 9 volte, `{a,b}` una volta | `{b}` pesa 0.75; `{a,b}` viola l'arco. |
| `cd` | `{d}` 99 volte, `{c}` una volta | `{c}` pesa 1. |

Restituire solo `{b,c,e}` di peso 2.25, incluso l'offset 0.5. Il risultato
non ha una frequenza globale osservata. L3 può verificare il massimo sulle
liste locali senza confrontare le quattro combinazioni ammissibili.

## S14. Criteri di accettazione

Usare piccoli grafi sintetici, profili simulati e controlli locali senza invii
al backend.

Per i test di esattezza enumerare indipendentemente i sottoinsiemi del grafo
originale e confrontare il massimo ammissibile con la ricostruzione dagli
ottimi locali. Non imporre lo stesso insieme in presenza di più ottimi.
Usare adapter simulati con contatori di chiamate e orologio controllabile.
Eseguire AT-01–34 con Lean disattivato come riferimento. Per i test delle
proprietà matematiche usare il verificatore Lean reale compilato localmente;
simulare indisponibilità, timeout e risposte malformate solo per verificare
l'integrazione. Non contare gli esiti simulati come prove formali.

| ID | Preparazione e azione | Risultato atteso |
|---|---|---|
| AT-01 | Eseguire il flusso precedente con analisi disattivata. | Nessun nuovo requisito o cambiamento del risultato. |
| AT-02 | Analizzare A tramite CLI. | Diretto, zero trasformazioni e zero chiamate di invio. |
| AT-03 | Configurare un adapter che compila solo tramite invio. | Non chiamarlo; senza alternative su A, `INCONCLUSIVO`. |
| AT-04 | Risolvere un dispositivo diverso da quello esplicitamente richiesto su A. | Nessun fallback e nessun piano per il dispositivo difforme. |
| AT-05 | Negare l'accesso su A e poi su D. | A inconclusivo; D risolto analiticamente senza invii. |
| AT-06 | Aggiornare la topologia di F con quella valida di A. | Piano verificato con la nuova istantanea tracciata. |
| AT-07 | Impedire l'aggiornamento in F. | `INCONCLUSIVO` con dato scaduto identificato. |
| AT-08 | Compilare tre nodi con cinque risorse su quattro disponibili. | Rifiutare quel mapping anche se il limite logico è rispettato. |
| AT-09 | Verificare una stella indotta `K1,6` nel modello di S4. | Esclusione geometrica motivata; valutare gli altri encoding ammessi. |
| AT-10 | Alterare i pesi o introdurre interazioni senza prova di fedeltà. | Non accettare l'artefatto come equivalente. |
| AT-11 | Fornire due strategie valide ordinate su A. | Fermarsi alla prima; nessun tentativo sulla seconda. |
| AT-12 | Simulare eccezione del primo compilatore e successo del secondo. | Primo tentativo incerto registrato, piano diretto verificato. |
| AT-13 | Passare un peso negativo, maggiore di 1 o non finito. | Errore di input prima della ricerca, senza normalizzazione. |
| AT-14 | Analizzare B e ricostruire dall'ottimo locale. | Offset 0.5 una sola volta, peso 1.25 e indipendenza verificata. |
| AT-15 | Analizzare D. | Pesi 0 e 1 ammessi, nodo nullo escluso, due isolati inclusi, offset e peso 1.5, zero task. |
| AT-16 | Analizzare il grafo vuoto. | Soluzione vuota di peso zero senza compilazione. |
| AT-17 | Analizzare C e risolvere localmente per enumerazione. | Due componenti, unione indipendente di peso 1.75. |
| AT-18 | Aggiungere l'arco `bc` a C e tentare la vecchia partizione. | Rifiutare la partizione per arco trasversale. |
| AT-19 | Analizzare E nel perimetro di S13. | `INCOMPATIBILE` con prova e motivi di non applicabilità degli adattamenti. |
| AT-20 | Interrompere C per timeout sulla seconda componente. | `INCONCLUSIVO`, nessun piano eseguibile. |
| AT-21 | Esaurire i tentativi dopo un fallimento euristico con alternative. | Riportare limite e alternative omesse, non impossibilità. |
| AT-22 | Lasciare incerto il diretto ed escludere la decomposizione. | `INCONCLUSIVO` con indicazione del percorso aperto. |
| AT-23 | Serializzare e ricaricare rapporti dei quattro esiti. | Campi condizionali coerenti, riferimenti risolvibili, nessun segreto. |
| AT-24 | Importare in UIX i quattro rapporti correnti. | Esecuzione MWIS solo per piano compatibile utilizzabile; prosecuzione senza sampler per presolve utilizzabile. Nessun invio dalla UIX. |
| AT-25 | Dopo un rapporto valido importare uno schema ignoto. | Errore visibile e comando precedente disabilitato. |
| AT-26 | Cambiare peso, solver o parametro rilevante dopo l'importazione. | UIX obsoleta; anche il vecchio comando CLI blocca l'invio. |
| AT-27 | Eseguire G. | Nessun invio, richiesta nuova analisi, rapporto storico invariato. |
| AT-28 | Alterare offset, ordine locale o artefatto della seconda parte di C. | Bloccare prima di inviare la prima parte. |
| AT-29 | Aggiornare un profilo senza invalidare il mapping di B. | Rivalidare e mantenere lo stesso piano, registrando la nuova versione. |
| AT-30 | Simulare errore o risposta assente sul secondo sottoproblema di C. | Esito parziale senza soluzione globale né reinvio automatico. |
| AT-31 | Restituire solo campioni illeggibili o con conflitti. | Motivare gli scarti, nessuna soluzione restituita alla pipeline. |
| AT-32 | Restituire solo `{a,c}` per A con punteggio diverso dal peso. | Ricalcolare 0.5 e dichiarare ammissibilità, non ottimalità. |
| AT-33 | Invertire l'ordine di due campioni locali a pari peso. | Stessa selezione secondo il criterio canonico di S12. |
| AT-34 | Analizzare D con capacità 3 e mapping diretto valido. | `COMPATIBILE` diretto senza avviare il presolve. |
| AT-35 | Eseguire A in `off` senza Lean installato. | Nessuna invocazione, `NOT_REQUESTED`, controlli ordinari invariati. |
| AT-36 | Certificare D e il grafo vuoto in `required`. | Ottimi 1.5 e 0 verificati senza task, nessuna prova vuota. |
| AT-37 | In D tentare di fissare `a` prima di escludere `b`. | Lean rifiuta il passo: `a` non è ancora isolato. |
| AT-38 | Presentare l'offset errato di I in `optional`. | `REJECTED`, nessuna adozione né dichiarazione d'incompatibilità. |
| AT-39 | Verificare C omettendo un nodo, duplicandolo o aggiungendo un arco trasversale all'originale. | Lean respinge ogni partizione non valida. |
| AT-40 | Certificare in `required` il grafo disconnesso di C con capacità 4. | Identità verificata senza imporre connessione o decomposizione. |
| AT-41 | Eseguire H con campioni simulati. | L2 e L3 verificati, peso 0.375, nessuna attestazione di ottimalità. |
| AT-42 | Alterare l'unione di H oppure dichiarare peso 1.75 per `{a,d}`. | L3 respinto, nessuna adozione o ripetizione dei task. |
| AT-43 | Convertire il `float` 0.1 e sostituire poi il razionale con `1/10`. | Prima conversione esatta come in S5 bis; sostituzione rilevata dalla CLI. |
| AT-44 | Simulare Lean assente e poi scadenza prima della prima prova. | `UNAVAILABLE` o `TIMEOUT`; avviso in `optional`, blocco in `required`. |
| AT-45 | Importare in UIX i due rapporti di J. | Stessa compatibilità, copertura visibile, comandi abilitati solo in `optional`. |
| AT-46 | Alterare testimone, politica o impronta lasciando `VERIFIED` nel rapporto. | CLI blocca prima del primo invio; nessuna fiducia nel solo stato. |
| AT-47 | Simulare risposta Lean illeggibile in `optional`. | `ERROR` e blocco, non semplice indisponibilità. |
| AT-48 | In `required` simulare timeout solo su L3 dopo gli invii. | Rapporto iniziale invariato, risultato non adottato, zero reinvii. |
| AT-49 | Verificare B con Lean e poi invalidare il profilo tecnico. | La prova matematica non autorizza un mapping non più valido. |
| AT-50 | Ripetere la verifica di C a partire dalle evidenze archiviate. | Stesso oggetto e stesse proprietà, con versioni, ipotesi e tempi tracciati. |
| AT-51 | Presentare direttamente a Lean un peso individuale `3/2` e poi verificare D con offset `3/2`. | Rifiutare il peso fuori dominio, accettare l'offset aggregato corretto. |
| AT-52 | Eseguire `analyze-mwis` con tre componenti e 100 letture per chiamata, prima con radice predefinita e poi con `--output-root` personalizzato. | In entrambi i casi `mwis-analysis.json` accanto agli altri output del run, percorso assoluto stampato, 300 letture previste, zero eseguite e nessun MIQP. |
| AT-53 | Avviare `run` con nuovo ID e rapporto compatibile sulla stessa istanza; ripetere cambiando profilo. | Primo run collegato all'analisi; secondo bloccato senza ripianificazione. |
| AT-54 | Proseguire da D con dominio ammissibile e sampler indisponibile. | Rivalidare il presolve, zero chiamate MWIS, avvio del solver classico simulato. |
| AT-55 | Richiedere due round o più candidati nel flusso pianificato. | Errore esplicito prima del solve; nessun nuovo vincolo sul flusso ordinario. |
| AT-56 | Eseguire S10.2 con e senza le due opzioni di certificazione Portfolio MV. | Lean MWIS resta richiesto; solo il primo caso attiva la verifica della perdita MV con il proprio limite. |
| AT-57 | Eseguire K e confrontare con l'enumerazione delle combinazioni nel solo test. | Un candidato di peso 2.25, due sorgenti tracciate, nessuna frequenza globale e offset contato una sola volta. |
| AT-58 | In K presentare a Lean `{a}` invece di `{b}` lasciando entrambe le scelte nella lista e aggiornando coerentemente unione e peso. | L'unione è ammissibile ma L3 respinge la scelta locale inferiore. |
| AT-59 | In C restituire solo l'assegnamento tutto zero per `ab` e `{c}` per `cd`, poi ripetere senza risposta per `ab`. | Prima si ottiene `{c}` di peso 1; poi nessun candidato globale. |

## S15. Sequenza di implementazione

Procedere in ordine: ogni fase usa i contratti e i controlli delle precedenti.
Gli ID indicano verifiche di riferimento, da completare con l'integrazione.

| Fase | Risultato richiesto per chiudere la fase | Verifica |
|---|---|---|
| 1. Contratti e profili | Risolvere selezione e capacità senza alterare il flusso disattivato. | AT-01, AT-04, AT-06 |
| 2. Mapping diretto | Compilare senza invio e produrre evidenze tecniche per strategia. | AT-03, AT-08–10 |
| 3. Presolve | Riprodurre ogni passo e verificare l'offset sull'originale. | AT-13–16 |
| 4. Componenti | Verificare partizione e ricostruzione per enumerazione. | AT-17–18 |
| 5. Ricerca | Rispettare ordine e limiti, distinguere prova e incertezza. | AT-11–12, AT-19–22, AT-34 |
| 6. Piano e rapporto | Serializzare e rileggere i quattro esiti senza perdita di evidenze. | AT-23 |
| 7. CLI di analisi | Produrre il rapporto senza invii anche nei percorsi di errore. | AT-02, AT-05, AT-07, AT-52, AT-55 |
| 8. Esecuzione | Rivalidare il piano o il presolve e ricomporre un candidato dai risultati simulati. | AT-27–33, AT-53–54, AT-57, AT-59 |
| 9. UIX | Generare comandi distinti e invalidare rapporti non correnti. | AT-24–26 |
| 10. Lean L1 | Formalizzare grafo, conversione, riduzioni e correttezza dei controlli; usare il formato del testimone progettato nelle fasi 1–3. | AT-37–38, AT-43 |
| 11. Lean L2 | Dimostrare partizione, identità, composizione e ricostruzione e collegarle ai dati del piano. | AT-39–40, AT-50 |
| 12. Lean L3 | Verificare le soluzioni concrete, la scelta fra campioni e il caso terminale senza residuo. | AT-36, AT-41–42, AT-58 |
| 13. Politiche Lean | Integrare modalità, resoconti, blocchi e rivalidazione nella CLI e in UIX. | AT-35, AT-44–49, AT-56 |
| 14. Regressione | Ripetere tutti gli scenari in locale senza accesso a backend reali. | AT-01–59 |

## Fuori perimetro

Tariffe, preventivi, budget di spesa, confronto economico e modelli empirici
di prestazione sono esclusi. Restano i limiti tecnici del solver e i limiti
di ricerca. Non introdurre ricerca del piano migliore, sostituzione del
solver, riduzioni avanzate, branching, separatori, accorpamento dei task o
pianificazione adattiva nella prima versione. Per Lean rinviare L4 e la
certificazione generale dell'ottimalità dei campioni del solver. Restano
inclusi L1–L3 e la prova dell'ottimo nel presolve completo.