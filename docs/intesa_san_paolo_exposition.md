# Esposizione QReduce su AWS per Intesa San Paolo

Il documento descrive tre architetture per rendere disponibile l'esperimento
**Portfolio SR** di QReduce a Intesa, con modalità di ingaggio agentica.

---

## 1. Contesto e requisiti

L'obiettivo è permettere a un utente esterno di eseguire esperimenti di
ottimizzazione portafoglio Sharpe Ratio tramite QReduce, senza accesso diretto
all'infrastruttura. L'interazione deve supportare una modalità agentica: l'utente
(o il suo assistente AI) formula richieste in linguaggio naturale o strutturato
e ottiene risultati interpretabili.

**Vincoli:**

- Limitare i costi AWS a carico del fornitore del servizio
- L'esperimento Portfolio SR non richiede upload di dati: i parametri CLI
  definiscono completamente l'istanza (numero asset, ticker, finestra temporale,
  vincoli)
- Il dataset S&P 500 è già incluso nel progetto

---

## 2. Architettura A: Amazon Bedrock Agent

In questa architettura, AWS fornisce sia l'infrastruttura di esecuzione sia
l'intelligenza agentica tramite Bedrock Agent.

### 2.1 Diagramma

```mermaid
flowchart TB
    subgraph Utente
        U[Browser / App]
    end

    subgraph AWS
        BA[Amazon Bedrock Agent]
        AG1[Action Group: configure]
        AG2[Action Group: run_experiment]
        AG3[Action Group: results]
        L[AWS Lambda]
        B[AWS Batch]
        S3[(Amazon S3)]
    end

    U -->|Chat / API| BA
    BA --> AG1
    BA --> AG2
    BA --> AG3
    AG1 --> L
    AG2 --> L
    AG3 --> L
    L -->|Avvia job| B
    L -->|Legge artifact| S3
    B -->|Scrive artifact| S3
```

### 2.2 Componenti

| Componente | Ruolo |
|------------|-------|
| **Bedrock Agent** | LLM gestito che interpreta le richieste e orchestra le azioni |
| **Action Groups** | Schema OpenAPI che definisce le operazioni disponibili |
| **Lambda** | Valida parametri, avvia job Batch, recupera risultati |
| **Batch** | Esegue il container QReduce con l'esperimento Portfolio SR |
| **S3** | Persiste gli artifact dei run |

### 2.3 Modalità di accesso per l'utente esterno

L'utente esterno può interagire con Bedrock Agent in tre modi:

| Modalità | Adatto a | Effort implementativo |
|----------|----------|----------------------|
| Console AWS | Solo sviluppatori con account AWS | Zero |
| API REST wrappata | Integrazioni programmatiche | Basso |
| Web App custom | Utenti finali non tecnici | Medio |

**API REST wrappata** (opzione raccomandata per utenti esterni):

```mermaid
flowchart LR
    subgraph Utente
        APP[Browser / App]
    end

    subgraph AWS
        APIGW[API Gateway]
        COG[Cognito]
        BA[Bedrock Agent]
    end

    APP -->|HTTPS + Token| APIGW
    APIGW --> COG
    APIGW -->|InvokeAgent| BA
```

L'utente invia messaggi via `POST` e riceve risposte in streaming:

```text
POST https://api.qreduce.example.com/chat
Authorization: Bearer <token_cognito>
Content-Type: application/json

{
  "session_id": "abc123",
  "message": "Ottimizza un portafoglio con 50 titoli"
}
```

**Web App custom**: una semplice interfaccia chat (React, Vue, HTML statico)
hostata su S3 + CloudFront che chiama l'API REST. Offre l'esperienza più
user-friendly per utenti non tecnici.

### 2.4 Flusso di interazione

1. L'utente invia un messaggio in linguaggio naturale
2. Bedrock Agent estrae l'intento e i parametri
3. L'agente invoca l'Action Group appropriato
4. Lambda costruisce il comando CLI e avvia il job Batch
5. Batch esegue l'esperimento e salva gli artifact su S3
6. Lambda recupera i risultati e li restituisce all'agente
7. L'agente sintetizza e presenta i risultati all'utente

---

