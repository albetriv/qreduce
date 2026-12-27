# Pianificazione degli audit interni

## 1. Descrizione del problema

La famiglia sperimentale `internal_audit` seleziona interventi di audit sulla base
delle giornate richieste e delle aree di rischio coperte. L'obiettivo è coprire
tutte le aree obbligatorie minimizzando le giornate complessive.

## 2. Formulazione matematica

Siano $I$ gli interventi candidati e $R$ le aree obbligatorie. La variabile
$\delta_i \in \{0,1\}$ indica la selezione dell'intervento $i$. Il modello
di copertura è:

$$
\begin{aligned}
\min\quad & \sum_{i\in I} c_i\delta_i \\
\text{s.t.}\quad & \sum_{i\in I} a_{ri}\delta_i \ge 1 && r\in R.
\end{aligned}
$$

I costi $c_i$ sono non negativi e $a_{ri}$ indica se l'intervento $i$ copre
l'area $r$. Tutte le aree sono obbligatorie. In baseline il MILP è risolto
per intero, senza costruire il grafo. Nel residuo si fissano a zero solo gli
interventi esclusi: costi e vincoli di copertura restano quelli originali.

## 3. Costruzione del grafo di riduzione

Ogni intervento ancora disponibile è un nodo. Per ogni area coperta riceve
un contributo pari al reciproco del numero di candidati rimasti per l'area.
La somma è divisa per uno più il costo e normalizzata rispetto al massimo
del round; i pesi sono riscalati nell'intervallo da 0,01 a 1. Le coppie sono
enumerate solo quando condividono almeno un'area, a partire dalle righe sparse.
Un arco compare quando il rapporto tra intersezione e unione delle aree
coperte raggiunge la soglia di Jaccard. L'arco indica ridondanza euristica,
non incompatibilità: entrambi gli interventi possono essere necessari.

Prima dei fissaggi, ogni round protegge gli unici interventi rimasti per
singole aree e controlla che il dominio candidato copra tutte le aree.
Per il recovery del precheck si può usare `retry_with_larger_domain`: ogni
tentativo aggiunge un intervento dal ranking dello stesso round senza
ricampionare. Raggiunto il cap o esaurito il budget, un dominio ancora
scoperto non viene passato al solver. Gli identificativi `area_N` usano la
numerazione originale da 1. La copertura garantisce l'esistenza di un piano
ammissibile, non la conservazione dell'ottimo originale.

## 4. CLI unificata

```bash
poetry run python -m qreduce.experiments.internal_audit --action run --help
```

Acquisire dalla OR-Library i file `scp41.txt`, `scp42.txt`, `scp51.txt`,
`scp61.txt` e `scpa1.txt` nel percorso locale
`data/benchmarks/or_library/set_covering/`. Il
[manifest](../../data/benchmarks/or_library/set_covering/manifest.json)
riporta URL, dimensioni, gruppi e SHA-256 dei file originali. I file `.txt`
sono ignorati da Git. I dati sono benchmark a righe: intestazione con il
numero di aree e interventi, costi, e per ogni area il numero e gli indici
degli interventi che la coprono. I file `rail*` a colonne non sono supportati.
La CLI e UIX non scaricano istanze durante un run.

Dalla root del repository, generare il catalogo locale e aprire il
[configuratore UIX](../../uix/experiment_internal_audit.html). Se si aggiunge
o rimuove un file, rigenerare il catalogo e ricaricare la pagina.

```bash
poetry run python -m qreduce.experiments.internal_audit --action catalog-instances
instance=data/benchmarks/or_library/set_covering/scp41.txt
poetry run python -m qreduce.experiments.internal_audit --action run \
  --instance "$instance" --run-id scp41-base --max-reduction-rounds 0
poetry run python -m qreduce.experiments.internal_audit --action run \
  --instance "$instance" --run-id scp41-reduced \
  --max-reduction-rounds 1 --mis-solver-id dwave_simulated_annealing \
  --overlap-threshold 0.3 --recovery-policy-on-domain-too-small retry_with_larger_domain \
  --max-recovery-attempts 30
poetry run python -m qreduce.experiments.internal_audit --action catalog-runs
```

I due run usano lo stesso solver classico (SCIP di default). Per confrontarli,
selezionarli nella scheda **Confronto** dopo aver aggiornato il catalogo.

## 5. Parametri

