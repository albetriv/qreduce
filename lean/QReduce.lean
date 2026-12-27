import Std

namespace QReduce

open Lean.Grind
variable {R : Type} [CommRing R] [LE R] [LT R] [Std.IsLinearOrder R]
  [Std.LawfulOrderLT R] [OrderedRing R]
variable {S I : Type} {P D A : S → Prop} {cost : S → R}
  {opt residual larger ub lb eps gap : R} {ref : S}

def Minimum (P : S → Prop) (cost : S → R) (v : R) : Prop :=
  (∃ x, P x ∧ cost x = v) ∧ ∀ x, P x → v ≤ cost x

def Restrict (P : S → Prop) (selected : S → I → Prop) (excluded : I → Prop) (x : S) : Prop :=
  P x ∧ ∀ i, excluded i → ¬ selected x i

variable {selected : S → I → Prop} {excluded : I → Prop}

theorem restriction_preserves_feasibility (h : Restrict P selected excluded ref) : P ref :=
  h.1

theorem feasible_solution_provides_bound (h : Minimum P cost opt)
    (feasible : P ref) (upper : cost ref ≤ ub) : opt ≤ ub := by
  have := h.2 ref feasible
  grind

theorem joint_bounded_exclusion_limits_loss
    (original : Minimum P cost opt)
    (restricted : Minimum (Restrict P selected excluded) cost residual)
    (feasible : Restrict P selected excluded ref) (upper : cost ref ≤ ub)
    (budget : 0 ≤ eps)
    (branches : ∀ i, excluded i → ∀ x, P x → selected x i → ub - eps ≤ cost x) :
    residual - opt ≤ eps := by
  obtain ⟨x, hx, value⟩ := original.1
  have hr := feasible_solution_provides_bound restricted feasible upper
  by_cases outside : ∃ i, excluded i ∧ selected x i
  · obtain ⟨i, hi, used⟩ := outside
    have bound := branches i hi x hx used
    grind
  · have inside : Restrict P selected excluded x :=
      ⟨hx, fun i hi used => outside ⟨i, hi, used⟩⟩
    have h := restricted.2 x inside
    grind

theorem bounded_exclusion_limits_loss (i : I)
    (original : Minimum P cost opt)
    (restricted : Minimum (Restrict P selected (· = i)) cost residual)
    (feasible : Restrict P selected (· = i) ref) (upper : cost ref ≤ ub)
    (budget : 0 ≤ eps) (branch : ∀ x, P x → selected x i → ub - eps ≤ cost x) :
    residual - opt ≤ eps := by
  apply joint_bounded_exclusion_limits_loss original restricted feasible upper budget
  intro j eq
  subst j
  exact branch

theorem exact_exclusion_preserves_optimum (i : I)
    (original : Minimum P cost opt)
    (restricted : Minimum (Restrict P selected (· = i)) cost residual)
    (feasible : Restrict P selected (· = i) ref) (upper : cost ref ≤ ub)
    (branch : ∀ x, P x → selected x i → ub ≤ cost x) : residual = opt := by
  have h := bounded_exclusion_limits_loss i original restricted feasible upper
    (eps := 0) (by grind) (by intro x hx hi; have := branch x hx hi; grind)
  obtain ⟨x, hx, value⟩ := restricted.1
  have other := original.2 x hx.1
  grind

theorem domain_expansion_preserves_bound (small : Minimum D cost residual)
    (big : Minimum A cost larger) (expansion : ∀ x, D x → A x)
    (bound : residual - opt ≤ eps) : larger - opt ≤ eps := by
  obtain ⟨x, hx, value⟩ := small.1
  have h := big.2 x (expansion x hx)
  grind

theorem residual_gap_composition (domain : residual - opt ≤ eps)
    (solver : cost ref - residual ≤ gap) : cost ref - opt ≤ eps + gap := by grind

theorem global_bound_certifies_solution (original : Minimum P cost opt)
    (restricted : Minimum D cost residual) (subset : ∀ x, D x → P x)
    (feasible : D ref) (upper : cost ref ≤ ub) (lower : ∀ x, P x → lb ≤ cost x) :
    0 ≤ residual - opt ∧ residual - opt ≤ cost ref - opt ∧ cost ref - opt ≤ ub - lb := by
  obtain ⟨x, hx, value⟩ := original.1
  obtain ⟨y, hy, other⟩ := restricted.1
  have h := lower x hx
  have h' := restricted.2 ref feasible
  have h'' := original.2 y (subset y hy)
  grind

end QReduce