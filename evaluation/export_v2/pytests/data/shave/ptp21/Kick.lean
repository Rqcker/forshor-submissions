import ForShor.ShorVerification.Framework.ToomCookTable
import ForShor.ShorVerification.Implementation.PhaseTripleProduct.Statement
import ForShor.ShorVerification.Framework.OverflowMode
import ForShor.ShorVerification.Framework.PrimitiveSynthesis

namespace PTPPolicySubmission

open Shor Operations

def tbl0 : PTP.PTPTable where
  k := 2
  pts := [Point.int 0, Point.frac 0, Point.int 1, Point.int 3]
  ops :=
    [ valid_ops.phaseProduct 0
    , valid_ops.phaseProduct 1
    , valid_ops.addScaled 0 1 false 0
    , valid_ops.phaseProduct 0
    , valid_ops.addScaled 0 1 true 0
    , valid_ops.addScaled 0 1 false 0
    , valid_ops.addScaled 0 1 false 1
    , valid_ops.phaseProduct 0
    , valid_ops.addScaled 0 1 true 1
    , valid_ops.addScaled 0 1 true 0
    ]

def policy : PTP.PTPPolicy where
  bands := [⟨80, tbl0⟩]

def submittedOverflow : Shor.OverflowMode := .shave
def submittedPrimitive : Shor.PrimitiveSynthesis := .catalyticB2

end PTPPolicySubmission
