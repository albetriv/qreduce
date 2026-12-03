# Piano: uniformare l’output MIS e rimuovere `local_greedy`

> Piano originale. Una decisione successiva ha rimosso `max_distinct_samples`:
> la pipeline elabora tutte le bitstring distinte ricevute. Per il contratto
> corrente, fanno fede le [specifiche](docs/specifications.md).

La modifica separa tre decisioni: **quante letture esegue il backend**, **quante bitstring valuta qreduce** e **quanti candidati usa per costruire il dominio ridotto**. Il backend non sceglierà più il candidato al posto della pipeline.

**Perimetro:** la rimozione di `local_greedy` è incompatibile, senza alias, fallback, migrazioni o supporto dedicato. La cartella `outputs` resta intatta: nessuna cancellazione, modifica o rigenerazione di run, baseline o cataloghi. `ptf_12_classic` non ha eseguito alcuna riduzione MIS e non è un bersaglio della modifica.

## 1. Definire un contratto unico per i backend MIS

- Ogni backend di campionamento restituisce **una riga per ogni bitstring logica distinta osservata nel campionamento finale**, nell’ordine canonico dei nodi, con il relativo numero di occorrenze. Restituisce anche le bitstring che violano gli archi: spetta a qreduce valutarle, non al backend scartarle prima della consegna.
- Per IBM e AWS Braket, i conteggi finali restano separati dagli shot usati per ottimizzare il circuito. Per Pasqal, il presolve esatto resta distinguibile dal campionamento: restituisce un risultato deterministico con **zero shot effettivi**.
- Rimuovere `requested_solution_count` dalle nuove configurazioni e richieste di esecuzione. Rimuovere anche `supports_solution_count`, che oggi ne governa la validazione. Prima di togliere il campo, rendere espliciti i default di `shots` e `num_reads` nei punti che oggi lo usano come ripiego. **Non cambiare implicitamente il budget di campionamento.**
- Aggiornare le specifiche e i costruttori delle richieste. Verificare anche la configurazione risolta e la serializzazione: i nuovi artefatti non devono più presentare `requested_solution_count` come controllo attivo.

## 2. Allineare D-Wave e centralizzare i limiti nella pipeline

- **D-Wave diretto:** leggere tutte le righe del `SampleSet`, decodificarle nell’ordine canonico e sommare le occorrenze delle bitstring uguali. Rimuovere il taglio che oggi, con `requested_solution_count = 1`, restituisce soltanto la prima riga per energia.
- **D-Wave con embedding:** fare la stessa aggregazione **dopo** la decodifica delle catene. Campioni fisici diversi possono diventare la stessa bitstring logica. Conservare separatamente le statistiche sulle catene e verificare che la somma delle occorrenze logiche corrisponda alle letture effettive.
- **Pipeline comune:** mantenere normalizzazione, deduplicazione difensiva e ranking canonico. Applicare poi `max_distinct_samples` alle bitstring distinte **da elaborare**, prima del repair e del completamento opzionali. Il limite non accorcia l’output grezzo salvato per la diagnostica.
- **Configurazione:** usare come default di `max_distinct_samples` il budget finale risolto (`shots`, `final_shots` o `num_reads`). Per un adapter senza budget di campionamento dichiarato, usare tutte le bitstring ricevute in assenza di un limite esplicito. Esporre lo stesso override positivo in CLI e UIX nelle famiglie che supportano la riduzione.
- **Selezione:** lasciare invariato `num_source_mis_candidates`. Con `1`, qreduce sceglie un candidato fra quelli che ha valutato; non obbliga il backend a consegnarne uno solo.

La fattibilità del dominio, il recovery e il postcheck restano invariati. Ricevere più campioni dà a qreduce più scelta, ma **non introduce un retry automatico con la seconda bitstring** se il dominio scelto è inammissibile.

## 3. Eliminare `local_greedy` dai nuovi run e dal repository

- Rimuovere implementazione, identificatore e registrazione. Eliminare i riferimenti attivi da `portfolio_mv`, `portfolio_sr` e `facility_location`: API, CLI, benchmark, preset, preferiti, UIX, documentazione e test.
- **Con riduzione attiva, richiedere un backend esplicito**, senza un nuovo default implicito. Un sottocomando dedicato come `braket` costituisce già una scelta esplicita. Aggiornare i benchmark che attivano la riduzione affinché dichiarino quale backend intendono usare.
- **Con zero round, non richiedere né istanziare un backend MIS.** Rappresentare `mis_solver_id` e `mis_execution` come assenti (`null` nella configurazione risolta), senza un identificatore fittizio. Verificare anche i benchmark solo classici che oggi passano il vecchio default pur non eseguendo la riduzione.
- Usare la normale validazione degli identificatori per rifiutare i backend non registrati. Nessun ramo speciale per il nome rimosso e nessun cambio automatico di backend per i vecchi comandi o preferiti. Gli output locali esistenti non vengono migrati né riscritti.

