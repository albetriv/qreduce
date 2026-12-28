/-
RuntimeLog: fase logging per il verificatore Lean.

Il logger legge la configurazione da un JSON esterno (variabile d'ambiente
QREDUCE_LEAN_LOG_CONFIG o default relativo al binario) e scrive eventi su file.
Non interferisce con il protocollo JSON stdin/stdout del REPL.
-/
import Lean.Data.Json

namespace RuntimeLog

/-- Livelli di log supportati. -/
inductive Level where
  | trace
  | debug
  | info
  | warn
  | error
  deriving Repr, BEq

instance : ToString Level where
  toString
    | .trace => "TRACE"
    | .debug => "DEBUG"
    | .info => "INFO"
    | .warn => "WARN"
    | .error => "ERROR"

/-- Parsea il livello dal JSON (case-insensitive). -/
def Level.fromString (s : String) : Option Level :=
  match s.toLower with
  | "trace" => some .trace
  | "debug" => some .debug
  | "info" => some .info
  | "warn" => some .warn
  | "error" => some .error
  | _ => none

def Level.priority : Level → Nat
  | .trace => 0
  | .debug => 1
  | .info => 2
  | .warn => 3
  | .error => 4

/-- Configurazione letta dal JSON. -/
structure Config where
  level : Level
  filePath : System.FilePath
  deriving Repr

/-- Stato del logger inizializzato. -/
structure State where
  config : Config
  handle : IO.FS.Handle

/-- Logger opzionale: None se la configurazione non è disponibile o invalida. -/
abbrev Logger := Option (IO.Ref State)

/-- Timestamp ISO 8601 con millisecondi. -/
private def isoTimestamp : IO String := do
  -- Usa il tempo di sistema in secondi, format semplificato
  let now ← IO.monoMsNow
  -- Fallback a timestamp monotono se non disponibile l'orologio reale
  return s!"T+{now}ms"

/-- Formatta un evento di log come JSON compatto (una riga). -/
private def formatEvent (level : Level) (phase : String) (op : String)
    (requestId : Option Nat) (durationMs : Option Nat) (extra : List (String × Lean.Json)) : Lean.Json :=
  let base := [
    ("level", Lean.Json.str (toString level)),
    ("phase", Lean.Json.str phase),
    ("op", Lean.Json.str op)
  ]
  let withId := match requestId with
    | some id => base ++ [("requestId", Lean.Json.num id)]
    | none => base
  let withDuration := match durationMs with
    | some ms => withId ++ [("durationMs", Lean.Json.num ms)]
    | none => withId
  Lean.Json.mkObj (withDuration ++ extra)

/-- Scrive un evento nel log se il livello è abilitato. -/
def log (logger : Logger) (level : Level) (phase : String) (op : String)
    (requestId : Option Nat := none) (durationMs : Option Nat := none)
    (extra : List (String × Lean.Json) := []) : IO Unit := do
  match logger with
  | none => pure ()
  | some ref => do
    let state ← ref.get
    if level.priority >= state.config.level.priority then
      let ts ← isoTimestamp
      let event := formatEvent level phase op requestId durationMs (("ts", Lean.Json.str ts) :: extra)
      state.handle.putStrLn event.compress
      state.handle.flush

/-- Scrive un evento info. -/
def info (logger : Logger) (phase : String) (op : String)
    (requestId : Option Nat := none) (durationMs : Option Nat := none)
    (extra : List (String × Lean.Json) := []) : IO Unit :=
  log logger .info phase op requestId durationMs extra

/-- Scrive un evento debug. -/
def debug (logger : Logger) (phase : String) (op : String)
    (requestId : Option Nat := none) (durationMs : Option Nat := none)
    (extra : List (String × Lean.Json) := []) : IO Unit :=
  log logger .debug phase op requestId durationMs extra

/-- Scrive un evento warn. -/
def warn (logger : Logger) (phase : String) (op : String)
    (requestId : Option Nat := none) (extra : List (String × Lean.Json) := []) : IO Unit :=
  log logger .warn phase op requestId none extra

/-- Scrive un evento error. -/
def error (logger : Logger) (phase : String) (op : String)
    (requestId : Option Nat := none) (extra : List (String × Lean.Json) := []) : IO Unit :=
  log logger .error phase op requestId none extra

