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
   e.cast d.price, e.cast d.alpha, e.cast d.beta, fun i => e.cast (d.offset i),
   fun i => e.cast (d.bonus i)⟩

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
  obtain ⟨offset, bonus, lo, hi', matrix⟩ := h.2.2.2 i hi
  refine ⟨?_, e.nonnegative bonus, ?_, ?_, ?_⟩
  · simpa only [dual, e.zero] using e.mono offset
  · simpa only [dual, model, coeff, e.add, e.sub, e.mul, two] using e.mono lo
  · simpa only [dual, model, coeff, e.add, e.sub, e.mul, two] using e.mono hi'
  · intro j hj
    simpa only [dual, model, gram, e.map_total, e.add, e.mul] using e.mono (matrix j hj)

theorem map_accepts {p : Model Rat} {d : Dual Rat} {s : Point Rat} {excluded : List Nat}
    {ub lb domain solution budget : Rat} {target : Bool}
    (h : accepts p s d excluded ub lb domain solution budget target) :
    accepts (e.model p) (e.point s) (e.dual d) excluded (e.cast ub) (e.cast lb)
      (e.cast domain) (e.cast solution) (e.cast budget) target := by
  obtain ⟨hs, upper, ok, low, pos, gap, threshold, kept⟩ := h
  refine ⟨e.map_feasible hs, ?_, e.map_valid ok, ?_, e.nonnegative pos, ?_, ?_, ?_⟩
  · simpa only [e.map_objective] using e.mono upper
  · simpa only [lower, model, dual, e.map_total, e.add, e.sub, e.mul] using e.mono low
  · simpa only [e.sub] using e.mono gap
  · cases target <;> simp only [Bool.false_eq_true, ↓reduceIte] at threshold ⊢ <;>
      exact e.mono threshold
  · intro i hi
    obtain ⟨mem, δ, weight, branch⟩ := kept i hi
    refine ⟨mem, (congrArg e.cast δ).trans e.zero, (congrArg e.cast weight).trans e.zero, ?_⟩
    simpa only [dual, e.sub, e.add] using e.mono branch

variable [LT R] [Std.IsLinearOrder R] [Std.LawfulOrderLT R] [OrderedRing R]

theorem scaled_transfer {p : Model Rat} {d : Dual Rat} {s : Point Rat} {excluded : List Nat}
    {ub lb domain solution budget : Rat} {target : Bool} {m : Mat Int} {den : Int}
    {opt residual : R}
    (checked : checkScaled p s d excluded ub lb domain solution budget target m den = true)
    (original : Minimum (feasible (e.model p)) (objective (e.model p)) opt)
    (restricted : Minimum (Restrict (feasible (e.model p)) selected (· ∈ excluded))
      (objective (e.model p)) residual) :
    Restrict (feasible (e.model p)) selected (· ∈ excluded) (e.point s) ∧
    residual - opt ≤ e.cast domain ∧ e.cast (objective p s) - opt ≤ e.cast solution ∧
    (if target then e.cast (objective p s) - opt ≤ e.cast budget else residual - opt ≤ e.cast budget) := by
  classical
  rw [checkScaled_eq, check, decide_eq_true_eq] at checked
  rw [e.map_objective]
  exact certificate_checker_soundness (show check (e.model p) (e.point s) (e.dual d)
      excluded (e.cast ub) (e.cast lb) (e.cast domain) (e.cast solution) (e.cast budget) target = true
    from decide_eq_true (e.map_accepts checked)) original restricted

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

theorem linked_transfer (e : RationalEmbedding R) {p : Model Rat} {d : Dual Rat}
    {s : Point Rat} {excluded : List Nat} {ub lb domain solution budget : Rat}
    {target : Bool} {m : Mat Int} {den : Int} {opt residual : R}
    (checked : checkScaled p s d excluded ub lb domain solution budget target m den = true)
    (original : Minimum (linked (e.model p)) (objective (e.model p)) opt)
    (restricted : Minimum (fixed (e.model p) excluded) (objective (e.model p)) residual) :
    fixed (e.model p) excluded (e.point s) ∧ residual - opt ≤ e.cast domain ∧
    e.cast (objective p s) - opt ≤ e.cast solution ∧
    (if target then e.cast (objective p s) - opt ≤ e.cast budget else residual - opt ≤ e.cast budget) := by
  have members : ∀ i ∈ excluded, i ∈ (e.model p).ids := by
    rw [checkScaled_eq, check, decide_eq_true_eq] at checked
    obtain ⟨_, _, _, _, _, _, _, kept⟩ := checked
    exact fun i hi => (kept i hi).1
  rw [linked_eq] at original
  rw [fixed_eq _ _ members] at restricted ⊢
  exact e.scaled_transfer checked original restricted

