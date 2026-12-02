# Offline portfolio artifact identity

`qreduce.experiments.portfolio_mv.identity` compares saved, single-round
portfolio reduction runs without accessing a provider. `portfolio_identity(path)`
loads a published run through the experiment artifact hash validator, checks
round zero, asset and node order, and reconstructs the standard MWIS QUBO from
the saved weighted graph. It returns versioned SHA-256 digests of the complete
original problem, graph (including policy and reasons), and canonical QUBO.
`require_matching_identity(reference, candidate)` raises `ValueError` on a
mismatch. Invalid or missing artifacts also raise an error.

```python
from qreduce.experiments.portfolio_mv.identity import (
    portfolio_identity, require_matching_identity,
)

reference = portfolio_identity("outputs/portfolio_mv/ptf_12_reduce_aer")
candidate = portfolio_identity("outputs/portfolio_mv/ptf_12_reduce_qpu")
require_matching_identity(reference, candidate)
```

Paths are examples and require locally published artifacts. Choose and protect
the reference independently: hashes provide content comparison, not provenance
or authentication. Identity does not establish that a run is PTF12 on its own,
nor compare reduction settings, residual solve policy, or execution results.
It implements no AWS functionality. The dedicated Portfolio MV Braket workflow
uses it as a local gate before submitting a job.
The classical-only baseline has no round-zero MWIS and is not accepted by this
function.
