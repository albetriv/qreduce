# QReduce — preparazione all’incontro con Intesa Sanpaolo


**Stato e perimetro:** il pilot su QPU descritto qui è una proposta futura, non una capacità verificata del perimetro Pasqal previsto. Il [piano di migrazione](../PIANO-MIGRAZIONE-PASQAL-MWIS.md) non è ancora implementato: prevede simulazione locale e cloud con il solo `EMU_FREE`, non un backend hardware. Oggi il campionamento Pasqal non codifica i pesi nella ricerca; la fedeltà alla QUBO canonica resta da implementare e verificare. Eventuali confronti su QPU richiedono un backend futuro qualificato e autorizzato.

Le risposte in citazione sono pensate per essere dette a voce. Le note sotto le risposte servono per gli approfondimenti e distinguono i risultati documentati da ciò che resta da misurare.

**Messaggio chiave:** nel pilot il solve finale resta classico. Vogliamo misurare se usare una QPU per restringere il dominio aggiunge valore rispetto al solver sul modello completo e a una riduzione classica competitiva. Non presupponiamo un vantaggio quantistico.

**Indice:** [Apertura](#apertura-partire-da-un-lavoro-di-intesa) · [Posizionamento](#posizionamento-e-alternative) · [Validazione](#validazione-ed-evidenze) · [Governance](#governance-e-operatività) · [Scheda tecnica](#scheda-tecnica-leap-cqm-qiskit-admm-e-qreduce) · [Pilot](#pilot-da-proporre) · [Riferimenti](#riferimenti-per-la-preparazione)

## Apertura: partire da un lavoro di Intesa

> «Per scegliere il primo caso d’uso siamo partiti da un vostro lavoro, con altri coautori, sullo Sharpe ratio e sulla diversificazione: il paper di Mattesi et al. Nel paper, la QUBO rappresenta il problema finanziario, i pesi sono codificati in bit e la diversificazione settoriale entra nell’obiettivo. Con QReduce usiamo l’hardware quantistico per un compito diverso: generare candidati per restringere l’universo dei titoli. Il solver classico calcola poi i pesi continui con i vincoli del modello. Vogliamo misurare quando questa divisione del lavoro porta a una soluzione accettabile prima, o a una soluzione migliore entro la stessa scadenza.»

`portfolio-sr` è **una variante ispirata al paper, non una replica**.

## Posizionamento e alternative

### 1. «Abbiamo già il progetto Quantum Risk Portfolio Optimization. Perché dovremmo fare un altro progetto?»

> «Non proporrei un secondo progetto generico sul portafoglio quantistico. QReduce testa un’ipotesi circoscritta: usare la QPU per decidere quali alternative lasciare al solver, senza trasferire alla QPU l’intera formulazione finanziaria. Se QRPO esplora già un’idea simile, confrontiamoci sullo stesso caso: non ha senso duplicare ciò che già funziona meglio.»

**Nota per l’incontro.** Il paper è l’ispirazione dichiarata di `portfolio-sr`. QRPO è un’iniziativa distinta: non presumere di conoscerne formulazione, benchmark o risultati interni.

### 2. «Non avete cambiato il problema rispetto al paper?»

> «Sì. Nel paper la diversificazione è una preferenza da bilanciare con lo Sharpe; nella demo QReduce, quando configurati, i limiti settoriali sono vincoli di ammissibilità. Anche la rappresentazione dei pesi è diversa. Non confronterei i valori delle due funzioni obiettivo come se fossero equivalenti. Concorderei prima il mandato, poi valuterei i portafogli con le stesse metriche, sugli stessi input, verificando gli stessi vincoli. Se una formulazione richiede un’approssimazione, la rendiamo esplicita.»

### 3. «Se il classico è già competitivo, perché usare una QPU?»

> «Sul caso continuo semplice l’obiezione è corretta: il paper stesso riconosce che lo Sharpe, da solo, può essere ottimizzato efficientemente con solver classici. Lo userei come controllo. Per il pilot sceglierei una variante con una decisione discreta rilevante, ad esempio un limite sul numero di posizioni, e un collo di bottiglia già misurato. Non basta aggiungere cardinalità: è il comportamento del solver sul problema completo a giustificare il test.»

**Evidenza esterna, non un risultato di QReduce.** Nel preprint di Stopfer e Wagner (v3, nei [riferimenti](#riferimenti-per-la-preparazione)), la programmazione intera mista certifica l’ottimo nell’ordine dei secondi su 270 istanze di una variante che minimizza la varianza, fino a 1.000 titoli. Nei confronti quantistici, limitati a istanze fino a 30 titoli, un’euristica di dominio ottiene una qualità migliore a parità di tempo. È una ragione per usare baseline classiche forti, non per concludere che il classico vinca su ogni problema o sui nostri residui.

### 4. «La QPU potrebbe risolvere anche il problema finale, intero o ridotto?»

> «In linea di principio sì, ma oggi QReduce risolve il residuo con SCIP o CPLEX. Nel portafoglio la QPU può suggerire quali titoli lasciare disponibili; il solver classico sceglie quali comprare e con quali pesi, senza discretizzarli. Una QPU nel solve finale sarebbe un’estensione da valutare, non un semplice cambio di solver.»

**Codifica e mapping.** La QUBO della MIS pesata (MWIS) è ausiliaria: non descrive l’obiettivo e i vincoli del solve finale. Per eseguire direttamente su un annealer il modello intero o il residuo serve una codifica compatibile, che per il portafoglio può richiedere di discretizzare i pesi, trasformare vincoli in penalità e introdurre variabili ausiliarie. Nell’[*embedding* D-Wave](https://docs.dwavequantum.com/en/latest/quantum_research/embedding_intro.html), una variabile logica può richiedere una catena di qubit fisici: ridurre il numero di decisioni non basta a garantire che il modello entri sul dispositivo. Contano anche le interazioni dopo la codifica. In ogni caso, la soluzione va verificata sul problema originale.

**Primo test di fattibilità.** Se si vuole esplorare l’estensione, partire da un residuo binario con interazioni sparse, non dai portafogli con pesi continui. Un modello che entra sulla QPU è un risultato di fattibilità, non di prestazioni. Il [pilot](#pilot-da-proporre) distingue i due risultati.

### 5. «Perché non usare direttamente `LeapHybridCQMSampler`?»

> «Sono due modi di integrare il quantistico. Con Leap sottoponiamo il modello CQM compatibile al servizio ibrido D-Wave. Con QReduce scegliamo esplicitamente cosa affidare alla QPU: generare candidati per un problema ausiliario su grafo. Possiamo ispezionare quali decisioni sono state fissate; il solve finale resta classico. Dove Leap accetta il modello e il cloud è autorizzato, lo includerei come benchmark end-to-end. Non abbiamo un confronto diretto documentato che dimostri quale convenga sul vostro caso.»

**Da verificare sul solver Leap accessibile per account e regione:** `maximum_number_of_quadratic_variables_real`. Il supporto delle variabili reali non implica il supporto dei termini quadratici che le coinvolgono; la documentazione mostra un esempio con valore zero.

Se il solver effettivo non accetta la varianza quadratica nei pesi continui, dichiarare il confronto non applicabile oppure documentare la riformulazione e valutarne l’output sul mandato originale. `dwave_simulated_annealing` è simulazione locale, non Leap né hardware.

### 6. «Perché non usare Qiskit ADMM per separare le binarie dai pesi?»

> «Con ADMM il blocco binario propone quali titoli selezionare e il solve continuo dà un riscontro: al giro successivo le scelte binarie possono cambiare. Con QReduce la QPU propone invece quali titoli lasciare disponibili. Il solver classico sceglie, tra quelli rimasti, quali comprare e con quali pesi. La differenza non è se ci sono più round, ma che cosa rappresenta il risultato della QPU: una proposta di selezione in ADMM, un insieme di candidati alla riduzione in QReduce.»

### 7. «Che cosa aggiunge QReduce rispetto al presolve o alla roof duality?»

> «Il vostro solver sul modello completo, con il suo presolve, è il primo riferimento. QReduce può usare informazioni di dominio, per esempio la correlazione fra titoli, per scegliere quali decisioni lasciare libere. È una leva in più, non una prova di superiorità: un fixing euristico può escludere la soluzione migliore. Se il vostro solver trova già una soluzione adeguata entro la scadenza, non partirei da quell’istanza.»

**Garanzie diverse, metodi combinabili.** La [*roof duality* di D-Wave](https://docs.dwavequantum.com/en/latest/ocean/api_ref_preprocessing/api_ref.html#roof-duality) opera sulla formulazione binaria quadratica (BQM). In modalità `strict=True` fissa solo valori comuni a tutti i suoi ottimi; con `strict=False` può fissare altri valori compatibili con almeno un ottimo. La garanzia riguarda la BQM di partenza, non il modello di dominio se la codifica è approssimata. Se il residuo si presta a una BQM, si può applicare la *roof duality* dopo QReduce, prima del solve: non recupera però le decisioni già escluse. Dove il modello completo è codificabile in una BQM confrontabile, testare anche la *roof duality* senza QReduce.

## Validazione ed evidenze

### 8. «Come isolate il contributo dell’hardware, e non del grafo o del repair?»

> «Usiamo lo stesso grafo, le stesse regole per selezionare e correggere i candidati e lo stesso solver residuo. Cambiamo il backend: QPU reale contro una riduzione classica competitiva, non solo contro il greedy più semplice. Valutiamo il risultato finale e il tempo totale, non soltanto il punteggio sul grafo. Separiamo i run che hanno davvero usato hardware da quelli risolti dal presolve.»

**Come leggere il confronto.** Il solver sul modello completo misura il valore della pipeline; il confronto a parità di pipeline misura il contributo della QPU sul test. Nessuno dei due, da solo, dimostra un vantaggio quantistico generale.

### 9. «Come sapete che non avete escluso i titoli più utili alla diversificazione?»

> «Non lo sappiamo a priori. Nella demo, lo Sharpe individuale pesa i titoli e la correlazione positiva è uno dei segnali usati per costruire il grafo. Nessuno dei due misura da solo il contributo marginale al portafoglio. Due titoli simili possono servire entrambi, per esempio se c’è un tetto per posizione. Possiamo tenere libere le scelte dichiarate obbligatorie e testare la sensibilità a soglie e cap, ma resta necessario misurare la qualità persa rispetto al modello completo.»

### 10. «Se il post-check passa, il risultato è ottimo? E se il residuo è infattibile?»

> «Il post-check verifica i vincoli sul modello originale; non vede le allocazioni migliori che abbiamo escluso. Un ottimo sul residuo non certifica l’ottimo globale, e un residuo infattibile non dimostra che lo sia il problema originale. In alcuni casi configurati possiamo ampliare il dominio nello stesso round; non c’è rollback automatico dei round precedenti né fallback silenzioso. Nel pilot manterrei indipendente il processo corrente della banca.»

**Come leggere gli esiti.** Usare un ottimo o un bound valido sul problema completo dove disponibile; altrimenti parlare di scostamento dalla migliore soluzione nota, non di gap certificato. In un eventuale test con QPU finale, non trovare campioni ammissibili non equivale a dimostrare che il residuo sia infattibile.

### 11. «Che cosa avete già dimostrato, e a quale scala?»

> «Il piano riporta una verifica di compatibilità della codifica DMM su due piccole istanze, sia in locale sia su `EMU_FREE`; non è una verifica del backend QReduce completo né una prova di prestazioni end-to-end. Per la scala contano i nodi del grafo, la densità e la rappresentabilità. Misurerei anche istanze che non compilano, non restituiscono candidati utili o non rientrano nella scadenza.»

**Esempi separati: portfolio media-varianza, non prove hardware su `portfolio-sr`.**

- **12 → 4 asset candidati:** stesso obiettivo della baseline nel run dimostrativo. Anche il greedy ottiene lo stesso risultato; l’emulatore locale è più lento end-to-end.
- **100 → 38 binarie libere:** soluzioni fattibili in entrambi i percorsi, ma obiettivo peggiore e circa 42,3 s contro 5,7 s nella baseline. Il backend era simulated annealing locale, non una QPU. Sono osservazioni su una singola istanza, non stime di performance.

## Governance e operatività

### 12. «Risk e Audit riescono a ricostruire la decisione?»

> «Possiamo mostrare la policy di riduzione, quali scelte sono state lasciate libere o fissate, il backend usato e il controllo finale. Per il pilot concorderei una scheda per run con versione del modello, configurazione, motivi delle esclusioni e confronto con la baseline. È tracciabilità, non una certificazione di ottimalità o un sostituto della vostra validazione.»

### 13. «Che cosa esce dal perimetro quando usate la QPU?»

> «Mostrerei il payload effettivo del flusso proposto e i metadati e log associati. Anche senza nomi o identificativi, parametri, coefficienti e struttura possono rivelare informazioni. Il primo test su hardware può usare istanze sintetiche; prima di inviare input interni serve approvazione sul dispositivo, sul servizio, sui dati trasmessi e sulle condizioni di conservazione e accesso.»

### 14. «Chi risponde se il job non torna in tempo, e quanto costa?»

> «Il pilot lavora in parallelo e non blocca il processo della banca. Concordiamo cap di costo, criteri di timeout, gestione dei job incerti e chi è responsabile del run. Misuriamo il costo per ottenere una soluzione accettabile entro la scadenza, non il costo per shot. Contiamo anche coda, job rifiutati e tentativi senza esito.»

### 15. «Cosa ci rimane se l’hardware non aggiunge valore?»

> «Un protocollo ripetibile, risultati per istanza e un’indicazione di dove si perde il beneficio: costruzione del grafo, mapping, accesso alla QPU o solve finale. Se la riduzione aiuta ma l’hardware non migliora il risultato, lo diciamo esplicitamente. E se serve un altro caso d’uso, scegliamolo con l’owner del processo: ALM e cessione di crediti deteriorati sono oggi proposte sperimentali, non moduli operativi pronti.»

## Scheda tecnica: Leap CQM, Qiskit ADMM e QReduce

| Approccio | Problemi affrontati | Ruolo della QPU | Euristica e garanzie |
| --- | --- | --- | --- |
| **D-Wave `LeapHybridCQMSampler`** | Modelli quadratici vincolati (CQM) con variabili binarie, intere e reali, nei limiti del solver. I vincoli si dichiarano nel modello. | Si invia il modello completo a Leap. Il servizio combina metodi classici e quantum annealing; non si specifica quale blocco affidare alla QPU. | Ricerca ibrida euristica: non certifica l’ottimo globale né garantisce un campione fattibile entro i limiti di esecuzione. |
| **Qiskit `ADMMOptimizer`** | Problemi misti con blocchi binario e continuo separabili nell’obiettivo e collegabili dai vincoli; la formulazione di riferimento assume un sottoproblema continuo convesso. Le intere possono essere codificate in binario. | Alterna una QUBO per il blocco binario e un solve classico per il continuo. Il blocco binario può usare QAOA su hardware a circuiti, un simulatore o un solver classico (il default è classico). | La decomposizione è euristica anche se la QUBO viene risolta esattamente a ogni passo. Il risultato va verificato sul modello originale. |
| **QReduce** | Nel perimetro attuale, MILP o MIQP con vincoli lineari e decisioni binarie da restringere. | La QPU genera candidati per un problema ausiliario su grafo (MWIS). Il solver residuo ottimizza sul dominio ridotto, con obiettivo e vincoli originali. | Il fixing è euristico. Il post-check verifica la fattibilità della soluzione restituita, ma un ottimo sul residuo non certifica l’ottimo globale. |

**Esempio `portfolio-sr` con cardinalità.** Le binarie indicano quali titoli selezionare; i pesi sono continui. Il termine di varianza è quadratico nei pesi e il collegamento con le binarie avviene nei vincoli: questa struttura è in linea di principio adatta ad ADMM, senza discretizzare i pesi. Per Leap va prima verificato il supporto dei termini quadratici reali, come spiegato sopra. Un confronto tra i tre approcci misura il valore delle strategie complete, non soltanto quello delle rispettive QPU.

### QUBO e QAOA: il problema e un modo per risolverlo

- **QUBO** (*Quadratic Unconstrained Binary Optimization*) è un **formato di problema**: una funzione quadratica di variabili binarie da minimizzare, senza vincoli espliciti oltre al dominio binario. Ad esempio, può premiare singoli titoli e penalizzare certe coppie. Se si parte da un problema con altri vincoli, questi possono essere incorporati nell’obiettivo tramite penalità, dove appropriato.
- **QAOA** (*Quantum Approximate Optimization Algorithm*) è un **algoritmo ibrido**: un circuito quantistico parametrico genera candidati e un ottimizzatore classico aggiorna i parametri. Può essere usato per affrontare una QUBO, ma la stessa QUBO può essere affrontata con metodi classici o con il quantum annealing. QAOA e quantum annealing non sono la stessa tecnica.

**In una frase:** QUBO descrive *che cosa* ottimizzare; QAOA è uno dei modi per cercare una soluzione. Nel confronto qui sopra, la QUBO di ADMM aggiorna le decisioni binarie del modello, mentre la QUBO di QReduce serve a restringere il dominio.

## Pilot da proporre

1. **Scegliere un caso e concordare le soglie.** Chiedere a Intesa una famiglia di istanze in cui il metodo corrente fatica a raggiungere la qualità richiesta entro la scadenza. Definire prima vincoli, tolleranza sulla qualità, tempo e costo massimi. Calibrare su un insieme e congelare la policy prima delle istanze di verifica.
2. **Confrontare i percorsi sulle stesse istanze.** I primi tre sono il nucleo del pilot e mantengono il solve finale classico; la soluzione diretta su QPU è un confronto facoltativo.

   - **Solver classico sul modello completo:** riferimento del processo corrente.
   - **QReduce con MWIS classica competitiva:** verifica se la riduzione è utile anche senza QPU.
   - **QReduce con MWIS su QPU reale:** a parità di grafo, regole di correzione e solver residuo, misura il contributo dell’hardware.
   - **Soluzione diretta del modello completo su QPU, dove praticabile:** usare una formulazione competitiva e dichiarare discretizzazione, penalità e altre approssimazioni. Se il mapping non riesce, documentare formulazione e dispositivo: non è un confronto di prestazioni.

   Come confronti aggiuntivi, considerare il metodo del paper o di Intesa se confrontabile, Leap se compatibile e autorizzato, e Qiskit ADMM se il modello si presta alla decomposizione. Per ADMM, distinguere le prove classiche, simulate e su hardware reale; quando osservabile, riportare il numero di chiamate alla QPU.

3. **Valutare tutti sul mandato originale.** Verificare fattibilità e ricalcolare l’obiettivo originale. Misurare **tempo e costo per raggiungere una qualità concordata**, oppure **qualità a parità di limiti di esecuzione**. Contare, dove applicabili, costruzione del grafo, conversioni, mapping, coda, campionamento, correzione dei candidati, solve residuo e verifica finale. Riportare anche timeout e run senza soluzione utilizzabile; ripetere i run stocastici. Le variabili eliminate aiutano a spiegare il risultato, ma non misurano da sole un’accelerazione.

4. **Decidere sulla base dei risultati.** Proseguire con la MWIS su QPU se migliora in modo ripetibile rispetto alla riduzione classica e il flusso è competitivo rispetto al solver completo. Se solo la riduzione classica aiuta, attribuire il beneficio alla riduzione, non all’hardware. Per valutare una QPU nel solve finale, confrontarla con il solver classico sullo **stesso residuo**, riusando gli stessi fixing. Investire nell’estensione se il beneficio a qualità, tempo e costo concordati è ripetibile: una maggiore disponibilità di hardware, da sola, non è un criterio sufficiente.

**Domanda di chiusura:** «Tra le istanze che avete già studiato, ce n’è una in cui qualità e tempo sono ancora in tensione? Possiamo usare il vostro mandato per misurare se affidare alla QPU la riduzione del dominio aggiunge valore?»

## Riferimenti per la preparazione

- Mattesi et al., *Diversifying Investments and Maximizing Sharpe Ratio: A Novel Quadratic Unconstrained Binary Optimization Formulation*, *Quantum Reports*, 2024: [preprint arXiv:2302.12291](https://arxiv.org/abs/2302.12291), [articolo pubblicato](https://doi.org/10.3390/quantum6020018).
- Stopfer e Wagner, *Quantum Portfolio Optimization: An Extensive Benchmark*, [preprint arXiv:2509.17876v3, 7 ottobre 2026](https://arxiv.org/abs/2509.17876v3).
- Intesa Sanpaolo Innovation Center: [comunicazione pubblica che menziona il progetto QRPO](https://www.intesasanpaoloinnovationcenter.com/it/news-ed-eventi/news/2026/02/what-if-quantum-computing/).
- D-Wave: [proprietà del solver CQM](https://docs.dwavequantum.com/en/latest/industrial_optimization/solver_cqm_properties.html), [API `sample_cqm`](https://docs.dwavequantum.com/en/latest/ocean/api_ref_system/generated/dwave.system.samplers.LeapHybridCQMSampler.sample_cqm.html).
- Qiskit Optimization: [API `ADMMOptimizer`](https://qiskit-community.github.io/qiskit-optimization/stubs/qiskit_optimization.algorithms.ADMMOptimizer.html) e [codice sorgente](https://qiskit-community.github.io/qiskit-optimization/_modules/qiskit_optimization/algorithms/admm_optimizer.html); IBM Quantum: [tutorial su QAOA](https://quantum.cloud.ibm.com/docs/en/tutorials/quantum-approximate-optimization-algorithm).
- Repository: confronto metodologico in `src/qreduce/experiments/portfolio_sr/README.md`; piano di migrazione Pasqal collegato sopra.