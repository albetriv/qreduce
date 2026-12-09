# D-Wave: dal modello di Ising alle letture dell'annealer

## 1. Che cosa si programma

Su un dispositivo a porte si specifica un circuito. Su una QPU (*Quantum
Processing Unit*) di annealing D-Wave si specificano invece i coefficienti
di un modello di Ising e i parametri dell'annealing. Ogni ripetizione
restituisce una configurazione di spin; non garantisce di trovare il minimo.

```text
Problema logico → QUBO/BQM → Ising → minor embedding
                → letture fisiche → decodifica → selezioni logiche
```

## 2. Dal MWIS al modello di Ising

### 2.1. La QUBO e la penalità di conflitto

Nel MWIS (*Maximum Weight Independent Set*) si cercano nodi di peso totale
massimo senza scegliere entrambi gli estremi di uno stesso arco. Siano
$w_i>0$ il peso del nodo $i$, $\delta_i\in\{0,1\}$ il suo bit di selezione,
$\boldsymbol{\delta}$ l'insieme ordinato dei bit, $\mathcal A$ l'insieme degli
archi non orientati contati una volta sola e $\lambda$ la penalità per arco
violato. Il peso selezionato $W$ e il costo logico $E$ sono:

$$
W(\boldsymbol{\delta})=\sum_i w_i\delta_i,
\qquad
E(\boldsymbol{\delta})=-W(\boldsymbol{\delta})
  +\lambda\sum_{(i,j)\in\mathcal A}\delta_i\delta_j.
$$

Questo è un problema QUBO (*Quadratic Unconstrained Binary Optimization*):
i vincoli non sono espliciti, ma entrano nel costo. Basta scegliere
$\lambda>\max_i w_i$: togliere un nodo in conflitto perde il suo peso,
ma elimina almeno una penalità più grande. Nei campioni non ottimi i
conflitti restano possibili. Ocean, il kit di sviluppo D-Wave, rappresenta
il costo con un BQM (*Binary Quadratic Model*), che ammette sia bit sia spin.

### 2.2. Conversione ed esempio del triangolo

Passiamo a spin $z_i\in\{-1,+1\}$ con $z_i=2\delta_i-1$, cioè
$\delta_i=(1+z_i)/2$. Siano $\mathbf z$ il vettore di spin, $c_{\mathrm I}$
l'offset, $h_i$ i campi locali e $J_{ij}$ gli accoppiamenti del modello Ising.
La sostituzione nel costo dà:

$$
E_{\mathrm I}(\mathbf z)=c_{\mathrm I}+\sum_i h_i z_i
  +\sum_{i<j}J_{ij}z_i z_j.
$$

Su un triangolo con nodi $A,B,C$, pesi rispettivamente $3,2,1$ e
$\lambda=4$, risulta $c_{\mathrm I}=0$ e:

$$
E_{\mathrm I}(\mathbf z)=\tfrac12 z_A+z_B+\tfrac32 z_C
  +z_Az_B+z_Bz_C+z_Cz_A.
$$

Nell'ordine $A,B,C$, i costi per `000`, `001`, `010`, `011`, `100`, `101`,
`110`, `111` sono rispettivamente $0,-1,-2,1,-3,0,-1,6$. L'ottimo unico è
`100`, ossia il solo nodo $A$. Per verificarlo in locale con il pacchetto
Python `dimod`:

```python
from dimod import BinaryQuadraticModel, ExactSolver

bqm = BinaryQuadraticModel.from_ising(
    {"A": 0.5, "B": 1, "C": 1.5},
    {("A", "B"): 1, ("B", "C"): 1, ("C", "A"): 1},
)
print(ExactSolver().sample(bqm).first)  # A=+1, B=C=-1, energia -3
```

## 3. Dal grafo logico alla topologia hardware

### 3.1. Il minor embedding

Il grafo operativo della QPU indica dove esistono accoppiatori utilizzabili.
Se manca la connettività logica, il *minor embedding* assegna ogni spin a un
insieme connesso e disgiunto di qubit fisici (una *catena*) e ogni interazione
logica ad almeno un accoppiatore fra le catene corrispondenti.

```mermaid
flowchart LR
    subgraph logico [Triangolo logico]
        direction TB
        LA((A)) --- LB((B))
        LA --- LC((C))
        LB --- LC
    end

    subgraph fisico [Quadrato fisico senza diagonali]
        direction TB
        PA1((A1)) --- PB((B))
        PA2((A2)) --- PC((C))
        PB --- PC
        PA1 ---|Catena di A| PA2
    end

    linkStyle 6 stroke-width:4px

    %% Vincolo di layout tra i riquadri, non un arco tra i nodi.
    logico ~~~ fisico
```

