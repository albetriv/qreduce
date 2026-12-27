import Portfolio

namespace Portfolio

-- Share the denominator across a whole dot product. Int has arbitrary precision.
def scaledGram (ids : List Nat) (m : Mat Int) (den : Int) (i j : Nat) : Rat :=
  Rat.divInt ((ids.map fun k => m i k * m j k).sum) (den * den)

private theorem common_add (a b d : Int) (hd : d ≠ 0) :
    Rat.divInt a d + Rat.divInt b d = Rat.divInt (a + b) d := by
  rw [Rat.divInt_add_divInt a b hd hd, ← Int.add_mul, Rat.divInt_mul_right hd]

theorem scaledGram_eq (ids : List Nat) (m : Mat Int) (den : Int) (hd : den ≠ 0)
    (f : Mat Rat) (i j : Nat)
    (hi : ∀ k ∈ ids, Rat.divInt (m i k) den = f i k)
    (hj : ∀ k ∈ ids, Rat.divInt (m j k) den = f j k) :
    scaledGram ids m den i j = gram ids f i j := by
  unfold scaledGram gram total
  induction ids with
  | nil => simp only [List.map_nil, List.sum_nil, Rat.zero_divInt]
  | cons k ks ih =>
    have tail := ih (fun l h => hi l (List.mem_cons_of_mem k h))
                    (fun l h => hj l (List.mem_cons_of_mem k h))
    simp only [List.map_cons, List.sum_cons]
    rw [← tail, ← hi k (by simp), ← hj k (by simp), Rat.divInt_mul_divInt,
      common_add _ _ _ (Int.mul_ne_zero hd hd)]

-- Traverse two precomputed rows in lockstep. Both come from the same ids,
-- so no entry can be dropped, even for non-contiguous or repeated indices.
private def dot : List Int → List Int → Int → Int
  | x :: xs, y :: ys, acc => dot xs ys (acc + x * y)
  | _, _, acc => acc

private theorem dot_eq (ids : List Nat) (a b : Vec Int) (acc : Int) :
    dot (ids.map a) (ids.map b) acc = acc + (ids.map fun k => a k * b k).sum := by
  induction ids generalizing acc with
  | nil => simp [dot]
  | cons k ks ih => simp only [List.map_cons, dot, ih, List.sum_cons, Int.add_assoc]

-- Only Gram is symmetric. Compare its shared value against BOTH covariance
-- entries, including when a certificate supplies an asymmetric matrix.
private def triangle (p : Model Rat) (d : Dual Rat) (g : Mat Rat) : Prop :=
  ∀ i ∈ p.ids, ∀ j ∈ p.ids, i ≤ j →
    let lhs := p.risk * g i j + d.slope i + d.slope j + d.intercept
    lhs ≤ p.risk * p.covariance i j ∧ lhs ≤ p.risk * p.covariance j i

private def side (p : Model Rat) (d : Dual Rat) : Prop :=
  0 ≤ p.risk ∧ 0 ≤ d.alpha ∧ 0 ≤ d.beta ∧
  ∀ i ∈ p.ids, d.offset i ≤ 0 ∧ 0 ≤ d.bonus i ∧
    d.offset i + d.bonus i + (d.alpha - d.beta) ≤ coeff p d i * p.lo i ∧
    d.offset i + d.bonus i + (d.alpha - d.beta) ≤ coeff p d i * p.hi i

private theorem triangular_valid (p : Model Rat) (d : Dual Rat) (g : Mat Rat)
    (eq : ∀ i ∈ p.ids, ∀ j ∈ p.ids, g i j = gram p.ids d.factor i j) :
    valid p d ↔ side p d ∧ triangle p d g := by
  have sym (i j : Nat) : gram p.ids d.factor i j = gram p.ids d.factor j i := by
    unfold gram total
    congr 1
    exact List.map_congr_left (fun k _ => Rat.mul_comm _ _)
  have flip (i j : Nat) :
      p.risk * gram p.ids d.factor i j + d.slope i + d.slope j + d.intercept =
      p.risk * gram p.ids d.factor j i + d.slope j + d.slope i + d.intercept := by
    rw [sym i j, Rat.add_assoc _ (d.slope i) (d.slope j), Rat.add_comm (d.slope i),
        ← Rat.add_assoc _ (d.slope j) (d.slope i)]
  constructor
  · intro h
    refine ⟨⟨h.1, h.2.1, h.2.2.1, ?_⟩, ?_⟩
    · intro i hi
      obtain ⟨a,b,c,e,_⟩ := h.2.2.2 i hi
      exact ⟨a,b,c,e⟩
    · intro i hi j hj _
      rw [eq i hi j hj]
      constructor
      · exact (h.2.2.2 i hi).2.2.2.2 j hj
      · rw [flip i j]; exact (h.2.2.2 j hj).2.2.2.2 i hi
  · rintro ⟨h,t⟩
    refine ⟨h.1, h.2.1, h.2.2.1, ?_⟩
    intro i hi
    obtain ⟨a,b,c,e⟩ := h.2.2.2 i hi
    refine ⟨a,b,c,e,?_⟩
    intro j hj
    rcases Nat.le_total i j with ij | ji
    · rw [← eq i hi j hj]
      exact (t i hi j hj ij).1
    · rw [flip i j, ← eq j hj i hi]
      exact (t j hj i hi ji).2