## 3. Architettura B: MCP Server remoto

In questa architettura, l'utente utilizza il proprio client MCP (Claude Desktop,
Cursor, Kiro CLI, ecc.) con il proprio abbonamento LLM. AWS ospita solo il
server MCP che espone i tool QReduce.

### 3.1 Diagramma

```mermaid
flowchart TB
    subgraph Utente ["Lato utente (paga LLM)"]
        CD[Claude Desktop / Cursor / IDE]
        LLM[LLM utente]
    end

    subgraph AWS ["Lato fornitore (paga infrastruttura)"]
        APIGW[API Gateway WebSocket]
        L[Lambda MCP Server]
        B[AWS Batch]
        S3[(Amazon S3)]
    end

    CD <-->|MCP JSON-RPC| APIGW
    CD --> LLM
    APIGW <--> L
    L -->|Avvia job| B
    L -->|Legge artifact| S3
    B -->|Scrive artifact| S3
```

### 3.2 Tool MCP esposti

| Tool | Descrizione |
|------|-------------|
| `run_portfolio_sr` | Avvia un esperimento con i parametri specificati |
| `get_run_status` | Verifica lo stato di un run in esecuzione |
| `get_run_results` | Recupera i risultati di un run completato |
| `compare_runs` | Confronta due run (baseline vs riduzione) |

### 3.3 Flusso di interazione

1. L'utente configura il proprio client MCP per connettersi al server remoto
2. L'utente formula una richiesta al proprio LLM
3. L'LLM dell'utente decide quali tool invocare
4. Il client MCP invia le richieste al server MCP su AWS
5. Lambda processa le richieste e interagisce con Batch/S3
6. I risultati tornano al client MCP
7. L'LLM dell'utente sintetizza e presenta i risultati

---

## 4. Architettura C: REST API con OpenAPI (raccomandata)

In questa architettura, AWS espone una semplice API REST documentata con
OpenAPI/Swagger. L'utente può usarla in modo agentico registrandola come tool
nel proprio LLM, oppure in modo tradizionale (script, Postman, integrazione
custom).

### 4.1 Diagramma

```mermaid
flowchart TB
    subgraph Utente ["Lato utente (paga LLM)"]
        LLM[LLM con tool-use]
        HTTP[Client HTTP]
    end

    subgraph AWS ["Lato fornitore (paga infrastruttura)"]
        APIGW[API Gateway REST]
        L[AWS Lambda]
        B[AWS Batch]
        S3[(Amazon S3)]
        SW[OpenAPI / Swagger]
    end

    LLM -->|Decide chiamate| HTTP
    HTTP <-->|HTTPS| APIGW
    APIGW --> L
    APIGW -.->|Pubblica| SW
    L -->|Avvia job| B
    L -->|Legge artifact| S3
    B -->|Scrive artifact| S3
```

### 4.2 Endpoint REST

| Metodo | Endpoint | Descrizione |
|--------|----------|-------------|
| `POST` | `/runs` | Avvia un nuovo esperimento |
| `GET` | `/runs/{run_id}` | Stato di un run |
| `GET` | `/runs/{run_id}/results` | Risultati di un run completato |
| `GET` | `/runs` | Lista dei run dell'utente |

### 4.3 Schema OpenAPI (estratto)

