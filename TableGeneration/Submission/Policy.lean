import ForShor.ShorVerification.Framework.PhaseLeaf
import ForShor.ShorVerification.Framework.ComparatorChoice
import ForShor.ShorVerification.Framework.FullRunDesign
import ForShor.ShorVerification.Framework.ToomCookTable
import ForShor.ShorVerification.Framework.Policy
import ForShor.ShorVerification.Submission.Decide

namespace TreePolicySubmission

open Shor Operations

abbrev band0K : ℕ := 6

def band0Pts : List Point :=
  [Point.int 0, Point.frac 0, Point.int 2, Point.int (-2), Point.frac 2, Point.frac (-2), Point.int 1, Point.int (-1), Point.int 3, Point.frac 3, Point.frac (-3)]

def band0Ops : Prog band0K :=
  [ valid_ops.phaseProduct 0
  , valid_ops.phaseProduct 5
  , valid_ops.addScaled 2 4 false 2
  , valid_ops.addScaled 4 0 true 0
  , valid_ops.addScaled 0 2 false 2
  , valid_ops.addScaled 3 5 false 2
  , valid_ops.addScaled 5 1 true 0
  , valid_ops.addScaled 1 3 false 2
  , valid_ops.addScaled 0 1 false 1
  , valid_ops.phaseProduct 0
  , valid_ops.addScaled 0 1 true 2
  , valid_ops.phaseProduct 0
  , valid_ops.addScaled 0 1 false 1
  , valid_ops.addScaled 0 4 true 4
  , valid_ops.addScaled 0 4 false 0
  , valid_ops.addScaled 1 5 true 4
  , valid_ops.addScaled 1 5 false 0
  , valid_ops.addScaled 1 0 false 1
  , valid_ops.phaseProduct 1
  , valid_ops.addScaled 1 0 true 2
  , valid_ops.phaseProduct 1
  , valid_ops.addScaled 1 0 false 1
  , valid_ops.addScaled 0 4 false 4
  , valid_ops.addScaled 0 2 true 2
  , valid_ops.addScaled 2 0 true 1
  , valid_ops.shiftL 0 3
  , valid_ops.addScaled 0 2 false 0
  , valid_ops.addScaled 2 4 true 0
  , valid_ops.addScaled 1 5 false 4
  , valid_ops.addScaled 1 3 true 2
  , valid_ops.addScaled 3 1 true 1
  , valid_ops.shiftL 1 3
  , valid_ops.addScaled 1 3 false 0
  , valid_ops.addScaled 3 5 true 0
  , valid_ops.addScaled 2 3 false 0
  , valid_ops.phaseProduct 2
  , valid_ops.addScaled 2 3 true 1
  , valid_ops.phaseProduct 2
  , valid_ops.addScaled 2 3 false 0
  , valid_ops.shiftL 0 3
  , valid_ops.addScaled 0 2 false 0
  , valid_ops.shiftL 1 3
  , valid_ops.addScaled 1 3 false 0
  , valid_ops.addScaled 0 1 false 1
  , valid_ops.addScaled 0 1 false 0
  , valid_ops.phaseProduct 0
  , valid_ops.addScaled 0 5 false 4
  , valid_ops.addScaled 0 4 true 4
  , valid_ops.addScaled 0 4 true 6
  , valid_ops.shiftL 1 2
  , valid_ops.addScaled 1 0 true 0
  , valid_ops.addScaled 0 1 true 2
  , valid_ops.addScaled 1 5 true 6
  , valid_ops.addScaled 0 1 false 1
  , valid_ops.phaseProduct 0
  , valid_ops.addScaled 0 1 true 0
  , valid_ops.shiftR 0 2
  , valid_ops.addScaled 1 0 true 1
  , valid_ops.phaseProduct 1
  , valid_ops.addScaled 1 0 false 1
  , valid_ops.addScaled 1 0 false 0
  , valid_ops.addScaled 0 2 true 0
  , valid_ops.shiftR 0 3
  , valid_ops.addScaled 2 4 true 0
  , valid_ops.addScaled 0 2 true 0
  , valid_ops.shiftR 0 3
  , valid_ops.addScaled 2 0 true 1
  , valid_ops.addScaled 4 0 false 0
  , valid_ops.addScaled 1 3 true 0
  , valid_ops.shiftR 1 3
  , valid_ops.addScaled 3 5 true 0
  , valid_ops.addScaled 1 3 true 0
  , valid_ops.shiftR 1 3
  , valid_ops.addScaled 3 1 true 1
  , valid_ops.addScaled 5 1 false 0
  , valid_ops.shiftL 0 31
  , valid_ops.shiftR 0 31
  ]

theorem band0Hpts : band0Pts.length = q band0K := rfl

def band0 : ShorLoweringSetup where
  k := band0K
  hk := by decide
  pts := band0Pts
  hpts := band0Hpts
  good := goodToomCookPoints_of_distinct band0Hpts (by decide +kernel)
  ops := band0Ops
  consumes := by decide +kernel
  returns := by decide +kernel

abbrev band1K : ℕ := 4

def band1Pts : List Point :=
  [Point.frac 0, Point.int 0, Point.int 2, Point.int (-2), Point.int (-1), Point.int 1, Point.frac 2]

def band1Ops : Prog band1K :=
  [ valid_ops.phaseProduct 3
  , valid_ops.phaseProduct 0
  , valid_ops.shiftL 2 2
  , valid_ops.addScaled 2 0 false 0
  , valid_ops.addScaled 2 1 false 1
  , valid_ops.addScaled 2 3 false 3
  , valid_ops.phaseProduct 2
  , valid_ops.addScaled 2 1 true 2
  , valid_ops.addScaled 2 3 true 4
  , valid_ops.phaseProduct 2
  , valid_ops.addScaled 2 0 true 0
  , valid_ops.addScaled 2 0 false 2
  , valid_ops.addScaled 2 1 true 1
  , valid_ops.addScaled 2 3 false 2
  , valid_ops.shiftR 2 2
  , valid_ops.phaseProduct 2
  , valid_ops.addScaled 2 1 false 1
  , valid_ops.addScaled 2 3 false 1
  , valid_ops.phaseProduct 2
  , valid_ops.shiftL 2 1
  , valid_ops.addScaled 2 0 true 1
  , valid_ops.addScaled 2 0 false 3
  , valid_ops.addScaled 2 1 false 1
  , valid_ops.addScaled 2 3 true 0
  , valid_ops.phaseProduct 2
  , valid_ops.addScaled 2 0 true 3
  , valid_ops.addScaled 2 1 true 2
  , valid_ops.addScaled 2 3 true 0
  , valid_ops.shiftR 2 1
  , valid_ops.shiftL 3 9
  , valid_ops.shiftR 3 9
  ]

theorem band1Hpts : band1Pts.length = q band1K := rfl

def band1 : ShorLoweringSetup where
  k := band1K
  hk := by decide
  pts := band1Pts
  hpts := band1Hpts
  good := goodToomCookPoints_of_distinct band1Hpts (by decide +kernel)
  ops := band1Ops
  consumes := by decide +kernel
  returns := by decide +kernel

abbrev band2K : ℕ := 3

def band2Pts : List Point :=
  [Point.int 0, Point.frac 0, Point.int (-1), Point.int 1, Point.frac (-2)]

def band2Ops : Prog band2K :=
  [ valid_ops.phaseProduct 0
  , valid_ops.phaseProduct 2
  , valid_ops.addScaled 0 1 true 0
  , valid_ops.addScaled 2 0 false 0
  , valid_ops.phaseProduct 2
  , valid_ops.addScaled 2 1 false 1
  , valid_ops.phaseProduct 2
  , valid_ops.addScaled 2 0 false 0
  , valid_ops.addScaled 2 0 false 1
  , valid_ops.phaseProduct 2
  , valid_ops.addScaled 0 1 false 0
  , valid_ops.addScaled 2 0 true 2
  , valid_ops.addScaled 2 1 false 1
  , valid_ops.shiftL 2 8
  , valid_ops.shiftR 2 8
  ]

theorem band2Hpts : band2Pts.length = q band2K := rfl

def band2 : ShorLoweringSetup where
  k := band2K
  hk := by decide
  pts := band2Pts
  hpts := band2Hpts
  good := goodToomCookPoints_of_distinct band2Hpts (by decide +kernel)
  ops := band2Ops
  consumes := by decide +kernel
  returns := by decide +kernel

abbrev band3K : ℕ := 2

def band3Pts : List Point :=
  [Point.int 0, Point.frac 0, Point.int 1]