/-- Parsea la configurazione dal JSON. -/
private def parseConfig (json : Lean.Json) (configDir : System.FilePath) : Except String Config := do
  let levelStr ← json.getObjValAs? String "level"
  let level ← match Level.fromString levelStr with
    | some l => pure l
    | none => throw s!"invalid log level: {levelStr}"
  let fileStr ← json.getObjValAs? String "file"
  -- Il percorso è relativo alla directory del JSON
  let filePath := if (System.FilePath.mk fileStr).isAbsolute then
    System.FilePath.mk fileStr
  else
    configDir / fileStr
  return { level, filePath }

/-- Assicura che la directory di destinazione del log esista. -/
private def ensureLogDir (path : System.FilePath) : IO Unit := do
  if let some parent := path.parent then
    -- Crea ricorsivamente la directory se non esiste
    IO.FS.createDirAll parent

/-- Calcola il percorso di default del JSON di configurazione dal binario. -/
private def defaultConfigPath (exePath : System.FilePath) : System.FilePath :=
  -- Layout previsto: lean/.lake/build/bin/repl
  -- Risaliamo a: lean/../../data/config/lean-logging.json
  -- cioè: bin -> build -> .lake -> lean -> root -> data/config
  let binDir := exePath.parent.getD "."
  binDir / ".." / ".." / ".." / ".." / "data" / "config" / "lean-logging.json"

/-- Carica il contenuto di un file di configurazione. -/
private def loadConfigFile (path : System.FilePath) : IO (Except String Config) := do
  let content ← IO.FS.readFile path
  let configDir := path.parent.getD "."
  match Lean.Json.parse content with
  | .ok json => return parseConfig json configDir
  | .error msg => return .error s!"JSON parse error: {msg}"

/-- Scrive una diagnostica di avvio su stderr (non su stdout per non rompere il protocollo). -/
private def diagnostic (msg : String) : IO Unit := do
  IO.eprintln s!"[RuntimeLog] {msg}"

/-- Inizializza il logger secondo la precedenza del piano:
    1. QREDUCE_LEAN_LOG_CONFIG se valorizzata
    2. Default relativo al binario
    3. Nessun logging se non disponibile -/
def init : IO Logger := do
  -- 1. Controlla la variabile d'ambiente
  let envVar := "QREDUCE_LEAN_LOG_CONFIG"
  match (← IO.getEnv envVar) with
  | some configPath =>
    -- Override esplicito: deve funzionare o segnalare errore
    let path := System.FilePath.mk configPath
    if !(← path.pathExists) then
      diagnostic s!"{envVar} set to '{configPath}' but file not found"
      return none
    match (← loadConfigFile path) with
    | .ok config =>
      match (← initWithConfig config) with
      | some logger => return some logger
      | none =>
        diagnostic s!"failed to open log file: {config.filePath}"
        return none
    | .error msg =>
      diagnostic s!"invalid config from {envVar}: {msg}"
      return none
  | none =>
    -- 2. Prova il default relativo al binario
    let exePath ← IO.appPath
    let defaultPath := defaultConfigPath exePath
    if !(← defaultPath.pathExists) then
      -- Nessuna configurazione disponibile, verifica prosegue senza logging
      return none
    match (← loadConfigFile defaultPath) with
    | .ok config =>
      match (← initWithConfig config) with
      | some logger => return some logger
      | none =>
        -- Default non funzionante: silenzioso, prosegue senza logging
        return none
    | .error _ =>
      -- Default invalido: silenzioso, prosegue senza logging
      return none
where
  initWithConfig (config : Config) : IO (Option (IO.Ref State)) := do
    try
      ensureLogDir config.filePath
      let handle ← IO.FS.Handle.mk config.filePath .append
      let state : State := { config, handle }
      let ref ← IO.mkRef state
      return some ref
    catch _ =>
      return none

/-- Chiude il logger (flush finale). -/
def close (logger : Logger) : IO Unit := do
  match logger with
  | none => pure ()
  | some ref => do
    let state ← ref.get
    state.handle.flush

end RuntimeLog
