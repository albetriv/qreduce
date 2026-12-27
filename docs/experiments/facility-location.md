# Esperimento facility location con capacità

## 1. Descrizione del problema

Si decide quali sedi aprire e come ripartire la domanda dei clienti tra le sedi
aperte, minimizzando costi fissi e costi di allocazione. La domanda è
frazionabile, ogni cliente può essere servito da più sedi e tutti i collegamenti
sede-cliente sono ammessi. Ogni domanda deve essere soddisfatta interamente e
ogni sede rispetta la propria capacità.

L'ingresso è un'istanza numerica OR-Library: capacità e costi fissi delle sedi,
domande dei clienti e costi di allocazione. Capacità e domande sono finite e
positive; i costi sono finiti e non negativi.

Il diagramma mostra una possibile allocazione ammissibile, non necessariamente
ottima, con costi illustrativi. Ogni freccia indica la quota di domanda coperta e
il costo pieno, cioè il costo che si avrebbe assegnando a quella sede il 100%
della domanda del cliente.

```mermaid
flowchart LR
    subgraph sedi [Sedi candidate]
        A["Sede A · aperta - <br/>Capacità 80<br/> - Costo fisso 120"]
        B["Sede B · aperta - <br/>Capacità 60<br/> - Costo fisso 90"]
        C["Sede C · chiusa - <br/>Capacità 90<br/> - Costo fisso 75"]
    end

    subgraph clienti [Clienti]
        J1["Cliente 1 - <br/>Domanda 50"]
        J2["Cliente 2 - <br/>Domanda 50"]
        J3["Cliente 3 - <br/>Domanda 30"]
    end

    A -->|"100% · costo pieno 100"| J1
    A -->|"60% · costo pieno 150"| J2
    B -->|"40% · costo pieno 100"| J2
    B -->|"100% · costo pieno 60"| J3
```

1. **Quantità servite e capacità.** Il cliente 2 richiede 50 unità: A ne serve
   30 (il 60% di 50) e B ne serve 20 (il 40%). Contando anche gli altri due
   clienti, A eroga 50 + 30 = 80 unità e raggiunge la propria capacità; B eroga
   20 + 30 = 50 unità, su una capacità di 60. I collegamenti non disegnati
   sono ammessi dal modello, ma non sono utilizzati in questa allocazione.
2. **Costo di allocazione.** Si applica la quota servita al costo pieno della
   freccia, senza moltiplicare nuovamente per il numero di unità. Per il cliente
   2, il 60% di 150 costa 90 da A e il 40% di 100 costa 40 da B: il cliente
   costa quindi 130. Il cliente 1 costa 100 e il cliente 3 costa 60, perché
   sono serviti interamente da una sola sede. Il totale di allocazione è
   100 + 130 + 60 = 290. Nota che il costo di allocazione di una determinata sede è diverso da cliente a cliente.
3. **Costo di apertura e totale.** Il costo fisso si paga una sola volta per
   ciascuna sede aperta: 120 per A e 90 per B, per un totale di 210. I 75 di C
   non si pagano perché la sede resta chiusa. Il costo complessivo è
   290 + 210 = 500.

## 2. Formulazione matematica

Siano $I$ l'insieme delle sedi e $J$ quello dei clienti. Per ogni sede
$i$, $u_i$ è la capacità e $f_i$ il costo fisso; per ogni cliente $j$,
$d_j$ è la domanda e $c_{ji}$ il costo di assegnare alla sede $i$
l'intera domanda del cliente $j$. Il costo di una frazione è proporzionale a
quella frazione: non si moltiplica nuovamente $c_{ji}$ per $d_j$.

La variabile binaria $\delta_i$ indica l'apertura della sede; la variabile
continua $x_{ij}$ è la frazione della domanda del cliente $j$ assegnata a
$i$. Il modello minimizza

$$
\min \quad \sum_{i\in I} f_i\delta_i +
\sum_{i\in I}\sum_{j\in J} c_{ji}x_{ij}
$$

soggetto ai seguenti vincoli, sempre attivi:

$$
\begin{aligned}
\sum_{i\in I} x_{ij} &= 1 && \forall j\in J && \text{(domanda)},\\
\sum_{j\in J} d_j x_{ij} &\le u_i\delta_i && \forall i\in I && \text{(capacità)},\\
x_{ij} &\le \delta_i && \forall i\in I,\ j\in J && \text{(collegamento)},\\
\delta_i &\in \{0,1\} && \forall i\in I,\\
0\le x_{ij} &\le 1 && \forall i\in I,\ j\in J.
\end{aligned}
$$

