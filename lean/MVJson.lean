import ScaledGram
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

private def verify (j : Json) (scaled : Bool) : Except String (Bool × Bool) := do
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
  let loss := if target == "solution" then solution else domain
  let sufficient := decide (loss ≤ budget)
  -- A valid, weaker claim still carries information, never compliance.
  let ub ← scalar "ub"
  let lb ← scalar "lb"
  let threshold := if sufficient then budget else loss
  let checked := if scaled then
      let (m, den) := scaledFactor n d.factor
      checkScaled p s d excluded ub lb domain solution threshold (target == "solution") m den
    else check p s d excluded ub lb domain solution threshold (target == "solution")
  return (checked && sufficient, checked)

def response (input : Json) (scaled := false) : Except String Json := do
  let (accepted, validEvidence) ← verify input scaled
  return Json.mkObj [("accepted", toJson accepted), ("valid", toJson validEvidence),
    ("version", toJson version)]

end MVJson