## 4. Aggiornare diagnostica e test di accettazione

Nei riepiloghi e nei notebook distinguere **letture effettive**, **bitstring distinte ricevute**, **bitstring elaborate** e **candidati aggregati**. La logica resta nei moduli Python; i notebook si limitano a presentarla. Non riscrivere gli output storici per farli apparire conformi al nuovo contratto.

| Verifica | Criterio di accettazione |
|---|---|
| D-Wave diretto e con embedding | Nessun taglio anticipato; una riga per bitstring logica; duplicati aggregati senza perdere occorrenze. |
| IBM, AWS Braket e Pasqal | I decoder conservano i conteggi finali; il presolve resta riconoscibile e non viene contato come una misura. |
| Limite comune | Abbassare `max_distinct_samples` riduce i campioni elaborati, non quelli salvati. Un solo candidato può essere scelto fra più bitstring. |
| Fattibilità | Un dominio insufficiente viene ancora rifiutato con la diagnostica prevista; nessuna soluzione non valida viene adottata. |
| CLI, API e UIX | Riduzione attiva senza backend: errore chiaro. Zero round senza backend: esecuzione classica riuscita. Nessun riferimento residuo al backend rimosso nei file tracciati, a eccezione di questo piano. |
| Protezione degli output | Nessuna scrittura nella cartella `outputs`; le eventuali prove locali usano una destinazione isolata sotto `.cline-tmp`. |

## 5. Allineare specifiche, README, guide ed esempi

I percorsi in questa sezione sono relativi alla root del repository.

- **Specifiche — `docs/specifications.md`:** descrivere il contratto comune di `MISBackendRequest` e `MISBackendResult`, la restituzione delle bitstring logiche con le relative occorrenze e il caso del presolve deterministico senza shot. Rimuovere `requested_solution_count` e `supports_solution_count` dal contratto attivo. Distinguere il budget finale di campionamento (`shots`, `final_shots` o `num_reads`), il limite di elaborazione `max_distinct_samples` e il numero di candidati aggregati `num_source_mis_candidates`. Documentare i default effettivi e l’override del limite.
- **Guide degli esperimenti — `docs/experiments/README.md`, `docs/experiments/portfolio-mv.md`, `docs/experiments/portfolio-sr.md`, `docs/experiments/facility-location.md` e `docs/experiments/portfolio-stability.md`:** allineare opzioni, default e comandi di esempio. Gli esempi con riduzione devono scegliere un backend disponibile esplicitamente, anche tramite un sottocomando dedicato; quelli solo classici non devono indicare un backend MIS. Rimuovere i riferimenti al backend eliminato senza introdurre istruzioni di migrazione o fallback.
- **README e guide dei backend:** verificare `README.md`, `src/qreduce/experiments/portfolio_sr/README.md`, le guide D-Wave (`docs/dwave-guida-visuale.md`), Braket (`docs/aws_braket_client.md`, `docs/aws_braket_portfolio_mv.md`, `docs/aws_braket_ptf12.md`), Pasqal (`docs/pasqal-guida-visuale.md`, `docs/implementation/pasqal-integration.md`) e le sezioni IBM nei Markdown pertinenti. Cercare anche descrizioni implicite del vecchio comportamento, come la restituzione della sola riga a energia minima. Aggiornare solo i file effettivamente impattati.

**Criteri di chiusura documentali:**

1. Verificare che nomi delle opzioni, valori predefiniti e comandi di esempio corrispondano alla CLI implementata. Controllare almeno un esempio con riduzione e uno solo classico per ciascuna famiglia interessata. Per i backend remoti, validare gli esempi senza inviare job.
2. Verificare che specifiche, implementazione Python, test e guide concordino su quali campioni vengono restituiti, elaborati e aggregati. Non documentare comportamenti non implementati o non verificati, né presentare gli artefatti storici come conformi al nuovo contratto.
3. Verificare che notebook ed esempi coinvolti usino la logica importata dai moduli Python senza duplicarla. Non riscrivere gli output storici.
4. Nel riepilogo finale, elencare i file aggiornati e quelli verificati e lasciati invariati, spiegando perché questi ultimi sono ancora coerenti. La verifica documentale è parte dell’accettazione della modifica, non un’attività facoltativa successiva.

**Ordine di implementazione:** aggiornare specifiche e configurazione del contratto, poi adapter e pipeline, quindi rimuovere il backend e aggiornare CLI/UIX. Chiudere con test, allineamento delle guide e verifica incrociata degli esempi. Le verifiche useranno simulatori locali e fixture per i backend cloud, senza inviare job remoti.