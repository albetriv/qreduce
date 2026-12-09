# Pasqal: dal registro di atomi alla dinamica analogica

## Glossario

### Atomi e interazioni

- **Atomo neutro, trappola ottica e registro (`Register`):** l'atomo è
  privo di carica netta; una trappola ottica lo confina in un sito. Il
  registro specifica quali atomi si usano, in che ordine e a quali coordinate.
- **Stato di Rydberg:** stato elettronico altamente eccitato, indicato qui
  con $\lvert r\rangle$. Nella base fondamentale–Rydberg, il bit `0`
  rappresenta lo stato fondamentale $\lvert g\rangle$ e il bit `1` quello
  di Rydberg.
- **Interazione di van der Waals e blocco di Rydberg:** nel modello della
  sezione 2, eccitare due atomi costa un'energia aggiuntiva $U_{ij}$ che
  decresce con la sesta potenza della distanza. A breve distanza il costo
  può portare la seconda eccitazione fuori risonanza e sopprimerla. Il blocco
  non è un divieto assoluto: anche le coppie che non sono archi del grafo
  interagiscono.

### Controlli degli impulsi

- **Transizione fondamentale–Rydberg:** passaggio tra lo stato fondamentale
  $\lvert g\rangle$ e lo stato eccitato $\lvert r\rangle$. Il laser può
  indurre il passaggio in entrambe le direzioni. *Pilotare la transizione*
  significa usare il laser per controllare la probabilità di trovare
  l'atomo nell'uno o nell'altro stato.
- **Frequenza di transizione:** frequenza che corrisponde alla differenza
  di energia tra i due stati. Per un atomo isolato, è la frequenza a cui
  accordare il laser per essere in risonanza. Non è la frequenza di Rabi.
- **Tuning (regolazione):** termine generico per la scelta o la variazione
  di un controllo, per esempio per accordare la frequenza del laser alla
  transizione. Non è un parametro distinto di `Pulse`.
- **Risonanza e detuning (disaccordo in frequenza) $\Delta$:** per un atomo
  isolato si è in risonanza quando la frequenza angolare effettiva del laser
  coincide con quella della transizione. Il detuning è la prima meno la
  seconda: è nullo in risonanza e, con il segno usato qui, se positivo
  abbassa il costo energetico dello stato di Rydberg.
- **Detuning globale e detuning locale (per sito):** il primo è un
  contributo uguale per tutti gli atomi; il secondo può variare da sito a
  sito. Il detuning effettivo di ciascun atomo è la somma del contributo
  globale e dell'eventuale correzione locale (sezione 5).
- **DMM (*Detuning Map Modulator*):** su un dispositivo compatibile,
  aggiunge una correzione di detuning senza pilotare la transizione. La
  *mappa di detuning* assegna a ciascun sito un fattore che moltiplica la
  forma d'onda del DMM; questi fattori non sono i pesi del MWIS.
- **Ampiezza di Rabi / frequenza di Rabi $\Omega$:** misura quanto
  fortemente il laser accoppia i due stati. Per un atomo isolato in
  risonanza, se l'ampiezza è costante, determina la frequenza angolare
  delle oscillazioni di popolazione. Non è la frequenza del laser né il
  suo scarto dalla risonanza.
- **Fase $\phi$, forma d'onda e rampa:** la fase fissa la fase relativa
  del termine che accoppia i due stati; una forma d'onda è il profilo
  temporale di un controllo. Una rampa lineare (`RampWaveform`) lo fa
  variare a velocità costante fra due valori.

In Pulser, Rabi e detuning si esprimono in rad/µs, la fase in radianti,
le durate degli impulsi in ns e le coordinate in µm.

### Modello ed esecuzione

- **Hamiltoniana:** operatore che descrive i controlli e le interazioni e
  governa l'evoluzione quantistica. Quando la Rabi finale è nulla, alle
  configurazioni di bit si può assegnare il costo della sezione 2.2.