def band3Ops : Prog band3K :=
  [ valid_ops.phaseProduct 0
  , valid_ops.phaseProduct 1
  , valid_ops.addScaled 0 1 false 0
  , valid_ops.phaseProduct 0
  , valid_ops.addScaled 0 1 true 0
  , valid_ops.shiftL 0 4
  , valid_ops.shiftR 0 4
  ]

theorem band3Hpts : band3Pts.length = q band3K := rfl

def band3 : ShorLoweringSetup where
  k := band3K
  hk := by decide
  pts := band3Pts
  hpts := band3Hpts
  good := goodToomCookPoints_of_distinct band3Hpts (by decide +kernel)
  ops := band3Ops
  consumes := by decide +kernel
  returns := by decide +kernel

abbrev band4K : ℕ := 2

def band4Pts : List Point :=
  [Point.int 0, Point.frac 0, Point.int 1]

def band4Ops : Prog band4K :=
  [ valid_ops.phaseProduct 0
  , valid_ops.phaseProduct 1
  , valid_ops.addScaled 0 1 false 0
  , valid_ops.phaseProduct 0
  , valid_ops.addScaled 0 1 true 0
  , valid_ops.shiftL 1 5
  , valid_ops.shiftR 1 5
  ]

theorem band4Hpts : band4Pts.length = q band4K := rfl

def band4 : ShorLoweringSetup where
  k := band4K
  hk := by decide
  pts := band4Pts
  hpts := band4Hpts
  good := goodToomCookPoints_of_distinct band4Hpts (by decide +kernel)
  ops := band4Ops
  consumes := by decide +kernel
  returns := by decide +kernel

abbrev band5K : ℕ := 2

def band5Pts : List Point :=
  [Point.int 0, Point.frac 0, Point.int 1]

def band5Ops : Prog band5K :=
  [ valid_ops.phaseProduct 0
  , valid_ops.phaseProduct 1
  , valid_ops.addScaled 0 1 false 0
  , valid_ops.phaseProduct 0
  , valid_ops.addScaled 0 1 true 0
  , valid_ops.shiftL 0 5
  , valid_ops.shiftR 0 5
  ]

theorem band5Hpts : band5Pts.length = q band5K := rfl

def band5 : ShorLoweringSetup where
  k := band5K
  hk := by decide
  pts := band5Pts
  hpts := band5Hpts
  good := goodToomCookPoints_of_distinct band5Hpts (by decide +kernel)
  ops := band5Ops
  consumes := by decide +kernel
  returns := by decide +kernel

abbrev band6K : ℕ := 2

def band6Pts : List Point :=
  [Point.int 0, Point.frac 0, Point.int 1]

def band6Ops : Prog band6K :=
  [ valid_ops.phaseProduct 0
  , valid_ops.phaseProduct 1
  , valid_ops.addScaled 0 1 false 0
  , valid_ops.phaseProduct 0
  , valid_ops.addScaled 0 1 true 0
  ]

theorem band6Hpts : band6Pts.length = q band6K := rfl

def band6 : ShorLoweringSetup where
  k := band6K
  hk := by decide
  pts := band6Pts
  hpts := band6Hpts
  good := goodToomCookPoints_of_distinct band6Hpts (by decide +kernel)
  ops := band6Ops
  consumes := by decide +kernel
  returns := by decide +kernel

abbrev band7K : ℕ := 3

def band7Pts : List Point :=
  [Point.frac 0, Point.int 0, Point.int (-1), Point.int 1, Point.int (-2)]

def band7Ops : Prog band7K :=
  [ valid_ops.phaseProduct 2
  , valid_ops.phaseProduct 0
  , valid_ops.addScaled 2 1 true 0
  , valid_ops.addScaled 0 2 false 0
  , valid_ops.phaseProduct 0
  , valid_ops.addScaled 0 1 false 1
  , valid_ops.phaseProduct 0
  , valid_ops.addScaled 0 2 false 0
  , valid_ops.addScaled 0 2 false 1
  , valid_ops.phaseProduct 0
  , valid_ops.addScaled 2 1 false 0
  , valid_ops.addScaled 0 2 true 2
  , valid_ops.addScaled 0 1 false 1
  , valid_ops.shiftL 2 8
  , valid_ops.shiftR 2 8
  ]

theorem band7Hpts : band7Pts.length = q band7K := rfl

def band7 : ShorLoweringSetup where
  k := band7K
  hk := by decide
  pts := band7Pts
  hpts := band7Hpts
  good := goodToomCookPoints_of_distinct band7Hpts (by decide +kernel)
  ops := band7Ops
  consumes := by decide +kernel
  returns := by decide +kernel

abbrev band8K : ℕ := 2

def band8Pts : List Point :=
  [Point.int 0, Point.frac 0, Point.int 1]

def band8Ops : Prog band8K :=
  [ valid_ops.phaseProduct 0
  , valid_ops.phaseProduct 1
  , valid_ops.addScaled 0 1 false 0
  , valid_ops.phaseProduct 0
  , valid_ops.addScaled 0 1 true 0
  , valid_ops.shiftL 1 4
  , valid_ops.shiftR 1 4
  ]

theorem band8Hpts : band8Pts.length = q band8K := rfl

def band8 : ShorLoweringSetup where
  k := band8K
  hk := by decide
  pts := band8Pts
  hpts := band8Hpts
  good := goodToomCookPoints_of_distinct band8Hpts (by decide +kernel)
  ops := band8Ops
  consumes := by decide +kernel
  returns := by decide +kernel

abbrev band9K : ℕ := 3

def band9Pts : List Point :=
  [Point.frac 0, Point.int 0, Point.int (-1), Point.int 1, Point.int (-2)]

def band9Ops : Prog band9K :=
  [ valid_ops.phaseProduct 2
  , valid_ops.phaseProduct 0
  , valid_ops.addScaled 2 1 true 0
  , valid_ops.addScaled 0 2 false 0
  , valid_ops.phaseProduct 0
  , valid_ops.addScaled 0 1 false 1
  , valid_ops.phaseProduct 0
  , valid_ops.addScaled 0 2 false 0
  , valid_ops.addScaled 0 2 false 1
  , valid_ops.phaseProduct 0
  , valid_ops.addScaled 2 1 false 0
  , valid_ops.addScaled 0 2 true 2
  , valid_ops.addScaled 0 1 false 1
  , valid_ops.shiftL 2 6
  , valid_ops.shiftR 2 6
  ]

theorem band9Hpts : band9Pts.length = q band9K := rfl

def band9 : ShorLoweringSetup where
  k := band9K
  hk := by decide
  pts := band9Pts
  hpts := band9Hpts
  good := goodToomCookPoints_of_distinct band9Hpts (by decide +kernel)
  ops := band9Ops
  consumes := by decide +kernel
  returns := by decide +kernel

abbrev band10K : ℕ := 2

def band10Pts : List Point :=
  [Point.int 0, Point.frac 0, Point.int 1]

def band10Ops : Prog band10K :=
  [ valid_ops.phaseProduct 0
  , valid_ops.phaseProduct 1
  , valid_ops.addScaled 0 1 false 0
  , valid_ops.phaseProduct 0
  , valid_ops.addScaled 0 1 true 0
  , valid_ops.shiftL 0 8
  , valid_ops.shiftR 0 8
  ]

theorem band10Hpts : band10Pts.length = q band10K := rfl

def band10 : ShorLoweringSetup where
  k := band10K
  hk := by decide
  pts := band10Pts
  hpts := band10Hpts
  good := goodToomCookPoints_of_distinct band10Hpts (by decide +kernel)
  ops := band10Ops
  consumes := by decide +kernel
  returns := by decide +kernel

abbrev band11K : ℕ := 2

def band11Pts : List Point :=
  [Point.int 0, Point.frac 0, Point.int 1]

def band11Ops : Prog band11K :=
  [ valid_ops.phaseProduct 0
  , valid_ops.phaseProduct 1
  , valid_ops.addScaled 0 1 false 0
  , valid_ops.phaseProduct 0
  , valid_ops.addScaled 0 1 true 0
  , valid_ops.shiftL 0 6
  , valid_ops.shiftR 0 6
  ]

theorem band11Hpts : band11Pts.length = q band11K := rfl

def band11 : ShorLoweringSetup where
  k := band11K
  hk := by decide
  pts := band11Pts
  hpts := band11Hpts
  good := goodToomCookPoints_of_distinct band11Hpts (by decide +kernel)
  ops := band11Ops
  consumes := by decide +kernel
  returns := by decide +kernel

abbrev band12K : ℕ := 3

def band12Pts : List Point :=
  [Point.int 0, Point.frac 0, Point.int (-1), Point.int 1, Point.frac (-2)]

