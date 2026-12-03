# Pasqal in QReduce: guida visuale

**Stato del workspace:** i backend locali e cloud implementano la compilazione MWIS pesata DMM; il backend per nuovi invii QPU non è presente nel registro. Il [piano di migrazione](../PIANO-MIGRAZIONE-PASQAL-MWIS.md) descrive obiettivi e verifiche, non attesta da solo un rilascio completo o una prova cloud reale.

**Il grafo dice quali titoli non vanno tenuti insieme; la QUBO canonica definisce l'obiettivo pesato.** Nel flusso attuale, posizioni e detuning lo traducono in un modello fisico; gli impulsi guidano l'evoluzione e le letture propongono candidati. Un registro valido non garantisce una lettura senza conflitti.

## 1. Dove interviene Pasqal?

```mermaid
flowchart TD
    G["Grafo logico e pesi"] --> B["QUBO canonica MWIS"]
    B --> E{"Il grafo ha archi?"}
    E -->|No| P["Presolve classico esatto: nessuno shot"]
    E -->|Sì| M["Mapping 2D e compilazione pesata"]
    M --> K{"Fedeltà verificata?"}
    K -->|No o non verificabile| X["Rifiuto prima dell'esecuzione"]
    K -->|Sì| L["Sequenza: detuning per sito e interazioni"]
    L --> S["QuTiP: simulazione locale"]
    L --> C["EMU_FREE: emulazione su Pasqal Cloud"]
    S --> D["Decoding: un bit per titolo"]
    C --> D
    D --> V{"Ci sono coppie incompatibili?"}
    V -->|Sì| R["Scarta il campione come candidato"]
    V -->|No| W["Ordina i candidati per peso MWIS"]
    P --> T["Verifica il dominio candidato"]
    W --> T
    T --> F["Risolvi il portafoglio con SCIP e verifica il risultato"]
```

Nel **grafo logico**, un nodo è un titolo e un arco indica che due titoli non vanno mantenuti insieme nella fase di riduzione. La variabile binaria `δ_i` vale `1` se il titolo è selezionato per il dominio candidato. Non è il peso `x_i` nel portafoglio: quello viene deciso dal solver classico sul problema residuo. In Portfolio MV, SCIP è il solver classico predefinito.

In **Pulser**, `Register` associa un identificativo a ogni posizione, `Device` descrive i vincoli del profilo e `Sequence` programma impulsi e misura. Nel percorso analogico attuale la QUBO non viene inviata come matrice di coefficienti liberamente assegnabili: il compilatore propone una geometria e una sequenza. Il detuning per sito deve tradurre i contributi lineari pesati; le interazioni fisiche tra coppie dipendono invece dalle distanze, anche per i non-archi.

La verifica confronta tutti i minimi del modello fisico finale con gli ottimi della QUBO canonica, entro una soglia di enumerazione esplicita; sopra soglia o senza margine sufficiente si rifiuta l'esecuzione. La fedeltà della compilazione non garantisce che ogni campione sia ottimo o privo di conflitti.

## 2. Come fa una distanza a rappresentare un conflitto?

Prendiamo il grafo **A–B–C**: A e B sono incompatibili, come B e C. A e C possono invece coesistere. Un possibile registro didattico è:

```text
Grafo logico          Registro 2D: tutti gli atomi su y = 0

A --- B --- C         A (-7, 0) ---- B (0, 0) ---- C (7, 0)
                             7 µm           7 µm
                      |----------- 14 µm -----------|
```

Due atomi vicini interagiscono fortemente quando sono entrambi eccitati allo stato di Rydberg. Il **blocco di Rydberg** sfavorisce quella doppia eccitazione: una lettura con entrambi i bit a `1` diventa meno probabile, non impossibile. A e C, due volte più lontani di A e B, interagiscono **64 volte meno** nel modello ideale, ma l'interazione non è zero:

```text
V_ij = C6 / r_ij^6
```

QReduce controlla sia gli archi sia i non-archi. Nel mapping locale usa una soglia geometrica di 10 µm con margine di 1 µm: archi a non più di 9 µm, non-archi ad almeno 11 µm. **Questa è una regola di mapping, non un raggio di blocco fisico fisso:** contano anche l'ampiezza e il detuning dell'impulso. Non tutti i grafi si possono rappresentare così in 2D; se la ricerca non trova un registro entro i limiti della ricerca, non ha dimostrato che non ne esista uno.

**D-Wave vs Pasqal.** Nel [minor embedding di D-Wave](dwave-guida-visuale.md), un titolo può occupare una catena di qubit su una topologia fissa. Qui ogni nodo mappato occupa un solo atomo e sono le distanze a determinare le interazioni. Non ci sono catene da ricomporre né un `chain_strength` da regolare.

