# QReduce - Stato di implementazione

Le [specifiche](../specifications.md) definiscono requisiti, garanzie e
criteri di accettazione. Questa pagina riassume lo stato di implementazione;
la presenza di un requisito nelle specifiche non implica che sia disponibile.
Le valutazioni delle milestone sono basate sulle verifiche documentate in
precedenza, non costituiscono una nuova esecuzione dei test.

## Milestone storiche

Le milestone M01–M09 descrivono le tappe della prima implementazione. La
tabella indica dove cercare oggi i relativi componenti, non riesegue le
verifiche storiche:

| ID | Ambito | Evidenze nel repository |
| --- | --- | --- |
| M01 | Fondazioni, Python 3.12 e packaging | `pyproject.toml`, test di indipendenza runtime |
| M02 | Configurazione, contratti, stati e provenance | `src/qreduce/reduction/`, `src/qreduce/domains/`, `src/qreduce/experiments/configuration.py` |
| M03 | Grafo MWIS, QUBO, Ising e diagnostica esatta | `src/qreduce/mwis/`, `tests/mwis/` |
| M04 | Contratti e backend MWIS | `src/qreduce/solving/mwis/`, test dei backend e capability |
| M05 | Riduzione di un round e fixing | `src/qreduce/reduction/`, test di selezione |
| M06 | Solve residuo, post-check e portfolio | `src/qreduce/solving/residual/`, `src/qreduce/experiments/portfolio_mv/` |
| M07 | Runner, artifact e notebook | `src/qreduce/experiments/runner.py`, `artifacts.py`, notebook e test |
| M08 | Multi-round e recovery | `src/qreduce/experiments/workflow_rounds.py`, `src/qreduce/experiments/recovery.py` |
| M09 | Orchestrazione end-to-end e baseline classica | `src/qreduce/experiments/runner.py`, `src/qreduce/experiments/workflow.py` |

## Modalità e limiti

`qreduce.reduction.run_reduction` esegue un round e restituisce una proposta
con dominio candidato, manifest dei fissaggi e diagnostica. `ReductionConfig`
e `ReductionAdapter` non richiedono un solver del residuo; il core non deve
importare né il residuo né gli esperimenti.

Negli esperimenti, `run_experiment` delega il workflow all'orchestratore
interno `run_workflow`. `ExperimentConfig` configura il percorso end-to-end;
`ExperimentWorkflowResult` separa la proposta di riduzione dagli esiti del
solve e della verifica. `max_reduction_rounds` seleziona baseline senza MWIS
(zero), single-pass (uno) o multi-round (più di uno). È un massimo, non un
numero fisso di esecuzioni. Il recovery può ampliare il dominio nello stesso
round senza un nuovo job MWIS; non riattiva item esclusi in round precedenti.

La riduzione costruisce un dominio candidato, non la soluzione finale. Il
solve residuo e il post-check verificano i vincoli del problema originale;
l'ottimalità del residuo dopo fixing euristico non certifica quella originale.
Il modello classico corrente supporta MILP e MIQP con vincoli lineari;
altre forme richiedono riformulazioni o estensioni esplicite.

Gli esperimenti del repository sono esclusi dal wheel e pubblicano artifact;
i notebook li leggono e usano logica definita nei moduli Python. Le verifiche
storiche e le precedenti schede delle milestone sono nella cronologia Git.

## Migrazione Pasqal MWIS

I backend `pasqal_local` e `pasqal_cloud_emulator` implementano la
compilazione pesata DMM della QUBO canonica e la verifica di fedeltà dei
minimi prima del campionamento. La verifica fallisce quando non è possibile
enumerare gli stati entro il limite previsto. Il cloud usa solo `EMU_FREE`,
senza fallback non pesato; il percorso hardware Pasqal è stato rimosso.

Le verifiche locali di compilazione non costituiscono una prova remota
end-to-end. Per dettagli e limiti si veda [integrazione Pasqal](pasqal-integration.md).

## Capacità e verifiche ulteriori

La disponibilità dei backend dipende da dipendenze, capability e ambiente.
Per il backend neutral-atom si vedano [integrazione Pasqal](pasqal-integration.md)
e i limiti delle singole CLI. Altre estensioni e
benchmark opzionali sono descritti nelle specifiche: non sono requisiti
implementati solo perché vi compaiono.

Le verifiche su hardware remoto richiedono accesso e autorizzazioni
esplicite e non sono sostituite dai test con trasporto simulato.