def band12Ops : Prog band12K :=
  [ valid_ops.phaseProduct 0
  , valid_ops.phaseProduct 2
  , valid_ops.addScaled 0 1 true 0
  , valid_ops.addScaled 2 0 false 0
  , valid_ops.phaseProduct 2
  , valid_ops.addScaled 2 1 false 1
  , valid_ops.phaseProduct 2
  , valid_ops.addScaled 2 0 false 0
  , valid_ops.addScaled 2 0 false 1
  , valid_ops.phaseProduct 2
  , valid_ops.addScaled 0 1 false 0
  , valid_ops.addScaled 2 0 true 2
  , valid_ops.addScaled 2 1 false 1
  , valid_ops.shiftL 0 9
  , valid_ops.shiftR 0 9
  ]

theorem band12Hpts : band12Pts.length = q band12K := rfl

def band12 : ShorLoweringSetup where
  k := band12K
  hk := by decide
  pts := band12Pts
  hpts := band12Hpts
  good := goodToomCookPoints_of_distinct band12Hpts (by decide +kernel)
  ops := band12Ops
  consumes := by decide +kernel
  returns := by decide +kernel

abbrev band13K : ℕ := 3

def band13Pts : List Point :=
  [Point.int 0, Point.frac 0, Point.int (-1), Point.int 1, Point.frac (-2)]

def band13Ops : Prog band13K :=
  [ valid_ops.phaseProduct 0
  , valid_ops.phaseProduct 2
  , valid_ops.addScaled 0 1 true 0
  , valid_ops.addScaled 2 0 false 0
  , valid_ops.phaseProduct 2
  , valid_ops.addScaled 2 1 false 1
  , valid_ops.phaseProduct 2
  , valid_ops.addScaled 2 0 false 0
  , valid_ops.addScaled 2 0 false 1
  , valid_ops.phaseProduct 2
  , valid_ops.addScaled 0 1 false 0
  , valid_ops.addScaled 2 0 true 2
  , valid_ops.addScaled 2 1 false 1
  , valid_ops.shiftL 0 5
  , valid_ops.shiftR 0 5
  ]

theorem band13Hpts : band13Pts.length = q band13K := rfl

def band13 : ShorLoweringSetup where
  k := band13K
  hk := by decide
  pts := band13Pts
  hpts := band13Hpts
  good := goodToomCookPoints_of_distinct band13Hpts (by decide +kernel)
  ops := band13Ops
  consumes := by decide +kernel
  returns := by decide +kernel

abbrev band14K : ℕ := 2

def band14Pts : List Point :=
  [Point.int 0, Point.frac 0, Point.int 1]

def band14Ops : Prog band14K :=
  [ valid_ops.phaseProduct 0
  , valid_ops.phaseProduct 1
  , valid_ops.addScaled 0 1 false 0
  , valid_ops.phaseProduct 0
  , valid_ops.addScaled 0 1 true 0
  , valid_ops.shiftL 0 9
  , valid_ops.shiftR 0 9
  ]

theorem band14Hpts : band14Pts.length = q band14K := rfl

def band14 : ShorLoweringSetup where
  k := band14K
  hk := by decide
  pts := band14Pts
  hpts := band14Hpts
  good := goodToomCookPoints_of_distinct band14Hpts (by decide +kernel)
  ops := band14Ops
  consumes := by decide +kernel
  returns := by decide +kernel

abbrev band15K : ℕ := 3

def band15Pts : List Point :=
  [Point.frac 0, Point.int 0, Point.int (-1), Point.int 1, Point.int (-2)]

def band15Ops : Prog band15K :=
  [ valid_ops.phaseProduct 2
  , valid_ops.phaseProduct 0
  , valid_ops.addScaled 2 1 true 0
  , valid_ops.addScaled 0 2 false 0
  , valid_ops.phaseProduct 0
  , valid_ops.addScaled 0 1 false 1
  , valid_ops.phaseProduct 0
  , valid_ops.addScaled 0 2 false 0
  , valid_ops.addScaled 0 2 false 1
  , valid_ops.phaseProduct 0
  , valid_ops.addScaled 2 1 false 0
  , valid_ops.addScaled 0 2 true 2
  , valid_ops.addScaled 0 1 false 1
  , valid_ops.shiftL 2 10
  , valid_ops.shiftR 2 10
  ]

theorem band15Hpts : band15Pts.length = q band15K := rfl

def band15 : ShorLoweringSetup where
  k := band15K
  hk := by decide
  pts := band15Pts
  hpts := band15Hpts
  good := goodToomCookPoints_of_distinct band15Hpts (by decide +kernel)
  ops := band15Ops
  consumes := by decide +kernel
  returns := by decide +kernel

abbrev band16K : ℕ := 2

def band16Pts : List Point :=
  [Point.int 0, Point.frac 0, Point.int 1]

def band16Ops : Prog band16K :=
  [ valid_ops.phaseProduct 0
  , valid_ops.phaseProduct 1
  , valid_ops.addScaled 0 1 false 0
  , valid_ops.phaseProduct 0
  , valid_ops.addScaled 0 1 true 0
  , valid_ops.shiftL 1 6
  , valid_ops.shiftR 1 6
  ]

theorem band16Hpts : band16Pts.length = q band16K := rfl

def band16 : ShorLoweringSetup where
  k := band16K
  hk := by decide
  pts := band16Pts
  hpts := band16Hpts
  good := goodToomCookPoints_of_distinct band16Hpts (by decide +kernel)
  ops := band16Ops
  consumes := by decide +kernel
  returns := by decide +kernel

abbrev band17K : ℕ := 3

def band17Pts : List Point :=
  [Point.frac 0, Point.int 0, Point.int (-1), Point.int 1, Point.int (-2)]

def band17Ops : Prog band17K :=
  [ valid_ops.phaseProduct 2
  , valid_ops.phaseProduct 0
  , valid_ops.addScaled 2 1 true 0
  , valid_ops.addScaled 0 2 false 0
  , valid_ops.phaseProduct 0
  , valid_ops.addScaled 0 1 false 1
  , valid_ops.phaseProduct 0
  , valid_ops.addScaled 0 2 false 0
  , valid_ops.addScaled 0 2 false 1
  , valid_ops.phaseProduct 0
  , valid_ops.addScaled 2 1 false 0
  , valid_ops.addScaled 0 2 true 2
  , valid_ops.addScaled 0 1 false 1
  , valid_ops.shiftL 0 7
  , valid_ops.shiftR 0 7
  ]

theorem band17Hpts : band17Pts.length = q band17K := rfl

def band17 : ShorLoweringSetup where
  k := band17K
  hk := by decide
  pts := band17Pts
  hpts := band17Hpts
  good := goodToomCookPoints_of_distinct band17Hpts (by decide +kernel)
  ops := band17Ops
  consumes := by decide +kernel
  returns := by decide +kernel

abbrev band18K : ℕ := 3

def band18Pts : List Point :=
  [Point.int 0, Point.frac 0, Point.int (-1), Point.int 1, Point.frac (-2)]

def band18Ops : Prog band18K :=
  [ valid_ops.phaseProduct 0
  , valid_ops.phaseProduct 2
  , valid_ops.addScaled 0 1 true 0
  , valid_ops.addScaled 2 0 false 0
  , valid_ops.phaseProduct 2
  , valid_ops.addScaled 2 1 false 1
  , valid_ops.phaseProduct 2
  , valid_ops.addScaled 2 0 false 0
  , valid_ops.addScaled 2 0 false 1
  , valid_ops.phaseProduct 2
  , valid_ops.addScaled 0 1 false 0
  , valid_ops.addScaled 2 0 true 2
  , valid_ops.addScaled 2 1 false 1
  , valid_ops.shiftL 0 10
  , valid_ops.shiftR 0 10
  ]

theorem band18Hpts : band18Pts.length = q band18K := rfl

def band18 : ShorLoweringSetup where
  k := band18K
  hk := by decide
  pts := band18Pts
  hpts := band18Hpts
  good := goodToomCookPoints_of_distinct band18Hpts (by decide +kernel)
  ops := band18Ops
  consumes := by decide +kernel
  returns := by decide +kernel

abbrev band19K : ℕ := 3

def band19Pts : List Point :=
  [Point.int 0, Point.frac 0, Point.int (-1), Point.int 1, Point.frac (-2)]

