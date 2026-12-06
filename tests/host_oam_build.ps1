<#
.SYNOPSIS
  Stage 5 step 3 M2 host harness checks (tools/host_oam_build.py): trap / bound self-test on stubs, the built ROM's mask,
  dummies and bank-4 trampolines, then the REAL builder over the 11,300 captured displays with every store trapped and the
  OAM bytes + sprite palette shadow compared with the byte-exact reference tools/nes_oam_ref.py (both passes: odd =
  traffic 15-30 + palettes through _oam_traffic_call, clouds 37-42 through _oam_even_call on both parities), and the car.
  Extra arguments go to the differential run (e.g. --max-cycles 3900).
#>
$root = Split-Path -Parent $PSScriptRoot
$py = Join-Path $root 'tools\host_oam_build.py'
$rc = 0
& python -I $py --selftest;    if ($LASTEXITCODE) { $rc = 1 }
& python -I $py --rom-checks;  if ($LASTEXITCODE) { $rc = 1 }
& python -I $py --pass both --oam-allow 15-30,37-42 --allow __current_bank --own ob_ --own sob_ --own _spr_cloud_pal `
    --ref (Join-Path $root 'tools\nes_oam_ref.py') --max-cycles 3900 --max-cycles-even 1500 @args; if ($LASTEXITCODE) { $rc = 1 }
# the player car (entries 4-6) + its palette shadow bytes
& python -I $py --entry _oam_car --oam-allow 4-6 --own _oc_ --own oc_ --pal 19-21 --max-cycles 400; if ($LASTEXITCODE) { $rc = 1 }
exit $rc
