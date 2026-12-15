# IBM Quantum: dai qubit ai circuiti e all'ottimizzazione con QAOA

## 1. Il percorso: modello, circuito, risultato

### 1.1. Qubit, circuiti e shot

Un qubit ha due stati di base, $\lvert 0\rangle$ e $\lvert 1\rangle$. Un
circuito applica porte (*gate*) per preparare e trasformare lo stato di
uno o più qubit. Per esempio, un gate Hadamard applicato a $\lvert 0\rangle$
prepara la sovrapposizione $(\lvert 0\rangle+\lvert 1\rangle)/\sqrt{2}$.
Misurando questo stato nella base computazionale si ottiene un solo bit,
con uguale probabilità di leggere $0$ o $1$. Ogni ripetizione del circuito
con misura è uno *shot*; le frequenze di molti shot stimano le probabilità.

Una QPU (*Quantum Processing Unit*) IBM esegue il circuito sul dispositivo
fisico. **Qiskit** descrive e compila il circuito; **Qiskit Runtime** offre
le primitive per eseguirlo sulla QPU e ottenere i risultati. La realizzazione
fisica dei qubit è descritta nell'approfondimento finale sui transmon.

### 1.2. L'ottimizzazione come esempio didattico

La QPU non riceve direttamente un grafo o un problema di ottimizzazione:
riceve un circuito compilato. Per seguire il percorso dal modello alle
misure, useremo un **MWIS** (*Maximum Weight Independent Set*): scegliere
un insieme di nodi di peso massimo senza selezionare entrambi gli estremi
di uno stesso arco. È un esempio di applicazione, non un requisito per
usare IBM Quantum.

```text
Problema classico -> QUBO -> Ising -> Hamiltoniana di costo
     -> circuito QAOA -> ottimizzazione classica dei parametri
     -> campionamento finale -> decodifica e validazione classica
```

Lungo il percorso cambiano gli oggetti: una configurazione binaria ha un
**costo**; un circuito parametrizzato prepara una **distribuzione** di
configurazioni; ogni esecuzione misurata (*shot*) dà un **campione**.
La guida usa lo stesso esempio a due nodi per collegare questi tre livelli.

## 2. Dal problema classico all'Hamiltoniana di costo

### 2.1. Da QP a QUBO

Un *Quadratic Program* (QP) ha un obiettivo al più quadratico e può avere
vincoli. Nella modellazione possono comparire variabili continue $x$, intere
o binarie $\delta$. Una **QUBO** (*Quadratic Unconstrained Binary
Optimization*) è il caso con sole variabili binarie, nessun vincolo esplicito
e un obiettivo da minimizzare:

$$
E(\boldsymbol{\delta}) = c + \sum_i a_i\delta_i
  + \sum_{i<j} b_{ij}\delta_i\delta_j,
\qquad \delta_i \in \{0,1\}.
$$

Ogni coppia compare una sola volta; i termini diagonali possono essere
assorbiti in quelli lineari perché $\delta_i^2 = \delta_i$. Un obiettivo di
massimizzazione si può negare. Eventuali vincoli si possono assorbire nel
costo tramite penalità quando la formulazione lo permette (sezione 5).
Questo non rende automaticamente qualunque QP una QUBO equivalente:
eventuali variabili non binarie richiedono una codifica, e discretizzare una
variabile continua introduce in generale un'approssimazione.

### 2.2. La QUBO del MWIS

Sia $w_i > 0$ il peso del nodo $i$, $\delta_i = 1$ se il nodo è scelto e
$\mathcal{A}$ l'insieme degli archi del grafo. L'obiettivo da minimizzare è:

$$
E(\boldsymbol{\delta}) = -\sum_i w_i\delta_i
  + \lambda \sum_{(i,j)\in\mathcal{A}} \delta_i\delta_j.
$$

Il primo termine premia il peso selezionato, il secondo addebita $\lambda$
per ogni arco violato. $\lambda > \max_i w_i$ è una condizione sufficiente:
se due estremi adiacenti sono selezionati, rimuoverne uno fa perdere il
suo peso ma elimina almeno una penalità più grande. Quindi ogni minimo
è un insieme indipendente e, tra gli insiemi indipendenti, minimizzare
il costo equivale a massimizzare il peso.