## 3. Quali percorsi sono disponibili?

La tabella descrive i backend presenti nel workspace; la disponibilità cloud richiede accesso al servizio.

| Backend QReduce | Dove gira | Ruolo |
|---|---|---|
| `pasqal_local` | Sul proprio computer, con Pulser/QuTiP | Simulazione della sequenza pesata su un profilo con DMM; nessuna credenziale. |
| `pasqal_cloud_emulator` | Su Pasqal Cloud, con il solo servizio `EMU_FREE` | Emulazione classica remota della sequenza pesata; servono credenziali e progetto Cloud. |

> **Perché FRESNEL è escluso dal perimetro attuale.** Nelle specifiche esposte al progetto, `FRESNEL_CAN1` offriva solo `rydberg_global` e Pulser ha rifiutato la mappa DMM in compilazione. Un detuning globale dà lo stesso contributo a ogni eccitazione e non codifica pesi distinti per nodo; ordinare le letture a posteriori non fa usare i pesi alla ricerca. La manutenzione non è il motivo dell'esclusione. `EMU_FRESNEL` è distinto dalla QPU e il suo supporto DMM non è stato verificato.
>
> Una futura QPU potrà essere rivalutata se esporrà al progetto detuning per singolo atomo tramite DMM o equivalente. Prima di reintrodurre un backend hardware serviranno verifica delle specifiche effettive, compilazione e controllo di fedeltà alla QUBO canonica, oltre a un test autorizzato sul dispositivo. Il risultato su `EMU_FREE` non sostituisce queste verifiche; non si assume la disponibilità di un dispositivo idoneo né una data.

**Remoto non significa quantistico.** Il catalogo Pasqal comprende anche emulatori come `EMU_SV` (vettore di stato) e `EMU_MPS` (approssimazione a rete tensoriale). Non sono opzioni del backend cloud di QReduce, che supporta solo `emu_free` e non passa automaticamente ad altri servizi. Al contrario, un risultato `presolve_only` per un grafo senza archi non è né una simulazione né una misura: QReduce risolve quel caso esattamente senza inviare un batch.

## 4. Come si legge una bitstring?

Prima si associa ogni bit al titolo giusto usando l'ordine degli atomi. Nella base `ground-rydberg` la convenzione è `0` per lo stato fondamentale e `1` per lo stato di Rydberg. Nell'esempio seguente l'ordine è A, B, C; per illustrare il ranking, assegniamo ai tre titoli pesi MWIS rispettivamente pari a 2, 5 e 2.

| Lettura | Titoli selezionati | Conflitti | Esito sul grafo logico |
|---|---|---:|---|
| `101` | A, C | 0 | Valida: massima cardinalità, peso totale 4. |
| `010` | B | 0 | Valida: peso totale 5, ottimo MWIS dell'esempio. |
| `110` | A, B | 1 | Non valida, anche se il peso totale è 7. |

**Più titoli non significa più peso MWIS.** I pesi sono codificati fisicamente tramite detuning per sito verificato rispetto alla QUBO; il ranking classico valuta i candidati osservati. Se `010` non compare, non può vincere il ranking dei campioni grezzi. L'eventuale completamento classico, disattivato per default, aggiunge nodi compatibili a un campione già valido; non ripara un campione con conflitti e non garantisce l'ottimo.

## Scheda rapida dei parametri

| Parametro | Che cosa controlla |
|---|---|
| Distanza tra atomi (µm) | Forza dell'interazione Rydberg. Il layout deve distinguere le coppie incompatibili dalle altre senza violare le specifiche del dispositivo. |
| Ampiezza di Rabi `Omega` (rad/µs) | Quanto intensamente l'impulso accoppia stato fondamentale e stato di Rydberg. |
| Detuning `Delta` (rad/µs) | Spostamento dalla risonanza. Un detuning positivo favorisce le eccitazioni, in competizione con il costo delle doppie eccitazioni. |
| Durata della sequenza (ns) | Per quanto tempo agiscono gli impulsi per singola esecuzione. La sequenza standard di QReduce è euristica: non garantisce di raggiungere lo stato ottimo. |
| `--pasqal-shots` | Quante letture raccogliere; la stessa bitstring può ricorrere. Default CLI attuale: 100 per locale ed emulatore cloud. |

**Più shot** significa osservare più volte la distribuzione della stessa sequenza, non cambiare la geometria o allungare l'impulso. Per capire un run, tieni separate tre domande: **il mapping è valido? Quanti shot, contando le ripetizioni, hanno zero conflitti? Che obiettivo ottiene SCIP sul dominio ridotto?** Le risposte non sono intercambiabili e una prova locale non predice il risultato della QPU.