- **MIS e MWIS:** nel *Maximum Independent Set* (MIS) si sceglie il
  maggior numero di nodi senza prendere entrambi gli estremi di alcun
  arco; nel *Maximum Weight Independent Set* (MWIS) si massimizza la
  somma dei pesi invece del numero di nodi.
- **Backend e QPU (*Quantum Processing Unit*):** il backend è il componente
  che esegue la sequenza, su un simulatore o emulatore classico oppure su
  una QPU fisica.
- **Shot e bitstring:** uno shot è una ripetizione della sequenza con
  misura; la bitstring è la stringa di bit osservata, nell'ordine del
  registro. La frequenza di un esito non è né il suo peso né la sua energia.

## 1. Che cosa si programma con Pulser

In un programma analogico non si prescrive una lista di porte: si dispongono
gli atomi e si specificano i controlli che cambiano nel tempo. Pulser è il
kit di sviluppo per costruire la sequenza; il backend determina dove e come
viene eseguita.

| Oggetto | Che cosa descrive |
| --- | --- |
| Registro (`Register`) | Identificatori, ordine e coordinate dei siti; su hardware può essere necessario partire da un layout di trappole. |
| Dispositivo | Geometrie, canali e limiti ammessi: per esempio distanza minima, risoluzione temporale, ampiezza e detuning massimi. |
| Canale | Quale transizione si controlla e con quale indirizzamento. Un canale Rydberg globale pilota tutti gli atomi del registro. |
| Impulso (`Pulse`) | Forma nel tempo dell'ampiezza e del detuning, fase e durata. |
| Sequenza (`Sequence`) | Associa registro e dispositivo, dichiara i canali, ordina gli impulsi e specifica la base di misura. |

## 2. Dai controlli all'energia finale

### 2.1. Hamiltoniana dipendente dal tempo

L'atomo $i$ ha stati $\lvert g\rangle_i$ (fondamentale) e $\lvert r\rangle_i$
(Rydberg); $n_i=\lvert r\rangle_i\langle r\rvert_i$ proietta sul secondo.
Al tempo $t$, l'ampiezza di Rabi $\Omega(t)$ regola l'accoppiamento fra
gli stati, la fase $\phi(t)$ ne determina la fase relativa e il detuning
$\Delta_i(t)$ misura lo scarto dalla risonanza: se positivo, abbassa
l'energia dello stato eccitato. Con il solo canale globale, $\Delta_i(t)$
è uguale per tutti i siti. Siano $r_{ij}$ la distanza tra $i$ e $j$,
$C_6>0$ il coefficiente d'interazione repulsiva, $\hbar$ la costante di
Planck ridotta e $U_{ij}=C_6/r_{ij}^6$ l'energia di doppia eccitazione.
Nel modello ideale, l'Hamiltoniana $H(t)$ è:

$$
\begin{aligned}
\frac{H(t)}{\hbar}={}&\sum_i\frac{\Omega(t)}{2}
  \left(e^{-\mathrm i\phi(t)}\lvert g\rangle_i\langle r\rvert_i
        +e^{\mathrm i\phi(t)}\lvert r\rangle_i\langle g\rvert_i\right)\\
  &-\sum_i\Delta_i(t)n_i+\sum_{i<j}\frac{U_{ij}}{\hbar}n_i n_j.
\end{aligned}
$$

Qui $\mathrm i$ negli esponenziali è l'unità immaginaria. La somma di coppia
comprende **tutte** le coppie, non solo gli archi del problema logico.
In Pulser le coordinate sono in micrometri, le durate degli impulsi in
nanosecondi, $\Omega$ e $\Delta_i$ in rad/µs e $\phi$ in radianti.
`device.interaction_coeff` esprime $C_6/\hbar$ in rad/µs moltiplicati per
µm alla sesta: dividendo per la distanza alla sesta si ottiene già
$U_{ij}/\hbar$, senza dividere ancora per $\hbar$.

### 2.2. Quando la Rabi si annulla

