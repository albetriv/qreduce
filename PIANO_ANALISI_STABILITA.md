# Piano di analisi della stabilità dei portfolio

## Obiettivo

Individuare esempi favorevoli per le famiglie `portfolio-mv` e `portfolio-sr`
e rappresentare con grafici come cambiano i risultati al variare di alcuni
parametri. L'analisi è una piccola esplorazione guidata, non uno studio
statistico completo.

## 1. Ricerca delle configurazioni favorevoli

La ricerca va eseguita **manualmente tramite la skill
`qreduce-advantage-search`**, separatamente per ciascuna famiglia e
configurazione. Non va incorporata come ricerca automatica nel notebook.

L'obiettivo è trovare due configurazioni per `portfolio-mv` e due per
`portfolio-sr`. Per ciascuna, confrontare la pipeline con riduzione con una
baseline classica sulla stessa istanza, verificando l'ammissibilità sul
problema originale, l'obiettivo e la dimensione effettiva del residuo.

Criteri iniziali, modificabili se necessario:

- riduzione di almeno il 50% delle variabili logiche libere totali,
  considerando le categorie effettivamente confrontabili;
- peggioramento dell'obiettivo rispetto alla baseline non superiore all'1%,
  con tolleranza assoluta `1e-8`;
- entrambe le soluzioni ammissibili sul problema originale.

Se l'obiettivo della baseline è vicino a zero, usare il confronto assoluto.
Se la baseline non certifica l'ottimo, identificarla come riferimento empirico
e riportare status ed eventuale gap. Documentare parametri, seed, risultati e
criteri usati. Se la ricerca limitata non trova abbastanza casi, riportare i
migliori tentativi e le ragioni del mancato superamento dei criteri, senza
presentarli come successi.

## 2. Variazione dei parametri

Partire da un parametro alla volta, con circa cinque valori attorno a ciascuna
configurazione favorevole, mantenendo invariato il resto. Il primo candidato è
`--correlation-threshold`, che interviene nella costruzione del grafo.

Le due famiglie non interpretano necessariamente la soglia allo stesso modo:
in `portfolio-mv` riguarda la correlazione assoluta, in `portfolio-sr` quella
con segno. Non confrontare automaticamente valori uguali come se avessero lo
stesso significato.

Valutare un secondo parametro solo dopo il primo sweep. Se la variazione cambia
il problema originale, ad esempio cambiando la cardinalità, rieseguire la
baseline sulla corrispondente istanza e con i corrispondenti vincoli.

## 3. Notebook e grafici

Per ciascuna configurazione rappresentare rispetto al parametro variato:

1. la percentuale di riduzione delle variabili logiche libere;
2. lo scostamento dell'obiettivo dalla baseline, evidenziando run falliti o
   soluzioni non ammissibili.

Accompagnare i grafici con una tabella essenziale di status, obiettivi e
conteggi originali e residui. Aggiungere i tempi solo se disponibili e
confrontabili, senza renderli un requisito iniziale. La riduzione dimensionale
non dimostra di per sé un vantaggio temporale o quantistico.

Riutilizzare, dove possibile, i notebook e i loader esistenti. Le esecuzioni e
la logica riutilizzabile di aggregazione devono rimanere nei moduli Python;
i notebook caricano artifact già prodotti e si limitano a chiamate,
visualizzazioni e spiegazioni.

## 4. Sequenza operativa

1. Verificare solver, dati e parametri disponibili localmente e definire un
   budget di ricerca ragionevole.
2. Cercare manualmente con `qreduce-advantage-search` e verificare fino a due
   configurazioni favorevoli per ciascuna famiglia.
3. Eseguire uno sweep limitato della soglia di correlazione attorno ai casi
   trovati.
4. Riutilizzare gli strumenti esistenti e aggiungere soltanto la logica Python
   e le visualizzazioni mancanti.
5. Verificare risultati, grafici e riproducibilità, presentando gli esempi
   come casi selezionati e non come prova di comportamento generale.