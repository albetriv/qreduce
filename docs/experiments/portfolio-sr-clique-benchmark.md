# Portfolio SR: benchmark delle clique di sostituibilità

Confronto locale sull'istanza esatta `outputs/portfolio_sr/ptf_250_classic/problem.json`.
Per ciascuna combinazione: un round, 1 campione sorgente aggregato, minimo
dominio 40, cap 124 / 100 / 80, penalità archi 2, nessun recupero, CPLEX
22.2.0.0 con un thread e seed 7 (limite 60 s per solve, 120 s end-to-end).
Il simulated annealing locale usa 256 letture, 2.000 sweep e seed 17, 29, 43.
Si confrontano `correlation_only` a 0.70 e `substitution_cliques` a 0.48
con dimensione massima 8. `zephyr_z12` usa la forza delle catene automatica;
è un embedding simulato, non un'esecuzione su hardware quantistico.

Tutte le 36 run hanno superato il postcheck. Ogni dominio ha raggiunto il cap
senza riempimento artificiale. Le variabili logiche residue sono rispettivamente
249, 201 e 161, su 501 iniziali. Gli Sharpe e le cardinalità pre-cap nelle
tabelle sono nell'ordine dei seed. Obiettivo trasformato ricalcolato, gap
del residuo e tempi sono mediane sui tre seed.

| Profilo | Cap | Policy | Sharpe (17, 29, 43) | Obiettivo | Gap | Ticker pre-cap |
| --- | ---: | --- | --- | ---: | ---: | --- |
| Logico | 124 | Correlazione | 3.649055, 3.649012, 3.649055 | 0.07509985 | 3.1e-5 | 181, 181, 181 |
| Logico | 124 | Clique | 3.648639, 3.647500, 3.647529 | 0.07516273 | 8.9e-5 | 134, 134, 134 |
| Logico | 100 | Correlazione | 3.611464, 3.611458, 3.611464 | 0.07667139 | 7.3e-5 | 181, 181, 181 |
| Logico | 100 | Clique | 3.648692, 3.647557, 3.647521 | 0.07516155 | 9.3e-5 | 134, 134, 134 |
| Logico | 80 | Correlazione | 3.565323, 3.565342, 3.565333 | 0.07866833 | 9.4e-5 | 181, 181, 181 |
| Logico | 80 | Clique | 3.638723, 3.637791, 3.637765 | 0.07556565 | 9.5e-5 | 134, 134, 134 |
| Zephyr | 124 | Correlazione | 3.648961, 3.648987, 3.649012 | 0.07510268 | 7.3e-5 | 181, 181, 180 |
| Zephyr | 124 | Clique | 3.647345, 3.647515, 3.647482 | 0.07516466 | 9.2e-5 | 134, 134, 134 |
| Zephyr | 100 | Correlazione | 3.611458, 3.638870, 3.611458 | 0.07667166 | 7.8e-5 | 181, 181, 180 |
| Zephyr | 100 | Clique | 3.647358, 3.647570, 3.647531 | 0.07516263 | 9.5e-5 | 134, 134, 134 |
| Zephyr | 80 | Correlazione | 3.565326, 3.565333, 3.565336 | 0.07866833 | 9.4e-5 | 181, 181, 180 |
| Zephyr | 80 | Clique | 3.635419, 3.637788, 3.637790 | 0.07556580 | 9.6e-5 | 134, 134, 134 |

Tempi mediani in secondi. Il tempo del grafo include il QP, quindi non va
sommato a quest'ultimo; il grafo storico non ha una misura separata.
Su Zephyr la compilazione comprende la ricerca dell'embedding.

| Profilo | Cap | Policy | QP | Grafo | Compilazione | Esecuzione MIS | Residuo | End-to-end |
| --- | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Logico | 124 | Correlazione | — | — | <0.002 | 0.929 | 0.082 | 1.381 |
| Logico | 124 | Clique | 0.175 | 0.187 | <0.002 | 0.967 | 0.114 | 1.655 |
| Logico | 100 | Correlazione | — | — | <0.002 | 0.908 | 0.053 | 1.330 |
| Logico | 100 | Clique | 0.169 | 0.180 | <0.002 | 0.901 | 0.155 | 1.524 |
| Logico | 80 | Correlazione | — | — | <0.002 | 0.918 | 0.148 | 1.421 |
| Logico | 80 | Clique | 0.158 | 0.170 | <0.002 | 0.881 | 0.115 | 1.419 |
| Zephyr | 124 | Correlazione | — | — | 0.998 | 1.203 | 0.072 | 2.714 |
| Zephyr | 124 | Clique | 0.177 | 0.189 | 0.271 | 1.033 | 0.104 | 1.906 |
| Zephyr | 100 | Correlazione | — | — | 0.898 | 1.323 | 0.072 | 2.572 |
| Zephyr | 100 | Clique | 0.204 | 0.217 | 0.304 | 1.019 | 0.107 | 1.930 |
| Zephyr | 80 | Correlazione | — | — | 0.836 | 1.172 | 0.128 | 2.531 |
| Zephyr | 80 | Clique | 0.187 | 0.199 | 0.273 | 0.998 | 0.119 | 1.878 |

Su questa istanza le clique migliorano lo Sharpe ai cap 100 e 80, ma non
al cap 124. A cap 100 con grafo logico lo Sharpe mediano è 3.647557 contro
3.611464 e il tempo end-to-end è 1.524 s contro 1.330 s: il confronto ripete
la direzione osservata nel prototipo, non i valori esatti. Su Zephyr in
queste prove la compilazione delle clique è risultata più breve: il dato
viene dai tempi misurati, non dal grado massimo. I risultati riguardano
una sola istanza e non giustificano né un cambio di default né un vantaggio
quantistico. Gli artefatti storici non sono stati rigenerati.