### 2.3. Da QUBO a Ising, e da Ising a Pauli Z

Nel modello di Ising si usano spin $z_i\in\{-1,+1\}$. Scegliamo la
convenzione $z_i=2\delta_i-1$, cioè $\delta_i=(1+z_i)/2$. Sostituendo
questa espressione nella QUBO si ottiene:

$$
E_{\mathrm{Ising}}(\mathbf{z}) = c_{\mathrm{I}} + \sum_i h_i z_i
  + \sum_{i<j} J_{ij}z_i z_j.
$$

Qui $h_i$ sono i campi locali, $J_{ij}$ gli accoppiamenti e $c_{\mathrm{I}}$
il termine costante (*offset*). Se il bit del qubit $i$ deve coincidere con
$\delta_i$, l'autovalore di Pauli $Z_i$ è l'opposto dello spin appena
definito: Pauli $Z$ ha infatti autovalore $+1$ su $\lvert 0\rangle$ e $-1$
su $\lvert 1\rangle$. Si può anche scegliere la convenzione opposta per
lo spin, facendolo coincidere con l'autovalore di $Z_i$; in quel caso
cambiano segno i coefficienti lineari, non quelli quadratici.

| Bit $\delta_i$ | Stato | Spin $z_i$ | Autovalore di $Z_i$ |
| --- | --- | --- | --- |
| $0$ | $\lvert 0\rangle$ | $-1$ | $+1$ |
| $1$ | $\lvert 1\rangle$ | $+1$ | $-1$ |

Per ottenere l'operatore a partire da Ising si sostituisce $z_i$ con
$-Z_i$; il prodotto di due spin diventa quindi $Z_i Z_j$. Partendo
direttamente dalla QUBO si ottiene lo stesso risultato sostituendo ogni
$\delta_i$ con il proiettore $(I-Z_i)/2$ sullo stato $\lvert 1\rangle$
del qubit $i$:

$$
\begin{aligned}
H_C &= c_{\mathrm{I}} I - \sum_i h_i Z_i + \sum_{i<j} J_{ij} Z_i Z_j, \\
H_C\lvert\boldsymbol{\delta}\rangle
  &= E(\boldsymbol{\delta})\lvert\boldsymbol{\delta}\rangle.
\end{aligned}
$$

$I$ è l'identità. $Z_i Z_j$ agisce come $Z$ su entrambi i qubit, moltiplicando
i loro autovalori ($+1$ per bit uguali, $-1$ per bit diversi). L'Hamiltoniana
$H_C$ è **diagonale** nella base computazionale: ogni bitstring è un
autostato con autovalore uguale al suo costo classico. Lo stato fondamentale
ha il costo minimo; se ci sono più ottimi, le rispettive bitstring hanno
tutte la stessa energia minima. L'offset non cambia quali bitstring sono
ottime né le probabilità del circuito QAOA: genera solo una fase globale.
Va però incluso nel valore riportato se si vuole confrontarlo con la QUBO.

### 2.4. Esempio: due nodi adiacenti

Siano $A$ e $B$ due nodi adiacenti, con pesi $3$ e $2$ e penalità $\lambda=4$.
Indichiamo le selezioni nell'ordine $(A,B)$:

$$
\begin{aligned}
E(\boldsymbol{\delta}) &= -3\delta_A - 2\delta_B + 4\delta_A\delta_B, \\
E_{\mathrm{Ising}}(\mathbf{z}) &= -\tfrac{3}{2} - \tfrac{1}{2}z_A + z_A z_B, \\
H_C &= -\tfrac{3}{2}I + \tfrac{1}{2}Z_A + Z_A Z_B.
\end{aligned}
$$

| Selezione $(\delta_A,\delta_B)$ | Spin $(z_A,z_B)$ | Costo / autovalore | Ammissibile (per MIS)? |
| --- | --- | ---: | --- |
| $(0,0)$ | $(-1,-1)$ | $0$ | Sì |
| $(1,0)$ | $(+1,-1)$ | $-3$ | Sì, è l'ottimo |
| $(0,1)$ | $(-1,+1)$ | $-2$ | Sì |
| $(1,1)$ | $(+1,+1)$ | $-1$ | No |

