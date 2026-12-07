# AWS / Amazon Braket — Accesso a dispositivi e simulatori

## 1. Un servizio, non un'architettura fisica

Amazon Braket è un servizio di Amazon Web Services (AWS) per lavorare con
simulatori classici e QPU (*Quantum Processing Unit*, unità di elaborazione
quantistica) di diversi produttori. Non esiste un «qubit Braket»: il significato
del programma dipende dal dispositivo. Alcuni esempi illustrano la differenza:

| Famiglia hardware | Esempio | Cosa si programma |
| --- | --- | --- |
| Ioni intrappolati, confinati da campi elettrici e controllati con laser | IonQ | Circuiti a porte |
| Circuiti superconduttivi | Rigetti | Circuiti a porte, con operazioni e connettività proprie del dispositivo |
| Atomi neutri disposti in trappole ottiche | QuEra Aquila | Simulazione analogica di Hamiltoniane: geometria e controlli continui |

## 2. Il modello si sceglie prima del dispositivo

In un circuito digitale si specificano porte e misure. Per esempio, un MWIS
(*Maximum Weight Independent Set*, insieme indipendente di peso massimo)
cerca i nodi di maggior peso totale senza selezionare entrambi gli estremi
di alcun arco. Si associa un bit `δ_i` a ogni nodo e si costruisce un costo
quadratico che premia i nodi selezionati e penalizza le coppie in conflitto.
Con QAOA (*Quantum Approximate Optimization Algorithm*, algoritmo quantistico
di ottimizzazione approssimata), il costo determina le fasi di uno strato
del circuito; altri strati modificano la distribuzione dei bit misurati.
Un ottimizzatore classico regola i parametri del circuito.

Nel paradigma AHS (*Analog Hamiltonian Simulation*, simulazione analogica di
Hamiltoniane), il programma descrive invece un registro fisico e campi di
controllo nel tempo. Un problema su grafo può essere rappresentato ponendo
vicini atomi che non si vogliono eccitare insieme, quando la geometria lo
permette. Non è lo stesso circuito QAOA eseguito da un altro fornitore: il
problema logico può essere lo stesso, la dinamica programmata no.

## 3. Compilazione specifica del dispositivo

Su due dispositivi a porte lo stesso circuito logico può essere tradotto in
sequenze diverse. Occorre rispettare la connettività, l'insieme dei gate nativi
e le operazioni consentite su ciascun qubit o coppia. La compilazione può
ridisporre i qubit e scomporre porte; quando il dispositivo consente di
preservare una sequenza nativa (*verbatim*), questi vincoli restano validi.
In AHS si controllano invece, per esempio, le distanze consentite nel registro
e l'intervallo e la risoluzione dei controlli. Un'interfaccia comune non rende
intercambiabili questi programmi.

## 4. Simulatore locale, simulatore remoto e QPU

| Percorso | Dove avviene il calcolo | Cosa rappresenta |
| --- | --- | --- |
| Simulatore locale del kit di sviluppo (SDK, *Software Development Kit*) | Nell'ambiente che esegue il programma | Il modello scelto: per esempio un circuito ideale, un circuito con rumore modellato o un programma AHS, a seconda del simulatore. È limitato dalle risorse classiche locali. |
| Simulatore remoto, per esempio SV1 | Su risorse classiche gestite da AWS | SV1 calcola un vettore di stato per circuiti ideali. La memoria di un vettore generale cresce esponenzialmente con i qubit; l'esecuzione remota non elimina questo limite né riproduce il rumore di una QPU. |
| QPU | Sul dispositivo fisico | Porte o evoluzione analogica effettive, con le imperfezioni di preparazione, controllo e lettura del dispositivo. |

## 5. Come confrontare le letture

Nel caso digitale, una ripetizione del programma (*shot*) restituisce una
stringa di bit; le sue **occorrenze** contano quante volte è stata osservata.
In un risultato analogico ad atomi neutri può esserci anche informazione su
quali siti fossero occupati prima dell'evoluzione: un sito vuoto non equivale
a un atomo preparato che si misura non eccitato. Prima di confrontare le
frequenze, allineare l'ordine delle variabili e la semantica delle misure.
Per il MWIS verificare separatamente i conflitti e il peso totale. La concordanza
con un simulatore ideale, su un piccolo esempio, non dimostra equivalenza
tra architetture o vantaggio quantistico.

## 6. Fonti ufficiali

- AWS: [famiglie di QPU](https://docs.aws.amazon.com/braket/latest/developerguide/braket-submit-tasks.html) e [compilazione dei circuiti](https://docs.aws.amazon.com/braket/latest/developerguide/braket-constructing-circuit.html).
- AWS: [simulatori locali e gestiti](https://docs.aws.amazon.com/braket/latest/developerguide/braket-submit-tasks-simulators.html).
- AWS: [simulazione analogica di Hamiltoniane](https://docs.aws.amazon.com/braket/latest/developerguide/braket-analog-hamiltonian-simulation.html).