### Origine dei dati

Le istanze di riferimento provengono dalla raccolta *Capacitated warehouse
location* di OR-Library (vedere § 8), che raccoglie i problemi di test usati da
J. E. Beasley nel suo studio del 1988. Ogni istanza descrive una rete di
magazzini candidati e clienti: specifica capacità e costo fisso di ciascun
magazzino, domanda di ciascun cliente e costo di soddisfarla interamente da
ciascun magazzino. La CLI legge questi dati senza generarli.

Il progetto censisce 16 istanze: 13 dei gruppi IV–XIII, con 50 clienti e 16,
25 o 50 magazzini candidati, e tre dei gruppi A, B e C, con 100 magazzini
candidati e 1.000 clienti ciascuna. Nei gruppi A, B e C, OR-Library usa un
segnaposto per la capacità, così da rappresentare più varianti dello stesso
problema. Le varianti censite assegnano a tutti i magazzini della stessa
istanza una capacità pari a 8.000 per A e 5.000 per B e C; domande e costi
restano invariati rispetto ai dati originali.

## 3. Costruzione del grafo di riduzione

### Nodi e pesi

Ogni nodo rappresenta una sede ancora disponibile nel round. Si calcolano la
domanda totale $D$, la capacità utile $U_i$ (non ha senso premiare la capacità
eccedente tutta la domanda) e una stima del costo $P_i$. Quest'ultima somma al
costo fisso il costo medio di allocazione per unità di domanda, moltiplicato
per la capacità utile. Non è il costo di un'allocazione ottimizzata:

$$
D = \sum_j d_j, \qquad U_i = \min(u_i, D), \qquad
P_i = f_i + U_i \frac{\sum_j c_{ji}}{D}.
$$

La convenienza $B_i$ è $1 - P_i / \max_k P_k$; se tutte le stime di costo
sono zero, vale 1 per tutte le sedi. Il peso del nodo è:

$$
w_i = \epsilon + (1-\epsilon)
\left(\alpha\frac{U_i}{\max_k U_k} + (1-\alpha)B_i\right).
$$

- **`--alpha`** (default `0.5`) bilancia capacità utile e convenienza di
  costo. Con `0` conta solo la convenienza; con `1` solo la capacità utile.
- **`--epsilon`** (default `0.01`) imposta il peso minimo. Aumentarlo
  comprime le differenze tra i pesi; non si limita ad alzare quelli più bassi.
  Con `1` tutti i pesi sono uguali e il MWIS massimizza il numero di nodi.

Questi due parametri cambiano i pesi, non gli archi.

### Criteri per gli archi

Un arco segnala che due sedi appaiono **ridondanti** perché hanno capacità
simili e risultano convenienti per clienti simili.

Per ogni sede $i$, sia $j_{i,t}$ il cliente in posizione $t$ nell'ordinamento
per costo unitario crescente $c_{ji}/d_j$, a parità di costo per indice del
cliente. Il profilo $S_i$ è il più breve prefisso che copre almeno la frazione
$\phi$ della domanda totale $D$:

$$
m_i = \min\left\{m \in \{1,\ldots,|J|\} :
\sum_{t=1}^{m} d_{j_{i,t}} \geq \phi D\right\}, \qquad
S_i = \{j_{i,1},\ldots,j_{i,m_i}\}.
$$

Per due sedi distinte $i$ e $k$, si calcolano la sovrapposizione dei profili
$O_{ik}$, pesata per domanda, e la differenza relativa $\Delta^u_{ik}$ tra
le capacità **nominali**:

$$
O_{ik} = \frac{\sum_{j\in S_i\cap S_k} d_j}
              {\sum_{j\in S_i\cup S_k} d_j}, \qquad
\Delta^u_{ik} = \frac{|u_i-u_k|}{\max(u_i,u_k)}.
$$

Sia $I_r$ l'insieme delle sedi ancora disponibili nel round $r$ ed $E_r$
l'insieme degli archi del round. Per $i,k\in I_r$ con $i\ne k$:

$$
\{i,k\}\in E_r \quad\Longleftrightarrow\quad
O_{ik}\geq\tau_O \quad\text{e}\quad \Delta^u_{ik}\leq\tau_u.
$$