```yaml
openapi: 3.0.3
info:
  title: QReduce Portfolio SR
  description: |
    API per ottimizzazione portafoglio Sharpe Ratio con riduzione
    del dominio combinatorio tramite MWIS.
  version: 1.0.0

servers:
  - url: https://api.qreduce.example.com/v1

paths:
  /runs:
    post:
      operationId: createRun
      summary: Avvia un esperimento portfolio SR
      requestBody:
        required: true
        content:
          application/json:
            schema:
              type: object
              required: [run_id]
              properties:
                run_id:
                  type: string
                  description: Identificativo univoco del run
                asset_count:
                  type: integer
                  minimum: 3
                  maximum: 200
                  default: 50
                max_reduction_rounds:
                  type: integer
                  minimum: 0
                  default: 0
                  description: "0 = baseline, 1+ = riduzione attiva"
                edge_mode:
                  type: string
                  enum: [near_duplicate, substitution_cliques, correlation_only]
                  default: near_duplicate
                correlation_threshold:
                  type: number
                  minimum: 0
                  maximum: 1
                  default: 0.80
                min_selected_assets:
                  type: integer
                  minimum: 0
                max_selected_assets:
                  type: integer
                  minimum: 1
                upper_bound:
                  type: number
                  minimum: 0
                  maximum: 1
                  default: 1.0
                lower_bound:
                  type: number
                  minimum: 0
                  maximum: 1
                  default: 0.0
      responses:
        '202':
          description: Run avviato

  /runs/{run_id}:
    get:
      operationId: getRunStatus
      summary: Stato di un run
      parameters:
        - name: run_id
          in: path
          required: true
          schema:
            type: string
      responses:
        '200':
          description: Stato corrente

  /runs/{run_id}/results:
    get:
      operationId: getRunResults
      summary: Risultati di un run completato
      parameters:
        - name: run_id
          in: path
          required: true
          schema:
            type: string
      responses:
        '200':
          description: Risultati dell'esperimento
```

### 4.4 Flusso di interazione agentica

1. L'utente importa lo schema OpenAPI come tool nel proprio LLM
2. L'utente formula una richiesta (es. "confronta baseline e riduzione con 80 titoli")
3. L'LLM dell'utente genera le chiamate API appropriate
4. Il client HTTP esegue le chiamate verso API Gateway
5. Lambda processa le richieste e interagisce con Batch/S3
6. Le risposte JSON tornano al client
7. L'LLM dell'utente interpreta i risultati e li presenta

---

## 5. Tabella comparativa

| Aspetto | Bedrock Agent | MCP Server | REST + OpenAPI |
|---------|---------------|------------|----------------|
| **Costo LLM** | A carico fornitore | A carico utente | A carico utente |
| **Costo infrastruttura/mese** | ~$30-70 | ~$5-20 | ~$5-20 |
| **Complessità implementativa** | Media | Media-alta | **Bassa** |
| **Requisiti per l'utente** | Nessuno | Client MCP + LLM | Client HTTP + LLM |
| **Barriera d'ingresso utente** | Bassa | Media-alta | **Bassa** |
| **Controllo esperienza utente** | Alto | Basso | Basso |
| **Standard** | Proprietario AWS | Emergente | **Consolidato** |
| **Compatibilità client** | Solo Bedrock | Client MCP | **Qualsiasi** |
| **Vendor lock-in** | Alto | Basso | **Nessuno** |
| **Time-to-market** | Medio | Lungo | **Breve** |
| **Manutenzione** | AWS gestisce agente | Gestire protocollo MCP | Solo API standard |

---

## 6. Raccomandazione

**L'architettura C (REST + OpenAPI) è raccomandata** per i seguenti motivi:

1. **Costi minimi**: nessun costo LLM, solo infrastruttura di base
2. **Semplicità**: pattern consolidato API Gateway + Lambda + Batch
3. **Universalità**: qualsiasi client può consumare l'API, agentico o meno
4. **Nessun lock-in**: standard HTTP/REST, portabile su qualsiasi cloud
5. **Flessibilità**: l'utente decide come integrare (LLM, script, UI custom)

Le architetture A e B restano valide per casi specifici:

- **Bedrock Agent**: per offrire un'esperienza chiavi-in-mano a utenti non tecnici,
  accettando costi LLM più elevati
- **MCP Server**: se si prevede un'utenza già dotata di client MCP e si vogliono
  sfruttare funzionalità specifiche del protocollo (risorse, prompt templates)

---

## 7. Stima dei costi (100 run/mese)

| Servizio | Bedrock Agent | MCP Server | REST + OpenAPI |
|---|---|---|---|
| Bedrock LLM | 20-50 USD | n/a | n/a |
| API Gateway | 1 USD | 1 USD | 1 USD |
| Lambda | 1 USD | 1 USD | 1 USD |
| Batch (Fargate Spot) | 5-15 USD | 5-15 USD | 5-15 USD |
| S3 | 1 USD | 1 USD | 1 USD |
| **Totale** | **30-70 USD** | **5-20 USD** | **5-20 USD** |