Le tre linee sottili del triangolo sono archi dello stesso tipo. Nel
quadrato, le linee sottili $A_1$–$B$, $B$–$C$ e $C$–$A_2$ realizzano,
rispettivamente, gli archi logici $A$–$B$, $B$–$C$ e $C$–$A$. La linea
spessa $A_1$–$A_2$ è invece l'accoppiamento di catena fra i due qubit che
rappresentano lo stesso spin logico $A$.

Il quadrato è una topologia didattica, non una QPU completa. Nessun gruppo di
tre vertici del quadrato forma un triangolo.

#### Pegasus, Zephyr e i profili di embedding di QReduce

**Pegasus** e **Zephyr** sono le famiglie di topologie delle QPU D-Wave
Advantage e Advantage2, rispettivamente. Come nel quadrato didattico, i
nodi rappresentano qubit e gli archi indicano quali coppie possono essere
accoppiate. QReduce usa grafi ideali di queste famiglie come destinazioni
per il minor embedding locale:

| Profilo di embedding | Grafo di destinazione | Nodi del grafo ideale | Connettività nominale |
| --- | --- | ---: | --- |
| `none` (predefinito) | Nessun embedding: si campiona il BQM logico | — | Nessun vincolo di topologia hardware |
| `pegasus_p16` | Pegasus P16 (parametro di taglia 16), famiglia Advantage | 5.640 | Fino a 15 vicini per nodo |
| `zephyr_z12` | Zephyr Z12 (parametro di taglia 12), famiglia Advantage2 | 4.800 | Fino a 20 vicini per nodo |

Il profilo **sceglie il grafo di destinazione**, non una mappa già pronta:
la ricerca dell'embedding assegna gli spin logici ai nodi del grafo per
l'istanza da risolvere. Il numero di nodi è un **limite superiore** al
numero di spin logici, non una capacità garantita: ogni spin occupa almeno
un nodo e le catene di spin diversi non possono condividerne. Nel disegno,
il triangolo ha tre spin logici ma occupa quattro nodi del quadrato, perché
$A$ ne usa due; su tre nodi già collegati a triangolo ne basterebbe uno per
spin. Zephyr Z12 ha meno nodi di Pegasus P16, ma la maggiore connettività
può permettere di rappresentare alcune istanze con catene più corte.
Contano sia le interazioni del grafo logico sia l'embedding trovato.

In QReduce si seleziona il profilo con `--mis-embedding-profile`.
`pegasus_p16` e `zephyr_z12` richiedono la riduzione attiva e il backend
`dwave_simulated_annealing`: il campionamento del BQM embedded resta
classico e locale. Il profilo **non seleziona una QPU remota**.

**Grafo ideale e grafo operativo.** Il grafo ideale è come la pianta di
un edificio: mostra tutte le stanze (qubit) e le porte che le collegano
(accoppiatori). Il grafo operativo indica quali stanze e porte sono
effettivamente utilizzabili sulla QPU scelta. Una porta chiusa può rendere
inutilizzabile un percorso senza cambiare la pianta dell'edificio.

I profili ideali permettono di confrontare, sullo stesso problema, quanti
nodi occupa ciascun embedding e quanto sono lunghe le catene, senza usare
una QPU. Una mappa riuscita in locale non garantisce però che le stesse
risorse siano disponibili sulla macchina reale. Se la QPU è già scelta,
non occorre cambiare topologia né passare dal profilo ideale: si può
verificare la mappa esistente o calcolarne una direttamente sul grafo
operativo (sezione 4).

### 3.2. Penalità, forza di catena e riscalamento

Siano $\tilde z_{A_1},\tilde z_{A_2},\tilde z_B,\tilde z_C\in\{-1,+1\}$
gli spin fisici, raccolti in $\tilde{\mathbf z}$, e $\kappa>0$ la forza di
catena. Ripartiamo il campo di $A$ a
metà e scegliamo l'offset in modo che la catena integra costi zero:

$$
\begin{aligned}
E_{\mathrm{fis}}(\tilde{\mathbf z})={}&\tfrac14(\tilde z_{A_1}+\tilde z_{A_2})
  +\tilde z_B+\tfrac32\tilde z_C \\
  &+\tilde z_{A_1}\tilde z_B+\tilde z_B\tilde z_C+\tilde z_C\tilde z_{A_2}
  +\kappa(1-\tilde z_{A_1}\tilde z_{A_2}).