-- A pointwise statement needs neither compactness nor attainment. If x uses
-- an excluded asset, the checked witness replaces it. Otherwise keep x itself.
theorem linked_pointwise (e : RationalEmbedding R) {p : Model Rat} {d : Dual Rat}
    {s : Point Rat} {excluded : List Nat} {ub lb domain solution budget : Rat}
    {target : Bool} {m : Mat Int} {den : Int}
    (checked : checkScaled p s d excluded ub lb domain solution budget target m den = true) :
    fixed (e.model p) excluded (e.point s) ∧
    ∀ x, linked (e.model p) x →
      e.cast (objective p s) - objective (e.model p) x ≤ e.cast solution ∧
      ∃ y, fixed (e.model p) excluded y ∧
        objective (e.model p) y - objective (e.model p) x ≤ e.cast domain := by
  rw [checkScaled_eq, check, decide_eq_true_eq] at checked
  obtain ⟨hs, upper, ok, low, pos, gap, _, kept⟩ := e.map_accepts checked
  have members : ∀ i ∈ excluded, i ∈ (e.model p).ids := fun i hi => (kept i hi).1
  rw [fixed_eq _ _ members, linked_eq, e.map_objective]
  have inside : Restrict (feasible (e.model p)) selected (· ∈ excluded) (e.point s) := by
    refine ⟨hs, ?_⟩
    intro i hi
    have := (kept i hi).2.1
    unfold selected; grind
  refine ⟨inside, ?_⟩
  intro x hx
  obtain ⟨globalBound, branch⟩ := dual_bounds ok hx
  refine ⟨by grind, ?_⟩
  by_cases outside : ∃ i ∈ excluded, selected x i
  · obtain ⟨i, hi, used⟩ := outside
    have bound := branch i (members i hi) used
    have penalty := (kept i hi).2.2.2
    exact ⟨e.point s, inside, by grind⟩
  · exact ⟨x, ⟨hx, fun i hi used => outside ⟨i, hi, used⟩⟩, by grind⟩

-- At zero loss, existence of a restricted minimizer is a conclusion, not
-- a hypothesis. This does not claim that the checked witness minimizes.
theorem linked_exact (e : RationalEmbedding R) {p : Model Rat} {d : Dual Rat}
    {s : Point Rat} {excluded : List Nat} {ub lb solution budget : Rat}
    {target : Bool} {m : Mat Int} {den : Int} {opt : R}
    (checked : checkScaled p s d excluded ub lb 0 solution budget target m den = true)
    (original : Minimum (linked (e.model p)) (objective (e.model p)) opt) :
    Minimum (fixed (e.model p) excluded) (objective (e.model p)) opt := by
  obtain ⟨x, hx, value⟩ := original.1
  obtain ⟨y, hy, delta⟩ := ((linked_pointwise e checked).2 x hx).2
  rw [e.zero, value] at delta
  have lowerBound := original.2 y hy.1
  exact ⟨⟨y, hy, by grind⟩, fun z hz => original.2 z hz.1⟩

-- Greatest lower bound of the objective values, not necessarily attained.
def Infimum (P : Point R → Prop) (cost : Point R → R) (v : R) : Prop :=
  (∀ x, P x → v ≤ cost x) ∧ ∀ b, (∀ x, P x → b ≤ cost x) → b ≤ v

theorem linked_infima (e : RationalEmbedding R) {p : Model Rat} {d : Dual Rat}
    {s : Point Rat} {excluded : List Nat} {ub lb domain solution budget : Rat}
    {target : Bool} {m : Mat Int} {den : Int} {opt residual : R}
    (checked : checkScaled p s d excluded ub lb domain solution budget target m den = true)
    (original : Infimum (linked (e.model p)) (objective (e.model p)) opt)
    (restricted : Infimum (fixed (e.model p) excluded) (objective (e.model p)) residual) :
    opt ≤ residual ∧ residual - opt ≤ e.cast domain ∧
    e.cast (objective p s) - opt ≤ e.cast solution ∧ (domain = 0 → residual = opt) := by
  have compare := (linked_pointwise e checked).2
  have subset := restricted.2 opt (fun x hx => original.1 x hx.1)
  have loss : residual - e.cast domain ≤ opt := by
    apply original.2
    intro x hx
    obtain ⟨y, hy, delta⟩ := (compare x hx).2
    have := restricted.1 y hy
    grind
  have witness : e.cast (objective p s) - e.cast solution ≤ opt := by
    apply original.2
    intro x hx
    have := (compare x hx).1
    grind
  refine ⟨subset, by grind, by grind, ?_⟩
  intro zero
  rw [zero, e.zero] at loss
  grind

end Portfolio