def band19Ops : Prog band19K :=
  [ valid_ops.phaseProduct 0
  , valid_ops.phaseProduct 2
  , valid_ops.addScaled 0 1 true 0
  , valid_ops.addScaled 2 0 false 0
  , valid_ops.phaseProduct 2
  , valid_ops.addScaled 2 1 false 1
  , valid_ops.phaseProduct 2
  , valid_ops.addScaled 2 0 false 0
  , valid_ops.addScaled 2 0 false 1
  , valid_ops.phaseProduct 2
  , valid_ops.addScaled 0 1 false 0
  , valid_ops.addScaled 2 0 true 2
  , valid_ops.addScaled 2 1 false 1
  , valid_ops.shiftL 2 10
  , valid_ops.shiftR 2 10
  ]

theorem band19Hpts : band19Pts.length = q band19K := rfl

def band19 : ShorLoweringSetup where
  k := band19K
  hk := by decide
  pts := band19Pts
  hpts := band19Hpts
  good := goodToomCookPoints_of_distinct band19Hpts (by decide +kernel)
  ops := band19Ops
  consumes := by decide +kernel
  returns := by decide +kernel

abbrev band20K : ℕ := 4

def band20Pts : List Point :=
  [Point.frac 0, Point.int 0, Point.int 2, Point.int (-2), Point.int (-1), Point.int 1, Point.frac 2]

def band20Ops : Prog band20K :=
  [ valid_ops.phaseProduct 3
  , valid_ops.phaseProduct 0
  , valid_ops.shiftL 2 2
  , valid_ops.addScaled 2 0 false 0
  , valid_ops.addScaled 2 1 false 1
  , valid_ops.addScaled 2 3 false 3
  , valid_ops.phaseProduct 2
  , valid_ops.addScaled 2 1 true 2
  , valid_ops.addScaled 2 3 true 4
  , valid_ops.phaseProduct 2
  , valid_ops.addScaled 2 0 true 0
  , valid_ops.addScaled 2 0 false 2
  , valid_ops.addScaled 2 1 true 1
  , valid_ops.addScaled 2 3 false 2
  , valid_ops.shiftR 2 2
  , valid_ops.phaseProduct 2
  , valid_ops.addScaled 2 1 false 1
  , valid_ops.addScaled 2 3 false 1
  , valid_ops.phaseProduct 2
  , valid_ops.shiftL 2 1
  , valid_ops.addScaled 2 0 true 1
  , valid_ops.addScaled 2 0 false 3
  , valid_ops.addScaled 2 1 false 1
  , valid_ops.addScaled 2 3 true 0
  , valid_ops.phaseProduct 2
  , valid_ops.addScaled 2 0 true 3
  , valid_ops.addScaled 2 1 true 2
  , valid_ops.addScaled 2 3 true 0
  , valid_ops.shiftR 2 1
  ]

theorem band20Hpts : band20Pts.length = q band20K := rfl

def band20 : ShorLoweringSetup where
  k := band20K
  hk := by decide
  pts := band20Pts
  hpts := band20Hpts
  good := goodToomCookPoints_of_distinct band20Hpts (by decide +kernel)
  ops := band20Ops
  consumes := by decide +kernel
  returns := by decide +kernel

abbrev band21K : ℕ := 3

def band21Pts : List Point :=
  [Point.frac 0, Point.int 0, Point.int (-1), Point.int 1, Point.int (-2)]

def band21Ops : Prog band21K :=
  [ valid_ops.phaseProduct 2
  , valid_ops.phaseProduct 0
  , valid_ops.addScaled 2 1 true 0
  , valid_ops.addScaled 0 2 false 0
  , valid_ops.phaseProduct 0
  , valid_ops.addScaled 0 1 false 1
  , valid_ops.phaseProduct 0
  , valid_ops.addScaled 0 2 false 0
  , valid_ops.addScaled 0 2 false 1
  , valid_ops.phaseProduct 0
  , valid_ops.addScaled 2 1 false 0
  , valid_ops.addScaled 0 2 true 2
  , valid_ops.addScaled 0 1 false 1
  , valid_ops.shiftL 0 9
  , valid_ops.shiftR 0 9
  ]

theorem band21Hpts : band21Pts.length = q band21K := rfl

def band21 : ShorLoweringSetup where
  k := band21K
  hk := by decide
  pts := band21Pts
  hpts := band21Hpts
  good := goodToomCookPoints_of_distinct band21Hpts (by decide +kernel)
  ops := band21Ops
  consumes := by decide +kernel
  returns := by decide +kernel

abbrev band22K : ℕ := 3

def band22Pts : List Point :=
  [Point.frac 0, Point.int 0, Point.int (-1), Point.int 1, Point.int (-2)]

def band22Ops : Prog band22K :=
  [ valid_ops.phaseProduct 2
  , valid_ops.phaseProduct 0
  , valid_ops.addScaled 2 1 true 0
  , valid_ops.addScaled 0 2 false 0
  , valid_ops.phaseProduct 0
  , valid_ops.addScaled 0 1 false 1
  , valid_ops.phaseProduct 0
  , valid_ops.addScaled 0 2 false 0
  , valid_ops.addScaled 0 2 false 1
  , valid_ops.phaseProduct 0
  , valid_ops.addScaled 2 1 false 0
  , valid_ops.addScaled 0 2 true 2
  , valid_ops.addScaled 0 1 false 1
  , valid_ops.shiftL 0 12
  , valid_ops.shiftR 0 12
  ]

theorem band22Hpts : band22Pts.length = q band22K := rfl

def band22 : ShorLoweringSetup where
  k := band22K
  hk := by decide
  pts := band22Pts
  hpts := band22Hpts
  good := goodToomCookPoints_of_distinct band22Hpts (by decide +kernel)
  ops := band22Ops
  consumes := by decide +kernel
  returns := by decide +kernel

abbrev band23K : ℕ := 3

def band23Pts : List Point :=
  [Point.frac 0, Point.int 0, Point.int (-1), Point.int 1, Point.int (-2)]

def band23Ops : Prog band23K :=
  [ valid_ops.phaseProduct 2
  , valid_ops.phaseProduct 0
  , valid_ops.addScaled 2 1 true 0
  , valid_ops.addScaled 0 2 false 0
  , valid_ops.phaseProduct 0
  , valid_ops.addScaled 0 1 false 1
  , valid_ops.phaseProduct 0
  , valid_ops.addScaled 0 2 false 0
  , valid_ops.addScaled 0 2 false 1
  , valid_ops.phaseProduct 0
  , valid_ops.addScaled 2 1 false 0
  , valid_ops.addScaled 0 2 true 2
  , valid_ops.addScaled 0 1 false 1
  , valid_ops.shiftL 2 12
  , valid_ops.shiftR 2 12
  ]

theorem band23Hpts : band23Pts.length = q band23K := rfl

def band23 : ShorLoweringSetup where
  k := band23K
  hk := by decide
  pts := band23Pts
  hpts := band23Hpts
  good := goodToomCookPoints_of_distinct band23Hpts (by decide +kernel)
  ops := band23Ops
  consumes := by decide +kernel
  returns := by decide +kernel

abbrev band24K : ℕ := 2

def band24Pts : List Point :=
  [Point.int 0, Point.frac 0, Point.int 1]

def band24Ops : Prog band24K :=
  [ valid_ops.phaseProduct 0
  , valid_ops.phaseProduct 1
  , valid_ops.addScaled 0 1 false 0
  , valid_ops.phaseProduct 0
  , valid_ops.addScaled 0 1 true 0
  , valid_ops.shiftL 1 7
  , valid_ops.shiftR 1 7
  ]

theorem band24Hpts : band24Pts.length = q band24K := rfl

def band24 : ShorLoweringSetup where
  k := band24K
  hk := by decide
  pts := band24Pts
  hpts := band24Hpts
  good := goodToomCookPoints_of_distinct band24Hpts (by decide +kernel)
  ops := band24Ops
  consumes := by decide +kernel
  returns := by decide +kernel

abbrev band25K : ℕ := 2

def band25Pts : List Point :=
  [Point.int 0, Point.frac 0, Point.int 1]

def band25Ops : Prog band25K :=
  [ valid_ops.phaseProduct 0
  , valid_ops.phaseProduct 1
  , valid_ops.addScaled 0 1 false 0
  , valid_ops.phaseProduct 0
  , valid_ops.addScaled 0 1 true 0
  , valid_ops.shiftL 1 8
  , valid_ops.shiftR 1 8
  ]

theorem band25Hpts : band25Pts.length = q band25K := rfl

def band25 : ShorLoweringSetup where
  k := band25K
  hk := by decide
  pts := band25Pts
  hpts := band25Hpts
  good := goodToomCookPoints_of_distinct band25Hpts (by decide +kernel)
  ops := band25Ops
  consumes := by decide +kernel
  returns := by decide +kernel

abbrev band26K : ℕ := 3

def band26Pts : List Point :=
  [Point.int 0, Point.frac 0, Point.int (-1), Point.int 1, Point.frac (-2)]