Sia $t_f$ l'istante finale programmato. Se $\Omega(t_f)=0$, scompaiono i
termini che cambiano lo stato di un atomo. Ogni configurazione
$\boldsymbol{\delta}$, con $\delta_i=0$ per $\lvert g\rangle_i$ e
$\delta_i=1$ per $\lvert r\rangle_i$, è allora un autostato: basta
sostituire a ogni $n_i$ il suo autovalore $\delta_i$. L'energia finale $E_f$ è:

$$
E_f(\boldsymbol{\delta})=-\hbar\sum_i\Delta_i(t_f)\delta_i
  +\sum_{i<j}U_{ij}\delta_i\delta_j.
$$

## 3. Esempio: un percorso di tre nodi

### 3.1. Il grafo e il costo effettivo

Nel MWIS (*Maximum Weight Independent Set*) si cerca una selezione di peso
massimo che non contenga entrambi gli estremi di uno stesso arco. Nel caso
di pesi unitari il peso è il numero di nodi scelti. Prendiamo il percorso
$A$–$B$–$C$ e associamo un atomo a ogni nodo, nell'ordine $A,B,C$.

```text
Grafo logico: A ----- B ----- C       (nessun arco A-C)
Registro:    A  7 µm B  7 µm C       (A-C: 14 µm)
```

Sia $U$ l'energia di interazione tra vicini. La coppia $A$–$C$ non è un
arco, ma contribuisce con $U/64$ perché la distanza raddoppia. Sia $d$
il premio energetico per sito, uguale per tutti e pari al detuning finale
moltiplicato per $\hbar$. Allora:

$$
E_f(\boldsymbol{\delta})=-d(\delta_A+\delta_B+\delta_C)
  +U(\delta_A\delta_B+\delta_B\delta_C)+\tfrac{U}{64}\delta_A\delta_C.
$$

Con $d=U/8$ l'enumerazione completa (raggruppata per costo) dà:

| Bit in ordine $A,B,C$ | Energia in unità di $U/64$ | Ammissibile? | Peso |
| --- | ---: | --- | ---: |
| `000` | $0$ | Sì | $0$ |
| `001`, `010`, `100` | $-8$ | Sì | $1$ |
| `101` | $-15$ | Sì | $2$ |
| `011`, `110` | $48$ | No | $2$ |
| `111` | $105$ | No | $3$ |

Il minimo unico è `101`, anche l'ottimo logico. Più in generale, qui
$U/64<d<U$ basta: aggiungere il secondo estremo al sito estremo già scelto
costa meno del premio, mentre aggiungere un vicino costa più del premio.
Non ne segue che una geometria qualunque rappresenti fedelmente un altro
grafo o altri pesi. In questa codifica a un atomo per variabile non ci sono
catene: a differenza di una rete di accoppiatori predefinita, qui è la
geometria a fissare la forza delle interazioni.

### 3.2. Costruire ed eseguire una sequenza locale

L'esempio usa `MockDevice`, un dispositivo virtuale. Parte a detuning
negativo, accende la Rabi, attraversa la risonanza e spegne la Rabi prima
di misurare. Nel tratto finale il detuning resta costante e l'ampiezza è
nulla. Il codice usa il pacchetto Python `pulser`, che include il backend
locale QuTiP.

```python
from pulser import MockDevice, Pulse, RampWaveform, Register, Sequence
from pulser.backends import QutipBackendV2

registro = Register({"A": (-7, 0), "B": (0, 0), "C": (7, 0)})
seq = Sequence(registro, MockDevice)
seq.declare_channel("drive", "rydberg_global")
detuning_pos = MockDevice.interaction_coeff / 7**6 / 8  # rad/µs
seq.add(Pulse.ConstantDetuning(RampWaveform(600, 0, 6), -detuning_pos, 0), "drive")
seq.add(Pulse.ConstantAmplitude(6, RampWaveform(2400, -detuning_pos, detuning_pos), 0), "drive")
seq.add(Pulse.ConstantDetuning(RampWaveform(600, 6, 0), detuning_pos, 0), "drive")
seq.add(Pulse.ConstantPulse(100, 0, detuning_pos, 0), "drive")
seq.measure("ground-rydberg")
print(QutipBackendV2(seq).run().final_bitstrings)
```

