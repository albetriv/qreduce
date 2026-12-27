import ScaledGram
import RuntimeLog
import Lean.Data.Json

open Lean Portfolio

namespace MVJson

def version := "qreduce-mv/1 lean/" ++ Lean.versionString

private def rational (j : Json) : Except String Rat := do
  let [n, d] := (← j.getStr?).splitOn "/" | throw "expected numerator/denominator"
  let some num := n.toInt? | throw "invalid numerator"
  let some den := d.toNat? | throw "invalid denominator"
  if den = 0 then throw "zero denominator"
  return Rat.divInt num den

private def vector (n : Nat) (j : Json) : Except String (Vec Rat) := do
  let a ← j.getArr?
  if a.size != n then throw "vector length mismatch"
  let values ← a.mapM rational
  return fun i => values.getD i 0

private def matrix (n : Nat) (j : Json) : Except String (Mat Rat) := do
  let a ← j.getArr?
  if a.size != n then throw "matrix length mismatch"
  let rows ← a.mapM (vector n)
  return fun i => rows.getD i (fun _ => 0)

-- A common denominator is a performance hint only. The kernel-checked
-- decision procedure verifies the scaled entries or uses rational arithmetic.
private def scaledFactor (n : Nat) (f : Mat Rat) : Mat Int × Int := Id.run do
  let mut den := 1
  for i in [:n] do
    for k in [:n] do
      den := Nat.lcm den (f i k).den
      if den.log2 > 4096 then return (fun _ _ => 0, 0)
  let rows := Array.ofFn fun i : Fin n => Array.ofFn fun k : Fin n =>
    let a := f i.val k.val
    a.num * (Int.ofNat (den / a.den))
  return (fun i k => (rows.getD i #[]).getD k 0, den)

/-- Decodifica il certificato JSON in strutture Lean per la verifica. -/
private def decodeCertificate (j : Json) : Except String
    (Model Rat × Point Rat × Dual Rat × List Nat × String × Rat × Rat × Rat × Rat × Rat × Nat) := do
  let str := fun k => j.getObjValAs? String k
  if (← str "model") != "portfolio-mv/1:minimize:original" then throw "unsupported model"
  let ids ← j.getObjValAs? (List String) "assets"
  let n := ids.length
  if n == 0 || !ids.Nodup then throw "invalid asset ids"
  let scalar := fun k => j.getObjVal? k >>= rational
  let vec := fun k => j.getObjVal? k >>= vector n
  let mat := fun k => j.getObjVal? k >>= matrix n
  let p : Model Rat := ⟨List.range n, ← mat "covariance", ← vec "mu", ← scalar "risk",
    ← vec "lo", ← vec "hi", ← scalar "kmin", ← scalar "kmax"⟩
  if p.risk <= 0 then throw "invalid risk"
  let s : Point Rat := ⟨← vec "x", ← vec "delta"⟩
  let d : Dual Rat := ⟨← mat "factor", ← scalar "intercept", ← vec "slope", ← scalar "price",
    ← scalar "alpha", ← scalar "beta", ← vec "offset", ← vec "bonus"⟩
  let excluded ← j.getObjValAs? (List Nat) "excluded"
  if !excluded.Nodup then throw "duplicate exclusion"
  let target ← str "target"
  if target != "domain" && target != "solution" then throw "invalid target"
  let domain ← scalar "domainLoss"
  let solution ← scalar "solutionLoss"
  let budget ← scalar "budget"
  if budget < 0 then throw "negative budget"
  let ub ← scalar "ub"
  let lb ← scalar "lb"
  return (p, s, d, excluded, target, domain, solution, budget, ub, lb, n)

/-- Prepara il fattore scalato se richiesto (operazione che può essere costosa). -/
private def prepareScaledFactor (n : Nat) (d : Dual Rat) (useScaled : Bool) : Mat Int × Int :=
  if useScaled then scaledFactor n d.factor else (fun _ _ => 0, 0)

/-- Esegue la verifica matematica del certificato. -/
private def runCheck (p : Model Rat) (s : Point Rat) (d : Dual Rat) (excluded : List Nat)
    (ub lb domain solution threshold : Rat) (onSolution : Bool)
    (useScaled : Bool) (m : Mat Int) (den : Int) : Bool :=
  if useScaled then
    checkScaled p s d excluded ub lb domain solution threshold onSolution m den
  else
    check p s d excluded ub lb domain solution threshold onSolution

/-- Risponde a una richiesta di verifica con logging degli eventi di fase. -/
def response (input : Json) (scaled := false) (logger : RuntimeLog.Logger := none)
    (requestId : Option Nat := none) : IO Json := do
  let op := if scaled then "check" else "reference"

  -- Fase 1: Decodifica del certificato
  let decodeStart ← IO.monoMsNow
  RuntimeLog.debug logger "decode_start" op requestId
  let decoded := decodeCertificate input
  let decodeEnd ← IO.monoMsNow
  let decodeDuration := decodeEnd - decodeStart

  match decoded with
  | .error msg =>
    RuntimeLog.info logger "decode_error" op requestId (some decodeDuration)
      (extra := [("error", toJson msg)])
    return Json.mkObj [("error", toJson msg)]
  | .ok (p, s, d, excluded, target, domain, solution, budget, ub, lb, n) =>
    RuntimeLog.debug logger "decode_done" op requestId (some decodeDuration)
      (extra := [("assets", toJson n), ("excluded", toJson excluded.length), ("target", toJson target)])

    -- Fase 2: Preparazione fattore scalato (se richiesto)
    let scaleStart ← IO.monoMsNow
    if scaled then
      RuntimeLog.debug logger "scale_start" op requestId
    let (m, den) := prepareScaledFactor n d scaled
    let scaleEnd ← IO.monoMsNow
    let scaleDuration := scaleEnd - scaleStart
    if scaled then
      RuntimeLog.debug logger "scale_done" op requestId (some scaleDuration)

    -- Fase 3: Verifica matematica
    let loss := if target == "solution" then solution else domain
    let sufficient := decide (loss ≤ budget)
    let threshold := if sufficient then budget else loss
    let onSolution := target == "solution"

    let checkStart ← IO.monoMsNow
    RuntimeLog.info logger "check_start" op requestId
      (extra := [("scaled", toJson scaled), ("target", toJson target)])
    let checked := runCheck p s d excluded ub lb domain solution threshold onSolution scaled m den
    let checkEnd ← IO.monoMsNow
    let checkDuration := checkEnd - checkStart

    -- Verdetto
    let accepted := checked && sufficient
    RuntimeLog.info logger "verdict" op requestId (some checkDuration)
      (extra := [("accepted", toJson accepted), ("valid", toJson checked), ("sufficient", toJson sufficient)])

    return Json.mkObj [("accepted", toJson accepted), ("valid", toJson checked),
      ("version", toJson version)]

end MVJson