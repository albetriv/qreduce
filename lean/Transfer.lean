import ScaledGram

namespace Portfolio
open Lean.Grind QReduce

-- No density or rational-attainment assumption. Only the finite certificate
-- is transported. The target model quantifies over all R-valued portfolios.
structure RationalEmbedding (R : Type) [CommRing R] [LE R] where
  cast : Rat → R
  zero : cast 0 = 0
  one : cast 1 = 1
  add : ∀ a b, cast (a + b) = cast a + cast b
  mul : ∀ a b, cast (a * b) = cast a * cast b
  sub : ∀ a b, cast (a - b) = cast a - cast b
  mono : ∀ {a b}, a ≤ b → cast a ≤ cast b

namespace RationalEmbedding
variable {R : Type} [CommRing R] [LE R] (e : RationalEmbedding R)

def model (p : Model Rat) : Model R :=
  ⟨p.ids, fun i j => e.cast (p.covariance i j), fun i => e.cast (p.mu i), e.cast p.risk,
   fun i => e.cast (p.lo i), fun i => e.cast (p.hi i), e.cast p.kmin, e.cast p.kmax⟩

def point (s : Point Rat) : Point R :=
  ⟨fun i => e.cast (s.x i), fun i => e.cast (s.delta i)⟩

def dual (d : Dual Rat) : Dual R :=
  ⟨fun i j => e.cast (d.factor i j), e.cast d.intercept, fun i => e.cast (d.slope i),
   e.cast d.price, e.cast d.alpha, e.cast d.beta, fun i => e.cast (d.offset i)⟩

theorem map_total (ids : List Nat) (v : Vec Rat) :
    e.cast (total ids v) = total ids (fun i => e.cast (v i)) := by
  induction ids with
  | nil => exact e.zero
  | cons i l ih =>
    change e.cast (v i + total l v) = e.cast (v i) + total l (fun k => e.cast (v k))
    rw [e.add, ih]

theorem map_objective (p : Model Rat) (s : Point Rat) :
    e.cast (objective p s) = objective (e.model p) (e.point s) := by
  simp only [objective, quad, model, point, e.map_total, e.sub, e.mul]

theorem map_lower (p : Model Rat) (d : Dual Rat) :
    e.cast (lower p d) = lower (e.model p) (e.dual d) := by
  simp only [lower, model, dual, e.map_total, e.add, e.sub, e.mul]

private theorem nonnegative {a : Rat} (h : 0 ≤ a) : 0 ≤ e.cast a := by
  simpa only [e.zero] using e.mono h

theorem map_feasible {p : Model Rat} {s : Point Rat} (h : feasible p s) :
    feasible (e.model p) (e.point s) := by
  obtain ⟨budget, kmin, kmax, links⟩ := h
  refine ⟨?_, ?_, ?_, ?_⟩
  · simpa only [model, point, e.map_total, e.one] using congrArg e.cast budget
  · simpa only [model, point, e.map_total] using e.mono kmin
  · simpa only [model, point, e.map_total] using e.mono kmax
  · intro i hi
    obtain ⟨pos, off | on⟩ := links i hi
    · exact ⟨e.nonnegative pos, .inl ⟨(congrArg e.cast off.1).trans e.zero,
        (congrArg e.cast off.2).trans e.zero⟩⟩
    · exact ⟨e.nonnegative pos, .inr ⟨(congrArg e.cast on.1).trans e.one,
        e.mono on.2.1, e.mono on.2.2⟩⟩

theorem map_valid {p : Model Rat} {d : Dual Rat} (h : valid p d) :
    valid (e.model p) (e.dual d) := by
  have two : e.cast 2 = 2 := by
    have h2 := e.add 1 1
    rw [e.one, show (1 : Rat) + 1 = 2 by grind] at h2
    rw [h2]; grind
  refine ⟨e.nonnegative h.1, e.nonnegative h.2.1, e.nonnegative h.2.2.1, ?_⟩
  intro i hi
  obtain ⟨offset, lo, hi', matrix⟩ := h.2.2.2 i hi
  refine ⟨?_, ?_, ?_, ?_⟩
  · simpa only [dual, e.zero] using e.mono offset
  · simpa only [dual, model, coeff, e.add, e.sub, e.mul, two] using e.mono lo
  · simpa only [dual, model, coeff, e.add, e.sub, e.mul, two] using e.mono hi'
  · intro j hj
    simpa only [dual, model, gram, e.map_total, e.add, e.mul] using e.mono (matrix j hj)

theorem map_validEvidence {p : Model Rat} {d : Dual Rat} {s : Point Rat} {excluded : List Nat}
    (h : validEvidence p s d excluded) :
    validEvidence (e.model p) (e.point s) (e.dual d) excluded := by
  obtain ⟨hs, ok, kept⟩ := h
  refine ⟨e.map_feasible hs, e.map_valid ok, ?_⟩
  intro i hi
  obtain ⟨mem, δ, weight⟩ := kept i hi
  exact ⟨mem, (congrArg e.cast δ).trans e.zero, (congrArg e.cast weight).trans e.zero⟩

end RationalEmbedding

variable {R : Type} [CommRing R] [LE R] [Std.IsLinearOrder R]

