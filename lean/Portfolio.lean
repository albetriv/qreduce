import QReduce

namespace Portfolio
open Lean.Grind
open QReduce

variable {R : Type} [CommRing R]

abbrev Vec (R : Type) := Nat → R
abbrev Mat (R : Type) := Nat → Nat → R

def total (ids : List Nat) (v : Vec R) := (ids.map v).sum

theorem scale (ids : List Nat) (f : Vec R) (a : R) :
    total ids (fun i => a * f i) = a * total ids f := by
  induction ids with
  | nil => simp [total]; grind
  | cons i l ih => simp only [total, List.map_cons, List.sum_cons] at *; grind

theorem plus (ids : List Nat) (f g : Vec R) :
    total ids (fun i => f i + g i) = total ids f + total ids g := by
  induction ids with
  | nil => simp [total]; grind
  | cons i l ih => simp only [total, List.map_cons, List.sum_cons] at *; grind

theorem swap (rows cols : List Nat) (f : Mat R) :
    total rows (fun i => total cols (f i)) = total cols (fun j => total rows (fun i => f i j)) := by
  induction rows with
  | nil =>
    change (0 : R) = total cols (fun _ => 0)
    induction cols with
    | nil => rfl
    | cons j l ih => simp only [total, List.map_cons, List.sum_cons] at *; grind
  | cons i l ih =>
    change total cols (f i) + total l (fun k => total cols (f k)) =
      total cols (fun j => f i j + total l (fun k => f k j))
    rw [ih, plus]

variable [LE R] [LT R] [Std.IsLinearOrder R] [Std.LawfulOrderLT R] [OrderedRing R]

theorem mono (ids : List Nat) {f g : Vec R} (h : ∀ i ∈ ids, f i ≤ g i) :
    total ids f ≤ total ids g := by
  induction ids with
  | nil => simp [total]; grind
  | cons i l ih =>
    have a := h i (by simp)
    have b := ih (fun j hj => h j (by simp [hj]))
    change f i + total l f ≤ g i + total l g
    grind

theorem nonneg (ids : List Nat) (v : Vec R) (h : ∀ i ∈ ids, 0 ≤ v i) : 0 ≤ total ids v := by
  induction ids with
  | nil => change (0 : R) ≤ 0; grind
  | cons i l ih =>
    have a := h i (by simp)
    have b := ih (fun j hj => h j (by simp [hj]))
    change 0 ≤ v i + total l v
    grind

def quad (ids : List Nat) (x : Vec R) (q : Mat R) :=
  total ids (fun i => x i * total ids (fun j => x j * q i j))

def gram (ids : List Nat) (f : Mat R) (i j : Nat) := total ids (fun k => f i k * f j k)

theorem gram_nonneg (ids : List Nat) (x : Vec R) (f : Mat R) :
    0 ≤ quad ids x (gram ids f) := by
  let v := fun k => total ids (fun i => x i * f i k)
  have row (i : Nat) : total ids (fun j => x j * gram ids f i j) =
      total ids (fun k => v k * f i k) := by
    have eq (j : Nat) : x j * gram ids f i j = total ids (fun k => f i k * (x j * f j k)) := by
      unfold gram
      rw [← scale]
      congr 1; funext k; grind
    simp only [eq]
    rw [swap ids ids (fun j k => f i k * (x j * f j k))]
    congr 1; funext k; rw [scale]; unfold v; grind
  unfold quad
  simp only [row]
  have eq (i : Nat) : x i * total ids (fun k => v k * f i k) =
      total ids (fun k => v k * (x i * f i k)) := by
    rw [← scale]; congr 1; funext k; grind
  simp only [eq]
  rw [swap ids ids (fun i k => v k * (x i * f i k))]
  apply nonneg
  intro k _
  rw [scale]
  change 0 ≤ v k * v k
  have sign : 0 ≤ v k ∨ 0 ≤ -v k := by grind
  rcases sign with pos | neg
  · exact OrderedRing.mul_nonneg pos pos
  · have := OrderedRing.mul_nonneg neg neg; grind