\end{aligned}
$$

- **Penalità di conflitto** $\lambda$: addebita un costo per ogni arco
  violato. Entra nella QUBO, prima dell'embedding.
- **Forza di catena** $\kappa$: l'accoppiamento ferromagnetico $-\kappa$
  favorisce l'accordo fra copie dello *stesso* spin. Con l'offset scelto,
  la rottura costa $2\kappa$; l'offset non si programma come accoppiatore.

#### Riscalamento dei coefficienti (`auto_scale`)

Dopo l'embedding, la QPU deve rappresentare sia i coefficienti del problema
sia gli accoppiamenti di catena. Con `auto_scale=True` (impostazione
predefinita della QPU), il solver divide **tutti** i campi e gli accoppiamenti
per lo stesso fattore positivo. Non taglia singolarmente i valori fuori
intervallo: sceglie il divisore per sfruttare la scala disponibile rispettando
gli intervalli dei coefficienti e i limiti sulle somme degli accoppiamenti
per qubit o per gruppo, a seconda del solver. Se il problema occupa solo una
parte dell'intervallo, il riscalamento può anche amplificarlo.

**Esempio sul quadrato.** Supponiamo, solo per fare i conti, che $-1$ sia
l'accoppiamento più negativo ammesso e che il limite della catena determini
il divisore. Gli accoppiamenti del triangolo valgono tutti $+1$ prima del
riscalamento, perciò:

| Forza di catena $\kappa$ | Divisore comune | Accoppiamento di catena programmato | Accoppiamento del problema programmato |
| ---: | ---: | ---: | ---: |
| $3$ | $3$ | $-1$ | $+1/3$ |
| $6$ | $6$ | $-1$ | $+1/6$ |

A parità di modello prima e dopo il riscalamento, tutte le differenze di
costo si dividono per lo stesso fattore: **l'ordinamento ideale e il minimo
non cambiano**. Confrontando invece le due righe, abbiamo cambiato $\kappa$:
la catena pesa di più *rispetto al problema*, anche se il suo accoppiamento
programmato resta $-1$. Per esempio, le soluzioni a catene integre `100` e
`010` della sezione 5 differiscono di un'unità prima del riscalamento; nel
modello programmato la differenza passa da $1/3$ a $1/6$. Sul dispositivo
analogico, distacchi minori possono essere più sensibili a rumore ed errori
di controllo (sezione 6.4). Il riscalamento dei coefficienti non modifica
direttamente la temperatura né la durata dell'annealing.

Qui la connettività è prefissata. In una codifica geometrica a un atomo per
nodo, invece, le posizioni fissano l'intensità delle interazioni fra coppie:
non si creano catene di copie della variabile.

## 4. Come si esegue il modello

| Percorso | Programma e risultato |
| --- | --- |
| QPU di annealing | `DWaveSampler` usa il grafo operativo della QPU. `EmbeddingComposite` può incorporare il BQM logico, inviare le letture richieste e decodificare gli spin restituiti. |
| Solver ibrido Leap | `LeapHybridSampler` riceve un BQM logico. Il servizio combina algoritmi classici e risorse quantistiche; i candidati restituiti non sono le letture fisiche di una singola chiamata alla QPU. |
| Simulated annealing classico | `dwave.samplers.SimulatedAnnealingSampler` aggiorna spin o bit secondo una temperatura algoritmica. In QReduce i profili della sezione 3.1 permettono di campionare un BQM embedded su un grafo ideale invece del BQM logico: non simulano la dinamica quantistica della QPU. |

`ExactSolver` (sezione 2.2) enumera tutte le configurazioni: è un riferimento
locale per problemi piccoli, non un annealer. Per la QPU controllare il
grafo operativo, gli intervalli dei coefficienti e il numero di letture
consentito; i solver accessibili dipendono anche dall'account e dalla regione.

## 5. Che cosa si legge e come si decodifica

Per il quadrato scegliamo $\kappa=3$ e quattro esiti illustrativi, non
misurati. I segni abbreviati $+$ e $-$ indicano spin $+1$ e $-1$. L'energia
fisica è il costo del BQM embedded **prima del riscalamento**, non una
misura in joule. Decodifichiamo le catene integre per accordo e, solo per
questa tabella, in caso di parità usiamo il valore di $\tilde z_{A_1}$.