- **$\phi$ (`--profile-fraction`, default `0.5`)** è la frazione di **domanda
  totale** da coprire nel profilo, non la frazione del numero di clienti né
  della capacità della sede. L'ultimo cliente è incluso per intero, perciò
  la domanda cumulata può superare la soglia. Con `1`, tutti i profili
  contengono tutti i clienti e la sovrapposizione vale sempre 1.
- **$\tau_O$ (`--overlap-threshold`, default `0.5`)** è la sovrapposizione minima
  per aggiungere un arco. Una domanda di 60 unità in comune su 100
  nell'unione dà `0.60` e supera la soglia predefinita. Alzare la soglia
  rende meno permissivo il test.
- **$\tau_u$ (`--capacity-difference`, default `0.25`)** è la differenza relativa
  massima per aggiungere un arco. Due sedi da 100 e 80 unità differiscono
  di `0.20`, che rientra nella soglia predefinita. Alzare la soglia rende
  più permissivo il test.

Entrambe le soglie includono l'uguaglianza. Pesi e profili si calcolano
sull'istanza originale.

### Ruolo del MWIS

Il MWIS (*maximum-weight independent set*) cerca un insieme di nodi senza
archi interni che massimizzi la somma dei pesi del grafo. Il risultato orienta
la scelta delle sedi candidate al MILP residuo, senza imporne l'apertura.
Un arco non vieta di aprire entrambe le sedi nel problema originale e la
riduzione non garantisce di conservarne l'ottimo. La baseline non usa il grafo.

## 4. CLI unificata

```bash
poetry run python -m qreduce.experiments.facility_location --action run --help
```

Esempi su un file OR-Library già presente (impostare `instance` al suo percorso):

```bash
poetry run python -m qreduce.experiments.facility_location --action run \
  --instance "$instance" --run-id facility-base --max-reduction-rounds 0
poetry run python -m qreduce.experiments.facility_location --action run \
  --instance "$instance" --run-id facility-reduced --max-reduction-rounds 1 \
  --mis-solver-id dwave_simulated_annealing
```

## 5. Parametri

### 5.1 Ingresso e configurazione

| Parametro | Significato e condizioni |
| --- | --- |
| `--instance` | Obbligatorio per `run`: percorso del file numerico OR-Library, codificato ASCII. Sono richieste dimensioni positive e il numero esatto di valori; i segnaposto `capacity` non sono supportati. |
| `--run-id` | Obbligatorio: identificativo non vuoto dell'esecuzione. |
| `--output-root` | Directory radice degli artifact; predefinita `outputs/facility_location`. |
| `--log-config` | Percorso della configurazione YAML dei log; se omesso si usa `QREDUCE_LOG_CONFIG` oppure, se non impostata, `data/config/logging.yaml` se presente. |
| `--action` | Operazione da eseguire; default `run`. |
| `-h`, `--help` | Mostra la guida ed esce. |

### 5.2 Riduzione e solver

