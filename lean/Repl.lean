import MVJson

open Lean

-- LeanInteract run_dict frames each JSON object with a blank line. No Lean
-- commands, paths or environment handles are accepted from the client.
private def dispatch (line : String) : Except String Json := do
  let request ← Json.parse line
  let id ← request.getObjValAs? Nat "id"
  let op ← request.getObjValAs? String "op"
  let result ← match op with
    | "version" => pure (toJson MVJson.version)
    | "check" | "reference" =>
      match request.getObjVal? "certificate" >>= (fun j => MVJson.response j (op == "check")) with
      | .ok reply => pure reply
      | .error msg => pure (Json.mkObj [("error", toJson msg)])
    | _ => throw "unknown request"
  return Json.mkObj [("id", toJson id), ("result", result)]

def main : IO Unit := do
  let input ← IO.getStdin
  let output ← IO.getStdout
  repeat
    let line ← input.getLine
    if line.isEmpty then break
    if line == "\n" || line == "\r\n" then continue
    let reply := match dispatch line with
      | .ok result => result
      | .error msg => Json.mkObj [("error", toJson msg)]
    output.putStr (reply.compress ++ "\n\n")
    output.flush