| Spin fisici $(A_1,A_2,B,C)$ | Occorrenze | $E_{\mathrm{fis}}$ | Catene rotte | Bit logici $ABC$ | $E$ logica | Ammissibile? | Peso $W$ |
| --- | ---: | ---: | --- | --- | ---: | --- | ---: |
| $(+,+,-,-)$ | 2 | $-3$ | Nessuna | `100` | $-3$ | Sì | $3$ |
| $(+,-,-,-)$ | 1 | $4.5$ | $A$ | `100` | $-3$ | Sì | $3$ |
| $(+,+,+,-)$ | 1 | $-1$ | Nessuna | `110` | $-1$ | No | $5$ |
| $(-,-,+,-)$ | 4 | $-2$ | Nessuna | `010` | $-2$ | Sì | $2$ |

Due esiti fisici diversi decodificano nello stesso `100`, per tre occorrenze
logiche. La lettura più frequente, `010`, non è l'ottimo; `110` ha catene
integre ma non è una soluzione valida. Il criterio di spareggio conta:
scegliendo $\tilde z_{A_2}$, la seconda riga diventerebbe `000`.

Il `SampleSet` dell'`EmbeddingComposite` è già decodificato: `energy` si
riferisce al BQM logico e `num_occurrences` conta le occorrenze della riga.
Con `chain_break_fraction=True`, `chain_break_fraction` indica la frazione
di catene discordanti *prima* della decodifica (qui $1/3$ nella seconda
riga). Per analizzare le singole letture e i costi fisici occorrono i
campioni embedded, non basta invertire la decodifica. Per scegliere una
soluzione MWIS, verificare gli archi e poi confrontare i pesi dei candidati
ammissibili.

## 6. Approfondimento: equazione di Schrödinger e quantum annealing

### 6.1. Dal costo di Ising all'Hamiltoniana

Un **qubit di flusso** è l'implementazione fisica del qubit astratto: un
circuito ad anello superconduttore i cui due stati di lettura corrispondono
a una corrente persistente in verso orario o antiorario. Il *flusso* nel nome
è il flusso magnetico attraverso l'anello, non la corrente stessa. Non si
tratta di distinguere una corrente accesa da una spenta.

Indichiamo i due stati con $\lvert z=-1\rangle$ e $\lvert z=+1\rangle$:
sono gli autostati di $\hat\sigma_z$ con i rispettivi autovalori. Una
sovrapposizione è una combinazione lineare dei due stati, non una corrente
classica intermedia. La lettura in questa base restituisce uno solo dei
due valori: lo spin fisico $\tilde z_i$ della sezione 3. Per una catena
integra, lo spin logico $z_i$ è quello condiviso dalle copie e il bit di
selezione è $\delta_i=(1+z_i)/2$, ossia $z_i=2\delta_i-1$.

Nella convenzione D-Wave, l'Hamiltoniana dell'annealing standard è:

$$
\hat H(s)=-\frac{A(s)}{2}\sum_i\hat\sigma_x^{(i)}
  +\frac{B(s)}{2}\underbrace{\left(
    \sum_i\tilde h_i\hat\sigma_z^{(i)}
    +\sum_{i<j}\tilde J_{ij}\hat\sigma_z^{(i)}\hat\sigma_z^{(j)}
  \right)}_{\hat H_{\mathrm P}}.
$$

Le $\hat\sigma_x^{(i)}$ e $\hat\sigma_z^{(i)}$ sono operatori di Pauli sul
qubit fisico $i$, ma fanno due cose diverse nella base di lettura:

- **Termine di problema.** $\hat\sigma_z$ non scambia i due stati: li
  moltiplica per il proprio autovalore. Per esempio, un campo positivo
  $\tilde h_i$ abbassa il costo dello stato $-1$ rispetto a $+1$. Sulla
  catena $A_1$–$A_2$ del quadrato, l'accoppiamento $-\kappa$ prima del
  riscalamento contribuisce $-\kappa$ se gli spin concordano e $+\kappa$
  se discordano. Questo produce la differenza di costo $2\kappa$ della
  sezione 3.2.
- **Termine trasverso.** $\hat\sigma_x$ scambia i due stati di base. Per
  esempio, $\hat\sigma_x^{(A_2)}$ collega $(+,+,-,-)$ a $(+,-,-,-)$,
  le prime due configurazioni della sezione 5. «Collega» significa che
  l'Hamiltoniana può trasferire ampiezza tra queste configurazioni durante
  l'evoluzione, non che il qubit cambi verso in modo deterministico.