### 3.3. Tre verifiche, tre domande diverse

1. **Validità della sequenza:** il dispositivo di destinazione accetta
   registro, canali, forme d'onda e durate? Accettare una sequenza su
   `MockDevice` non la valida per la QPU.
2. **Fedeltà del modello finale:** i minimi dell'energia programmata
   corrispondono agli ottimi logici? Per tre nodi basta la tabella della
   sezione 3.1, purché geometria e controlli finali siano quelli ipotizzati.
3. **Qualità del campionamento:** con quale frequenza la dinamica produce
   selezioni ammissibili e di peso alto? Un minimo fedele non garantisce
   che l'evoluzione di durata finita lo raggiunga.

## 4. Dove si esegue e che cosa si misura

| Percorso | Che cosa esegue e restituisce |
| --- | --- |
| Simulazione locale | Il backend classico, qui QuTiP, calcola l'evoluzione e campiona il modello. Il costo di rappresentare lo stato completo cresce esponenzialmente. |
| Emulazione remota | Un backend classico gestito altrove calcola il modello, eventualmente con approssimazioni. Un identificatore o lo stato del batch consente di seguirlo, ma non è un campione. |
| QPU (*Quantum Processing Unit*) | Gli impulsi agiscono su atomi reali. Dopo l'esecuzione si acquisiscono esiti di misura soggetti alle imperfezioni di preparazione, controllo e lettura. |

Nella base fondamentale–Rydberg, le stringhe binarie seguono l'ordine del
registro. Ogni occorrenza conta una misura, non il peso della selezione:
`010` è valido con peso uno, `110` viola l'arco A–B e `101` è l'ottimo.
Confrontare la quota di campioni ammissibili e quella degli ottimi sul
totale dei campioni analizzati, oltre al peso del miglior esito ammissibile.

## 5. Approfondimento: detuning per sito

Su dispositivi che lo supportano, un DMM (*Detuning Map Modulator*) aggiunge
detuning senza pilotare la transizione di Rabi. Siano $\Delta_{\rm glob}(t)$
il detuning globale, $\Delta_{\rm DMM}(t)\leq 0$ la forma d'onda del
modulatore e $\epsilon_i\in[0,1]$ il peso del sito nella mappa. La somma
dei contributi dà:

$$
\Delta_i(t)=\Delta_{\rm glob}(t)+\epsilon_i\Delta_{\rm DMM}(t).
$$

Un contributo globale positivo e correzioni diverse per sito permettono
premi lineari diversi. I pesi della mappa non sono i pesi del MWIS: conta
il detuning effettivo finale. Il DMM non cancella le interazioni tra coppie
non adiacenti e va controllato rispetto ai limiti del dispositivo.

## 6. Approfondimento: trappole, stati di Rydberg e lettura

Le trappole ottiche posizionano gli atomi. Il laser li accoppia a uno stato
di Rydberg, uno stato elettronico altamente eccitato. Se due atomi sono
vicini, la repulsione sposta la doppia eccitazione fuori risonanza: è il
*blocco di Rydberg*, una soppressione, non un vincolo assoluto. Una lettura
ottica può inferire l'eccitazione dalla mancata ricattura dell'atomo;
perdite indipendenti dall'eccitazione possono quindi causare errori di
identificazione. Un esito binario non è una misura diretta dell'energia.

## 7. Fonti ufficiali

- Pulser: [convenzioni e Hamiltoniana](https://docs.pasqal.com/pulser/conventions/), [specifiche hardware](https://docs.pasqal.com/pulser/hardware/) e [guida all'esecuzione](https://docs.pasqal.com/pulser/quick_run_guide/).
- Pasqal: [QPU ed emulatori](https://docs.pasqal.com/qpu-emulators/), [modulazione DMM](https://docs.pasqal.com/pulser/tutorials/dmm/) e [ottimizzazione analogica del MWIS](https://docs.pasqal.com/pulser/tutorials/mwis/).