Per esempio, selezionando solo $A$, $Z_A$ ha autovalore $-1$ e $Z_A Z_B$
ha autovalore $-1$, quindi il costo è $-\tfrac{3}{2}-\tfrac{1}{2}-1=-3$.
La tupla segue l'ordine dei nodi, non quello della stringa stampata da
Qiskit (sezione 7).

## 3. Che cosa si misura: Sampler ed Estimator

### 3.1. Singolo esito e valore atteso

Un osservabile è un operatore hermitiano. Nella decomposizione spettrale
$O = \sum_k \lambda_k P_k$, $P_k$ è il proiettore sul sottospazio con
autovalore $\lambda_k$. Per uno stato normalizzato $\lvert\psi\rangle$,
una misura ideale di $O$ restituisce uno di quegli autovalori:

$$
\begin{aligned}
p_k = \Pr(m=\lambda_k) &= \langle\psi\rvert P_k\lvert\psi\rangle, \\
\langle O\rangle_\psi &= \langle\psi\rvert O\lvert\psi\rangle
  = \sum_k p_k\lambda_k.
\end{aligned}
$$

Il **valore atteso** è una media, non necessariamente uno degli esiti.
Per esempio, misurando $Z$ su $\lvert +\rangle$ (la sovrapposizione
della sezione 1.1) si leggono i bit $0$ e $1$ con uguale probabilità,
associati rispettivamente agli autovalori $+1$ e $-1$. La media ideale
è $0$ e nessun singolo shot ha autovalore $0$.

### 3.2. Gate, osservabili e cambi di base

Un **gate** è unitario ($U^\dagger U=I$) e trasforma lo stato. Un
**osservabile** è hermitiano ($O^\dagger=O$) e specifica quale quantità
misurare: i suoi autovalori sono reali. Pauli $X$, $Y$, $Z$ e il gate
Hadamard soddisfano entrambe le proprietà, ma il ruolo dipende dal contesto.
In QAOA, $H_C$ è l'osservabile di costo; **non è il gate di costo**.
L'esponenziale $\mathrm{e}^{-\mathrm{i}\gamma H_C}$ è invece unitario e usa $H_C$
come generatore nella preparazione dello stato (sezione 4).