Il termine $\hat H_{\mathrm P}$ è dunque diagonale nella base di lettura:
per ogni configurazione il suo autovalore è il costo di Ising calcolato con
i coefficienti nominali programmati $\tilde h_i,\tilde J_{ij}$, dopo embedding
ed eventuale riscalamento. L'offset costante del BQM è omesso: non cambia né
il minimo né le probabilità di misura. $B(s)/2$ converte quel costo senza
unità nel contributo fisico del problema all'energia; $A(s)/2$ determina
l'intensità del termine trasverso. Nessuna delle due scale coincide con i
costi BQM della sezione 5.

### 6.2. L'equazione di Schrödinger descrive l'evoluzione

Nel modello ideale di sistema isolato, lo stato quantistico
$\lvert\psi(t)\rangle$ evolve secondo l'equazione di Schrödinger dipendente
dal tempo:

$$
i\hbar\frac{\mathrm d}{\mathrm dt}\lvert\psi(t)\rangle
  =\hat H(s(t))\lvert\psi(t)\rangle.
$$

Qui $\hbar$ è la costante di Planck ridotta, $t$ è il tempo fisico e
$s(t)$ è l'avanzamento normalizzato dell'annealing; per una rampa lineare
$s(t)=t/t_f$, con $t_f$ durata totale. L'Hamiltoniana definisce le energie
istantanee, mentre l'equazione di Schrödinger determina come cambia lo
stato nel tempo a partire dallo stato iniziale. Non impone che lo stato
coincida con quello di minima energia a ogni istante.

Nella base di lettura, lo stato è descritto da un'**ampiezza complessa per
ogni configurazione**. L'equazione di Schrödinger aggiorna queste ampiezze,
non una singola stringa di spin: il termine diagonale ne cambia le fasi e
il termine trasverso può trasferire ampiezza tra configurazioni. Nel modello
ideale, la probabilità di leggere una configurazione è il quadrato del
modulo della sua ampiezza al momento della lettura.

**Esempio con un solo qubit.** Isoliamo l'effetto del termine trasverso
ponendo il campo locale a zero e tenendo $A>0$ costante. Se prepariamo il
qubit nello stato $\lvert z=-1\rangle$ e lo lasciamo evolvere secondo
$\hat H=-A\hat\sigma_x/2$, la probabilità di leggere $+1$ dopo un tempo $t$
è $\sin^2(At/(2\hbar))$. Vale zero all'inizio e vale $1/2$ per
$t=\pi\hbar/(2A)$. Se togliamo il termine trasverso e lasciamo solo un
campo lungo $\hat\sigma_z$, lo stesso stato iniziale resta invece leggibile
come $-1$ con certezza, anche se il campo favorisce $+1$. In un sistema
isolato, abbassare l'energia di uno stato non basta a farlo occupare.
Questo è un esperimento mentale a parametri fissi, non lo schedule D-Wave:
nell'annealing reale i pesi dei due termini variano nel tempo.

### 6.3. Che cosa significano «annealing» e «adiabatica»

- **Annealing quantistico**: protocollo che modifica nel tempo
  l'Hamiltoniana per cercare configurazioni a bassa energia. Nella variante
  diretta di D-Wave si parte con il termine trasverso dominante
  ($A(0)\gg B(0)$), il cui stato fondamentale è facile da preparare. Lo
  *schedule* riduce il peso del termine trasverso e aumenta quello del
  problema, che domina alla fine ($A(1)\ll B(1)$). Si misurano quindi gli
  spin fisici nella base di lettura e si decodificano le catene come nella
  sezione 5. A differenza del simulated annealing della sezione 4, qui non
  si abbassa una temperatura algoritmica: si variano i termini
  dell'Hamiltoniana.
- **Evoluzione adiabatica (in senso quantistico)**: evoluzione che segue un
  autostato istantaneo, a meno di una fase, nel limite di variazione lenta.
  Per il caso di interesse, se il sistema isolato parte nello stato
  fondamentale, l'Hamiltoniana varia in modo regolare e un divario di
  energia (*gap*) positivo separa il fondamentale dal resto dello spettro
  lungo il percorso, una variazione sufficientemente lenta mantiene lo
  stato vicino al fondamentale istantaneo. Quanto debba essere lenta
  dipende sia dal gap sia da come varia l'Hamiltoniana.