structure Model (R : Type) where
  ids : List Nat
  covariance : Mat R
  mu : Vec R
  risk : R
  lo : Vec R
  hi : Vec R
  kmin : R
  kmax : R

structure Point (R : Type) where
  x : Vec R
  delta : Vec R

structure Dual (R : Type) where
  factor : Mat R
  intercept : R
  slope : Vec R
  price : R
  alpha : R
  beta : R
  offset : Vec R

def objective (p : Model R) (s : Point R) :=
  p.risk * quad p.ids s.x p.covariance - total p.ids (fun i => s.x i * p.mu i)

def feasible (p : Model R) (s : Point R) : Prop :=
  total p.ids s.x = 1 ∧ p.kmin ≤ total p.ids s.delta ∧ total p.ids s.delta ≤ p.kmax ∧
  ∀ i ∈ p.ids, 0 ≤ s.x i ∧ ((s.delta i = 0 ∧ s.x i = 0) ∨
    (s.delta i = 1 ∧ p.lo i ≤ s.x i ∧ s.x i ≤ p.hi i))

def coeff (p : Model R) (d : Dual R) (i : Nat) := 2 * d.slope i - p.mu i - d.price

def valid (p : Model R) (d : Dual R) : Prop :=
  0 ≤ p.risk ∧ 0 ≤ d.alpha ∧ 0 ≤ d.beta ∧
  ∀ i ∈ p.ids, d.offset i ≤ 0 ∧
    d.offset i + (d.alpha - d.beta) ≤ coeff p d i * p.lo i ∧
    d.offset i + (d.alpha - d.beta) ≤ coeff p d i * p.hi i ∧
    ∀ j ∈ p.ids, p.risk * gram p.ids d.factor i j + d.slope i + d.slope j + d.intercept ≤
      p.risk * p.covariance i j

def lower (p : Model R) (d : Dual R) := d.intercept + d.price +
  d.alpha * p.kmin - d.beta * p.kmax + total p.ids d.offset

variable {p : Model R} {d : Dual R} {s : Point R}

theorem quadratic_bound (ok : valid p d) (hs : feasible p s) :
    d.intercept + d.price + total p.ids (fun i => coeff p d i * s.x i) ≤ objective p s := by
  let g := gram p.ids d.factor
  let dot := total p.ids (fun i => d.slope i * s.x i)
  have pos := OrderedRing.mul_nonneg ok.1 (gram_nonneg p.ids s.x d.factor)
  have row (i : Nat) (hi : i ∈ p.ids) : p.risk * total p.ids (fun j => s.x j * g i j) +
      (d.slope i + d.intercept) + dot ≤ p.risk * total p.ids (fun j => s.x j * p.covariance i j) := by
    have a := mono p.ids (f := fun j => p.risk * (s.x j * g i j) +
        (d.slope i + d.intercept) * s.x j + d.slope j * s.x j)
        (g := fun j => p.risk * (s.x j * p.covariance i j)) (by
      intro j hj
      have h := OrderedRing.mul_le_mul_of_nonneg_right ((ok.2.2.2 i hi).2.2.2 j hj) (hs.2.2.2 j hj).1
      unfold g; grind)
    rw [plus, plus, scale, scale, hs.1, scale] at a
    unfold dot; grind
  have a := mono p.ids (f := fun i => p.risk * (s.x i * total p.ids (fun j => s.x j * g i j)) +
      d.slope i * s.x i + (d.intercept + dot) * s.x i)
      (g := fun i => p.risk * (s.x i * total p.ids (fun j => s.x j * p.covariance i j))) (by
    intro i hi
    have := OrderedRing.mul_le_mul_of_nonneg_right (row i hi) (hs.2.2.2 i hi).1
    grind)
  rw [plus, plus, scale, scale, hs.1, scale] at a
  have eq (i : Nat) : coeff p d i * s.x i =
      2 * (d.slope i * s.x i) + (-1) * (s.x i * p.mu i) + (-d.price) * s.x i := by
    unfold coeff; grind
  simp only [eq]
  rw [plus, plus, scale, scale, scale, hs.1]
  unfold objective quad
  unfold quad at pos
  unfold dot g at a
  grind