In Qiskit un osservabile può essere rappresentato come somma di stringhe
di Pauli, per esempio con [`SparsePauliOp`](https://quantum.cloud.ibm.com/docs/en/api/qiskit/qiskit.quantum_info.SparsePauliOp).
Per linearità si stimano le medie dei termini e poi si combinano i coefficienti:

$$
\begin{aligned}
O &= 0{,}3\,ZI + 0{,}5\,IZ - 1{,}2\,ZZ, \\
\langle O\rangle &= 0{,}3\,\langle ZI\rangle + 0{,}5\,\langle IZ\rangle
  - 1{,}2\,\langle ZZ\rangle.
\end{aligned}
$$

Nelle etichette di Pauli di Qiskit il carattere più a destra si riferisce
al qubit di indice $0$. Se si associa $A$ al qubit $0$ e $B$ al qubit $1$,
`IZ` indica $Z_A$ e `ZI` indica $Z_B$.

Per stimare un termine Pauli da bit misurati, si cambia base sui qubit
interessati **dopo** aver preparato lo stato: per $Z$ non serve alcuna
rotazione; per $X$ si applica Hadamard; per $Y$ si applica prima $S^\dagger$
e poi Hadamard. Ogni bit misurato dà un segno ($0$ dà $+1$, $1$ dà $-1$);
il prodotto dei segni sui qubit su cui il termine non è l'identità dà
l'esito. Termini compatibili, come $Z_i$ e $Z_i Z_j$ nella QUBO, si possono
stimare dagli stessi shot. Questo procedimento non equivale in generale
a misurare direttamente l'intero $O$ in un solo shot.

### 3.3. Le due primitive in Qiskit

| Primitiva | Input concettuale | Output | Domanda |
| --- | --- | --- | --- |
| `SamplerV2` | Circuito con misure; valori dei parametri, se necessario | Bitstring per registro; da queste si ricavano i conteggi | Quali configurazioni sono state osservate? |
| `EstimatorV2` | Circuito di preparazione senza misure finali, osservabile ed eventuali valori dei parametri | Stima del valore atteso | Qual è il valore medio dell'osservabile? |

Per uno stato $\lvert\psi\rangle = \sum_{\boldsymbol{\delta}}
c_{\boldsymbol{\delta}}\lvert\boldsymbol{\delta}\rangle$, misurare nella
base computazionale dà $P(\boldsymbol{\delta}) =
\lvert c_{\boldsymbol{\delta}}\rvert^2$. Se il costo è diagonale, si può
stimare il suo valore atteso con Estimator oppure dai conteggi del
Sampler. Indichiamo con $N_{\boldsymbol{\delta}}$ il conteggio della
configurazione e con $N$ il numero totale di shot:

$$
\begin{aligned}
\langle H_C\rangle &= \sum_{\boldsymbol{\delta}}
  P(\boldsymbol{\delta}) E(\boldsymbol{\delta}), \\
\widehat{E} &= \sum_{\boldsymbol{\delta}}
  \frac{N_{\boldsymbol{\delta}}}{N} E(\boldsymbol{\delta}).
\end{aligned}
$$

Il secondo calcolo usa tutti i campioni, anche quelli non ammissibili: il
loro costo include la penalità. La stima cambia da un insieme di shot
all'altro; sulla QPU si aggiungono gli effetti del rumore. Una media scalare
non basta a ricostruire l'istogramma né a identificare la soluzione migliore.
Il [tutorial IBM su QAOA](https://quantum.cloud.ibm.com/docs/en/tutorials/quantum-approximate-optimization-algorithm)
illustra il flusso con Estimator durante l'ottimizzazione e Sampler alla fine.
Per un costo diagonale si può usare Sampler anche durante l'ottimizzazione,
calcolando la media a ogni valutazione dei parametri.

## 4. Come QAOA costruisce e ottimizza il circuito

### 4.1. Ansatz, stato iniziale e parametri

QAOA (*Quantum Approximate Optimization Algorithm*) è un metodo variazionale
ibrido: il circuito quantistico prepara uno stato, mentre un ottimizzatore
classico sceglie i parametri. Nella codifica qui descritta $n$ è il numero
di variabili binarie e quindi di qubit logici; $p$ è il numero scelto di
livelli costo–mixer. L'**ansatz** è la famiglia di stati ottenuta variando
i $2p$ angoli reali, un $\gamma_j$ e un $\beta_j$ per livello. Nella
versione standard si applica Hadamard a ogni qubit inizialmente a
$\lvert 0\rangle$ per preparare:

$$
\lvert\psi_0\rangle = \lvert +\rangle^{\otimes n}
  = \frac{1}{\sqrt{2^n}}\sum_{\boldsymbol{\delta}}\lvert\boldsymbol{\delta}\rangle.
$$

Poi si alternano l'unitaria di costo, generata da $H_C$, e quella di mixer,
generata da $H_M=\sum_i X_i$:

$$
\begin{aligned}
U_C(\gamma_j) &= \mathrm{e}^{-\mathrm{i}\gamma_j H_C}, \\
U_M(\beta_j) &= \mathrm{e}^{-\mathrm{i}\beta_j H_M}, \\
\lvert\psi(\boldsymbol{\beta},\boldsymbol{\gamma})\rangle
  &= U_M(\beta_p)U_C(\gamma_p)\cdots
     U_M(\beta_1)U_C(\gamma_1)\lvert\psi_0\rangle.
\end{aligned}
$$

Gli operatori agiscono da destra verso sinistra. Nell'esempio a due nodi,
per $p=2$ si prepara $\lvert +\rangle^{\otimes 2}$ e si eseguono in ordine
$U_C(\gamma_1)$, $U_M(\beta_1)$, $U_C(\gamma_2)$ e $U_M(\beta_2)$.
Aumentare $p$ rende l'ansatz più espressivo, ma in genere aumenta porte
e profondità.

### 4.2. Strato di costo e mixer: dalle fasi alle probabilità

L'esponenziale di un'Hamiltoniana ha la forma matematica di un'evoluzione
unitaria; qui $\gamma_j$ e $\beta_j$ sono parametri variazionali, non durate
degli impulsi sul dispositivo. Dato che $H_C$ è diagonale, lo strato di
costo moltiplica la componente $\lvert\boldsymbol{\delta}\rangle$ per
$\mathrm{e}^{-\mathrm{i}\gamma_j E(\boldsymbol{\delta})}$.
Questa fase dipende dal costo ma ha modulo uno. Se si misura subito dopo
lo strato di costo nella base computazionale, le probabilità sono quindi
le stesse di prima: dipendono solo dal quadrato del modulo delle ampiezze.

Il mixer standard applica a ogni qubit una rotazione $R_X(2\beta_j)$,
cioè una rotazione di angolo $2\beta_j$ attorno all'asse $X$ della sfera
di Bloch. Il fattore $2$ viene dalla definizione della porta: nell'esponente
compare metà dell'angolo di rotazione. Infatti:

$$
R_X(\theta) = \mathrm{e}^{-\mathrm{i}\theta X/2},
\qquad R_X(2\beta_j) = \mathrm{e}^{-\mathrm{i}\beta_j X}.
$$

I termini $X_i$ di $H_M$ agiscono su qubit distinti e commutano, quindi
$U_M(\beta_j)$ è il prodotto di queste rotazioni. Su un singolo qubit,
per esempio:

$$
R_X(2\beta_j)\lvert 0\rangle
  = \cos(\beta_j)\lvert 0\rangle
    - \mathrm{i}\sin(\beta_j)\lvert 1\rangle.
$$

Con $\beta_j=\pi/4$, prima della rotazione si legge sempre $0$; dopo, si
leggono $0$ e $1$ con uguale probabilità. Il mixer può quindi cambiare le
probabilità, ma non le cambia necessariamente per ogni stato e angolo.

Nell'esempio della sezione 2.4, lo strato di costo assegna fasi dipendenti
dai costi $-3$ e $-1$ alle ampiezze di $(1,0)$ e $(1,1)$, senza alterarne
le probabilità. Durante il mixer, la rotazione sul qubit di $B$ mescola
queste due ampiezze: entrambe contribuiscono alla nuova ampiezza di $(1,0)$.
A seconda delle loro fasi relative, i contributi possono rinforzarsi o
cancellarsi in parte. Gli angoli non selezionano direttamente una bitstring
o un livello di energia: attraverso questa interferenza possono modificare
la distribuzione osservabile.

La sovrapposizione iniziale coinvolge tutte le configurazioni, ma non è
un'enumerazione classica in parallelo: uno shot rivela una sola bitstring.

### 4.3. Loop ibrido e campionamento finale

1. Si inizializzano gli angoli e si esegue il circuito con quei valori.
2. Si stima il costo medio:

   $$
   F(\boldsymbol{\beta},\boldsymbol{\gamma}) =
     \langle\psi(\boldsymbol{\beta},\boldsymbol{\gamma})\rvert
     H_C\lvert\psi(\boldsymbol{\beta},\boldsymbol{\gamma})\rangle.
   $$

3. L'ottimizzatore classico usa il costo medio, non quello della bitstring
   più frequente, per proporre nuovi angoli fino al criterio di arresto o
   al limite di valutazioni.
4. Si esegue un campionamento separato con gli angoli che hanno dato il
   costo medio più basso tra quelli valutati. Si valutano classicamente le
   bitstring ottenute: il loro costo medio QUBO, pesato per frequenza, può
   differire dalla stima precedente e non viene usato per aggiornare gli angoli.

L'obiettivo è favorire le configurazioni a basso costo. Un costo medio
più basso non garantisce però che l'ottimo sia la bitstring più probabile
o che venga osservato con il budget di shot disponibile.

## 5. Vincoli: penalità o mixer dedicato

### 5.1. Penalità nell'Hamiltoniana di costo

Con il mixer standard si esplora anche la parte non ammissibile dello
spazio. Una penalità ben dimensionata esclude le violazioni dai minimi
del costo, non dai possibili esiti del circuito. Per vincoli generali:

- **Uguaglianza.** Per $M\boldsymbol{\delta}=\mathbf{b}$ si può aggiungere
  $\lambda\lVert M\boldsymbol{\delta}-\mathbf{b}\rVert_2^2$. Per esempio,
  per scegliere esattamente un nodo fra $A$ e $B$ si aggiunge
  $\lambda(\delta_A+\delta_B-1)^2$.
- **Disuguaglianza.** Per $\sum_i\omega_i\delta_i\leq\mu$ si può introdurre
  uno *slack* $s\geq 0$ e penalizzare il quadrato del residuo di
  $\sum_i\omega_i\delta_i+s=\mu$. Una soluzione ammissibile può avere
  penalità nulla se lo slack residuo è rappresentabile. Con dati interi
  occorre codificare in bit un intervallo sufficiente di valori interi di
  $s$; una soluzione che supera $\mu$ richiederebbe invece uno slack negativo.

Non tutte le disuguaglianze richiedono slack. Il vincolo di arco
$\delta_i+\delta_j\leq 1$ ha già la penalità quadratica diretta
$\lambda\delta_i\delta_j$: il prodotto vale $1$ esattamente quando
entrambi gli estremi sono selezionati.

### 5.2. Mixer che preserva l'ammissibilità

L'alternativa è partire da uno stato ammissibile e usare un mixer che
preservi il sottospazio delle soluzioni valide. Per il MWIS, ad esempio,
si può partire dall'insieme vuoto e consentire il flip di un nodo solo
se tutti i suoi vicini sono deselezionati. Occorre anche che le mosse
permettano di raggiungere le soluzioni ammissibili d'interesse. La
garanzia di restare nel sottospazio vale per il circuito ideale, non per
le letture di una QPU rumorosa. Si veda [Hadfield et al.](https://doi.org/10.3390/a12020034).

### 5.3. Compromesso sul dispositivo

Il mixer standard è semplice, ma una penalità quadratica può introdurre
molte interazioni a due qubit e lo slack può richiedere qubit aggiuntivi.
Un mixer dedicato può evitare entrambe le cose, al prezzo di una
preparazione iniziale o di porte controllate più costose. Nessuna delle
due strategie è sempre più corta: per una QPU rumorosa conviene confrontare
numero di qubit, porte a due qubit e profondità **dopo** la compilazione.

## 6. Dal circuito logico ad Aer e alla QPU IBM

### 6.1. Transpilation, connettività e gate nativi

Il circuito logico esprime interazioni fra variabili; quelle coppie non
sono necessariamente collegate sul dispositivo. Nella *transpilation*, il
**layout** assegna i qubit logici a quelli fisici, il **routing** rende
eseguibili le interazioni non direttamente supportate (ad esempio inserendo
SWAP), e la traduzione riscrive il circuito nei **gate nativi**. Il `Target`
di Qiskit descrive quali istruzioni sono supportate e su quali qubit. La
profondità del circuito compilato non si deduce dal solo $p$.
Riferimento: [fasi della transpilation in Qiskit](https://quantum.cloud.ibm.com/docs/en/qiskit/transpiler-stages).

### 6.2. Simulazione locale ed esecuzione fisica

- **Qiskit Aer** esegue una simulazione su risorse classiche. Un vettore
  di stato generale ha $2^n$ ampiezze, e tempo e memoria limitano la
  simulazione. [Aer](https://qiskit.github.io/qiskit-aer/stubs/qiskit_aer.AerSimulator.html)
  offre più metodi e può includere modelli di rumore, che riproducono
  soltanto gli effetti modellati.
- **QPU IBM** realizza il circuito compilato su qubit fisici. Oltre alla
  variabilità da shot finiti si osservano gli effetti di errori di
  controllo, decoerenza ed errori di lettura. Una simulazione ideale è
  utile per verificare la logica del circuito, non per convalidarne le
  prestazioni sul dispositivo.

### 6.3. Flusso di esecuzione su IBM Quantum

1. Si sceglie un dispositivo IBM accessibile tramite Qiskit Runtime.
2. Si transpila il circuito per il `Target` del dispositivo. Per Sampler
   il circuito include le misure; per Estimator si compila il circuito di
   preparazione e si applica il layout all'osservabile, ad esempio con
   `observable.apply_layout(isa_circuit.layout)`.
3. Si inviano alla primitiva il circuito compilato, i valori dei parametri
   ed eventualmente il numero di shot (Sampler) o la precisione richiesta
   (Estimator). Il risultato del *job* fornisce i campioni o le medie da
   elaborare classicamente.

Nell'esempio MWIS, Estimator può guidare l'ottimizzazione degli angoli;
Sampler con gli angoli scelti fornisce le configurazioni candidate.

## 7. Leggere i risultati del MWIS

### 7.1. Dalle bitstring alle variabili del problema

Qiskit visualizza i bit di un registro classico con l'indice più alto a
sinistra. Supponiamo di associare $A$ a $q_0$ e $B$ a $q_1$ e di misurare
$q_0$ in $c_0$ e $q_1$ in $c_1$ nello stesso registro. La stringa `01`
indica allora $c_1=0$ e $c_0=1$: la selezione $(\delta_A,\delta_B)$
è $(1,0)$. La stringa descrive i bit **classici**, non l'ordine dei
qubit fisici: per decodificarla conta la mappa delle misure del circuito.
Riferimento: [ordine dei bit in Qiskit](https://quantum.cloud.ibm.com/docs/en/qiskit/bit-ordering).

### 7.2. Esempio: frequenza, costo medio e migliore candidato

Per l'esempio a due nodi, supponiamo di ottenere i seguenti conteggi
illustrativi in 1.000 shot:

| Stringa Qiskit | Selezione $(\delta_A,\delta_B)$ | Conteggio | Costo |
| --- | --- | ---: | ---: |
| `00` | $(0,0)$ | 100 | $0$ |
| `01` | $(1,0)$ | 380 | $-3$ |
| `10` | $(0,1)$ | 450 | $-2$ |
| `11` | $(1,1)$ | 70 | $-1$ |

- **Campione più frequente:** `10` (45%), che seleziona $B$.
- **Costo medio stimato:** comprende anche il costo della violazione.

  $$
  \widehat{E} = \frac{100\cdot 0 + 380\cdot(-3) + 450\cdot(-2) + 70\cdot(-1)}{1000}
  = -2{,}11.
  $$

- **Quota ammissibile:** 93%. `11` viola l'arco e non è un insieme
  indipendente, ma contribuisce comunque alla media della QUBO.
- **Miglior candidato ammissibile osservato:** `01`, che seleziona $A$
  e ha peso $3$, pur essendo meno frequente di `10`.

In generale si verifica l'ammissibilità sul grafo e si calcola il peso
dei nodi scelti. Il miglior candidato osservato non è un certificato di
ottimalità: in questo piccolo esempio l'ottimo è noto solo perché la
tabella della sezione 2.4 enumera tutte le configurazioni.

## 8. Approfondimento finale: che cos'è un transmon

### 8.1. Dal circuito superconduttivo al qubit

Un transmon è un circuito elettrico superconduttivo in cui una capacità
è posta in parallelo a una giunzione Josephson. I suoi livelli di energia
sono discreti. La giunzione rende il circuito **debolmente anarmonico**:
la frequenza della transizione tra il primo e il secondo livello non è
identica a quella tra il secondo e il terzo. Per rappresentare il qubit
si usano i **due livelli più bassi**, denominati $\lvert 0\rangle$ e
$\lvert 1\rangle$. La differenza tra le frequenze permette di pilotare
soprattutto la transizione desiderata,
ma non elimina il rischio di popolare livelli superiori (*leakage*).
La capacità di shunt riduce la sensibilità alle fluttuazioni di carica.
Riferimento: [Koch et al., progetto del transmon](https://doi.org/10.1103/PhysRevA.76.042319).

### 8.2. Come si realizzano le porte e come si legge un bit

Le porte del circuito sono astrazioni: il sistema di controllo della QPU
realizza i gate nativi con operazioni calibrate, ad esempio impulsi a
microonde per alcune rotazioni, e sfrutta gli accoppiamenti fisici per
le operazioni a due qubit. Per leggere un transmon si usa un risonatore
accoppiato al qubit: la risposta del risonatore a un segnale a microonde
dipende dallo stato del qubit. L'elettronica misura il segnale e lo
classifica come $0$ o $1$, con una certa probabilità d'errore.

### 8.3. Perché l'energia del transmon non è il costo QUBO

L'**Hamiltoniana fisica** descrive le energie del transmon e ne governa
l'evoluzione. L'**Hamiltoniana di costo** $H_C$ è invece un operatore scelto
per codificare il problema: le sue energie sono valori dell'obiettivo,
non livelli energetici del dispositivo. Raffreddare il processore serve
a far funzionare l'hardware, non a trovare il minimo del grafo. QAOA usa
porte compilate per riprodurre le fasi definite da $H_C$, poi misura bit
dai quali il software ricava il costo e le selezioni candidate.