In breve, **annealing indica il protocollo; adiabatico descrive come lo
stato segue l'Hamiltoniana**. La QPU reale non è isolata e ogni esecuzione
ha durata finita: possono verificarsi transizioni non adiabatiche e scambi
di energia con l'ambiente. Perciò ogni lettura restituisce un campione,
non una garanzia di aver trovato il minimo.

### 6.4. Perché la QPU può non trovare l'ottimo

Ci sono due domande distinte: **il sistema raggiunge lo stato a energia
minima?** E **il modello realizzato dal dispositivo ha lo stesso minimo
del modello che volevamo risolvere?**

**Limiti della dinamica.**

- **Gap minimo e durata finita.** Il gap misura la distanza in energia
  fra il fondamentale e il primo eccitato istantanei. Se diventa piccolo
  durante la rampa, attraversare quella regione troppo rapidamente può
  lasciare il sistema in uno stato eccitato anche in assenza di rumore.
  Questo gap lungo la rampa non è la differenza fra i due migliori costi
  classici della sezione 5.
- **Temperatura finita.** La QPU scambia energia con l'ambiente: può
  essere eccitata, ma può anche rilassarsi verso energie più basse. Una
  rampa più lunga non garantisce quindi un miglioramento.
- **Freeze-out.** Verso la fine, le transizioni fra alcune configurazioni
  possono diventare troppo lente rispetto al tempo rimasto. Le probabilità
  di lettura cambiano allora poco, anche se l'Hamiltoniana continua a
  variare. Il momento in cui questo accade dipende dal problema e dallo
  schedule: non c'è un istante universale di congelamento.

**Limiti della rappresentazione hardware.**

- **Precisione analogica.** I campi e gli accoppiamenti realizzati possono
  scostarsi da quelli nominali. Se due configurazioni hanno costi molto
  vicini, gli errori di controllo possono persino invertirne l'ordine.
- **Connettività e catene.** Una catena troppo debole può dare letture
  discordanti; una molto forte può dominare il riscalamento e comprimere
  le differenze di costo del problema, come nella sezione 3.2. L'esito
  decodificato dipende anche da come si trattano le catene rotte.

Nell'esempio della sezione 5, `010` è il campione più frequente ma `100`
ha peso maggiore; `110` ha catene integre ma viola un vincolo. Per il
MWIS conviene quindi verificare l'ammissibilità dei campioni decodificati
e confrontarne il peso, non scegliere il più frequente. Su istanze piccole
si può verificare l'ottimo con `ExactSolver`; ripetere le letture della QPU
produce più candidati, ma non certifica l'ottimalità.

## 7. Fonti

- D-Wave: [annealing quantistico](https://docs.dwavequantum.com/en/latest/quantum_research/quantum_annealing_intro.html) e [minor embedding](https://docs.dwavequantum.com/en/latest/quantum_research/embedding_intro.html).
- D-Wave: [topologie Pegasus e Zephyr e grafo operativo](https://docs.dwavequantum.com/en/latest/quantum_research/topologies.html).
- QReduce: opzioni dei profili di embedding nei riferimenti CLI per [Portfolio MV](experiments/portfolio-mv.md), [Portfolio SR](experiments/portfolio-sr.md) e [Facility Location](experiments/facility-location.md).
- D-Wave: [implementazione e controlli dell'annealing](https://docs.dwavequantum.com/en/latest/quantum_research/annealing.html), per i qubit di flusso, l'Hamiltoniana, lo schedule e il freeze-out della sezione 6; [errori di controllo](https://docs.dwavequantum.com/en/latest/quantum_research/errors.html), per la precisione analogica.
- S. Jansen, M.-B. Ruskai e R. Seiler (2007), [*Bounds for the adiabatic approximation with applications to quantum computation*](https://arxiv.org/abs/quant-ph/0603175), per l'equazione di Schrödinger dipendente dal tempo e le condizioni del teorema adiabatico.
- D-Wave: [forza di catena e riscalamento](https://docs.dwavequantum.com/en/latest/quantum_research/embedding_guidance.html) e [parametro QPU `auto_scale`](https://docs.dwavequantum.com/en/latest/quantum_research/solver_parameters.html#auto-scale).
- Ocean: [dimod](https://docs.dwavequantum.com/en/latest/ocean/api_ref_dimod/index.html), [sampler QPU e ibridi](https://docs.dwavequantum.com/en/latest/ocean/api_ref_system/samplers.html), [composite](https://docs.dwavequantum.com/en/latest/ocean/api_ref_system/composites.html) e [sampler classici](https://docs.dwavequantum.com/en/latest/ocean/api_ref_samplers/index.html).