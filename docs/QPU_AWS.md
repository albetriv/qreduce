# Amazon Braket: scegliere, eseguire e leggere un programma

## 1. Un servizio, non un'architettura fisica

Amazon Braket è un servizio AWS che dà accesso a simulatori classici e
QPU (*Quantum Processing Unit*) di diversi produttori. Non esiste un
«qubit Braket»: il dispositivo scelto determina che cosa si può programmare
e misurare. Il kit di sviluppo Python (SDK) offre un'interfaccia comune,
ma non traduce automaticamente un circuito in un programma analogico.

| Percorso | Che cosa si programma | Che cosa si legge |
| --- | --- | --- |
| Digitale | Circuito di porte e misure | Bit dei qubit misurati, aggregabili in conteggi |
| Analogico AHS (*Analog Hamiltonian Simulation*) | Registro fisico e campi di controllo nel tempo | Per ogni sito, occupazione iniziale e lettura finale |

### 1.1. Esempi di QPU nel catalogo Braket

Esempi di QPU fisiche rilevati nel [catalogo ufficiale AWS](https://docs.aws.amazon.com/braket/latest/developerguide/braket-devices.html) l'**8 dicembre 2026**:

| Percorso | Dispositivo | Tecnologia | Regione AWS |
| --- | --- | --- | --- |
| Digitale | IonQ Forte-1 | Ioni intrappolati | `us-east-1` |
| Digitale | IQM Garnet | Qubit superconduttivi | `eu-north-1` |
| Digitale | Rigetti Cepheus-1-108Q | Qubit superconduttivi | `us-west-1` |
| Analogico AHS | QuEra Aquila | Atomi neutri con interazioni di Rydberg | `us-east-1` |

Ai dispositivi digitali si invia un circuito a porte; ad Aquila si inviano
la disposizione degli atomi e i controlli laser nel tempo. Prima di un invio
remoto, verificare disponibilità e proprietà del dispositivo (sezione 4).
Gli esempi delle sezioni 2 e 3 usano invece simulatori locali, non queste QPU.

## 2. Percorso digitale: dal circuito ai conteggi

### 2.1. Costruire ed eseguire un circuito

Prepariamo i qubit $0$ e $1$ in $\lvert 0,1\rangle$ con una porta `X`
sul qubit $1$. Applichiamo `H` al qubit $0$ e poi `CNOT`, controllata dal
qubit $0$ e con bersaglio il qubit $1$. Lo stato ideale prima della misura,
nell'ordine $(0,1)$, è:

$$
\frac{\lvert 0,1\rangle+\lvert 1,0\rangle}{\sqrt{2}}.
$$

Ogni *shot* è una ripetizione del programma con misura. Questo esempio
usa il simulatore locale a vettore di stato, senza invii ad AWS. Per
entrambi gli esempi serve il pacchetto Python `amazon-braket-sdk`:

```python
from braket.circuits import Circuit
from braket.devices import LocalSimulator

circuito = Circuit().x(1).h(0).cnot(0, 1).measure([0, 1])
task = LocalSimulator("braket_sv").run(circuito, shots=200)
risultato = task.result()
print(risultato.measured_qubits)
print(risultato.measurement_counts)
```

### 2.2. Interpretare i bit

Un risultato ideale contiene solo `01` e `10`, ciascuno con probabilità
$1/2$. I conteggi non devono essere esattamente uguali. Per assegnare i
bit ai qubit, usare l'ordine in `measured_qubits` (qui `[0, 1]`). Se quei
bit rappresentano i due nodi adiacenti di un MWIS (*Maximum Weight
Independent Set*, insieme indipendente di peso massimo), entrambe le
stringhe sono ammissibili. Con pesi $3$ e $2$ per i nodi $0$ e $1$,
l'enumerazione dà: `00` vale zero, `01` vale due, `10` vale tre e `11` non
è ammissibile. Si preferisce quindi `10` anche se `01` compare più spesso.
Il circuito illustra il campionamento, non è un algoritmo che ottimizza
i pesi.

## 3. Percorso analogico AHS: dal registro agli esiti per sito

### 3.1. Costruire ed eseguire un programma analogico

Il registro ha due siti occupati e un terzo intenzionalmente vuoto.
`DrivingField` specifica una forma d'onda globale: l'ampiezza di Rabi
sale e ridiscende a zero, detuning e fase restano nulli. Non è un
programma di ottimizzazione. Nell'SDK Braket le coordinate sono in
metri, i tempi in secondi, l'ampiezza di Rabi e il detuning in rad/s e
la fase in radianti.

```python
from braket.ahs.analog_hamiltonian_simulation import AnalogHamiltonianSimulation
from braket.ahs.atom_arrangement import AtomArrangement, SiteType
from braket.ahs.driving_field import DrivingField
from braket.devices import LocalSimulator

registro = AtomArrangement().add((0, 0)).add((6e-6, 0))
registro.add((12e-6, 0), SiteType.VACANT)
controllo = DrivingField.from_lists(
    times=[0, 0.5e-6, 1e-6],
    amplitudes=[0, 3e6, 0],
    detunings=[0, 0, 0],
    phases=[0, 0, 0],
)
programma = AnalogHamiltonianSimulation(registro, controllo)
task = LocalSimulator("braket_ahs").run(programma, shots=100)
risultato = task.result()
print(risultato.measurements[0])
print(risultato.get_counts())
```

### 3.2. Interpretare occupazione e lettura finale

Per uno shot con lettura disponibile, `pre_sequence` indica quali siti
erano occupati prima dell'evoluzione; `post_sequence` indica la presenza
rilevata dopo. Gli array seguono l'ordine del registro. L'SDK combina le
due informazioni così:

| Bit iniziale | Bit finale | Simbolo di `get_counts()` | Interpretazione |
| --- | --- | --- | --- |
| 0 | Irrilevante | `e` | Sito inizialmente vuoto |
| 1 | 1 | `g` | Atomo presente alla fine, interpretato come non eccitato |
| 1 | 0 | `r` | Atomo assente alla fine, interpretato come eccitato in Rydberg |

Per esempio, `[1, 1, 0]` prima e `[1, 0, 0]` dopo danno `gre`, non `grg`:
l'ultimo sito era vuoto, non nello stato fondamentale. Su una QPU anche
le mancate preparazioni o perdite non dovute all'eccitazione possono
influire sulla lettura. `get_counts()` aggrega solo gli shot con stato
`SUCCESS`; prima di confrontare frequenze, riportare quanti shot sono
stati inclusi e come sono stati trattati i siti vuoti.

## 4. Prima dell'invio: controllare il dispositivo e il programma

### 4.1. Capacità, compilazione e validazione

1. **Entrambi i percorsi:** leggere le proprietà del dispositivo, per
   esempio `AwsDevice.properties` per un dispositivo remoto. Verificare
   il tipo di programma accettato, i limiti sugli shot e le operazioni o
   i risultati supportati.
2. **Digitale:** controllare porte, connettività e misure. La compilazione
   può cambiare la mappatura dei qubit e scomporre porte logiche in porte
   native. Se si chiede una compilazione *verbatim*, verificarne il
   supporto e usare operazioni native rispettando la connettività.
3. **AHS:** controllare geometria, distanze minime, durata, limiti e
   risoluzioni dei controlli. Per un dispositivo che la supporta,
   `programma.discretize(dispositivo)` adatta coordinate e controlli alla
   risoluzione richiesta. Ricontrollare il programma discretizzato:
   l'arrotondamento non è una validazione completa e un'esecuzione
   locale riuscita non garantisce l'accettazione sulla QPU.

### 4.2. Dove eseguire e come seguire un task

| Destinazione | Che cosa avviene |
| --- | --- |
| Simulatore locale | Il calcolo è classico e usa le risorse della propria macchina. Scegliere un backend che supporti il programma, come nei due esempi. |
| Simulatore gestito | Il calcolo resta classico, ma avviene su risorse AWS. Un simulatore remoto per circuiti non accetta per questo un programma AHS. |
| QPU | Porte o controlli agiscono sul dispositivo fisico, con i suoi limiti e le sue imperfezioni. |

Prima di un invio remoto verificare anche regione, permessi, destinazione
dei risultati e costi. La chiamata di invio restituisce un riferimento al
*quantum task*, non un istogramma. L'identificatore e lo stato servono a
seguire l'esecuzione; `task.result()` recupera il risultato. Distinguere
lo stato dell'intero task dallo stato del singolo shot AHS (sezione 3.2).

## 5. Fonti ufficiali

- AWS: [primo circuito](https://docs.aws.amazon.com/braket/latest/developerguide/braket-get-started-run-circuit.html), [compilazione](https://docs.aws.amazon.com/braket/latest/developerguide/braket-constructing-circuit.html) e [simulatori](https://docs.aws.amazon.com/braket/latest/developerguide/braket-submit-tasks-simulators.html).
- AWS: [introduzione ad AHS](https://docs.aws.amazon.com/braket/latest/developerguide/braket-analog-hamiltonian-simulation.html) e [primo programma AHS](https://docs.aws.amazon.com/braket/latest/developerguide/braket-get-started-hello-ahs.html).
- Braket SDK: [risultato del task AHS](https://amazon-braket-sdk-python.readthedocs.io/en/stable/_apidoc/braket.tasks.analog_hamiltonian_simulation_quantum_task_result.html).