## Da dove partire

### Esempio pesato locale eseguibile

Dalla root del progetto, con le dipendenze del gruppo `experiments` installate (`poetry install --with experiments`), eseguire con `poetry run python` il seguente codice. Non richiede credenziali né invia job remoti. Costruisce la QUBO canonica con penalità 6, compila il grafo A–B–C e simula 100 shot; controlla compilazione, fedeltà e conteggio, poi mostra i campioni grezzi e il miglior campione valido osservato.

```python
from qreduce.mwis import CanonicalMWISProblem, ReductionGraph, build_mwis_qubo, qubo_to_ising
from qreduce.solving.mwis.contracts import MISBackendRequest, MISCompilationRequest, MISCompletionStatus
from qreduce.solving.mwis.pasqal_local_backend import PasqalLocalMISBackend
from qreduce.status import BackendFamily, ExecutionMode, ProblemForm
from qreduce.mwis.validation import validate_binary_selection

nodes = ("A", "B", "C")
weights = {"A": 2.0, "B": 5.0, "C": 2.0}
edges = (("A", "B"), ("B", "C"))
graph = ReductionGraph(nodes, weights, edges, dict.fromkeys(edges, "conflict"), "example", "1")
qubo = build_mwis_qubo(graph, 6.0)
problem = CanonicalMWISProblem(graph, qubo, qubo_to_ising(qubo))
backend = PasqalLocalMISBackend()
request = MISCompilationRequest(
    "example", 0, nodes, 0, "pasqal", "pasqal_local",
    BackendFamily.NEUTRAL_ATOM, ExecutionMode.LOCAL, ProblemForm.MIS_GRAPH,
)
compiled = backend.compile(problem, request)
assert compiled.completion_status == MISCompletionStatus.COMPLETED, compiled.diagnostic_message
job = compiled.compiled_job
assert job.provider_payload["weight_encoding_mode"] == "physically_encoded"
assert job.provider_payload["fidelity"]["status"] == "faithful"
print("Codifica:", job.provider_payload["weight_encoding_mode"])
print("Fedeltà:", job.provider_payload["fidelity"]["status"])
print("Detuning:", job.provider_payload["detunings"])
execution = MISBackendRequest(
    "example", 0, job.compiled_job_id, nodes, None, 0,
    execution_parameters={"shots": 100},
)
result = backend.solve(job, execution)
assert result.completion_status == MISCompletionStatus.COMPLETED, result.diagnostic_message
assert sum(s.occurrence_count for s in result.samples) == 100
valid = []
for sample in result.samples:
    validation = validate_binary_selection(graph, sample.delta)
    independent = validation.is_independent_set
    weight = validation.selection_weight
    print("Campione:", sample.delta, "occorrenze:", sample.occurrence_count,
          "valido:", independent, "peso:", weight)
    if independent:
        valid.append((weight, sample.delta))
print("Migliore valido osservato:", max(valid) if valid else "nessuno")
```

Il sampling non supporta un seed: conteggi e migliore osservato possono cambiare; l'ottimo esatto dell'istanza è B con peso 5, ma non è garantito tra le letture. Il controllo di fedeltà riguarda il modello diagonale finale, non certifica la dinamica né la qualità degli shot. L'esempio non esegue SCIP o una pipeline di portafoglio.

Come riferimento concettuale, consultare il [tutorial DMM](https://docs.pasqal.com/pulser/tutorials/dmm/) e l'[esempio MWIS](https://docs.pasqal.com/pulser/tutorials/mwis/) ufficiali. La [guida d'integrazione Pasqal](implementation/pasqal-integration.md) descrive anche il recupero dei batch storici e i limiti delle verifiche.

## Fonti

- Pulser: [Registro e interazioni di Rydberg](https://docs.pasqal.com/pulser/register/) e [Quick Run Guide](https://docs.pasqal.com/pulser/quick_run_guide/) per la costruzione e l'esecuzione di una sequenza. Gli esempi ufficiali possono usare API più recenti di quelle fissate nel progetto (`pulser-simulation` 1.10.1, `pasqal-cloud` 0.24.x).
- Pasqal: [Catalogo delle QPU e specifiche](https://docs.pasqal.com/qpu-emulators/qpus/) e [catalogo degli emulatori](https://docs.pasqal.com/qpu-emulators/emulators/). Per un'esecuzione reale, verificare le specifiche e i servizi disponibili al proprio progetto, non dedurli dal nome del dispositivo.
- QReduce: [Portfolio Mean–Variance e opzioni CLI](experiments/portfolio-mv.md).