| Parametro | Significato e default |
| --- | --- |
| `--action` | Operazione da eseguire; default `run`. |
| `-h`, `--help` | Mostra l'aiuto. |
| `--instance` | Percorso obbligatorio al file OR-Library locale per `run`. |
| `--run-id` | Identificatore obbligatorio e univoco nella root di output. |
| `--output-root` | Root degli artifact, `outputs/internal_audit`. |
| `--log-config` | File YAML; in assenza si usa `QREDUCE_LOG_CONFIG` o il default locale. |
| `--seed` | Seed, 7. |
| `--max-reduction-rounds` | Numero massimo di round, 0 (baseline); il workflow si arresta al primo successo. |
| `--overlap-threshold` | Soglia di Jaccard in (0, 1], 0,5. |
| `--candidate-domain-min-items` | Cardinalità minima, 1. |
| `--candidate-domain-max-items` | Cap; se omesso coincide col numero di interventi dell'istanza. |
| `--num-source-mis-candidates` | Candidati MIS da aggregare, 1. |
| `--target-binary-variables` | Soglia di arresto sulle binarie residue, 1. |
| `--min-reduction-ratio` | Frazione minima di riduzione per proseguire, 0,1. |
| `--protect-all` | Protegge tutte le binarie nel dominio, disattivato. |
| `--recovery-policy-on-domain-too-small` | Precheck del dominio: `fail` (default) o `retry_with_larger_domain`. |
| `--recovery-policy-on-infeasible` | Inammissibilità riportata dal solver: `fail` (default) o `retry_with_larger_domain`. |
| `--max-recovery-attempts` | Budget per round, 0; con retry serve almeno 1. |
| `--classical-solver-id` | `scip` (default) o `cplex` se disponibile. |
| `--mis-solver-id` | `dwave_simulated_annealing`, da specificare solo con riduzione attiva. |
| `--mis-num-reads` | Letture del simulatore, 1. |
| `--mis-num-sweeps` | Sweep del simulatore, default del backend. |
| `--mis-embedding-profile` | `none` (default), `pegasus_p16` o `zephyr_z12`. |
| `--mis-chain-strength` | Valore positivo finito per l'embedding Pegasus o Zephyr. |
| `--max-end-to-end-runtime-seconds` | Limite pipeline, 60 secondi; 0 lo disabilita. |
| `--classical-time-limit-seconds` | Limite per solve, 60 secondi; 0 lo disabilita. Il budget globale può comunque limitarlo. |
| `--model-export` | Esporta il modello risolto, disattivato. |
| `--model-export-path` | Percorso opzionale `.lp` o `.mps`; richiede `--model-export`. |

## 6. Directory degli artifact

Gli artifact comuni sono pubblicati in `outputs/internal_audit/<run-id>/`
(modificabile con `--output-root`). I metadata identificano istanza, SHA-256,
dimensioni, formulazione e policy; `config_used.json` contiene la configurazione
risolta. Il risultato include il vettore completo, i fissaggi cumulativi, i
conteggi iniziali e residui, i tempi, la diagnosi e gli esiti del recovery.
Il post-check verifica binarietà, fissaggi e copertura e ricalcola il costo
sul piano discreto. UIX mostra il piano e il costo solo se verificati.

`--action catalog-instances` e `--action catalog-runs` generano rispettivamente
`internal_audit_instances.js` e `internal_audit_runs.js` nella root di output
predefinita. Con output personalizzato, la scheda **Confronto** suggerisce
`--action catalog-runs --output-root` con il percorso impostato nel configuratore.
Il confronto richiede lo stesso hash e la
stessa formulazione. Il report `<prefix>-benchmark.json` distingue il delta
rispetto al costo verificato della baseline, il delta rispetto a un eventuale
ottimo pubblicato (non registrato nel catalogo iniziale) e il gap del solver
sul solo modello risolto. In particolare, gap zero sul residuo non prova
l'ottimalità sul modello intero. Se un run fallisce, il benchmark conserva
il report diagnostico e restituisce codice di uscita `1`.

## 7. Riferimenti

- [OR-Library, set covering](https://people.brunel.ac.uk/~mastjjb/jeb/orlib/scpinfo.html): istanze e formulazione del problema di copertura.
- [Attività di audit, Intesa Sanpaolo](https://group.intesasanpaolo.com/it/sostenibilita/governo-sostenibilita/integrita-nella-condotta-aziendale): contesto della pianificazione degli audit.