theorem dual_bound (ok : valid p d) (hs : feasible p s) : lower p d ≤ objective p s := by
  let slack := fun i => coeff p d i * s.x i + (-1) * d.offset i + (d.beta - d.alpha) * s.delta i
  have localBound (i : Nat) (hi : i ∈ p.ids) : 0 ≤ slack i := by
    obtain ⟨neg, left, right, _⟩ := ok.2.2.2 i hi
    unfold slack
    rcases (hs.2.2.2 i hi).2 with ⟨zero, off⟩ | ⟨one, lo, hi'⟩
    · rw [zero, off]; grind
    · rw [one]
      have sign : 0 ≤ coeff p d i ∨ 0 ≤ -coeff p d i := by grind
      rcases sign with a | b
      · have := OrderedRing.mul_le_mul_of_nonneg_left lo a; grind
      · have := OrderedRing.mul_le_mul_of_nonneg_left hi' b; grind
  have balance : lower p d + total p.ids slack ≤ objective p s := by
    have a := OrderedRing.mul_le_mul_of_nonneg_left hs.2.1 ok.2.1
    have b := OrderedRing.mul_le_mul_of_nonneg_left hs.2.2.1 ok.2.2.1
    have q := quadratic_bound ok hs
    unfold lower slack
    rw [plus, plus, scale, scale]
    grind
  have := nonneg p.ids slack localBound
  grind

def selected (s : Point R) (i : Nat) := s.delta i = 1

def validEvidence (p : Model R) (s : Point R) (d : Dual R) (excluded : List Nat) : Prop :=
  feasible p s ∧ valid p d ∧
  ∀ i ∈ excluded, i ∈ p.ids ∧ s.delta i = 0 ∧ s.x i = 0

instance [DecidableLE R] [DecidableEq R] (p : Model R) (s : Point R) (d : Dual R)
    (excluded : List Nat) : Decidable (validEvidence p s d excluded) := by
  unfold validEvidence feasible valid
  infer_instance

def check [DecidableLE R] [DecidableEq R] (p : Model R) (s : Point R) (d : Dual R)
    (excluded : List Nat) : Bool :=
  decide (validEvidence p s d excluded)

theorem certificate_checker_soundness [DecidableLE R] [DecidableEq R]
    {excluded : List Nat} {budget : R}
    (checked : check p s d excluded = true)
    (withinBudget : objective p s - lower p d ≤ budget) :
    Restrict (feasible p) selected (· ∈ excluded) s ∧
    ∀ x, feasible p x → lower p d ≤ objective p x ∧ objective p s - objective p x ≤ budget := by
  simp only [check, decide_eq_true_eq] at checked
  obtain ⟨hs, ok, kept⟩ := checked
  constructor
  · refine ⟨hs, ?_⟩
    intro i hi
    have := (kept i hi).2.1
    unfold selected; grind
  · intro x hx
    have bound := dual_bound ok hx
    exact ⟨bound, by grind⟩

theorem certificate_domain_soundness [DecidableLE R] [DecidableEq R]
    {excluded : List Nat} {budget opt residual : R}
    (checked : check p s d excluded = true)
    (withinBudget : objective p s - lower p d ≤ budget)
    (original : Minimum (feasible p) (objective p) opt)
    (restricted : Minimum (Restrict (feasible p) selected (· ∈ excluded)) (objective p) residual) :
    lower p d ≤ opt ∧ opt ≤ residual ∧ residual ≤ objective p s ∧
    objective p s - opt ≤ budget ∧ residual - opt ≤ budget := by
  obtain ⟨inside, bounds⟩ := certificate_checker_soundness checked withinBudget
  obtain ⟨x, hx, value⟩ := original.1
  obtain ⟨y, hy, other⟩ := restricted.1
  have low := bounds x hx
  have sub := original.2 y hy.1
  have up := restricted.2 s inside
  grind

end Portfolio