-- The continuous variables are nonnegative, not discretized. A zero lower
-- bound permits a selected asset with weight zero, even in the full model.
def linked (p : Model R) (s : Point R) : Prop :=
  total p.ids s.x = 1 ∧ p.kmin ≤ total p.ids s.delta ∧ total p.ids s.delta ≤ p.kmax ∧
  ∀ i ∈ p.ids, 0 ≤ s.x i ∧ (s.delta i = 0 ∨ s.delta i = 1) ∧
    p.lo i * s.delta i ≤ s.x i ∧ s.x i ≤ p.hi i * s.delta i

theorem linked_eq (p : Model R) : linked p = feasible p := by
  funext s
  apply propext
  constructor
  · rintro ⟨budget, low, high, links⟩
    refine ⟨budget, low, high, ?_⟩
    intro i hi
    obtain ⟨pos, off | on, lo, up⟩ := links i hi
    · rw [off, Semiring.mul_zero] at up
      exact ⟨pos, .inl ⟨off, Std.le_antisymm up pos⟩⟩
    · rw [on, Semiring.mul_one] at lo up
      exact ⟨pos, .inr ⟨on, lo, up⟩⟩
  · rintro ⟨budget, low, high, links⟩
    refine ⟨budget, low, high, ?_⟩
    intro i hi
    obtain ⟨pos, off | on⟩ := links i hi
    · refine ⟨pos, .inl off.1, ?_⟩
      rw [off.1, off.2, Semiring.mul_zero, Semiring.mul_zero]
      exact ⟨Std.le_refl _, Std.le_refl _⟩
    · refine ⟨pos, .inr on.1, ?_⟩
      rw [on.1, Semiring.mul_one, Semiring.mul_one]
      exact on.2

def fixed (p : Model R) (excluded : List Nat) (s : Point R) : Prop :=
  linked p s ∧ ∀ i ∈ excluded, s.delta i = 0 ∧ s.x i = 0

variable [LT R] [Std.LawfulOrderLT R] [OrderedRing R]

theorem fixed_eq (p : Model R) (excluded : List Nat) (members : ∀ i ∈ excluded, i ∈ p.ids) :
    fixed p excluded = Restrict (feasible p) selected (· ∈ excluded) := by
  funext s
  apply propext
  unfold fixed Restrict selected
  rw [linked_eq]
  constructor
  · rintro ⟨hs, zero⟩
    refine ⟨hs, ?_⟩
    intro i hi
    have := (zero i hi).1
    grind
  · rintro ⟨hs, unused⟩
    refine ⟨hs, ?_⟩
    intro i hi
    exact (hs.2.2.2 i (members i hi)).2.resolve_right (fun on => unused i hi on.1)

-- The same checked witness is within the proved gap of every point in the
-- continuous original model. No compactness or attainment is assumed.
theorem linked_pointwise (e : RationalEmbedding R) {p : Model Rat} {d : Dual Rat}
    {s : Point Rat} {excluded : List Nat} {m : Mat Int} {den : Int}
    (checked : checkScaled p s d excluded m den = true) :
    fixed (e.model p) excluded (e.point s) ∧
    ∀ x, linked (e.model p) x →
      e.cast (lower p d) ≤ objective (e.model p) x := by
  rw [checkScaled_eq, check, decide_eq_true_eq] at checked
  obtain ⟨hs, ok, kept⟩ := e.map_validEvidence checked
  refine ⟨⟨by simpa only [linked_eq] using hs, fun i hi => (kept i hi).2⟩, ?_⟩
  intro x hx
  rw [e.map_lower]
  exact dual_bound ok (by simpa only [linked_eq] using hx)

-- Greatest lower bound of the objective values, not necessarily attained.
def Infimum (P : Point R → Prop) (cost : Point R → R) (v : R) : Prop :=
  (∀ x, P x → v ≤ cost x) ∧ ∀ b, (∀ x, P x → b ≤ cost x) → b ≤ v

theorem linked_infima (e : RationalEmbedding R) {p : Model Rat} {d : Dual Rat}
    {s : Point Rat} {excluded : List Nat} {budget : Rat}
    {m : Mat Int} {den : Int} {opt residual : R}
    (checked : checkScaled p s d excluded m den = true)
    (withinBudget : objective p s - lower p d ≤ budget)
    (original : Infimum (linked (e.model p)) (objective (e.model p)) opt)
    (restricted : Infimum (fixed (e.model p) excluded) (objective (e.model p)) residual) :
    fixed (e.model p) excluded (e.point s) ∧
    e.cast (lower p d) ≤ opt ∧ opt ≤ residual ∧ residual ≤ e.cast (objective p s) ∧
    e.cast (objective p s) - opt ≤ e.cast budget ∧ residual - opt ≤ e.cast budget := by
  obtain ⟨inside, globalBound⟩ := linked_pointwise e checked
  have low := original.2 _ globalBound
  have subset := restricted.2 opt (fun x hx => original.1 x hx.1)
  have up := restricted.1 _ inside
  rw [← e.map_objective] at up
  have gap := e.mono withinBudget
  rw [e.sub] at gap
  exact ⟨inside, low, subset, up, by grind, by grind⟩

end Portfolio