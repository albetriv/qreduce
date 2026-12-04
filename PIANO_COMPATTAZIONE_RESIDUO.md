# Piano di implementazione: compattazione esatta del residuo

## Obiettivo e perimetro

Introdurre un solo passaggio di compattazione, indipendente dal solver, tra la costruzione del residuo e la traduzione per CPLEX o SCIP. Il passaggio sostituisce le variabili già fissate, restituisce un modello più piccolo e conserva la mappa necessaria per ricostruire la soluzione completa. Un futuro compilatore per QPU potrà riusare il risultato prima di generare bit ausiliari, penalità o embedding.

La garanzia riguarda il **residuo con lo stesso insieme di fissaggi**: dopo la ricostruzione, stessi punti ammissibili e stesso obiettivo. Non si promettono la conservazione dell'ottimo del problema senza fissaggi, un'accelerazione del solve o la fattibilità dell'embedding QPU.

## 1. Contratto di preparazione

- Aggiungere un modulo condiviso in `qreduce.solving.residual`, senza dipendenze da binding o domini sperimentali.
- Restituire il modello compatto, oppure un esito esplicito di infeasibilità o di residuo completamente fissato. Includere la mappa nome-valore dei fissaggi, la costante d'obiettivo e i conteggi di righe, colonne e termini quadratici prima e dopo la trasformazione.
- Mantenere il comportamento di `ClassicalModelProvider.build_classical_model()` e aggiungere un accesso opzionale ai fissaggi espliciti. `portfolio-sr` e `portfolio-mv` usano il manifest cumulativo; `facility-location` usa le esclusioni cumulative e la mappa delle variabili di apertura e assegnazione. Non inferire fissaggi dal nome delle righe.
- I backend integrati usano lo stesso preparatore; i provider esterni senza l'estensione continuano a funzionare. Nella prima versione il modello esteso viene ancora costruito in Python per compatibilità, ma non viene consegnato al solver quando la compattazione è applicabile. Una futura compilazione diretta del modello compatto è fuori dal perimetro iniziale.

## 2. Sostituzione e casi limite

1. Validare che i nomi esistano, che i valori siano finiti e compatibili con tipo e bounds e che le assegnazioni ripetute concordino. Dati di fixing incoerenti producono un errore di contratto, distinto dall'infeasibilità del residuo.
2. Spostare sul termine noto il contributo delle variabili fissate in ogni vincolo. Rimuovere solo le righe costanti soddisfatte. Una riga costante violata produce un esito di infeasibilità con il nome della riga. Conservare le righe con variabili libere: in `portfolio-sr`, alcuni vincoli di asset esclusi conservano la variabile di scala.
3. Riscrivere l'obiettivo: due variabili libere conservano il termine quadratico; una sola variabile libera lo rende lineare; nessuna variabile libera lo rende costante. Verificare diagonali, accumulo dei coefficienti e fissaggi non nulli. Non introdurre inferenza generale o soglie arbitrarie per cancellare coefficienti piccoli.
4. Se non restano variabili libere, verificare tutti i vincoli e calcolare l'obiettivo senza creare un modello nativo vuoto. Distinguere negli artifact una soluzione determinata dalla preparazione da un incumbent trovato dal solver.

## 3. Integrazione con CPLEX, SCIP e pipeline

- **Preparazione e budget:** usare il preparatore comune prima della traduzione nativa. Contabilizzare il tempo di preparazione nel budget end-to-end e verificare il tempo rimanente prima di avviare il solve. La baseline senza fissaggi mantiene il comportamento attuale.
- **Obiettivo, bound e gap:** preservare l'offset una sola volta nella traduzione nativa, anche nel percorso SCIP con epigrafo quadratico. Verificare obiettivo, best bound, gap relativo ed export con offset non nullo; non correggere solo l'obiettivo lasciando bound e gap su scale diverse.
- **Ricostruzione:** reinserire i valori fissati solo in presenza di una soluzione utilizzabile, senza inventare valori per variabili libere mancanti. Il postcheck continua a ricevere il problema originale, la soluzione completa e il manifest cumulativo, anche in multi-round e recovery.
- **Diagnostica ed export:** distinguere conteggi logici delle variabili libere, dimensioni del modello compatto e dimensioni native prima del presolve. Le ausiliarie del backend, per esempio l'epigrafo SCIP, non sono variabili logiche del dominio. Esportare il modello effettivamente inviato e rendere disponibili mappa di ricostruzione e offset per l'audit, senza reinterpretare silenziosamente campi esistenti.

## 4. Test e criteri di accettazione

| Livello | Verifica prevista |
| --- | --- |
| Trasformatore puro | Nessun fixing; valori nulli e non nulli su variabili continue, intere e binarie; termini quadratici misti e diagonali; tautologie, contraddizioni e residuo completamente fissato. Confrontare obiettivo e fattibilità prima e dopo la ricostruzione. |
| Backend | Controllare righe e colonne native, offset non nullo, incumbent presente o assente, bound, gap ed export. Testare separatamente il percorso SCIP con epigrafo. |
| Tre esperimenti | Su istanze piccole, risolvere la formulazione con equazioni di fissaggio e quella compatta usando lo stesso manifest. Richiedere obiettivi equivalenti entro tolleranza e postcheck valido, non lo stesso portafoglio o assegnamento in presenza di ottimi multipli. |
| Pipeline | Coprire single-pass, multi-round, recovery, timeout con e senza incumbent, infeasibilità rilevata in preparazione e provider esterno senza l'estensione. |
| Regressione CPLEX 1016 | Riutilizzare il manifest di `portfolio-sr` a 250 asset e 126 esclusioni, senza rilanciare MIS o embedding. Verificare che il modello nativo, prima del presolve, abbia 249 colonne e meno di 1.000 righe invece di 501 colonne e 1.010 righe. Eseguire uno smoke test locale a tempo limitato se il binding è disponibile; altrimenti distinguere la verifica strutturale dalla prova di licenza non eseguita. |

La soglia dell'1% di degradazione dell'obiettivo è un criterio sperimentale separato: la compattazione preserva il residuo dato, ma non cambia quali asset sono stati esclusi. La regressione `1016` non richiede un solve lungo né il raggiungimento di quella soglia.

## 5. Documentazione, confine QPU e ordine di consegna

Aggiornare le specifiche del solve residuo e la documentazione degli esperimenti per descrivere equivalenza, ricostruzione, conteggi ed export. Il confine riusabile da un futuro backend QPU è il **modello compatto con la mappa di ricostruzione**. In questo intervento non si introducono un backend quantistico, discretizzazione dei pesi, QUBO, penalità o modifiche alle policy MIS.

1. Implementare il trasformatore puro e i test di equivalenza.
2. Integrare i tre esperimenti, i due backend e la normalizzazione degli esiti.
3. Eseguire la regressione `1016`, verificare artifact ed export e allineare la documentazione.