def band26Ops : Prog band26K :=
  [ valid_ops.phaseProduct 0
  , valid_ops.phaseProduct 2
  , valid_ops.addScaled 0 1 true 0
  , valid_ops.addScaled 2 0 false 0
  , valid_ops.phaseProduct 2
  , valid_ops.addScaled 2 1 false 1
  , valid_ops.phaseProduct 2
  , valid_ops.addScaled 2 0 false 0
  , valid_ops.addScaled 2 0 false 1
  , valid_ops.phaseProduct 2
  , valid_ops.addScaled 0 1 false 0
  , valid_ops.addScaled 2 0 true 2
  , valid_ops.addScaled 2 1 false 1
  , valid_ops.shiftL 0 12
  , valid_ops.shiftR 0 12
  ]

theorem band26Hpts : band26Pts.length = q band26K := rfl

def band26 : ShorLoweringSetup where
  k := band26K
  hk := by decide
  pts := band26Pts
  hpts := band26Hpts
  good := goodToomCookPoints_of_distinct band26Hpts (by decide +kernel)
  ops := band26Ops
  consumes := by decide +kernel
  returns := by decide +kernel

abbrev band27K : ℕ := 3

def band27Pts : List Point :=
  [Point.frac 0, Point.int 0, Point.int (-1), Point.int 1, Point.int (-2)]

def band27Ops : Prog band27K :=
  [ valid_ops.phaseProduct 2
  , valid_ops.phaseProduct 0
  , valid_ops.addScaled 2 1 true 0
  , valid_ops.addScaled 0 2 false 0
  , valid_ops.phaseProduct 0
  , valid_ops.addScaled 0 1 false 1
  , valid_ops.phaseProduct 0
  , valid_ops.addScaled 0 2 false 0
  , valid_ops.addScaled 0 2 false 1
  , valid_ops.phaseProduct 0
  , valid_ops.addScaled 2 1 false 0
  , valid_ops.addScaled 0 2 true 2
  , valid_ops.addScaled 0 1 false 1
  , valid_ops.shiftL 0 11
  , valid_ops.shiftR 0 11
  ]

theorem band27Hpts : band27Pts.length = q band27K := rfl

def band27 : ShorLoweringSetup where
  k := band27K
  hk := by decide
  pts := band27Pts
  hpts := band27Hpts
  good := goodToomCookPoints_of_distinct band27Hpts (by decide +kernel)
  ops := band27Ops
  consumes := by decide +kernel
  returns := by decide +kernel

abbrev band28K : ℕ := 3

def band28Pts : List Point :=
  [Point.int 0, Point.frac 0, Point.int (-1), Point.int 1, Point.frac (-2)]

def band28Ops : Prog band28K :=
  [ valid_ops.phaseProduct 0
  , valid_ops.phaseProduct 2
  , valid_ops.addScaled 0 1 true 0
  , valid_ops.addScaled 2 0 false 0
  , valid_ops.phaseProduct 2
  , valid_ops.addScaled 2 1 false 1
  , valid_ops.phaseProduct 2
  , valid_ops.addScaled 2 0 false 0
  , valid_ops.addScaled 2 0 false 1
  , valid_ops.phaseProduct 2
  , valid_ops.addScaled 0 1 false 0
  , valid_ops.addScaled 2 0 true 2
  , valid_ops.addScaled 2 1 false 1
  , valid_ops.shiftL 0 11
  , valid_ops.shiftR 0 11
  ]

theorem band28Hpts : band28Pts.length = q band28K := rfl

def band28 : ShorLoweringSetup where
  k := band28K
  hk := by decide
  pts := band28Pts
  hpts := band28Hpts
  good := goodToomCookPoints_of_distinct band28Hpts (by decide +kernel)
  ops := band28Ops
  consumes := by decide +kernel
  returns := by decide +kernel

abbrev band29K : ℕ := 3

def band29Pts : List Point :=
  [Point.int 0, Point.frac 0, Point.int (-1), Point.int 1, Point.frac (-2)]

def band29Ops : Prog band29K :=
  [ valid_ops.phaseProduct 0
  , valid_ops.phaseProduct 2
  , valid_ops.addScaled 0 1 true 0
  , valid_ops.addScaled 2 0 false 0
  , valid_ops.phaseProduct 2
  , valid_ops.addScaled 2 1 false 1
  , valid_ops.phaseProduct 2
  , valid_ops.addScaled 2 0 false 0
  , valid_ops.addScaled 2 0 false 1
  , valid_ops.phaseProduct 2
  , valid_ops.addScaled 0 1 false 0
  , valid_ops.addScaled 2 0 true 2
  , valid_ops.addScaled 2 1 false 1
  , valid_ops.shiftL 0 8
  , valid_ops.shiftR 0 8
  ]

theorem band29Hpts : band29Pts.length = q band29K := rfl

def band29 : ShorLoweringSetup where
  k := band29K
  hk := by decide
  pts := band29Pts
  hpts := band29Hpts
  good := goodToomCookPoints_of_distinct band29Hpts (by decide +kernel)
  ops := band29Ops
  consumes := by decide +kernel
  returns := by decide +kernel

abbrev band30K : ℕ := 2

def band30Pts : List Point :=
  [Point.int 0, Point.frac 0, Point.int 1]

def band30Ops : Prog band30K :=
  [ valid_ops.phaseProduct 0
  , valid_ops.phaseProduct 1
  , valid_ops.addScaled 0 1 false 0
  , valid_ops.phaseProduct 0
  , valid_ops.addScaled 0 1 true 0
  , valid_ops.shiftL 1 9
  , valid_ops.shiftR 1 9
  ]

theorem band30Hpts : band30Pts.length = q band30K := rfl

def band30 : ShorLoweringSetup where
  k := band30K
  hk := by decide
  pts := band30Pts
  hpts := band30Hpts
  good := goodToomCookPoints_of_distinct band30Hpts (by decide +kernel)
  ops := band30Ops
  consumes := by decide +kernel
  returns := by decide +kernel

abbrev band31K : ℕ := 3

def band31Pts : List Point :=
  [Point.frac 0, Point.int 0, Point.int (-1), Point.int 1, Point.int (-2)]

def band31Ops : Prog band31K :=
  [ valid_ops.phaseProduct 2
  , valid_ops.phaseProduct 0
  , valid_ops.addScaled 2 1 true 0
  , valid_ops.addScaled 0 2 false 0
  , valid_ops.phaseProduct 0
  , valid_ops.addScaled 0 1 false 1
  , valid_ops.phaseProduct 0
  , valid_ops.addScaled 0 2 false 0
  , valid_ops.addScaled 0 2 false 1
  , valid_ops.phaseProduct 0
  , valid_ops.addScaled 2 1 false 0
  , valid_ops.addScaled 0 2 true 2
  , valid_ops.addScaled 0 1 false 1
  , valid_ops.shiftL 0 13
  , valid_ops.shiftR 0 13
  ]

theorem band31Hpts : band31Pts.length = q band31K := rfl

def band31 : ShorLoweringSetup where
  k := band31K
  hk := by decide
  pts := band31Pts
  hpts := band31Hpts
  good := goodToomCookPoints_of_distinct band31Hpts (by decide +kernel)
  ops := band31Ops
  consumes := by decide +kernel
  returns := by decide +kernel

def bands : ShorPolicySubmission where
  bands := [(4096, band0), (4095, band1), (4094, band2), (4093, band3), (4092, band4), (4091, band5), (4090, band6), (4089, band7), (4088, band8), (4087, band9), (4086, band10), (4085, band11), (4084, band12), (4083, band13), (4082, band14), (4081, band15), (4080, band16), (4079, band17), (4078, band18), (4077, band19), (4076, band20), (4075, band21), (4074, band22), (4073, band23), (4072, band24), (4071, band25), (4070, band26), (4069, band27), (4068, band28), (4067, band29), (4066, band30), (4065, band31)]
  sorted := by decide
  widthRule := .exact

