import ForShor.ShorVerification.Framework.ToomCookTable
import ForShor.ShorVerification.Implementation.PhaseTripleProduct.Statement
import ForShor.ShorVerification.Framework.OverflowMode

namespace PTPPolicySubmission

open Shor Operations

/-- Table 0: k = 4, 10 points, 56 operations. -/
abbrev t0K : ℕ := 4

def t0Pts : List Point :=
  [Point.int 0, Point.frac 0, Point.int 1, Point.int (-1), Point.int 2, Point.int (-2), Point.frac (2), Point.frac (-2), Point.int 4, Point.int (-4)]

def t0Ops : Prog t0K :=
  [ valid_ops.addScaled 2 0 false 0
  , valid_ops.addScaled 1 3 false 0
  , valid_ops.addScaled 1 2 false 0
  , valid_ops.shiftL 2 1
  , valid_ops.addScaled 2 1 true 0
  , valid_ops.phaseProduct 0
  , valid_ops.phaseProduct 3
  , valid_ops.phaseProduct 1
  , valid_ops.phaseProduct 2
  , valid_ops.addScaled 2 1 false 0
  , valid_ops.shiftR 2 1
  , valid_ops.addScaled 1 2 true 0
  , valid_ops.addScaled 1 3 true 0
  , valid_ops.addScaled 2 0 true 0
  , valid_ops.addScaled 0 2 false 2
  , valid_ops.shiftL 1 1
  , valid_ops.addScaled 1 3 false 3
  , valid_ops.addScaled 1 0 false 0
  , valid_ops.shiftL 0 1
  , valid_ops.addScaled 0 1 true 0
  , valid_ops.phaseProduct 1
  , valid_ops.phaseProduct 0
  , valid_ops.addScaled 0 1 false 0
  , valid_ops.shiftR 0 1
  , valid_ops.addScaled 1 0 true 0
  , valid_ops.addScaled 1 3 true 3
  , valid_ops.shiftR 1 1
  , valid_ops.addScaled 0 2 true 2
  , valid_ops.addScaled 3 1 false 2
  , valid_ops.shiftL 2 1
  , valid_ops.addScaled 2 0 false 3
  , valid_ops.addScaled 2 3 false 0
  , valid_ops.shiftL 3 1
  , valid_ops.addScaled 3 2 true 0
  , valid_ops.phaseProduct 2
  , valid_ops.phaseProduct 3
  , valid_ops.addScaled 3 2 false 0
  , valid_ops.shiftR 3 1
  , valid_ops.addScaled 2 3 true 0
  , valid_ops.addScaled 2 0 true 3
  , valid_ops.shiftR 2 1
  , valid_ops.addScaled 3 1 true 2
  , valid_ops.addScaled 0 2 false 4
  , valid_ops.shiftL 1 2
  , valid_ops.addScaled 1 3 false 6
  , valid_ops.addScaled 1 0 false 0
  , valid_ops.shiftL 0 1
  , valid_ops.addScaled 0 1 true 0
  , valid_ops.phaseProduct 1
  , valid_ops.phaseProduct 0
  , valid_ops.addScaled 0 1 false 0
  , valid_ops.shiftR 0 1
  , valid_ops.addScaled 1 0 true 0
  , valid_ops.addScaled 1 3 true 6
  , valid_ops.shiftR 1 2
  , valid_ops.addScaled 0 2 true 4 ]

theorem t0Hpts : t0Pts.length = PTP.pointCount t0K := by decide

/-- Table 0 as a `PTPTable`. -/
def tbl0 : PTP.PTPTable := ⟨t0K, t0Pts, t0Ops⟩

/-- **Edit me.** The policy: bands widest first, each a threshold and a table. The default negation is one
qubit; add `negation := .scratch` to ask for the other construction (not priced on the boards). -/
def policy : PTP.PTPPolicy where
  bands := [⟨519, tbl0⟩]

def submittedOverflow : Shor.OverflowMode := .shave

end PTPPolicySubmission
