# Piano: logging del verificatore Lean

Stato: piano concordato, non ancora implementato.

## Obiettivo e perimetro

Rendere visibili le fasi del verificatore Portfolio MV mentre il REPL gira. Il logger vive in Lean, legge un JSON esterno e scrive direttamente su file. Python non cattura né inoltra eventi; il protocollo JSON su `stdin` e `stdout` resta invariato.

Non sono previsti aggiornamenti a tempo, percentuali o contatori di righe. Se il checker impiega mezz'ora, il log mostra subito l'inizio del controllo ma non aggiunge eventi fino al verdetto. `check`, `checkScaled` e le prove esistenti restano invariati: si strumentano solo i confini delle fasi.

## Configurazione e precedenza

1. **Override facoltativo:** se `QREDUCE_LEAN_LOG_CONFIG` è valorizzata, il REPL carica il JSON indicato dal percorso assoluto. Se il file non esiste, è invalido o il log non si può aprire, segnala una diagnostica di avvio senza ripiegare in silenzio e senza scrivere su `stdout`.
2. **Default automatico:** altrimenti il REPL cerca `data/config/lean-logging.json` nel checkout associato al proprio eseguibile. Ricava la radice dalla posizione del binario nel layout previsto (`lean/.lake/build/bin/repl`, o `repl.exe` su Windows), non dalla directory di lavoro. Se il default non è disponibile, ad esempio per un REPL esterno al checkout, la verifica prosegue senza logging.

Contenuto iniziale proposto per il JSON di default:

```json
{
  "level": "info",
  "file": "../../logs/lean-verifier.log"
}
```

Il percorso `file`, se relativo, è interpretato rispetto alla directory del JSON. Il log è distinto da `qreduce.log`, che resta gestito da Python con la propria configurazione e rotazione.

**Chi imposta l'override:** chi avvia QReduce, e solo se vuole usare un JSON diverso. Il valore si può impostare una volta nell'ambiente dello script di avvio, della UI, del job CI o del servizio, prima di avviare il launcher. Il REPL eredita quell'ambiente e legge il valore una volta all'avvio. Per l'uso normale non si passa nulla; per cambiare il livello o il file di output locali basta modificare il JSON di default. La variabile Python `QREDUCE_LOG_CONFIG` non viene riutilizzata. Un eventuale flag per il singolo run è fuori dal perimetro iniziale.

## Interventi previsti

1. **Logger Lean.** Aggiungere un modulo `RuntimeLog` senza dipendenze esterne. Inizializzarlo in `Repl.main`: validare la configurazione, predisporre la directory di destinazione e aprire il file in append. Scrivere un evento per riga e fare `flush` dopo ogni scrittura, così il file si può seguire con `tail -f` durante il run.
2. **Eventi di fase.** Registrare la decodifica del certificato, la preparazione del fattore scalato quando prevista, l'inizio del controllo matematico e il verdetto. Includere ID richiesta, operazione, fase e, al termine di ciascuna fase, durata monotona. Non registrare il payload del certificato né i dati del portafoglio. Distinguere il completamento tecnico dalla validità e dall'accettazione del certificato.
3. **Integrazione minima.** Separare in `MVJson` solo le fasi necessarie per collocare gli eventi prima e dopo le operazioni esistenti. Non introdurre nuove implementazioni del controllo matematico e non modificare l'avvio del REPL da Python. Aggiornare la guida Portfolio MV al momento dell'implementazione.

## Criteri di accettazione

- Il default funziona senza variabili d'ambiente anche se il REPL parte da una directory di lavoro diversa. Un override valido ha precedenza; uno non valido è diagnosticato; senza configurazione disponibile la verifica resta operativa.
- Il log è scritto in append e un evento di inizio controllo è leggibile sul file **prima** che il REPL consegni il verdetto. Non compaiono aggiornamenti periodici.
- Con logger attivo o disattivo, le stesse richieste producono le stesse risposte JSON, con lo stesso framing e gli stessi esiti, inclusi `check`, `reference` e le richieste non valide.
- Compilare con `lake build` ed eseguire i test di certificazione esistenti e quelli di configurazione e scrittura del log. Non sono previste nuove prove matematiche.