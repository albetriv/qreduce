import MVJson
import RuntimeLog

open Lean

-- LeanInteract run_dict frames each JSON object with a blank line. No Lean
-- commands, paths or environment handles are accepted from the client.
private def dispatch (line : String) (logger : RuntimeLog.Logger) : IO Json := do
  match Json.parse line with
  | .error msg => return Json.mkObj [("error", toJson msg)]
  | .ok request =>
    match request.getObjValAs? Nat "id", request.getObjValAs? String "op" with
    | .ok id, .ok op =>
      let result ← match op with
        | "version" => pure (toJson MVJson.version)
        | "check" | "reference" =>
          match request.getObjVal? "certificate" with
          | .ok certJson =>
            MVJson.response certJson (op == "check") logger (some id)
          | .error msg => pure (Json.mkObj [("error", toJson msg)])
        | _ => pure (Json.mkObj [("error", toJson "unknown request")])
      return Json.mkObj [("id", toJson id), ("result", result)]
    | .error msg, _ => return Json.mkObj [("error", toJson msg)]
    | _, .error msg => return Json.mkObj [("error", toJson msg)]

def main : IO Unit := do
  -- Inizializza il logger secondo la precedenza del piano
  let logger ← RuntimeLog.init
  RuntimeLog.info logger "startup" "repl" (extra := [("version", toJson MVJson.version)])

  let input ← IO.getStdin
  let output ← IO.getStdout
  repeat
    let line ← input.getLine
    if line.isEmpty then break
    if line == "\n" || line == "\r\n" then continue
    let reply ← dispatch line logger
    output.putStr (reply.compress ++ "\n\n")
    output.flush

  RuntimeLog.info logger "shutdown" "repl"
  RuntimeLog.close logger