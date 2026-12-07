# Pasqal — Atomi neutri e ottimizzazione analogica

## 1. Atomi intrappolati e blocco di Rydberg

Trappole ottiche dispongono atomi neutri in un registro, cioè una disposizione
di siti con coordinate definite. Un laser accoppia lo stato fondamentale
`|g⟩` con uno stato eccitato di Rydberg `|r⟩`. Nel regime repulsivo descritto
qui, eccitare entrambi gli atomi di una coppia a distanza `r` aggiunge
un'energia `C6 / r^6`, con coefficiente positivo `C6`. Se questa interazione è
forte rispetto al controllo laser, la doppia eccitazione è fuori risonanza
e viene soppressa: è il **blocco di Rydberg**, non un divieto assoluto.

## 2. Cosa si programma

Nel modello analogico, Pulser descrive un registro e una sequenza di impulsi.
L'ampiezza di Rabi controlla l'accoppiamento tra `|g⟩` e `|r⟩`; il **detuning**
è lo scarto dalla risonanza, che cambia il costo energetico dell'eccitazione.
Fase e durata degli impulsi contribuiscono a determinare l'evoluzione. Il
detuning può avere un contributo globale e uno diverso per sito, se consentito
dal dispositivo. Il DMM (*Detuning Map Modulator*, modulatore con mappa di
detuning) applica un contributo pesato per sito. L'Hamiltoniana, cioè
l'operatore che governa l'evoluzione, cambia nel tempo con gli impulsi.

Nel MWIS (*Maximum Weight Independent Set*, insieme indipendente di peso
massimo) si cerca la selezione di maggior peso senza scegliere entrambi gli
estremi di un arco. Si associa a ogni nodo un atomo, con `δ_i = 0` per `|g⟩`
e `δ_i = 1` per `|r⟩`. Se l'ampiezza di Rabi finale è nulla, ogni stringa di
bit ha un'energia ben definita nel modello ideale:

```text
Energia = - somma sui siti di ħ * Δ_i * δ_i
          + somma su tutte le coppie (i,j) di (C6 / r_ij^6) * δ_i * δ_j
```

Qui `Δ_i` è il detuning finale del sito in frequenza angolare, `ħ` la costante
di Planck ridotta e `r_ij` la distanza tra gli atomi. I termini lineari possono
premiare i nodi con pesi diversi; quelli a coppie penalizzano l'eccitazione
congiunta. Una strategia di ottimizzazione è partire con detuning negativo
(favorendo gli atomi non eccitati), variare gradualmente il controllo con
Rabi non nulla e infine ridurre a zero la Rabi. Questo mira a preparare stati
a bassa energia, senza garantire che la dinamica trovi il minimo.

## 3. Mapping geometrico: A–B–C

Nel grafo A–B–C, A–B e B–C sono archi; A–C non lo è. Come esempio geometrico,
si dispongono tre atomi sulla stessa retta nelle posizioni −7, 0 e +7 µm.
I vicini distano 7 µm, mentre A e C distano 14 µm e interagiscono 64 volte
meno. L'interazione A–C è piccola rispetto a quelle degli archi, ma non nulla.

```text
Grafo logico: A ----- B ----- C        (nessun arco A-C)
Registro:    A  7 µm B  7 µm C        (A-C: 14 µm)
```

Con pesi unitari il MWIS ideale è `{A,C}`, cioè `101` nell'ordine A, B, C.
Se si indica con `U` l'interazione fra vicini e con `d` il premio energetico
uguale per ogni eccitazione, `101` costa `-2d + U/64`, mentre `010` costa
`-d` e `110` costa `-2d + U`. Per `U/64 < d < U`, `101` è il minimo di
questo modello finale: costa meno di un singolo nodo, di qualsiasi coppia
adiacente e anche di `111`, che paga entrambe le interazioni forti. Con
premi diversi, trascurare l'interazione A–C può cambiare l'ottimo.

Una geometria valida deve rispettare anche le condizioni del dispositivo,
come la distanza minima fra siti. Non tutti i grafi ammettono una disposizione
fedele. A differenza del [minor embedding D-Wave](QPU_DWAVE.md), in questo
schema non si concatenano copie di una variabile su accoppiatori predefiniti:
si sceglie la posizione degli atomi e si tiene conto di tutte le interazioni.

## 4. Simulazione locale, emulazione remota e QPU

| Percorso | Cosa avviene |
| --- | --- |
| Simulazione locale | Risorse classiche locali integrano il modello della sequenza; per esempio si può usare QuTiP (*Quantum Toolbox in Python*). Rappresentare lo stato completo costa memoria esponenziale nel numero di atomi. |
| Emulazione remota | Risorse classiche gestite altrove calcolano l'evoluzione. A seconda del metodo, possono rappresentare lo stato completo o approssimarlo, per esempio con reti tensoriali. |
| QPU (*Quantum Processing Unit*, unità di elaborazione quantistica) | Gli impulsi agiscono sugli atomi reali; preparazione, controllo e lettura non sono ideali. Un emulatore riproduce questi effetti solo nella misura in cui sono nel suo modello. |

## 5. Fedeltà della rappresentazione e risultati

La misura finale nella base fondamentale–Rydberg dà una stringa di bit
(*bitstring*) nell'ordine dei siti. Nell'esempio, `010` è valido ma non
ottimo a pesi unitari, mentre `110` viola l'arco A–B. Le **occorrenze** di
`101` contano quante volte è stato osservato, non quanto pesa la soluzione.

**Fedeltà** e **campionamento** sono verifiche distinte. La prima chiede se i
minimi dell'energia fisica finale corrispondono agli ottimi del problema
logico. La seconda chiede quali configurazioni produce effettivamente
l'evoluzione, e quanto spesso si misurano. Anche con un minimo fedele,
una sequenza finita può restituire letture subottimali o in conflitto.

## 6. Fonti ufficiali

- Pulser: [convenzioni e Hamiltoniana](https://docs.pasqal.com/pulser/conventions/), [esempio di blocco a tre atomi](https://docs.pasqal.com/pulser/quick_run_guide/) e [mappa di detuning](https://docs.pasqal.com/pulser/tutorials/dmm/).
- Pasqal: [ottimizzazione analogica del MWIS](https://docs.pasqal.com/pulser/tutorials/mwis/) e [QPU ed emulatori](https://docs.pasqal.com/qpu-emulators/).