-- Materialize O(n^2) row entries once, outside the two nested quantifiers.
private def cachedTriangle (p : Model Rat) (d : Dual Rat)
    (rows : List (Nat × List Int)) (square : Int) : Prop :=
  ∀ a ∈ rows, ∀ b ∈ rows, a.1 ≤ b.1 →
    let g := Rat.divInt (dot a.2 b.2 0) square
    let lhs := p.risk * g + d.slope a.1 + d.slope b.1 + d.intercept
    lhs ≤ p.risk * p.covariance a.1 b.1 ∧ lhs ≤ p.risk * p.covariance b.1 a.1

-- Keep the rows as a function argument: unfolding this decision at the
-- call site would rebuild the mapped list for every inner quantifier.
@[noinline] private instance decideCachedTriangle (p : Model Rat) (d : Dual Rat)
    (rows : List (Nat × List Int)) (square : Int) : Decidable (cachedTriangle p d rows square) := by
  unfold cachedTriangle
  infer_instance

private theorem cachedTriangle_iff (p : Model Rat) (d : Dual Rat) (m : Mat Int) (den : Int) :
    cachedTriangle p d (p.ids.map fun i => (i, p.ids.map (m i))) (den * den) ↔
      triangle p d (scaledGram p.ids m den) := by
  simp only [cachedTriangle, List.forall_mem_map, triangle, scaledGram, dot_eq, Int.zero_add]

-- The conversion tests are executable; only their proofs are erased.
private def scaledDecision (p : Model Rat) (s : Point Rat) (d : Dual Rat)
    (excluded : List Nat) (ub lb domainLoss solutionLoss budget : Rat) (onSolution : Bool)
    (m : Mat Int) (den : Int) (hd : den ≠ 0)
    (exactFactor : ∀ i ∈ p.ids, ∀ k ∈ p.ids, Rat.divInt (m i k) den = d.factor i k) :
    Decidable (accepts p s d excluded ub lb domainLoss solutionLoss budget onSolution) := by
  have eq : ∀ i ∈ p.ids, ∀ j ∈ p.ids, scaledGram p.ids m den i j = gram p.ids d.factor i j := by
    intro i hi j hj
    exact scaledGram_eq _ _ _ hd _ i j (exactFactor i hi) (exactFactor j hj)
  unfold accepts feasible
  rw [triangular_valid p d _ eq, ← cachedTriangle_iff]
  unfold side
  infer_instance

def checkScaled (p : Model Rat) (s : Point Rat) (d : Dual Rat) (excluded : List Nat)
    (ub lb domainLoss solutionLoss budget : Rat) (onSolution : Bool)
    (m : Mat Int) (den : Int) : Bool :=
  if hd : den ≠ 0 then
    if h : ∀ i ∈ p.ids, ∀ k ∈ p.ids, Rat.divInt (m i k) den = d.factor i k then
      @decide _ (scaledDecision p s d excluded ub lb domainLoss solutionLoss budget onSolution m den hd h)
    else check p s d excluded ub lb domainLoss solutionLoss budget onSolution
  else check p s d excluded ub lb domainLoss solutionLoss budget onSolution

theorem checkScaled_eq (p : Model Rat) (s : Point Rat) (d : Dual Rat) (excluded : List Nat)
    (ub lb domainLoss solutionLoss budget : Rat) (onSolution : Bool) (m : Mat Int) (den : Int) :
    checkScaled p s d excluded ub lb domainLoss solutionLoss budget onSolution m den =
      check p s d excluded ub lb domainLoss solutionLoss budget onSolution := by
  unfold checkScaled check
  split
  · split
    · apply congrArg (fun inst => @decide (accepts p s d excluded ub lb domainLoss solutionLoss budget onSolution) inst)
      exact Subsingleton.elim _ _
    · rfl
  · rfl

end Portfolio