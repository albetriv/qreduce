# D-Wave — Annealing quantistico e minor embedding

## 1. Dal qubit di flusso all'annealing

In una QPU (*Quantum Processing Unit*, unità di elaborazione quantistica) di
annealing D-Wave, i due stati di lettura di un qubit di flusso corrispondono
a correnti persistenti in versi opposti in un anello superconduttivo. I campi
locali favoriscono un verso; gli accoppiatori controllano quali configurazioni
di due qubit hanno energia minore.

Non si programma una sequenza di porte. All'inizio dell'**annealing quantistico**
domina un termine trasverso che mescola le configurazioni di spin. Durante
l'evoluzione questo termine si indebolisce e cresce il peso dell'Hamiltoniana
di problema (l'operatore che assegna l'energia ai diversi stati). Alla fine si
misurano gli spin. Una lettura può avere energia bassa senza essere un minimo:
la dinamica reale risente, tra l'altro, della durata finita e della temperatura.

## 2. BQM, QUBO e Ising

Un BQM (*Binary Quadratic Model*, modello quadratico binario) contiene termini
su singole variabili e su coppie. Nel MWIS (*Maximum Weight Independent Set*,
insieme indipendente di peso massimo), ogni nodo ha peso positivo `w_i`. Si
vuole massimizzare la somma dei pesi scelti senza selezionare entrambi gli
estremi di un arco. Con `δ_i = 1` per i nodi scelti, si può minimizzare una
QUBO (*Quadratic Unconstrained Binary Optimization*, ottimizzazione quadratica
binaria senza vincoli espliciti):

```text
Energia = - somma sui nodi di w_i * δ_i
          + λ * somma sugli archi (i,j) di δ_i * δ_j
```

Un valore di `λ` maggiore di ogni peso rende sconveniente selezionare due
nodi in conflitto. L'energia è il costo del modello, non il peso totale.
Sostituendo `δ_i = (1 + z_i) / 2`, ossia `z_i = 2δ_i - 1`, si ottiene un
modello **Ising** equivalente, con spin `z_i` in `{-1,+1}`, campi locali
che moltiplicano `z_i`, accoppiamenti che moltiplicano `z_i z_j` e un offset
costante. Ocean rappresenta entrambe le forme come BQM.

## 3. Dal grafo logico alla topologia hardware

Topologie come Pegasus e Zephyr descrivono quali coppie di qubit possono
essere direttamente accoppiate. Il grafo operativo di una macchina può
avere meno qubit e accoppiatori di quello ideale. Il **minor embedding**
associa a ogni variabile logica un qubit o un insieme connesso di qubit
(una **catena**); per ogni interazione logica occorre almeno un accoppiatore
tra i due insiemi, che non condividono qubit.

Un triangolo logico A–B–C non entra in tre vertici di un quadrato senza
diagonali. Si può usare il lato A1–A2 per rappresentare A. Gli altri lati
A1–B, B–C e C–A2 rappresentano i tre conflitti logici. Il quadrato serve solo
a illustrare il principio, non rappresenta una topologia D-Wave completa.

```text
Triangolo logico         Quadrato fisico
       A                 A1 === A2  (catena di A)
      / \                |       |
     B---C               B ----- C
```

La **forza di catena** (*chain strength*) è l'intensità dell'accoppiamento
che favorisce l'accordo fra copie della stessa variabile. Non è la penalità
fra due variabili logiche distinte. Una catena troppo debole può dare letture
discordanti; una troppo forte può comprimere la scala delle interazioni
logiche se i coefficienti vanno riscalati per rientrare nei limiti del dispositivo.

Il [mapping geometrico Pasqal](QPU_PASQAL.md) dell'esempio a un atomo per nodo
non replica la variabile. In D-Wave si scelgono qubit e accoppiatori da una
rete già definita; in Pasqal le distanze fra atomi determinano l'intensità
delle interazioni, anche tra coppie che non sono archi logici.

## 4. QPU, solver ibrido e simulated annealing

| Percorso | Che cosa esegue |
| --- | --- |
| QPU di annealing | Evoluzione quantistica su qubit e accoppiatori fisici; restituisce letture di spin. |
| Solver ibrido Leap | Combina ricerca classica e risorse quantistiche; restituisce risultati del servizio, non un istogramma grezzo di una singola QPU. |
| Simulated annealing classico | Aggiorna configurazioni di variabili con transizioni probabilistiche e una temperatura algoritmica. Può usare il BQM logico o quello embedded. |

Campionare il BQM embedded su una topologia ideale può mostrare effetti
delle catene nel modello classico. Non simula il termine quantistico, il
rumore o la dinamica fisica della QPU e non verifica il suo grafo operativo.

## 5. Dalle letture fisiche alle selezioni logiche

L'**unembedding** ricostruisce un valore logico per catena. Una catena è rotta
se i suoi qubit non concordano. Il voto di maggioranza è un possibile criterio
di decodifica, ma non garantisce il rispetto del grafo logico. Per esempio,
su un solo arco A–B, in codifica binaria, A letto come `1,1,0` e B come `0`
produce una selezione valida nonostante la rottura. A letto come `1,1,1` e
B come `1` viola l'arco pur avendo catene integre.

Le **occorrenze** contano quante letture producono la stessa configurazione
fisica o, dopo la decodifica, lo stesso candidato logico. Distinguere il costo
del BQM fisico, che include le catene, dall'energia logica ricalcolata. Per un
MWIS contano ammissibilità e somma dei pesi dei nodi scelti, non il fatto che
una selezione sia la più frequente o provenga da catene tutte integre.

## 6. Fonti ufficiali

- D-Wave: [annealing quantistico](https://docs.dwavequantum.com/en/latest/quantum_research/quantum_annealing_intro.html), [topologie](https://docs.dwavequantum.com/en/latest/quantum_research/topologies.html) e [minor embedding](https://docs.dwavequantum.com/en/latest/quantum_research/embedding_intro.html).
- D-Wave/Ocean: [campionatori classici](https://docs.dwavequantum.com/en/latest/ocean/api_ref_samplers/index.html) e [solver ibridi Leap](https://docs.dwavequantum.com/en/latest/industrial_optimization/index.html).