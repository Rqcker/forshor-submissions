import ForShor.ShorVerification.Framework.ToomCookTable
import ForShor.ShorVerification.Framework.Policy
import ForShor.ShorVerification.Submission.Decide
import ForShor.ShorVerification.Framework.OverflowMode

namespace PolicySubmission

open Shor Operations

/-! =========================================================
    EDIT HERE — band 0, used at the widest operands
========================================================= -/

/-- **Edit me.** Band 0's arity. -/
abbrev band0K : ℕ := 3

/-- **Edit me.** Band 0's interpolation points, in consumption order. -/
def band0Pts : List Point :=
  [Point.int 0, Point.int (-1), Point.int 1, Point.int (-2), Point.int 2]

/-- **Edit me.** Band 0's table. -/
def band0Ops : Prog band0K :=
  [ valid_ops.phaseProduct 0
  , valid_ops.addScaled 0 1 true 0
  , valid_ops.addScaled 0 2 false 0
  , valid_ops.phaseProduct 0
  , valid_ops.addScaled 0 2 true 0
  , valid_ops.addScaled 0 1 false 0
  , valid_ops.addScaled 0 1 false 0
  , valid_ops.addScaled 0 2 false 0
  , valid_ops.phaseProduct 0
  , valid_ops.addScaled 0 2 true 0
  , valid_ops.addScaled 0 1 true 0
  , valid_ops.addScaled 0 1 true 1
  , valid_ops.addScaled 0 2 false 2
  , valid_ops.phaseProduct 0
  , valid_ops.addScaled 0 2 true 2
  , valid_ops.addScaled 0 1 false 1
  , valid_ops.addScaled 0 1 false 1
  , valid_ops.addScaled 0 2 false 2
  , valid_ops.phaseProduct 0
  , valid_ops.addScaled 0 2 true 2
  , valid_ops.addScaled 0 1 true 1
  ]

/-- **Edit me.** C1 for band 0. -/
theorem band0Hpts : band0Pts.length = q band0K := rfl

/-- **Edit me.** Band 0 as a submission record: the table with C1–C4 proved,
each field reduced by Lean's kernel. -/
def band0 : ShorLoweringSetup where
  k := band0K
  hk := by decide
  pts := band0Pts
  hpts := band0Hpts
  good := goodToomCookPoints_of_distinct band0Hpts (by decide +kernel)
  ops := band0Ops
  consumes := by decide +kernel
  returns := by decide +kernel

/-! =========================================================
    EDIT HERE — band 1, used on the middle widths
========================================================= -/

/-- **Edit me.** Band 1's arity. -/
abbrev band1K : ℕ := 2

/-- **Edit me.** Band 1's interpolation points. -/
def band1Pts : List Point :=
  [Point.int 0, Point.int (-1), Point.int 1]

/-- **Edit me.** Band 1's table. -/
def band1Ops : Prog band1K :=
  [ valid_ops.phaseProduct 0
  , valid_ops.negate 1
  , valid_ops.addScaled 0 1 false 0
  , valid_ops.phaseProduct 0
  , valid_ops.negate 1
  , valid_ops.addScaled 0 1 false 0
  , valid_ops.addScaled 0 1 false 0
  , valid_ops.phaseProduct 0
  , valid_ops.addScaled 0 1 true 0
  ]

/-- **Edit me.** C1 for band 1. -/
theorem band1Hpts : band1Pts.length = q band1K := rfl

/-- **Edit me.** Band 1 as a submission record. -/
def band1 : ShorLoweringSetup where
  k := band1K
  hk := by decide
  pts := band1Pts
  hpts := band1Hpts
  good := goodToomCookPoints_of_distinct band1Hpts (by decide +kernel)
  ops := band1Ops
  consumes := by decide +kernel
  returns := by decide +kernel

/-! =========================================================
    EDIT HERE — the policy
========================================================= -/

/-- **Edit me.** The bands, widest first, each with the smallest operand
width it covers. `sorted` is the one obligation a policy adds on top of its
bands' own C1–C4, and `decide` closes it. `negation` chooses how a negation is built and priced, see
"The `negation` option" above. -/
def policy : ShorPolicySubmission where
  bands := [(40, band0), (14, band1)]
  sorted := by decide
  /- **Edit me, or delete the line.** `.oneQubit` is the default: 1 clean qubit per negation, about
     `10 w` to `12 w` Toffolis. `.scratch`: `w + 1` clean qubits, `2 w - 3` Toffolis. -/
  negation := .oneQubit

def submittedOverflow : Shor.OverflowMode := .shave

end PolicySubmission