def tree : ShorLoweringTree :=
  .node 0 11 ![.node 1 7 ![.node 2 5 ![.node 3 3 ![.leaf, .leaf, .leaf], .node 3 3 ![.leaf, .leaf, .leaf], .node 4 3 ![.leaf, .leaf, .leaf], .node 5 3 ![.leaf, .leaf, .leaf], .node 6 3 ![.leaf, .leaf, .leaf]], .node 7 5 ![.node 8 3 ![.leaf, .leaf, .leaf], .node 8 3 ![.leaf, .leaf, .leaf], .node 3 3 ![.leaf, .leaf, .leaf], .node 4 3 ![.leaf, .leaf, .leaf], .node 5 3 ![.leaf, .leaf, .leaf]], .node 9 5 ![.node 10 3 ![.leaf, .leaf, .leaf], .node 5 3 ![.leaf, .leaf, .leaf], .node 5 3 ![.leaf, .leaf, .leaf], .node 11 3 ![.leaf, .leaf, .leaf], .node 11 3 ![.leaf, .leaf, .leaf]], .node 9 5 ![.node 10 3 ![.leaf, .leaf, .leaf], .node 5 3 ![.leaf, .leaf, .leaf], .node 5 3 ![.leaf, .leaf, .leaf], .node 11 3 ![.leaf, .leaf, .leaf], .node 11 3 ![.leaf, .leaf, .leaf]], .node 12 5 ![.node 3 3 ![.leaf, .leaf, .leaf], .node 3 3 ![.leaf, .leaf, .leaf], .node 4 3 ![.leaf, .leaf, .leaf], .node 6 3 ![.leaf, .leaf, .leaf], .node 6 3 ![.leaf, .leaf, .leaf]], .node 13 5 ![.node 10 3 ![.leaf, .leaf, .leaf], .node 10 3 ![.leaf, .leaf, .leaf], .node 9 5 ![.leaf, .leaf, .leaf, .leaf, .leaf], .node 14 3 ![.leaf, .leaf, .leaf], .node 11 3 ![.leaf, .leaf, .leaf]], .node 15 5 ![.node 6 3 ![.leaf, .leaf, .leaf], .node 6 3 ![.leaf, .leaf, .leaf], .node 6 3 ![.leaf, .leaf, .leaf], .node 6 3 ![.leaf, .leaf, .leaf], .node 6 3 ![.leaf, .leaf, .leaf]]], .node 1 7 ![.node 7 5 ![.node 3 3 ![.leaf, .leaf, .leaf], .node 3 3 ![.leaf, .leaf, .leaf], .node 5 3 ![.leaf, .leaf, .leaf], .node 5 3 ![.leaf, .leaf, .leaf], .node 16 3 ![.leaf, .leaf, .leaf]], .node 7 5 ![.node 3 3 ![.leaf, .leaf, .leaf], .node 8 3 ![.leaf, .leaf, .leaf], .node 5 3 ![.leaf, .leaf, .leaf], .node 4 3 ![.leaf, .leaf, .leaf], .node 16 3 ![.leaf, .leaf, .leaf]], .node 17 5 ![.node 5 3 ![.leaf, .leaf, .leaf], .node 5 3 ![.leaf, .leaf, .leaf], .node 16 3 ![.leaf, .leaf, .leaf], .node 11 3 ![.leaf, .leaf, .leaf], .node 16 3 ![.leaf, .leaf, .leaf]], .node 17 5 ![.node 5 3 ![.leaf, .leaf, .leaf], .node 5 3 ![.leaf, .leaf, .leaf], .node 16 3 ![.leaf, .leaf, .leaf], .node 11 3 ![.leaf, .leaf, .leaf], .node 16 3 ![.leaf, .leaf, .leaf]], .node 12 5 ![.node 6 3 ![.leaf, .leaf, .leaf], .node 6 3 ![.leaf, .leaf, .leaf], .node 6 3 ![.leaf, .leaf, .leaf], .node 6 3 ![.leaf, .leaf, .leaf], .node 6 3 ![.leaf, .leaf, .leaf]], .node 18 5 ![.node 6 3 ![.leaf, .leaf, .leaf], .node 6 3 ![.leaf, .leaf, .leaf], .node 6 3 ![.leaf, .leaf, .leaf], .node 6 3 ![.leaf, .leaf, .leaf], .node 6 3 ![.leaf, .leaf, .leaf]], .node 19 5 ![.node 6 3 ![.leaf, .leaf, .leaf], .node 6 3 ![.leaf, .leaf, .leaf], .node 6 3 ![.leaf, .leaf, .leaf], .node 6 3 ![.leaf, .leaf, .leaf], .node 6 3 ![.leaf, .leaf, .leaf]]], .node 20 7 ![.node 7 5 ![.node 3 3 ![.leaf, .leaf, .leaf], .node 10 3 ![.leaf, .leaf, .leaf], .node 9 5 ![.leaf, .leaf, .leaf, .leaf, .leaf], .node 14 3 ![.leaf, .leaf, .leaf], .node 16 3 ![.leaf, .leaf, .leaf]], .node 21 5 ![.node 10 3 ![.leaf, .leaf, .leaf], .node 10 3 ![.leaf, .leaf, .leaf], .node 5 3 ![.leaf, .leaf, .leaf], .node 14 3 ![.leaf, .leaf, .leaf], .node 11 3 ![.leaf, .leaf, .leaf]], .node 22 5 ![.node 5 3 ![.leaf, .leaf, .leaf], .node 4 3 ![.leaf, .leaf, .leaf], .node 5 3 ![.leaf, .leaf, .leaf], .node 16 3 ![.leaf, .leaf, .leaf], .node 6 3 ![.leaf, .leaf, .leaf]], .node 22 5 ![.node 5 3 ![.leaf, .leaf, .leaf], .node 4 3 ![.leaf, .leaf, .leaf], .node 5 3 ![.leaf, .leaf, .leaf], .node 16 3 ![.leaf, .leaf, .leaf], .node 6 3 ![.leaf, .leaf, .leaf]], .node 15 5 ![.node 10 3 ![.leaf, .leaf, .leaf], .node 5 3 ![.leaf, .leaf, .leaf], .node 5 3 ![.leaf, .leaf, .leaf], .node 11 3 ![.leaf, .leaf, .leaf], .node 11 3 ![.leaf, .leaf, .leaf]], .node 19 5 ![.node 5 3 ![.leaf, .leaf, .leaf], .node 5 3 ![.leaf, .leaf, .leaf], .node 5 3 ![.leaf, .leaf, .leaf], .node 11 3 ![.leaf, .leaf, .leaf], .node 11 3 ![.leaf, .leaf, .leaf]], .node 23 5 ![.node 5 3 ![.leaf, .leaf, .leaf], .node 4 3 ![.leaf, .leaf, .leaf], .node 11 3 ![.leaf, .leaf, .leaf], .node 16 3 ![.leaf, .leaf, .leaf], .node 24 3 ![.leaf, .leaf, .leaf]]], .node 20 7 ![.node 7 5 ![.node 3 3 ![.leaf, .leaf, .leaf], .node 10 3 ![.leaf, .leaf, .leaf], .node 9 5 ![.leaf, .leaf, .leaf, .leaf, .leaf], .node 14 3 ![.leaf, .leaf, .leaf], .node 16 3 ![.leaf, .leaf, .leaf]], .node 21 5 ![.node 10 3 ![.leaf, .leaf, .leaf], .node 10 3 ![.leaf, .leaf, .leaf], .node 5 3 ![.leaf, .leaf, .leaf], .node 14 3 ![.leaf, .leaf, .leaf], .node 11 3 ![.leaf, .leaf, .leaf]], .node 22 5 ![.node 5 3 ![.leaf, .leaf, .leaf], .node 4 3 ![.leaf, .leaf, .leaf], .node 5 3 ![.leaf, .leaf, .leaf], .node 16 3 ![.leaf, .leaf, .leaf], .node 6 3 ![.leaf, .leaf, .leaf]], .node 22 5 ![.node 5 3 ![.leaf, .leaf, .leaf], .node 4 3 ![.leaf, .leaf, .leaf], .node 5 3 ![.leaf, .leaf, .leaf], .node 16 3 ![.leaf, .leaf, .leaf], .node 6 3 ![.leaf, .leaf, .leaf]], .node 15 5 ![.node 10 3 ![.leaf, .leaf, .leaf], .node 5 3 ![.leaf, .leaf, .leaf], .node 5 3 ![.leaf, .leaf, .leaf], .node 11 3 ![.leaf, .leaf, .leaf], .node 11 3 ![.leaf, .leaf, .leaf]], .node 19 5 ![.node 5 3 ![.leaf, .leaf, .leaf], .node 5 3 ![.leaf, .leaf, .leaf], .node 5 3 ![.leaf, .leaf, .leaf], .node 11 3 ![.leaf, .leaf, .leaf], .node 11 3 ![.leaf, .leaf, .leaf]], .node 23 5 ![.node 5 3 ![.leaf, .leaf, .leaf], .node 4 3 ![.leaf, .leaf, .leaf], .node 11 3 ![.leaf, .leaf, .leaf], .node 16 3 ![.leaf, .leaf, .leaf], .node 24 3 ![.leaf, .leaf, .leaf]]], .node 20 7 ![.node 2 5 ![.node 10 3 ![.leaf, .leaf, .leaf], .node 3 3 ![.leaf, .leaf, .leaf], .node 9 5 ![.leaf, .leaf, .leaf, .leaf, .leaf], .node 14 3 ![.leaf, .leaf, .leaf], .node 11 3 ![.leaf, .leaf, .leaf]], .node 21 5 ![.node 25 3 ![.leaf, .leaf, .leaf], .node 10 3 ![.leaf, .leaf, .leaf], .node 5 3 ![.leaf, .leaf, .leaf], .node 14 3 ![.leaf, .leaf, .leaf], .node 14 3 ![.leaf, .leaf, .leaf]], .node 23 5 ![.node 5 3 ![.leaf, .leaf, .leaf], .node 4 3 ![.leaf, .leaf, .leaf], .node 5 3 ![.leaf, .leaf, .leaf], .node 16 3 ![.leaf, .leaf, .leaf], .node 11 3 ![.leaf, .leaf, .leaf]], .node 23 5 ![.node 5 3 ![.leaf, .leaf, .leaf], .node 4 3 ![.leaf, .leaf, .leaf], .node 5 3 ![.leaf, .leaf, .leaf], .node 16 3 ![.leaf, .leaf, .leaf], .node 11 3 ![.leaf, .leaf, .leaf]], .node 15 5 ![.node 10 3 ![.leaf, .leaf, .leaf], .node 3 3 ![.leaf, .leaf, .leaf], .node 14 3 ![.leaf, .leaf, .leaf], .node 5 3 ![.leaf, .leaf, .leaf], .node 11 3 ![.leaf, .leaf, .leaf]], .node 19 5 ![.node 3 3 ![.leaf, .leaf, .leaf], .node 10 3 ![.leaf, .leaf, .leaf], .node 14 3 ![.leaf, .leaf, .leaf], .node 5 3 ![.leaf, .leaf, .leaf], .node 16 3 ![.leaf, .leaf, .leaf]], .node 26 5 ![.node 5 3 ![.leaf, .leaf, .leaf], .node 4 3 ![.leaf, .leaf, .leaf], .node 5 3 ![.leaf, .leaf, .leaf], .node 11 3 ![.leaf, .leaf, .leaf], .node 11 3 ![.leaf, .leaf, .leaf]]], .node 20 7 ![.node 2 5 ![.node 10 3 ![.leaf, .leaf, .leaf], .node 10 3 ![.leaf, .leaf, .leaf], .node 9 5 ![.leaf, .leaf, .leaf, .leaf, .leaf], .node 14 3 ![.leaf, .leaf, .leaf], .node 11 3 ![.leaf, .leaf, .leaf]], .node 21 5 ![.node 25 3 ![.leaf, .leaf, .leaf], .node 10 3 ![.leaf, .leaf, .leaf], .node 5 3 ![.leaf, .leaf, .leaf], .node 14 3 ![.leaf, .leaf, .leaf], .node 14 3 ![.leaf, .leaf, .leaf]], .node 23 5 ![.node 4 3 ![.leaf, .leaf, .leaf], .node 4 3 ![.leaf, .leaf, .leaf], .node 5 3 ![.leaf, .leaf, .leaf], .node 16 3 ![.leaf, .leaf, .leaf], .node 11 3 ![.leaf, .leaf, .leaf]], .node 23 5 ![.node 4 3 ![.leaf, .leaf, .leaf], .node 4 3 ![.leaf, .leaf, .leaf], .node 5 3 ![.leaf, .leaf, .leaf], .node 16 3 ![.leaf, .leaf, .leaf], .node 11 3 ![.leaf, .leaf, .leaf]], .node 15 5 ![.node 4 3 ![.leaf, .leaf, .leaf], .node 10 3 ![.leaf, .leaf, .leaf], .node 14 3 ![.leaf, .leaf, .leaf], .node 14 3 ![.leaf, .leaf, .leaf], .node 11 3 ![.leaf, .leaf, .leaf]], .node 19 5 ![.node 3 3 ![.leaf, .leaf, .leaf], .node 10 3 ![.leaf, .leaf, .leaf], .node 14 3 ![.leaf, .leaf, .leaf], .node 5 3 ![.leaf, .leaf, .leaf], .node 16 3 ![.leaf, .leaf, .leaf]], .node 26 5 ![.node 5 3 ![.leaf, .leaf, .leaf], .node 4 3 ![.leaf, .leaf, .leaf], .node 5 3 ![.leaf, .leaf, .leaf], .node 11 3 ![.leaf, .leaf, .leaf], .node 11 3 ![.leaf, .leaf, .leaf]]], .node 20 7 ![.node 2 5 ![.node 10 3 ![.leaf, .leaf, .leaf], .node 10 3 ![.leaf, .leaf, .leaf], .node 9 5 ![.leaf, .leaf, .leaf, .leaf, .leaf], .node 14 3 ![.leaf, .leaf, .leaf], .node 11 3 ![.leaf, .leaf, .leaf]], .node 7 5 ![.node 10 3 ![.leaf, .leaf, .leaf], .node 10 3 ![.leaf, .leaf, .leaf], .node 5 3 ![.leaf, .leaf, .leaf], .node 14 3 ![.leaf, .leaf, .leaf], .node 14 3 ![.leaf, .leaf, .leaf]], .node 27 5 ![.node 5 3 ![.leaf, .leaf, .leaf], .node 4 3 ![.leaf, .leaf, .leaf], .node 5 3 ![.leaf, .leaf, .leaf], .node 16 3 ![.leaf, .leaf, .leaf], .node 11 3 ![.leaf, .leaf, .leaf]], .node 27 5 ![.node 5 3 ![.leaf, .leaf, .leaf], .node 4 3 ![.leaf, .leaf, .leaf], .node 5 3 ![.leaf, .leaf, .leaf], .node 16 3 ![.leaf, .leaf, .leaf], .node 11 3 ![.leaf, .leaf, .leaf]], .node 15 5 ![.node 4 3 ![.leaf, .leaf, .leaf], .node 10 3 ![.leaf, .leaf, .leaf], .node 14 3 ![.leaf, .leaf, .leaf], .node 14 3 ![.leaf, .leaf, .leaf], .node 11 3 ![.leaf, .leaf, .leaf]], .node 15 5 ![.node 4 3 ![.leaf, .leaf, .leaf], .node 10 3 ![.leaf, .leaf, .leaf], .node 14 3 ![.leaf, .leaf, .leaf], .node 14 3 ![.leaf, .leaf, .leaf], .node 11 3 ![.leaf, .leaf, .leaf]], .node 28 5 ![.node 5 3 ![.leaf, .leaf, .leaf], .node 4 3 ![.leaf, .leaf, .leaf], .node 5 3 ![.leaf, .leaf, .leaf], .node 11 3 ![.leaf, .leaf, .leaf], .node 11 3 ![.leaf, .leaf, .leaf]]], .node 20 7 ![.node 29 5 ![.node 10 3 ![.leaf, .leaf, .leaf], .node 10 3 ![.leaf, .leaf, .leaf], .node 9 5 ![.leaf, .leaf, .leaf, .leaf, .leaf], .node 9 5 ![.leaf, .leaf, .leaf, .leaf, .leaf], .node 5 3 ![.leaf, .leaf, .leaf]], .node 7 5 ![.node 10 3 ![.leaf, .leaf, .leaf], .node 10 3 ![.leaf, .leaf, .leaf], .node 5 3 ![.leaf, .leaf, .leaf], .node 14 3 ![.leaf, .leaf, .leaf], .node 14 3 ![.leaf, .leaf, .leaf]], .node 27 5 ![.node 5 3 ![.leaf, .leaf, .leaf], .node 4 3 ![.leaf, .leaf, .leaf], .node 5 3 ![.leaf, .leaf, .leaf], .node 16 3 ![.leaf, .leaf, .leaf], .node 11 3 ![.leaf, .leaf, .leaf]], .node 27 5 ![.node 5 3 ![.leaf, .leaf, .leaf], .node 4 3 ![.leaf, .leaf, .leaf], .node 5 3 ![.leaf, .leaf, .leaf], .node 16 3 ![.leaf, .leaf, .leaf], .node 11 3 ![.leaf, .leaf, .leaf]], .node 15 5 ![.node 4 3 ![.leaf, .leaf, .leaf], .node 10 3 ![.leaf, .leaf, .leaf], .node 14 3 ![.leaf, .leaf, .leaf], .node 14 3 ![.leaf, .leaf, .leaf], .node 11 3 ![.leaf, .leaf, .leaf]], .node 15 5 ![.node 4 3 ![.leaf, .leaf, .leaf], .node 10 3 ![.leaf, .leaf, .leaf], .node 14 3 ![.leaf, .leaf, .leaf], .node 14 3 ![.leaf, .leaf, .leaf], .node 11 3 ![.leaf, .leaf, .leaf]], .node 28 5 ![.node 5 3 ![.leaf, .leaf, .leaf], .node 4 3 ![.leaf, .leaf, .leaf], .node 5 3 ![.leaf, .leaf, .leaf], .node 11 3 ![.leaf, .leaf, .leaf], .node 11 3 ![.leaf, .leaf, .leaf]]], .node 20 7 ![.node 15 5 ![.node 10 3 ![.leaf, .leaf, .leaf], .node 10 3 ![.leaf, .leaf, .leaf], .node 30 3 ![.leaf, .leaf, .leaf], .node 14 3 ![.leaf, .leaf, .leaf], .node 11 3 ![.leaf, .leaf, .leaf]], .node 12 5 ![.node 10 3 ![.leaf, .leaf, .leaf], .node 3 3 ![.leaf, .leaf, .leaf], .node 9 5 ![.leaf, .leaf, .leaf, .leaf, .leaf], .node 14 3 ![.leaf, .leaf, .leaf], .node 11 3 ![.leaf, .leaf, .leaf]], .node 31 5 ![.node 5 3 ![.leaf, .leaf, .leaf], .node 5 3 ![.leaf, .leaf, .leaf], .node 6 3 ![.leaf, .leaf, .leaf], .node 6 3 ![.leaf, .leaf, .leaf], .node 6 3 ![.leaf, .leaf, .leaf]], .node 31 5 ![.node 5 3 ![.leaf, .leaf, .leaf], .node 5 3 ![.leaf, .leaf, .leaf], .node 6 3 ![.leaf, .leaf, .leaf], .node 6 3 ![.leaf, .leaf, .leaf], .node 6 3 ![.leaf, .leaf, .leaf]], .node 27 5 ![.node 5 3 ![.leaf, .leaf, .leaf], .node 5 3 ![.leaf, .leaf, .leaf], .node 5 3 ![.leaf, .leaf, .leaf], .node 11 3 ![.leaf, .leaf, .leaf], .node 11 3 ![.leaf, .leaf, .leaf]], .node 28 5 ![.node 5 3 ![.leaf, .leaf, .leaf], .node 9 5 ![.leaf, .leaf, .leaf, .leaf, .leaf], .node 14 3 ![.leaf, .leaf, .leaf], .node 11 3 ![.leaf, .leaf, .leaf], .node 11 3 ![.leaf, .leaf, .leaf]], .node 23 5 ![.node 5 3 ![.leaf, .leaf, .leaf], .node 5 3 ![.leaf, .leaf, .leaf], .node 11 3 ![.leaf, .leaf, .leaf], .node 11 3 ![.leaf, .leaf, .leaf], .node 24 3 ![.leaf, .leaf, .leaf]]], .node 20 7 ![.node 19 5 ![.node 10 3 ![.leaf, .leaf, .leaf], .node 10 3 ![.leaf, .leaf, .leaf], .node 30 3 ![.leaf, .leaf, .leaf], .node 14 3 ![.leaf, .leaf, .leaf], .node 11 3 ![.leaf, .leaf, .leaf]], .node 12 5 ![.node 10 3 ![.leaf, .leaf, .leaf], .node 10 3 ![.leaf, .leaf, .leaf], .node 9 5 ![.leaf, .leaf, .leaf, .leaf, .leaf], .node 14 3 ![.leaf, .leaf, .leaf], .node 11 3 ![.leaf, .leaf, .leaf]], .node 31 5 ![.node 5 3 ![.leaf, .leaf, .leaf], .node 5 3 ![.leaf, .leaf, .leaf], .node 11 3 ![.leaf, .leaf, .leaf], .node 11 3 ![.leaf, .leaf, .leaf], .node 24 3 ![.leaf, .leaf, .leaf]], .node 31 5 ![.node 5 3 ![.leaf, .leaf, .leaf], .node 5 3 ![.leaf, .leaf, .leaf], .node 11 3 ![.leaf, .leaf, .leaf], .node 11 3 ![.leaf, .leaf, .leaf], .node 24 3 ![.leaf, .leaf, .leaf]], .node 27 5 ![.node 10 3 ![.leaf, .leaf, .leaf], .node 5 3 ![.leaf, .leaf, .leaf], .node 14 3 ![.leaf, .leaf, .leaf], .node 11 3 ![.leaf, .leaf, .leaf], .node 16 3 ![.leaf, .leaf, .leaf]], .node 27 5 ![.node 10 3 ![.leaf, .leaf, .leaf], .node 5 3 ![.leaf, .leaf, .leaf], .node 14 3 ![.leaf, .leaf, .leaf], .node 11 3 ![.leaf, .leaf, .leaf], .node 16 3 ![.leaf, .leaf, .leaf]], .node 23 5 ![.node 14 3 ![.leaf, .leaf, .leaf], .node 9 5 ![.leaf, .leaf, .leaf, .leaf, .leaf], .node 11 3 ![.leaf, .leaf, .leaf], .node 16 3 ![.leaf, .leaf, .leaf], .node 24 3 ![.leaf, .leaf, .leaf]]], .node 20 7 ![.node 19 5 ![.node 10 3 ![.leaf, .leaf, .leaf], .node 10 3 ![.leaf, .leaf, .leaf], .node 30 3 ![.leaf, .leaf, .leaf], .node 14 3 ![.leaf, .leaf, .leaf], .node 11 3 ![.leaf, .leaf, .leaf]], .node 12 5 ![.node 10 3 ![.leaf, .leaf, .leaf], .node 10 3 ![.leaf, .leaf, .leaf], .node 9 5 ![.leaf, .leaf, .leaf, .leaf, .leaf], .node 14 3 ![.leaf, .leaf, .leaf], .node 11 3 ![.leaf, .leaf, .leaf]], .node 31 5 ![.node 5 3 ![.leaf, .leaf, .leaf], .node 5 3 ![.leaf, .leaf, .leaf], .node 11 3 ![.leaf, .leaf, .leaf], .node 11 3 ![.leaf, .leaf, .leaf], .node 24 3 ![.leaf, .leaf, .leaf]], .node 31 5 ![.node 5 3 ![.leaf, .leaf, .leaf], .node 5 3 ![.leaf, .leaf, .leaf], .node 11 3 ![.leaf, .leaf, .leaf], .node 11 3 ![.leaf, .leaf, .leaf], .node 24 3 ![.leaf, .leaf, .leaf]], .node 27 5 ![.node 10 3 ![.leaf, .leaf, .leaf], .node 5 3 ![.leaf, .leaf, .leaf], .node 14 3 ![.leaf, .leaf, .leaf], .node 11 3 ![.leaf, .leaf, .leaf], .node 16 3 ![.leaf, .leaf, .leaf]], .node 27 5 ![.node 10 3 ![.leaf, .leaf, .leaf], .node 5 3 ![.leaf, .leaf, .leaf], .node 14 3 ![.leaf, .leaf, .leaf], .node 11 3 ![.leaf, .leaf, .leaf], .node 16 3 ![.leaf, .leaf, .leaf]], .node 23 5 ![.node 14 3 ![.leaf, .leaf, .leaf], .node 9 5 ![.leaf, .leaf, .leaf, .leaf, .leaf], .node 11 3 ![.leaf, .leaf, .leaf], .node 16 3 ![.leaf, .leaf, .leaf], .node 24 3 ![.leaf, .leaf, .leaf]]]]

def policy : ShorTreeSubmission where
  bands := bands
  tree := tree
  wellFormed := by decide +kernel

def phaseProductEntry : String := "89111286eea03260c2383e54229088d877d1d78a"

def submittedPhaseLeaf : Shor.PhaseLeaf := .signedProduct

def submittedDesign : Shor.SubmissionDesign := { readout := .semiclassical }

def submittedComparator : Shor.ComparatorChoice := .hrsPPHybrid

def submittedHybridStep3 : Shor.HybridStep3 := .flagCarry

def submittedHybridApproxCT : Shor.HybridApproxCT := { wide := some 33, carry := some 33, accum := some 33, low := some 33 }

def submittedFullRunDesign : Shor.FullRunDesign :=
  { data := some ⟨.catalytic, .approximate ⟨188050233047022327466493809, 30, by decide, by decide, by decide⟩⟩,
    work := some ⟨.catalytic, .approximate ⟨215944194942499009191240027, 30, by decide, by decide, by decide⟩⟩,
    synthesis := some .mixedFallback }

end TreePolicySubmission
