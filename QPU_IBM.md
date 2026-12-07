# IBM Quantum — Transmon, circuiti e QAOA

## 1. Dal transmon al circuito

Un transmon è un circuito superconduttivo con una giunzione Josephson e una
capacità. La non linearità separa la transizione tra i due livelli più bassi
da quelle verso livelli superiori: i primi due livelli codificano il qubit.
Gli impulsi di controllo realizzano operazioni su uno o più qubit. Chi scrive
un circuito a porte specifica queste operazioni come una successione di
gate; una misura nella base computazionale restituisce un bit per qubit misurato.
Una QPU (*Quantum Processing Unit*, unità di elaborazione quantistica) esegue
il circuito sul dispositivo fisico.

## 2. Dal grafo all'Hamiltoniana di costo

Nel MWIS (*Maximum Weight Independent Set*, insieme indipendente di peso
massimo), ogni nodo ha un peso positivo `w_i`; ogni arco vieta di scegliere
entrambi i suoi estremi. Il bit `δ_i` vale 1 se il nodo è scelto. Si può
minimizzare una QUBO (*Quadratic Unconstrained Binary Optimization*,
ottimizzazione quadratica binaria senza vincoli espliciti):

```text
E(δ) = -Σ_i w_i δ_i + λ Σ_(i,j)∈E δ_i δ_j
```

Qui `E(δ)` è l'energia, cioè il valore del costo, mentre la somma sulle coppie
usa gli archi del grafo. Con `λ > max_i w_i`, togliere un estremo di un arco
violato abbassa il costo; quindi ogni minimo è valido e massimizza il peso.

L'Hamiltoniana di costo `H_C` è l'operatore diagonale che assegna energia
`E(δ)` allo stato computazionale `|δ⟩`. Nella forma Ising, gli spin classici
seguono `z_i = 2δ_i - 1`, ossia `δ_i = (1 + z_i) / 2`. Il Pauli `Z` ha invece
autovalore `1 - 2δ_i = -z_i` su quello stato: per passare dalla QUBO agli
operatori si sostituisce ogni `δ_i` con `(I - Z_i) / 2`, dove `I` è l'identità.
Un offset costante cambia il valore riportato del costo, non le probabilità.

### Come lavora QAOA

QAOA (*Quantum Approximate Optimization Algorithm*, algoritmo quantistico di
ottimizzazione approssimata) è un metodo variazionale quantistico-classico.
Nella versione standard si parte da una sovrapposizione uniforme e si
alternano, per `p` livelli, due operazioni parametrizzate:

1. **Strato di costo.** Applica a ogni configurazione una fase che dipende
   dalla sua energia e dall'angolo `γ`. Da solo non cambia le probabilità.
2. **Strato di mixer.** Con l'angolo `β` applica rotazioni attorno all'asse X
   dei singoli qubit. Le componenti possono così interferire e cambiare le
   probabilità delle configurazioni.

Un ottimizzatore classico propone nuovi angoli a partire dal costo medio
stimato del circuito. Si può quindi campionare con gli angoli scelti per
ottenere candidati. Più livelli danno più libertà al circuito, ma in genere
comportano più porte e più esposizione al rumore. Il metodo non certifica
che un campione sia ottimo.

## 3. Dal circuito logico al dispositivo

Un termine di costo tra due nodi può richiedere un'operazione a due qubit. Il
**layout** assegna i qubit del circuito ai qubit fisici; il **routing** rende
eseguibili le interazioni non direttamente connesse, per esempio inserendo
scambi di stato. La traduzione scompone il circuito nei **gate nativi** del
dispositivo. Questi sono passaggi della *transpilation* (compilazione da un
circuito a un altro); in Qiskit il `Target` descrive quali operazioni sono
supportate e su quali qubit. La profondità fisica non si deduce dal solo `p`.

## 4. Aer e QPU

- **Qiskit Aer** calcola l'evoluzione di un modello su risorse classiche.
  Un vettore di stato generale ha `2^n` ampiezze per `n` qubit; tempo e memoria
  limitano la simulazione. Aer offre anche metodi specializzati e modelli di
  rumore. Un modello rumoroso riproduce solo gli effetti che include.
- **QPU IBM** realizza il circuito compilato su transmon. Le letture risentono
  di errori di controllo, decoerenza ed errori di misura; un circuito che funziona
  idealmente in Aer non è, per questo solo fatto, validato sul dispositivo.

## 5. Che cosa dice il risultato

Un valore atteso è una media delle energie ponderata dalle probabilità delle
configurazioni. Si può stimare direttamente come valore di un osservabile o,
per un costo diagonale, valutando l'energia delle configurazioni campionate.
Una stima scalare non permette di ricostruire la distribuzione. Un istogramma
riporta invece le **occorrenze**, cioè quante volte si è letta ciascuna
stringa di bit in un numero finito di ripetizioni (*shot*).

Per leggere i candidati MWIS, ricondurre i bit all'ordine dei nodi, scartare
come non valide le selezioni che contengono entrambi gli estremi di un arco
e sommare i pesi dei nodi scelti nelle selezioni valide. Frequenza elevata,
costo medio basso e miglior peso osservato sono tre informazioni diverse.

## 6. Fonti ufficiali

- IBM Research: [il transmon superconduttivo](https://research.ibm.com/publications/the-merged-element-transmon).
- IBM Quantum: [QAOA](https://quantum.cloud.ibm.com/docs/en/tutorials/quantum-approximate-optimization-algorithm) e [fasi della transpilation](https://quantum.cloud.ibm.com/docs/en/qiskit/transpiler-stages).
- Qiskit Aer: [metodi di simulazione e modelli di rumore](https://qiskit.github.io/qiskit-aer/stubs/qiskit_aer.AerSimulator.html).