| Parametro | Significato e condizioni |
| --- | --- |
| `--max-reduction-rounds` | Intero non negativo, massimo numero di round di riduzione; predefinito `0`, ossia baseline senza riduzione. |
| `--classical-solver-id` | Identificativo del solver classico: `scip` (predefinito) o `cplex`. |
| `--mis-solver-id` | Obbligatorio con riduzione attiva e vietato in baseline. L'unico valore ammesso è `dwave_simulated_annealing` (D-Wave Local Simulated Annealing). |
| `--mis-num-reads` | Intero positivo, default `1`. Numero di letture per round, solo con riduzione attiva e `dwave_simulated_annealing`. Più letture possono produrre la stessa bitstring. |
| `--seed` | Intero, predefinito `7`; seed passato alle opzioni MIS e al solver classico. |
| `--mis-num-sweeps` | Intero positivo; se omesso si usa il default del sampler. Solo con riduzione attiva. |
| `--mis-embedding-profile` | `none` (predefinito), `pegasus_p16` o `zephyr_z12`. Solo con riduzione attiva; i profili sono topologie locali, non dispositivi remoti. |
| `--mis-chain-strength` | Numero finito positivo, ammesso solo con riduzione attiva e profilo Pegasus o Zephyr. |
| `--max-end-to-end-runtime-seconds` | Secondi, numero finito non negativo; predefinito effettivo `60.0`. Limite temporale complessivo condiviso tra round e recovery; `0` elimina il limite globale. |
| `--classical-time-limit-seconds` | Secondi, numero finito non negativo; predefinito effettivo `60.0`. Limite per ciascuna invocazione del solver classico; `0` elimina il limite per solve, ma resta applicabile il limite temporale globale. |
| `--candidate-domain-min-items` | Minimo numero di sedi nel dominio candidato; intero positivo, default `1`. |
| `--candidate-domain-max-items` | Massimo numero di sedi nel dominio candidato; intero non inferiore al minimo. Se omesso è il numero di sedi dell'istanza. |
| `--num-source-mis-candidates` | Numero di candidati MIS da aggregare; intero positivo, default `1`. |
| `--target-binary-variables` | Obiettivo per il numero di binarie residue; intero positivo, default `1`. |
| `--protect-all` | Flag, disattivato per default: protegge tutte le sedi dall'esclusione, senza imporne l'apertura. |
| `--recovery-policy-on-domain-too-small` | Recovery per dominio troppo piccolo: `fail` (predefinito) o `retry_with_larger_domain`. |
| `--recovery-policy-on-infeasible` | Recovery per residuo non fattibile: `fail` (predefinito) o `retry_with_larger_domain`. |
| `--max-recovery-attempts` | Intero non negativo, default `0`. Per ritentare servono riduzione attiva, almeno una policy di retry e un limite positivo. |
| `--min-reduction-ratio` | Numero finito in `[0, 1]`, predefinito `0.1`: soglia minima della frazione di riduzione. |
| `--model-export` | Flag, disattivato per default: richiede l'esportazione del modello classico residuo. |
| `--model-export-path` | Percorso opzionale `.lp` o `.mps`; richiede `--model-export`. |


### 5.3 Policy del grafo

Questi parametri sono numeri finiti e controllano il grafo di riduzione.

| Parametro | Significato e valori ammessi |
| --- | --- |
| `--alpha` | Peso della capacità utile nello score, in `[0, 1]`; predefinito `0.5`. Il peso restante è attribuito alla convenienza di costo. |
| `--epsilon` | Limite inferiore dello score, in `(0, 1]`; predefinito `0.01`. |
| `--profile-fraction` | Frazione della domanda totale da coprire nel profilo di ciascuna sede, in `(0, 1]`; predefinita `0.5`. I clienti sono ordinati per costo unitario e indice. |
| `--overlap-threshold` | Sovrapposizione minima dei profili, pesata per domanda, per creare un arco; in `[0, 1]`, predefinita `0.5`. |
| `--capacity-difference` | Differenza relativa massima tra capacità per creare un arco, in `[0, 1]`; predefinita `0.25`. Anche la soglia di sovrapposizione deve essere soddisfatta. |

## 6. Directory degli artifact

La directory radice predefinita è `outputs/facility_location`; `--output-root`
la sostituisce. Il manifest usa lo schema `1.1`.

La scheda **Confronto con la baseline** usa il costo ricalcolato (da
minimizzare), tutte le variabili logiche libere e il timer della fase classica
finale (inclusi preparazione e costruzione del modello). Il tempo end-to-end
rimane nei dettagli. Con solver classici diversi o un timeout, il confronto
temporale è omesso. I cataloghi precedenti restano leggibili: se il timer o i
conteggi completi non sono proiettati, gli assi corrispondenti e il giudizio
complessivo risultano non disponibili fino alla rigenerazione del catalogo,
se gli artifact contengono i dati necessari.

Nella scheda **Confronto**, la sezione **Struttura del grafo MWIS** mostra per
ogni round nodi, archi, densità percentuale, grado medio (inclusi i nodi
isolati) e grado massimo. Le metriche descrivono il grafo registrato per la
riduzione, non il MILP residuo. Per la baseline compare **Non applicabile**;
se il grafo del round manca o non è valido, compare **Non disponibile**.
Per aggiornare il catalogo dagli artifact esistenti, eseguire dalla root del
repository e ricaricare la pagina; non occorre rilanciare i solver:

```bash
poetry run python -m qreduce.experiments.facility_location --action catalog-runs
```

## 7. Note specifiche

### 7.1 Come leggere il modello

La formulazione del §2 è un modello lineare misto-intero (MILP). Per ogni sede
$i$, la variabile binaria $\delta_i$ indica se è aperta: se vale 1 si paga il
costo fisso $f_i$ e si rende disponibile la capacità $u_i$. La variabile
continua $x_{ij}$ è la **frazione** della domanda del cliente $j$ servita dalla
sede $i$: la quantità effettiva è $d_j x_{ij}$. La funzione obiettivo somma i
costi fissi di apertura e i costi di allocazione $c_{ji}x_{ij}$.

Il coefficiente $c_{ji}$ è il costo per servire **tutta** la domanda del
cliente $j$ dalla sede $i$, non il costo per unità. Se il cliente richiede
80 unità, $c_{ji}$ vale 200 euro e la sede ne serve un quarto, l'allocazione
impegna 20 unità di capacità e costa 50 euro. Non si moltiplica il costo una
seconda volta per la domanda.

I vincoli richiedono che le frazioni di ciascun cliente sommino a 1, che il
carico di ogni sede rientri nella sua capacità e che una sede chiusa non serva
clienti.

### 7.2 Due esempi pratici

Gli esempi usano volumi aggregati su uno stesso periodo: si può dividere il
volume tra sedi, senza dover dividere una singola pratica o un singolo ordine.

| Termine | Banca: rete di uffici per la gestione delle pratiche | Logistica: rete di magazzini per la distribuzione |
| --- | --- | --- |
| Sedi candidate $i$ | Uffici che la banca può attivare per evadere pratiche standard dei clienti. | Magazzini che il distributore può attivare per rifornire i negozi. |
| Clienti $j$ e domanda $d_j$ | Ogni cliente del modello è un gruppo di clienti bancari, ad esempio un bacino territoriale. La domanda è il numero atteso di pratiche standard al mese del gruppo. | Ogni cliente è un negozio. La domanda è il volume di merce richiesto in un mese, ad esempio in pallet equivalenti. |
| Capacità $u_i$ | Numero di pratiche standard che l'ufficio può evadere in un mese. | Volume massimo che il magazzino può movimentare in un mese. |
| Costo fisso $f_i$ | Costo mensile per tenere operativo l'ufficio, per esempio affitto e presidio minimo. | Costo mensile per tenere operativo il magazzino, per esempio affitto e personale di base. |
| Costo di allocazione $c_{ji}$ | Costo variabile stimato per evadere tutte le pratiche mensili del gruppo $j$ nell'ufficio $i$. | Costo variabile stimato per preparare e trasportare tutta la merce mensile del negozio $j$ dal magazzino $i$. |
| Decisioni $\delta_i$ e $x_{ij}$ | Quali uffici attivare e quale quota delle pratiche di ciascun gruppo assegnare a ogni ufficio. | Quali magazzini attivare e quale quota del fabbisogno di ciascun negozio spedire da ogni magazzino. |

Per esempio, un bacino bancario con 400 pratiche attese può assegnarne 300 a
un ufficio e 100 a un altro: le quote sono 0,75 e 0,25. Un negozio che
richiede 80 pallet equivalenti può riceverne 20 da un magazzino e 60 da un
altro. In entrambi i casi si assume che ogni sede possa servire ogni cliente
del modello e che i costi variabili siano proporzionali al volume allocato.
Se invece un cliente deve essere assegnato a un'unica sede o alcuni
collegamenti non sono ammessi, serve una formulazione diversa.

### 7.3 Che cosa cambia con la riduzione

In baseline il solver risolve il modello completo, senza usare il grafo.
Con la riduzione, per ogni sede esclusa dal dominio candidato si fissano a
zero sia l'apertura $\delta_i$ sia tutte le allocazioni $x_{ij}$. Le sedi
mantenute restano candidate: è il solver del MILP residuo a decidere se
aprirle.

La pipeline protegge dall'esclusione le sedi la cui rimozione, da sola,
farebbe scendere la capacità disponibile sotto la domanda totale. Verifica
anche la capacità dell'intero dominio candidato: più esclusioni ammissibili
singolarmente potrebbero lasciare capacità insufficiente se applicate
insieme. Con collegamenti completi e domanda frazionabile, una capacità
complessiva sufficiente permette di soddisfare la domanda. Questo tutela
la **fattibilità**, non l'**ottimalità** sul modello originale: il grafo
potrebbe comunque portare a escludere una sede utile nella soluzione di
costo minimo.

## 8. Riferimenti

- [OR-Library: capacitated warehouse location](https://people.brunel.ac.uk/~mastjjb/jeb/orlib/capinfo.html): formato e istanze benchmark del problema.
- [SCIP Optimization Suite](https://www.scipopt.org/): documentazione di un solver per programmazione mista intera.
