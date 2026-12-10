# Instructions

- Following Playwright test failed.
- Explain why, be concise, respect Playwright best practices.
- Provide a snippet of code with the fix, if possible.

# Test info

- Name: smoke/visual-regression.spec.ts >> Visual regression — authenticated pages (full-page) >> free-agency-out-of-phase-mobile
- Location: tests/e2e/smoke/visual-regression.spec.ts:258:9

# Error details

```
Error: expect(page).toHaveScreenshot(expected) failed

  22293 pixels (ratio 0.03 of all image pixels) are different.

  Snapshot: free-agency-out-of-phase-mobile.png

Call log:
  - Expect "toHaveScreenshot(free-agency-out-of-phase-mobile.png)" with timeout 10000ms
    - verifying given screenshot expectation
  - taking page screenshot
    - disabled all CSS animations
  - waiting for fonts to load...
  - fonts loaded
  - 22293 pixels (ratio 0.03 of all image pixels) are different.
  - waiting 100ms before taking screenshot
  - taking page screenshot
    - disabled all CSS animations
  - waiting for fonts to load...
  - fonts loaded
  - captured a stable screenshot
  - 22293 pixels (ratio 0.03 of all image pixels) are different.

```

# Page snapshot

```yaml
- generic [active] [ref=f1e1]:
  - navigation [ref=f1e2]:
    - link "Switch to localhost" [ref=f1e5] [cursor=pointer]:
      - /url: http://localhost/ibl5/modules.php?name=FreeAgency
    - generic [ref=f1e10]:
      - link "IBL Sim League" [ref=f1e11] [cursor=pointer]:
        - /url: index.php
        - generic [ref=f1e18]:
          - generic [ref=f1e19]: IBL
          - generic [ref=f1e20]: Sim League
      - generic [ref=f1e21]:
        - button "Switch to desktop view" [ref=f1e22]
        - button "Toggle menu" [ref=f1e25]
  - main [ref=f1e26]:
    - status [ref=f1e27]: "Admin mode: You can view this module, but it is currently closed to non-admin GMs."
    - heading "Free Agency" [level=1] [ref=f1e28]
    - region "Players under contract" [ref=f1e30]:
      - table [ref=f1e31]:
        - rowgroup [ref=f1e39]:
          - row [ref=f1e40]:
            - columnheader "Players Under Contract" [ref=f1e41]
          - row [ref=f1e43]:
            - columnheader "Pos" [ref=f1e44] [cursor=pointer]
            - columnheader "Player" [ref=f1e45] [cursor=pointer]
            - columnheader "Age" [ref=f1e46] [cursor=pointer]
            - columnheader "2ga" [ref=f1e47] [cursor=pointer]
            - columnheader "2g%" [ref=f1e48] [cursor=pointer]
            - columnheader "fta" [ref=f1e49] [cursor=pointer]
            - columnheader "ft%" [ref=f1e50] [cursor=pointer]
            - columnheader "3ga" [ref=f1e51] [cursor=pointer]
            - columnheader "3g%" [ref=f1e52] [cursor=pointer]
            - columnheader "orb" [ref=f1e53] [cursor=pointer]
            - columnheader "drb" [ref=f1e54] [cursor=pointer]
            - columnheader "ast" [ref=f1e55] [cursor=pointer]
            - columnheader "stl" [ref=f1e56] [cursor=pointer]
            - columnheader "tvr" [ref=f1e57] [cursor=pointer]
            - columnheader "blk" [ref=f1e58] [cursor=pointer]
            - columnheader "foul" [ref=f1e59] [cursor=pointer]
            - columnheader "oo" [ref=f1e60] [cursor=pointer]
            - columnheader "do" [ref=f1e61] [cursor=pointer]
            - columnheader "po" [ref=f1e62] [cursor=pointer]
            - columnheader "to" [ref=f1e63] [cursor=pointer]
            - columnheader "od" [ref=f1e64] [cursor=pointer]
            - columnheader "dd" [ref=f1e65] [cursor=pointer]
            - columnheader "pd" [ref=f1e66] [cursor=pointer]
            - columnheader "td" [ref=f1e67] [cursor=pointer]
            - columnheader "T" [ref=f1e68] [cursor=pointer]
            - columnheader "S" [ref=f1e69] [cursor=pointer]
            - columnheader "I" [ref=f1e70] [cursor=pointer]
            - columnheader "25-26" [ref=f1e71] [cursor=pointer]
            - columnheader "26-27" [ref=f1e72] [cursor=pointer]
            - columnheader "27-28" [ref=f1e73] [cursor=pointer]
            - columnheader "28-29" [ref=f1e74] [cursor=pointer]
            - columnheader "29-30" [ref=f1e75] [cursor=pointer]
            - columnheader "30-31" [ref=f1e76] [cursor=pointer]
            - columnheader "Loy" [ref=f1e77] [cursor=pointer]
            - columnheader "PFW" [ref=f1e78] [cursor=pointer]
            - columnheader "PT" [ref=f1e79] [cursor=pointer]
            - columnheader "Sec" [ref=f1e80] [cursor=pointer]
            - columnheader "Trd" [ref=f1e81] [cursor=pointer]
        - rowgroup [ref=f1e82]:
          - row [ref=f1e83]:
            - cell "SG" [ref=f1e84]
            - cell [ref=f1e85]:
              - link "Test Player" [ref=f1e86] [cursor=pointer]:
                - /url: ./modules.php?name=Player&pa=showpage&pid=1
            - cell "28" [ref=f1e87]
            - cell "0" [ref=f1e88]
            - cell "0" [ref=f1e89]
            - cell "0" [ref=f1e90]
            - cell "0" [ref=f1e91]
            - cell "0" [ref=f1e92]
            - cell "0" [ref=f1e93]
            - cell "0" [ref=f1e94]
            - cell "0" [ref=f1e95]
            - cell "0" [ref=f1e96]
            - cell "0" [ref=f1e97]
            - cell "65" [ref=f1e98]
            - cell "0" [ref=f1e99]
            - cell "0" [ref=f1e100]
            - cell "75" [ref=f1e101]
            - cell "65" [ref=f1e102]
            - cell "72" [ref=f1e103]
            - cell "70" [ref=f1e104]
            - cell "70" [ref=f1e105]
            - cell "60" [ref=f1e106]
            - cell "68" [ref=f1e107]
            - cell "0" [ref=f1e108]
            - cell "0" [ref=f1e109]
            - cell "0" [ref=f1e110]
            - cell "0" [ref=f1e111]
            - cell "880" [ref=f1e112]
            - cell "0" [ref=f1e113]
            - cell "0" [ref=f1e114]
            - cell "0" [ref=f1e115]
            - cell "0" [ref=f1e116]
            - cell "0" [ref=f1e117]
            - cell "0" [ref=f1e118]
            - cell "0" [ref=f1e119]
            - cell "0" [ref=f1e120]
            - cell "0" [ref=f1e121]
            - cell "0" [ref=f1e122]
          - row [ref=f1e123]:
            - cell "PF" [ref=f1e124]
            - cell [ref=f1e125]:
              - link "T.P. Two" [ref=f1e126] [cursor=pointer]:
                - /url: ./modules.php?name=Player&pa=showpage&pid=2
            - cell "26" [ref=f1e127]
            - cell "0" [ref=f1e128]
            - cell "0" [ref=f1e129]
            - cell "0" [ref=f1e130]
            - cell "0" [ref=f1e131]
            - cell "0" [ref=f1e132]
            - cell "0" [ref=f1e133]
            - cell "0" [ref=f1e134]
            - cell "0" [ref=f1e135]
            - cell "0" [ref=f1e136]
            - cell "0" [ref=f1e137]
            - cell "63" [ref=f1e138]
            - cell "0" [ref=f1e139]
            - cell "0" [ref=f1e140]
            - cell "72" [ref=f1e141]
            - cell "63" [ref=f1e142]
            - cell "70" [ref=f1e143]
            - cell "68" [ref=f1e144]
            - cell "68" [ref=f1e145]
            - cell "58" [ref=f1e146]
            - cell "66" [ref=f1e147]
            - cell "0" [ref=f1e148]
            - cell "0" [ref=f1e149]
            - cell "0" [ref=f1e150]
            - cell "0" [ref=f1e151]
            - cell "660" [ref=f1e152]
            - cell "0" [ref=f1e153]
            - cell "0" [ref=f1e154]
            - cell "0" [ref=f1e155]
            - cell "0" [ref=f1e156]
            - cell "0" [ref=f1e157]
            - cell "0" [ref=f1e158]
            - cell "0" [ref=f1e159]
            - cell "0" [ref=f1e160]
            - cell "0" [ref=f1e161]
            - cell "0" [ref=f1e162]
          - row [ref=f1e163]:
            - cell "PG" [ref=f1e164]
            - cell [ref=f1e165]:
              - link "Metros PG" [ref=f1e166] [cursor=pointer]:
                - /url: ./modules.php?name=Player&pa=showpage&pid=20
            - cell "27" [ref=f1e167]
            - cell "0" [ref=f1e168]
            - cell "0" [ref=f1e169]
            - cell "0" [ref=f1e170]
            - cell "0" [ref=f1e171]
            - cell "0" [ref=f1e172]
            - cell "0" [ref=f1e173]
            - cell "0" [ref=f1e174]
            - cell "0" [ref=f1e175]
            - cell "0" [ref=f1e176]
            - cell "0" [ref=f1e177]
            - cell "65" [ref=f1e178]
            - cell "0" [ref=f1e179]
            - cell "0" [ref=f1e180]
            - cell "76" [ref=f1e181]
            - cell "66" [ref=f1e182]
            - cell "72" [ref=f1e183]
            - cell "70" [ref=f1e184]
            - cell "70" [ref=f1e185]
            - cell "60" [ref=f1e186]
            - cell "68" [ref=f1e187]
            - cell "0" [ref=f1e188]
            - cell "0" [ref=f1e189]
            - cell "0" [ref=f1e190]
            - cell "0" [ref=f1e191]
            - cell "330" [ref=f1e192]
            - cell "0" [ref=f1e193]
            - cell "0" [ref=f1e194]
            - cell "0" [ref=f1e195]
            - cell "0" [ref=f1e196]
            - cell "0" [ref=f1e197]
            - cell "0" [ref=f1e198]
            - cell "0" [ref=f1e199]
            - cell "0" [ref=f1e200]
            - cell "0" [ref=f1e201]
            - cell "0" [ref=f1e202]
          - row [ref=f1e203]:
            - cell "SF" [ref=f1e204]
            - cell [ref=f1e205]:
              - link "Metros SF" [ref=f1e206] [cursor=pointer]:
                - /url: ./modules.php?name=Player&pa=showpage&pid=21
            - cell "26" [ref=f1e207]
            - cell "0" [ref=f1e208]
            - cell "0" [ref=f1e209]
            - cell "0" [ref=f1e210]
            - cell "0" [ref=f1e211]
            - cell "0" [ref=f1e212]
            - cell "0" [ref=f1e213]
            - cell "0" [ref=f1e214]
            - cell "0" [ref=f1e215]
            - cell "0" [ref=f1e216]
            - cell "0" [ref=f1e217]
            - cell "63" [ref=f1e218]
            - cell "0" [ref=f1e219]
            - cell "0" [ref=f1e220]
            - cell "74" [ref=f1e221]
            - cell "64" [ref=f1e222]
            - cell "70" [ref=f1e223]
            - cell "68" [ref=f1e224]
            - cell "68" [ref=f1e225]
            - cell "58" [ref=f1e226]
            - cell "66" [ref=f1e227]
            - cell "0" [ref=f1e228]
            - cell "0" [ref=f1e229]
            - cell "0" [ref=f1e230]
            - cell "0" [ref=f1e231]
            - cell "220" [ref=f1e232]
            - cell "0" [ref=f1e233]
            - cell "0" [ref=f1e234]
            - cell "0" [ref=f1e235]
            - cell "0" [ref=f1e236]
            - cell "0" [ref=f1e237]
            - cell "0" [ref=f1e238]
            - cell "0" [ref=f1e239]
            - cell "0" [ref=f1e240]
            - cell "0" [ref=f1e241]
            - cell "0" [ref=f1e242]
          - row [ref=f1e243]:
            - cell "C" [ref=f1e244]
            - cell [ref=f1e245]:
              - link "Metros Center" [ref=f1e246] [cursor=pointer]:
                - /url: ./modules.php?name=Player&pa=showpage&pid=22
            - cell "29" [ref=f1e247]
            - cell "0" [ref=f1e248]
            - cell "0" [ref=f1e249]
            - cell "0" [ref=f1e250]
            - cell "0" [ref=f1e251]
            - cell "0" [ref=f1e252]
            - cell "0" [ref=f1e253]
            - cell "0" [ref=f1e254]
            - cell "0" [ref=f1e255]
            - cell "0" [ref=f1e256]
            - cell "0" [ref=f1e257]
            - cell "69" [ref=f1e258]
            - cell "0" [ref=f1e259]
            - cell "0" [ref=f1e260]
            - cell "78" [ref=f1e261]
            - cell "68" [ref=f1e262]
            - cell "76" [ref=f1e263]
            - cell "74" [ref=f1e264]
            - cell "72" [ref=f1e265]
            - cell "64" [ref=f1e266]
            - cell "72" [ref=f1e267]
            - cell "0" [ref=f1e268]
            - cell "0" [ref=f1e269]
            - cell "0" [ref=f1e270]
            - cell "0" [ref=f1e271]
            - cell "330" [ref=f1e272]
            - cell "0" [ref=f1e273]
            - cell "0" [ref=f1e274]
            - cell "0" [ref=f1e275]
            - cell "0" [ref=f1e276]
            - cell "0" [ref=f1e277]
            - cell "0" [ref=f1e278]
            - cell "0" [ref=f1e279]
            - cell "0" [ref=f1e280]
            - cell "0" [ref=f1e281]
            - cell "0" [ref=f1e282]
          - row [ref=f1e283]:
            - cell "PG" [ref=f1e284]
            - cell [ref=f1e285]:
              - link "M.B. PG" [ref=f1e286] [cursor=pointer]:
                - /url: ./modules.php?name=Player&pa=showpage&pid=25
            - cell "24" [ref=f1e287]
            - cell "0" [ref=f1e288]
            - cell "0" [ref=f1e289]
            - cell "0" [ref=f1e290]
            - cell "0" [ref=f1e291]
            - cell "0" [ref=f1e292]
            - cell "0" [ref=f1e293]
            - cell "0" [ref=f1e294]
            - cell "0" [ref=f1e295]
            - cell "0" [ref=f1e296]
            - cell "0" [ref=f1e297]
            - cell "60" [ref=f1e298]
            - cell "0" [ref=f1e299]
            - cell "0" [ref=f1e300]
            - cell "70" [ref=f1e301]
            - cell "60" [ref=f1e302]
            - cell "67" [ref=f1e303]
            - cell "65" [ref=f1e304]
            - cell "65" [ref=f1e305]
            - cell "55" [ref=f1e306]
            - cell "63" [ref=f1e307]
            - cell "0" [ref=f1e308]
            - cell "0" [ref=f1e309]
            - cell "0" [ref=f1e310]
            - cell "0" [ref=f1e311]
            - cell "110" [ref=f1e312]
            - cell "0" [ref=f1e313]
            - cell "0" [ref=f1e314]
            - cell "0" [ref=f1e315]
            - cell "0" [ref=f1e316]
            - cell "0" [ref=f1e317]
            - cell "0" [ref=f1e318]
            - cell "0" [ref=f1e319]
            - cell "0" [ref=f1e320]
            - cell "0" [ref=f1e321]
            - cell "0" [ref=f1e322]
          - row [ref=f1e323]:
            - cell "C" [ref=f1e324]
            - cell [ref=f1e325]:
              - link "K. Papadopoulos" [ref=f1e326] [cursor=pointer]:
                - /url: ./modules.php?name=Player&pa=showpage&pid=200000030
            - cell "27" [ref=f1e327]
            - cell "0" [ref=f1e328]
            - cell "0" [ref=f1e329]
            - cell "0" [ref=f1e330]
            - cell "0" [ref=f1e331]
            - cell "0" [ref=f1e332]
            - cell "0" [ref=f1e333]
            - cell "0" [ref=f1e334]
            - cell "0" [ref=f1e335]
            - cell "0" [ref=f1e336]
            - cell "0" [ref=f1e337]
            - cell "0" [ref=f1e338]
            - cell "0" [ref=f1e339]
            - cell "0" [ref=f1e340]
            - cell "70" [ref=f1e341]
            - cell "60" [ref=f1e342]
            - cell "68" [ref=f1e343]
            - cell "66" [ref=f1e344]
            - cell "65" [ref=f1e345]
            - cell "55" [ref=f1e346]
            - cell "64" [ref=f1e347]
            - cell "61" [ref=f1e348]
            - cell "0" [ref=f1e349]
            - cell "0" [ref=f1e350]
            - cell "0" [ref=f1e351]
            - cell "440" [ref=f1e352]
            - cell "0" [ref=f1e353]
            - cell "0" [ref=f1e354]
            - cell "0" [ref=f1e355]
            - cell "0" [ref=f1e356]
            - cell "0" [ref=f1e357]
            - cell "0" [ref=f1e358]
            - cell "0" [ref=f1e359]
            - cell "0" [ref=f1e360]
            - cell "0" [ref=f1e361]
            - cell "0" [ref=f1e362]
          - row [ref=f1e363]:
            - cell "SF" [ref=f1e364]
            - cell [ref=f1e365]:
              - link "M.B. SF" [ref=f1e366] [cursor=pointer]:
                - /url: ./modules.php?name=Player&pa=showpage&pid=26
            - cell "25" [ref=f1e367]
            - cell "0" [ref=f1e368]
            - cell "0" [ref=f1e369]
            - cell "0" [ref=f1e370]
            - cell "0" [ref=f1e371]
            - cell "0" [ref=f1e372]
            - cell "0" [ref=f1e373]
            - cell "0" [ref=f1e374]
            - cell "0" [ref=f1e375]
            - cell "0" [ref=f1e376]
            - cell "0" [ref=f1e377]
            - cell "59" [ref=f1e378]
            - cell "0" [ref=f1e379]
            - cell "0" [ref=f1e380]
            - cell "69" [ref=f1e381]
            - cell "59" [ref=f1e382]
            - cell "66" [ref=f1e383]
            - cell "64" [ref=f1e384]
            - cell "64" [ref=f1e385]
            - cell "54" [ref=f1e386]
            - cell "62" [ref=f1e387]
            - cell "0" [ref=f1e388]
            - cell "0" [ref=f1e389]
            - cell "0" [ref=f1e390]
            - cell "0" [ref=f1e391]
            - cell "110" [ref=f1e392]
            - cell "0" [ref=f1e393]
            - cell "0" [ref=f1e394]
            - cell "0" [ref=f1e395]
            - cell "0" [ref=f1e396]
            - cell "0" [ref=f1e397]
            - cell "0" [ref=f1e398]
            - cell "0" [ref=f1e399]
            - cell "0" [ref=f1e400]
            - cell "0" [ref=f1e401]
            - cell "0" [ref=f1e402]
          - row [ref=f1e403]:
            - cell "PF" [ref=f1e404]
            - cell [ref=f1e405]:
              - link "Metros Utility" [ref=f1e406] [cursor=pointer]:
                - /url: ./modules.php?name=Player&pa=showpage&pid=27
            - cell "26" [ref=f1e407]
            - cell "0" [ref=f1e408]
            - cell "0" [ref=f1e409]
            - cell "0" [ref=f1e410]
            - cell "0" [ref=f1e411]
            - cell "0" [ref=f1e412]
            - cell "0" [ref=f1e413]
            - cell "0" [ref=f1e414]
            - cell "0" [ref=f1e415]
            - cell "0" [ref=f1e416]
            - cell "0" [ref=f1e417]
            - cell "61" [ref=f1e418]
            - cell "0" [ref=f1e419]
            - cell "0" [ref=f1e420]
            - cell "71" [ref=f1e421]
            - cell "61" [ref=f1e422]
            - cell "68" [ref=f1e423]
            - cell "66" [ref=f1e424]
            - cell "66" [ref=f1e425]
            - cell "56" [ref=f1e426]
            - cell "64" [ref=f1e427]
            - cell "0" [ref=f1e428]
            - cell "0" [ref=f1e429]
            - cell "0" [ref=f1e430]
            - cell "0" [ref=f1e431]
            - cell "130" [ref=f1e432]
            - cell "0" [ref=f1e433]
            - cell "0" [ref=f1e434]
            - cell "0" [ref=f1e435]
            - cell "0" [ref=f1e436]
            - cell "0" [ref=f1e437]
            - cell "0" [ref=f1e438]
            - cell "0" [ref=f1e439]
            - cell "0" [ref=f1e440]
            - cell "0" [ref=f1e441]
            - cell "0" [ref=f1e442]
          - row [ref=f1e443]:
            - cell "SF" [ref=f1e444]
            - cell [ref=f1e445]:
              - link "M.B. SF2" [ref=f1e446] [cursor=pointer]:
                - /url: ./modules.php?name=Player&pa=showpage&pid=28
            - cell "23" [ref=f1e447]
            - cell "0" [ref=f1e448]
            - cell "0" [ref=f1e449]
            - cell "0" [ref=f1e450]
            - cell "0" [ref=f1e451]
            - cell "0" [ref=f1e452]
            - cell "0" [ref=f1e453]
            - cell "0" [ref=f1e454]
            - cell "0" [ref=f1e455]
            - cell "0" [ref=f1e456]
            - cell "0" [ref=f1e457]
            - cell "58" [ref=f1e458]
            - cell "0" [ref=f1e459]
            - cell "0" [ref=f1e460]
            - cell "68" [ref=f1e461]
            - cell "58" [ref=f1e462]
            - cell "65" [ref=f1e463]
            - cell "63" [ref=f1e464]
            - cell "63" [ref=f1e465]
            - cell "53" [ref=f1e466]
            - cell "61" [ref=f1e467]
            - cell "0" [ref=f1e468]
            - cell "0" [ref=f1e469]
            - cell "0" [ref=f1e470]
            - cell "0" [ref=f1e471]
            - cell "88" [ref=f1e472]
            - cell "0" [ref=f1e473]
            - cell "0" [ref=f1e474]
            - cell "0" [ref=f1e475]
            - cell "0" [ref=f1e476]
            - cell "0" [ref=f1e477]
            - cell "0" [ref=f1e478]
            - cell "0" [ref=f1e479]
            - cell "0" [ref=f1e480]
            - cell "0" [ref=f1e481]
            - cell "0" [ref=f1e482]
          - row [ref=f1e483]:
            - cell "PF" [ref=f1e484]
            - cell [ref=f1e485]:
              - link "M.B. PF" [ref=f1e486] [cursor=pointer]:
                - /url: ./modules.php?name=Player&pa=showpage&pid=29
            - cell "27" [ref=f1e487]
            - cell "0" [ref=f1e488]
            - cell "0" [ref=f1e489]
            - cell "0" [ref=f1e490]
            - cell "0" [ref=f1e491]
            - cell "0" [ref=f1e492]
            - cell "0" [ref=f1e493]
            - cell "0" [ref=f1e494]
            - cell "0" [ref=f1e495]
            - cell "0" [ref=f1e496]
            - cell "0" [ref=f1e497]
            - cell "62" [ref=f1e498]
            - cell "0" [ref=f1e499]
            - cell "0" [ref=f1e500]
            - cell "72" [ref=f1e501]
            - cell "62" [ref=f1e502]
            - cell "69" [ref=f1e503]
            - cell "67" [ref=f1e504]
            - cell "67" [ref=f1e505]
            - cell "57" [ref=f1e506]
            - cell "65" [ref=f1e507]
            - cell "0" [ref=f1e508]
            - cell "0" [ref=f1e509]
            - cell "0" [ref=f1e510]
            - cell "0" [ref=f1e511]
            - cell "155" [ref=f1e512]
            - cell "0" [ref=f1e513]
            - cell "0" [ref=f1e514]
            - cell "0" [ref=f1e515]
            - cell "0" [ref=f1e516]
            - cell "0" [ref=f1e517]
            - cell "0" [ref=f1e518]
            - cell "0" [ref=f1e519]
            - cell "0" [ref=f1e520]
            - cell "0" [ref=f1e521]
            - cell "0" [ref=f1e522]
          - row [ref=f1e523]:
            - cell "SF" [ref=f1e524]
            - cell [ref=f1e525]:
              - link "Waive Target" [ref=f1e526] [cursor=pointer]:
                - /url: ./modules.php?name=Player&pa=showpage&pid=200000031
            - cell "27" [ref=f1e527]
            - cell "0" [ref=f1e528]
            - cell "0" [ref=f1e529]
            - cell "0" [ref=f1e530]
            - cell "0" [ref=f1e531]
            - cell "0" [ref=f1e532]
            - cell "0" [ref=f1e533]
            - cell "0" [ref=f1e534]
            - cell "0" [ref=f1e535]
            - cell "0" [ref=f1e536]
            - cell "0" [ref=f1e537]
            - cell "63" [ref=f1e538]
            - cell "0" [ref=f1e539]
            - cell "0" [ref=f1e540]
            - cell "72" [ref=f1e541]
            - cell "63" [ref=f1e542]
            - cell "70" [ref=f1e543]
            - cell "68" [ref=f1e544]
            - cell "68" [ref=f1e545]
            - cell "58" [ref=f1e546]
            - cell "66" [ref=f1e547]
            - cell "0" [ref=f1e548]
            - cell "0" [ref=f1e549]
            - cell "0" [ref=f1e550]
            - cell "0" [ref=f1e551]
            - cell "1" [ref=f1e552]
            - cell "0" [ref=f1e553]
            - cell "0" [ref=f1e554]
            - cell "0" [ref=f1e555]
            - cell "0" [ref=f1e556]
            - cell "0" [ref=f1e557]
            - cell "0" [ref=f1e558]
            - cell "0" [ref=f1e559]
            - cell "0" [ref=f1e560]
            - cell "0" [ref=f1e561]
            - cell "0" [ref=f1e562]
          - row [ref=f1e563]:
            - cell "PG" [ref=f1e564]
            - cell [ref=f1e565]:
              - link "R.O. Target" [ref=f1e566] [cursor=pointer]:
                - /url: ./modules.php?name=Player&pa=showpage&pid=200000032
            - cell "23" [ref=f1e567]
            - cell "0" [ref=f1e568]
            - cell "0" [ref=f1e569]
            - cell "0" [ref=f1e570]
            - cell "0" [ref=f1e571]
            - cell "0" [ref=f1e572]
            - cell "0" [ref=f1e573]
            - cell "0" [ref=f1e574]
            - cell "0" [ref=f1e575]
            - cell "0" [ref=f1e576]
            - cell "0" [ref=f1e577]
            - cell "64" [ref=f1e578]
            - cell "0" [ref=f1e579]
            - cell "0" [ref=f1e580]
            - cell "74" [ref=f1e581]
            - cell "64" [ref=f1e582]
            - cell "71" [ref=f1e583]
            - cell "69" [ref=f1e584]
            - cell "69" [ref=f1e585]
            - cell "59" [ref=f1e586]
            - cell "67" [ref=f1e587]
            - cell "0" [ref=f1e588]
            - cell "0" [ref=f1e589]
            - cell "0" [ref=f1e590]
            - cell "0" [ref=f1e591]
            - cell "1" [ref=f1e592]
            - cell "500" [ref=f1e593]
            - cell "0" [ref=f1e594]
            - cell "0" [ref=f1e595]
            - cell "0" [ref=f1e596]
            - cell "0" [ref=f1e597]
            - cell "0" [ref=f1e598]
            - cell "0" [ref=f1e599]
            - cell "0" [ref=f1e600]
            - cell "0" [ref=f1e601]
            - cell "0" [ref=f1e602]
          - row [ref=f1e603]:
            - cell [ref=f1e604]
            - cell [ref=f1e605]:
              - link "Cash from Trade" [ref=f1e606] [cursor=pointer]:
                - /url: ./modules.php?name=Player&pa=showpage&pid=0
            - cell "0" [ref=f1e607]
            - cell "0" [ref=f1e608]
            - cell "0" [ref=f1e609]
            - cell "0" [ref=f1e610]
            - cell "0" [ref=f1e611]
            - cell "0" [ref=f1e612]
            - cell "0" [ref=f1e613]
            - cell "0" [ref=f1e614]
            - cell "0" [ref=f1e615]
            - cell "0" [ref=f1e616]
            - cell "0" [ref=f1e617]
            - cell "0" [ref=f1e618]
            - cell "0" [ref=f1e619]
            - cell "0" [ref=f1e620]
            - cell "0" [ref=f1e621]
            - cell "0" [ref=f1e622]
            - cell "0" [ref=f1e623]
            - cell "0" [ref=f1e624]
            - cell "0" [ref=f1e625]
            - cell "0" [ref=f1e626]
            - cell "0" [ref=f1e627]
            - cell "0" [ref=f1e628]
            - cell "0" [ref=f1e629]
            - cell "0" [ref=f1e630]
            - cell "0" [ref=f1e631]
            - cell "0" [ref=f1e632]
            - cell "0" [ref=f1e633]
            - cell "0" [ref=f1e634]
            - cell "0" [ref=f1e635]
            - cell "0" [ref=f1e636]
            - cell "0" [ref=f1e637]
            - cell "0" [ref=f1e638]
            - cell "0" [ref=f1e639]
            - cell "0" [ref=f1e640]
            - cell "0" [ref=f1e641]
            - cell "0" [ref=f1e642]
        - rowgroup [ref=f1e643]:
          - row [ref=f1e644]:
            - cell [ref=f1e645]
            - cell [ref=f1e646]:
              - strong [ref=f1e647]: Metros Total Salary
            - cell [ref=f1e648]:
              - strong [ref=f1e649]: "5315"
            - cell [ref=f1e650]:
              - strong [ref=f1e651]: "2216"
            - cell [ref=f1e652]:
              - strong [ref=f1e653]: "1300"
            - cell [ref=f1e654]:
              - strong [ref=f1e655]: "0"
            - cell [ref=f1e656]:
              - strong [ref=f1e657]: "0"
            - cell [ref=f1e658]:
              - strong [ref=f1e659]: "0"
            - cell [ref=f1e660]
    - region "Contract offers" [ref=f1e662]:
      - table [ref=f1e663]:
        - rowgroup [ref=f1e671]:
          - row [ref=f1e672]:
            - columnheader "Contract Offers" [ref=f1e673]
          - row [ref=f1e675]:
            - columnheader "Actions" [ref=f1e676] [cursor=pointer]
            - columnheader "Pos" [ref=f1e678] [cursor=pointer]
            - columnheader "Player" [ref=f1e679] [cursor=pointer]
            - columnheader "Age" [ref=f1e680] [cursor=pointer]
            - columnheader "2ga" [ref=f1e681] [cursor=pointer]
            - columnheader "2g%" [ref=f1e682] [cursor=pointer]
            - columnheader "fta" [ref=f1e683] [cursor=pointer]
            - columnheader "ft%" [ref=f1e684] [cursor=pointer]
            - columnheader "3ga" [ref=f1e685] [cursor=pointer]
            - columnheader "3g%" [ref=f1e686] [cursor=pointer]
            - columnheader "orb" [ref=f1e687] [cursor=pointer]
            - columnheader "drb" [ref=f1e688] [cursor=pointer]
            - columnheader "ast" [ref=f1e689] [cursor=pointer]
            - columnheader "stl" [ref=f1e690] [cursor=pointer]
            - columnheader "tvr" [ref=f1e691] [cursor=pointer]
            - columnheader "blk" [ref=f1e692] [cursor=pointer]
            - columnheader "foul" [ref=f1e693] [cursor=pointer]
            - columnheader "oo" [ref=f1e694] [cursor=pointer]
            - columnheader "do" [ref=f1e695] [cursor=pointer]
            - columnheader "po" [ref=f1e696] [cursor=pointer]
            - columnheader "to" [ref=f1e697] [cursor=pointer]
            - columnheader "od" [ref=f1e698] [cursor=pointer]
            - columnheader "dd" [ref=f1e699] [cursor=pointer]
            - columnheader "pd" [ref=f1e700] [cursor=pointer]
            - columnheader "td" [ref=f1e701] [cursor=pointer]
            - columnheader "T" [ref=f1e702] [cursor=pointer]
            - columnheader "S" [ref=f1e703] [cursor=pointer]
            - columnheader "I" [ref=f1e704] [cursor=pointer]
            - columnheader "25-26" [ref=f1e705] [cursor=pointer]
            - columnheader "26-27" [ref=f1e706] [cursor=pointer]
            - columnheader "27-28" [ref=f1e707] [cursor=pointer]
            - columnheader "28-29" [ref=f1e708] [cursor=pointer]
            - columnheader "29-30" [ref=f1e709] [cursor=pointer]
            - columnheader "30-31" [ref=f1e710] [cursor=pointer]
            - columnheader "Loy" [ref=f1e711] [cursor=pointer]
            - columnheader "PFW" [ref=f1e712] [cursor=pointer]
            - columnheader "PT" [ref=f1e713] [cursor=pointer]
            - columnheader "Sec" [ref=f1e714] [cursor=pointer]
            - columnheader "Trd" [ref=f1e715] [cursor=pointer]
        - rowgroup [ref=f1e716]:
          - row [ref=f1e717]:
            - cell [ref=f1e718]:
              - link "Offer" [ref=f1e719] [cursor=pointer]:
                - /url: modules.php?name=FreeAgency&pa=negotiate&pid=11
            - cell "C" [ref=f1e720]
            - cell [ref=f1e721]:
              - link "F. Center" [ref=f1e722] [cursor=pointer]:
                - /url: ./modules.php?name=Player&pa=showpage&pid=11
            - cell "30" [ref=f1e723]
            - cell "0" [ref=f1e724]
            - cell "0" [ref=f1e725]
            - cell "0" [ref=f1e726]
            - cell "0" [ref=f1e727]
            - cell "0" [ref=f1e728]
            - cell "0" [ref=f1e729]
            - cell "0" [ref=f1e730]
            - cell "0" [ref=f1e731]
            - cell "0" [ref=f1e732]
            - cell "0" [ref=f1e733]
            - cell "0" [ref=f1e734]
            - cell "0" [ref=f1e735]
            - cell "0" [ref=f1e736]
            - cell "72" [ref=f1e737]
            - cell "63" [ref=f1e738]
            - cell "70" [ref=f1e739]
            - cell "68" [ref=f1e740]
            - cell "68" [ref=f1e741]
            - cell "58" [ref=f1e742]
            - cell "66" [ref=f1e743]
            - cell "63" [ref=f1e744]
            - cell "0" [ref=f1e745]
            - cell "0" [ref=f1e746]
            - cell "0" [ref=f1e747]
            - cell "480" [ref=f1e748]
            - cell "528" [ref=f1e749]
            - cell "0" [ref=f1e750]
            - cell "0" [ref=f1e751]
            - cell "0" [ref=f1e752]
            - cell "0" [ref=f1e753]
            - cell "0" [ref=f1e754]
            - cell "0" [ref=f1e755]
            - cell "0" [ref=f1e756]
            - cell "0" [ref=f1e757]
            - cell "0" [ref=f1e758]
          - row [ref=f1e759]:
            - cell [ref=f1e760]:
              - link "Offer" [ref=f1e761] [cursor=pointer]:
                - /url: modules.php?name=FreeAgency&pa=negotiate&pid=12
            - cell "SF" [ref=f1e762]
            - cell [ref=f1e763]:
              - link "F. Forward" [ref=f1e764] [cursor=pointer]:
                - /url: ./modules.php?name=Player&pa=showpage&pid=12
            - cell "25" [ref=f1e765]
            - cell "0" [ref=f1e766]
            - cell "0" [ref=f1e767]
            - cell "0" [ref=f1e768]
            - cell "0" [ref=f1e769]
            - cell "0" [ref=f1e770]
            - cell "0" [ref=f1e771]
            - cell "0" [ref=f1e772]
            - cell "0" [ref=f1e773]
            - cell "0" [ref=f1e774]
            - cell "0" [ref=f1e775]
            - cell "0" [ref=f1e776]
            - cell "0" [ref=f1e777]
            - cell "0" [ref=f1e778]
            - cell "74" [ref=f1e779]
            - cell "64" [ref=f1e780]
            - cell "71" [ref=f1e781]
            - cell "69" [ref=f1e782]
            - cell "69" [ref=f1e783]
            - cell "59" [ref=f1e784]
            - cell "67" [ref=f1e785]
            - cell "64" [ref=f1e786]
            - cell "0" [ref=f1e787]
            - cell "0" [ref=f1e788]
            - cell "0" [ref=f1e789]
            - cell "380" [ref=f1e790]
            - cell "418" [ref=f1e791]
            - cell "460" [ref=f1e792]
            - cell "0" [ref=f1e793]
            - cell "0" [ref=f1e794]
            - cell "0" [ref=f1e795]
            - cell "0" [ref=f1e796]
            - cell "0" [ref=f1e797]
            - cell "0" [ref=f1e798]
            - cell "0" [ref=f1e799]
            - cell "0" [ref=f1e800]
          - row [ref=f1e801]:
            - cell [ref=f1e802]:
              - link "Offer" [ref=f1e803] [cursor=pointer]:
                - /url: modules.php?name=FreeAgency&pa=negotiate&pid=10
            - cell "SG" [ref=f1e804]
            - cell [ref=f1e805]:
              - link "FA Guard" [ref=f1e806] [cursor=pointer]:
                - /url: ./modules.php?name=Player&pa=showpage&pid=10
            - cell "26" [ref=f1e807]
            - cell "0" [ref=f1e808]
            - cell "0" [ref=f1e809]
            - cell "0" [ref=f1e810]
            - cell "0" [ref=f1e811]
            - cell "0" [ref=f1e812]
            - cell "0" [ref=f1e813]
            - cell "0" [ref=f1e814]
            - cell "0" [ref=f1e815]
            - cell "0" [ref=f1e816]
            - cell "0" [ref=f1e817]
            - cell "0" [ref=f1e818]
            - cell "0" [ref=f1e819]
            - cell "0" [ref=f1e820]
            - cell "75" [ref=f1e821]
            - cell "65" [ref=f1e822]
            - cell "72" [ref=f1e823]
            - cell "70" [ref=f1e824]
            - cell "70" [ref=f1e825]
            - cell "60" [ref=f1e826]
            - cell "68" [ref=f1e827]
            - cell "65" [ref=f1e828]
            - cell "0" [ref=f1e829]
            - cell "0" [ref=f1e830]
            - cell "0" [ref=f1e831]
            - cell "700" [ref=f1e832]
            - cell "770" [ref=f1e833]
            - cell "840" [ref=f1e834]
            - cell "0" [ref=f1e835]
            - cell "0" [ref=f1e836]
            - cell "0" [ref=f1e837]
            - cell "0" [ref=f1e838]
            - cell "0" [ref=f1e839]
            - cell "0" [ref=f1e840]
            - cell "0" [ref=f1e841]
            - cell "0" [ref=f1e842]
        - rowgroup [ref=f1e843]:
          - row [ref=f1e844]:
            - cell [ref=f1e845]
            - cell [ref=f1e846]:
              - strong [ref=f1e847]: Metros Total Salary Plus Contract Offers
            - cell [ref=f1e848]:
              - strong [ref=f1e849]: "5315"
            - cell [ref=f1e850]:
              - strong [ref=f1e851]: "2216"
            - cell [ref=f1e852]:
              - strong [ref=f1e853]: "1300"
            - cell [ref=f1e854]:
              - strong [ref=f1e855]: "0"
            - cell [ref=f1e856]:
              - strong [ref=f1e857]: "0"
            - cell [ref=f1e858]:
              - strong [ref=f1e859]: "0"
            - cell [ref=f1e860]
          - row [ref=f1e861]:
            - cell [ref=f1e862]
            - cell "Soft Cap Space" [ref=f1e863]
            - cell "-315" [ref=f1e864]
            - cell "2784" [ref=f1e865]
            - cell "3700" [ref=f1e866]
            - cell "5000" [ref=f1e867]
            - cell "5000" [ref=f1e868]
            - cell "5000" [ref=f1e869]
            - cell [ref=f1e870]
            - cell [ref=f1e871]:
              - strong [ref=f1e872]: "MLE:"
            - cell "✅" [ref=f1e873]
            - cell [ref=f1e874]
          - row [ref=f1e875]:
            - cell [ref=f1e876]
            - cell "Hard Cap Space" [ref=f1e877]
            - cell "1685" [ref=f1e878]
            - cell "4784" [ref=f1e879]
            - cell "5700" [ref=f1e880]
            - cell "7000" [ref=f1e881]
            - cell "7000" [ref=f1e882]
            - cell "7000" [ref=f1e883]
            - cell [ref=f1e884]
            - cell [ref=f1e885]:
              - strong [ref=f1e886]: "LLE:"
            - cell "✅" [ref=f1e887]
            - cell [ref=f1e888]
          - row [ref=f1e889]:
            - cell [ref=f1e890]
            - cell "Empty Roster Slots" [ref=f1e891]
            - cell "-1" [ref=f1e892]
            - cell "11" [ref=f1e893]
            - cell "13" [ref=f1e894]
            - cell "15" [ref=f1e895]
            - cell "15" [ref=f1e896]
            - cell "15" [ref=f1e897]
            - cell [ref=f1e898]
    - region "Unsigned free agents" [ref=f1e900]:
      - table [ref=f1e901]:
        - rowgroup [ref=f1e909]:
          - row [ref=f1e910]:
            - 'columnheader "Unsigned Free Agents (Note: * and italicized indicates player has Bird Rights)" [ref=f1e911]':
              - generic [ref=f1e912]:
                - text: Unsigned Free Agents
                - generic [ref=f1e913]:
                  - text: "(Note: * and"
                  - emphasis [ref=f1e914]: italicized
                  - text: indicates player has Bird Rights)
          - row [ref=f1e915]:
            - columnheader "Actions" [ref=f1e916] [cursor=pointer]
            - columnheader "Pos" [ref=f1e918] [cursor=pointer]
            - columnheader "Player" [ref=f1e919] [cursor=pointer]
            - columnheader "Age" [ref=f1e920] [cursor=pointer]
            - columnheader "2ga" [ref=f1e921] [cursor=pointer]
            - columnheader "2g%" [ref=f1e922] [cursor=pointer]
            - columnheader "fta" [ref=f1e923] [cursor=pointer]
            - columnheader "ft%" [ref=f1e924] [cursor=pointer]
            - columnheader "3ga" [ref=f1e925] [cursor=pointer]
            - columnheader "3g%" [ref=f1e926] [cursor=pointer]
            - columnheader "orb" [ref=f1e927] [cursor=pointer]
            - columnheader "drb" [ref=f1e928] [cursor=pointer]
            - columnheader "ast" [ref=f1e929] [cursor=pointer]
            - columnheader "stl" [ref=f1e930] [cursor=pointer]
            - columnheader "tvr" [ref=f1e931] [cursor=pointer]
            - columnheader "blk" [ref=f1e932] [cursor=pointer]
            - columnheader "foul" [ref=f1e933] [cursor=pointer]
            - columnheader "oo" [ref=f1e934] [cursor=pointer]
            - columnheader "do" [ref=f1e935] [cursor=pointer]
            - columnheader "po" [ref=f1e936] [cursor=pointer]
            - columnheader "to" [ref=f1e937] [cursor=pointer]
            - columnheader "od" [ref=f1e938] [cursor=pointer]
            - columnheader "dd" [ref=f1e939] [cursor=pointer]
            - columnheader "pd" [ref=f1e940] [cursor=pointer]
            - columnheader "td" [ref=f1e941] [cursor=pointer]
            - columnheader "T" [ref=f1e942] [cursor=pointer]
            - columnheader "S" [ref=f1e943] [cursor=pointer]
            - columnheader "I" [ref=f1e944] [cursor=pointer]
            - columnheader "25-26" [ref=f1e945] [cursor=pointer]
            - columnheader "26-27" [ref=f1e946] [cursor=pointer]
            - columnheader "27-28" [ref=f1e947] [cursor=pointer]
            - columnheader "28-29" [ref=f1e948] [cursor=pointer]
            - columnheader "29-30" [ref=f1e949] [cursor=pointer]
            - columnheader "30-31" [ref=f1e950] [cursor=pointer]
            - columnheader "Loy" [ref=f1e951] [cursor=pointer]
            - columnheader "PFW" [ref=f1e952] [cursor=pointer]
            - columnheader "PT" [ref=f1e953] [cursor=pointer]
            - columnheader "Sec" [ref=f1e954] [cursor=pointer]
            - columnheader "Trd" [ref=f1e955] [cursor=pointer]
        - rowgroup [ref=f1e956]:
          - row [ref=f1e957]:
            - cell [ref=f1e958]
            - cell "SG" [ref=f1e959]
            - cell [ref=f1e960]:
              - link [ref=f1e961] [cursor=pointer]:
                - /url: modules.php?name=Player&pa=showpage&pid=10
                - text: "*"
                - emphasis [ref=f1e962]: FA Guard
                - text: "*"
            - cell "26" [ref=f1e963]
            - cell "0" [ref=f1e964]
            - cell "0" [ref=f1e965]
            - cell "0" [ref=f1e966]
            - cell "0" [ref=f1e967]
            - cell "0" [ref=f1e968]
            - cell "0" [ref=f1e969]
            - cell "0" [ref=f1e970]
            - cell "0" [ref=f1e971]
            - cell "0" [ref=f1e972]
            - cell "0" [ref=f1e973]
            - cell "0" [ref=f1e974]
            - cell "0" [ref=f1e975]
            - cell "0" [ref=f1e976]
            - cell "75" [ref=f1e977]
            - cell "65" [ref=f1e978]
            - cell "72" [ref=f1e979]
            - cell "70" [ref=f1e980]
            - cell "70" [ref=f1e981]
            - cell "60" [ref=f1e982]
            - cell "68" [ref=f1e983]
            - cell "65" [ref=f1e984]
            - cell "0" [ref=f1e985]
            - cell "0" [ref=f1e986]
            - cell "0" [ref=f1e987]
            - cell "800" [ref=f1e988]
            - cell "880" [ref=f1e989]
            - cell "960" [ref=f1e990]
            - cell "1040" [ref=f1e991]
            - cell [ref=f1e992]
            - cell [ref=f1e993]
            - cell "0" [ref=f1e994]
            - cell "0" [ref=f1e995]
            - cell "0" [ref=f1e996]
            - cell "0" [ref=f1e997]
            - cell "0" [ref=f1e998]
          - row [ref=f1e999]:
            - cell [ref=f1e1000]
            - cell "SG" [ref=f1e1001]
            - cell [ref=f1e1002]:
              - link "E. Vet" [ref=f1e1003] [cursor=pointer]:
                - /url: modules.php?name=Player&pa=showpage&pid=30
            - cell "30" [ref=f1e1004]
            - cell "0" [ref=f1e1005]
            - cell "0" [ref=f1e1006]
            - cell "0" [ref=f1e1007]
            - cell "0" [ref=f1e1008]
            - cell "0" [ref=f1e1009]
            - cell "0" [ref=f1e1010]
            - cell "0" [ref=f1e1011]
            - cell "0" [ref=f1e1012]
            - cell "0" [ref=f1e1013]
            - cell "0" [ref=f1e1014]
            - cell "71" [ref=f1e1015]
            - cell "0" [ref=f1e1016]
            - cell "0" [ref=f1e1017]
            - cell "80" [ref=f1e1018]
            - cell "70" [ref=f1e1019]
            - cell "78" [ref=f1e1020]
            - cell "76" [ref=f1e1021]
            - cell "75" [ref=f1e1022]
            - cell "65" [ref=f1e1023]
            - cell "74" [ref=f1e1024]
            - cell "0" [ref=f1e1025]
            - cell "0" [ref=f1e1026]
            - cell "0" [ref=f1e1027]
            - cell "0" [ref=f1e1028]
            - cell [ref=f1e1029]
            - cell [ref=f1e1030]
            - cell [ref=f1e1031]
            - cell [ref=f1e1032]
            - cell [ref=f1e1033]
            - cell [ref=f1e1034]
            - cell "0" [ref=f1e1035]
            - cell "0" [ref=f1e1036]
            - cell "0" [ref=f1e1037]
            - cell "0" [ref=f1e1038]
            - cell "0" [ref=f1e1039]
          - row [ref=f1e1040]:
            - cell [ref=f1e1041]
            - cell "SG" [ref=f1e1042]
            - cell [ref=f1e1043]:
              - link "E.C. Target" [ref=f1e1044] [cursor=pointer]:
                - /url: modules.php?name=Player&pa=showpage&pid=200000033
            - cell "30" [ref=f1e1045]
            - cell "0" [ref=f1e1046]
            - cell "0" [ref=f1e1047]
            - cell "0" [ref=f1e1048]
            - cell "0" [ref=f1e1049]
            - cell "0" [ref=f1e1050]
            - cell "0" [ref=f1e1051]
            - cell "0" [ref=f1e1052]
            - cell "0" [ref=f1e1053]
            - cell "0" [ref=f1e1054]
            - cell "0" [ref=f1e1055]
            - cell "71" [ref=f1e1056]
            - cell "0" [ref=f1e1057]
            - cell "0" [ref=f1e1058]
            - cell "80" [ref=f1e1059]
            - cell "70" [ref=f1e1060]
            - cell "78" [ref=f1e1061]
            - cell "76" [ref=f1e1062]
            - cell "75" [ref=f1e1063]
            - cell "65" [ref=f1e1064]
            - cell "74" [ref=f1e1065]
            - cell "0" [ref=f1e1066]
            - cell "0" [ref=f1e1067]
            - cell "0" [ref=f1e1068]
            - cell "0" [ref=f1e1069]
            - cell [ref=f1e1070]
            - cell [ref=f1e1071]
            - cell [ref=f1e1072]
            - cell [ref=f1e1073]
            - cell [ref=f1e1074]
            - cell [ref=f1e1075]
            - cell "0" [ref=f1e1076]
            - cell "0" [ref=f1e1077]
            - cell "0" [ref=f1e1078]
            - cell "0" [ref=f1e1079]
            - cell "0" [ref=f1e1080]
    - table [ref=f1e1083]:
      - rowgroup [ref=f1e1091]:
        - row [ref=f1e1092]:
          - columnheader "All Other Free Agents" [ref=f1e1093]
        - row [ref=f1e1095]:
          - columnheader "Actions" [ref=f1e1096] [cursor=pointer]
          - columnheader "Pos" [ref=f1e1098] [cursor=pointer]
          - columnheader "Player" [ref=f1e1099] [cursor=pointer]
          - columnheader "Team" [ref=f1e1100] [cursor=pointer]
          - columnheader "Age" [ref=f1e1101] [cursor=pointer]
          - columnheader "2ga" [ref=f1e1102] [cursor=pointer]
          - columnheader "2g%" [ref=f1e1103] [cursor=pointer]
          - columnheader "fta" [ref=f1e1104] [cursor=pointer]
          - columnheader "ft%" [ref=f1e1105] [cursor=pointer]
          - columnheader "3ga" [ref=f1e1106] [cursor=pointer]
          - columnheader "3g%" [ref=f1e1107] [cursor=pointer]
          - columnheader "orb" [ref=f1e1108] [cursor=pointer]
          - columnheader "drb" [ref=f1e1109] [cursor=pointer]
          - columnheader "ast" [ref=f1e1110] [cursor=pointer]
          - columnheader "stl" [ref=f1e1111] [cursor=pointer]
          - columnheader "tvr" [ref=f1e1112] [cursor=pointer]
          - columnheader "blk" [ref=f1e1113] [cursor=pointer]
          - columnheader "foul" [ref=f1e1114] [cursor=pointer]
          - columnheader "oo" [ref=f1e1115] [cursor=pointer]
          - columnheader "do" [ref=f1e1116] [cursor=pointer]
          - columnheader "po" [ref=f1e1117] [cursor=pointer]
          - columnheader "to" [ref=f1e1118] [cursor=pointer]
          - columnheader "od" [ref=f1e1119] [cursor=pointer]
          - columnheader "dd" [ref=f1e1120] [cursor=pointer]
          - columnheader "pd" [ref=f1e1121] [cursor=pointer]
          - columnheader "td" [ref=f1e1122] [cursor=pointer]
          - columnheader "T" [ref=f1e1123] [cursor=pointer]
          - columnheader "S" [ref=f1e1124] [cursor=pointer]
          - columnheader "I" [ref=f1e1125] [cursor=pointer]
          - columnheader "25-26" [ref=f1e1126] [cursor=pointer]
          - columnheader "26-27" [ref=f1e1127] [cursor=pointer]
          - columnheader "27-28" [ref=f1e1128] [cursor=pointer]
          - columnheader "28-29" [ref=f1e1129] [cursor=pointer]
          - columnheader "29-30" [ref=f1e1130] [cursor=pointer]
          - columnheader "30-31" [ref=f1e1131] [cursor=pointer]
          - columnheader "Loy" [ref=f1e1132] [cursor=pointer]
          - columnheader "PFW" [ref=f1e1133] [cursor=pointer]
          - columnheader "PT" [ref=f1e1134] [cursor=pointer]
          - columnheader "Sec" [ref=f1e1135] [cursor=pointer]
          - columnheader "Trd" [ref=f1e1136] [cursor=pointer]
      - rowgroup [ref=f1e1137]:
        - row [ref=f1e1138]:
          - cell [ref=f1e1139]:
            - link "Offer" [ref=f1e1140] [cursor=pointer]:
              - /url: modules.php?name=FreeAgency&pa=negotiate&pid=11
          - cell "C" [ref=f1e1141]
          - cell [ref=f1e1142]:
            - link "F. Center" [ref=f1e1143] [cursor=pointer]:
              - /url: ./modules.php?name=Player&pa=showpage&pid=11
          - cell "FA" [ref=f1e1144]
          - cell "30" [ref=f1e1145]
          - cell "0" [ref=f1e1146]
          - cell "0" [ref=f1e1147]
          - cell "0" [ref=f1e1148]
          - cell "0" [ref=f1e1149]
          - cell "0" [ref=f1e1150]
          - cell "0" [ref=f1e1151]
          - cell "0" [ref=f1e1152]
          - cell "0" [ref=f1e1153]
          - cell "0" [ref=f1e1154]
          - cell "0" [ref=f1e1155]
          - cell "0" [ref=f1e1156]
          - cell "0" [ref=f1e1157]
          - cell "0" [ref=f1e1158]
          - cell "72" [ref=f1e1159]
          - cell "63" [ref=f1e1160]
          - cell "70" [ref=f1e1161]
          - cell "68" [ref=f1e1162]
          - cell "68" [ref=f1e1163]
          - cell "58" [ref=f1e1164]
          - cell "66" [ref=f1e1165]
          - cell "63" [ref=f1e1166]
          - cell "0" [ref=f1e1167]
          - cell "0" [ref=f1e1168]
          - cell "0" [ref=f1e1169]
          - cell "500" [ref=f1e1170]
          - cell "550" [ref=f1e1171]
          - cell "600" [ref=f1e1172]
          - cell [ref=f1e1173]
          - cell [ref=f1e1174]
          - cell [ref=f1e1175]
          - cell "0" [ref=f1e1176]
          - cell "0" [ref=f1e1177]
          - cell "0" [ref=f1e1178]
          - cell "0" [ref=f1e1179]
          - cell "0" [ref=f1e1180]
        - row [ref=f1e1181]:
          - cell [ref=f1e1182]:
            - link "Offer" [ref=f1e1183] [cursor=pointer]:
              - /url: modules.php?name=FreeAgency&pa=negotiate&pid=4040404
          - cell "C" [ref=f1e1184]
          - cell [ref=f1e1185]:
            - link "N. Starter" [ref=f1e1186] [cursor=pointer]:
              - /url: ./modules.php?name=Player&pa=showpage&pid=4040404
          - cell "FA" [ref=f1e1187]
          - cell "0" [ref=f1e1188]
          - cell "0" [ref=f1e1189]
          - cell "0" [ref=f1e1190]
          - cell "0" [ref=f1e1191]
          - cell "0" [ref=f1e1192]
          - cell "0" [ref=f1e1193]
          - cell "0" [ref=f1e1194]
          - cell "0" [ref=f1e1195]
          - cell "0" [ref=f1e1196]
          - cell "0" [ref=f1e1197]
          - cell "0" [ref=f1e1198]
          - cell "0" [ref=f1e1199]
          - cell "0" [ref=f1e1200]
          - cell "0" [ref=f1e1201]
          - cell "0" [ref=f1e1202]
          - cell "0" [ref=f1e1203]
          - cell "0" [ref=f1e1204]
          - cell "0" [ref=f1e1205]
          - cell "0" [ref=f1e1206]
          - cell "0" [ref=f1e1207]
          - cell "0" [ref=f1e1208]
          - cell "0" [ref=f1e1209]
          - cell "0" [ref=f1e1210]
          - cell "0" [ref=f1e1211]
          - cell "0" [ref=f1e1212]
          - cell [ref=f1e1213]
          - cell [ref=f1e1214]
          - cell [ref=f1e1215]
          - cell [ref=f1e1216]
          - cell [ref=f1e1217]
          - cell [ref=f1e1218]
          - cell "0" [ref=f1e1219]
          - cell "0" [ref=f1e1220]
          - cell "0" [ref=f1e1221]
          - cell "0" [ref=f1e1222]
          - cell "0" [ref=f1e1223]
        - row [ref=f1e1224]:
          - cell [ref=f1e1225]:
            - link "Offer" [ref=f1e1226] [cursor=pointer]:
              - /url: modules.php?name=FreeAgency&pa=negotiate&pid=12
          - cell "SF" [ref=f1e1227]
          - cell [ref=f1e1228]:
            - link "F. Forward" [ref=f1e1229] [cursor=pointer]:
              - /url: ./modules.php?name=Player&pa=showpage&pid=12
          - cell [ref=f1e1230]:
            - link "Stars" [ref=f1e1231] [cursor=pointer]:
              - /url: modules.php?name=Team&op=team&teamid=2
          - cell "25" [ref=f1e1233]
          - cell "0" [ref=f1e1234]
          - cell "0" [ref=f1e1235]
          - cell "0" [ref=f1e1236]
          - cell "0" [ref=f1e1237]
          - cell "0" [ref=f1e1238]
          - cell "0" [ref=f1e1239]
          - cell "0" [ref=f1e1240]
          - cell "0" [ref=f1e1241]
          - cell "0" [ref=f1e1242]
          - cell "0" [ref=f1e1243]
          - cell "0" [ref=f1e1244]
          - cell "0" [ref=f1e1245]
          - cell "0" [ref=f1e1246]
          - cell "74" [ref=f1e1247]
          - cell "64" [ref=f1e1248]
          - cell "71" [ref=f1e1249]
          - cell "69" [ref=f1e1250]
          - cell "69" [ref=f1e1251]
          - cell "59" [ref=f1e1252]
          - cell "67" [ref=f1e1253]
          - cell "64" [ref=f1e1254]
          - cell "0" [ref=f1e1255]
          - cell "0" [ref=f1e1256]
          - cell "0" [ref=f1e1257]
          - cell "400" [ref=f1e1258]
          - cell "440" [ref=f1e1259]
          - cell "480" [ref=f1e1260]
          - cell "520" [ref=f1e1261]
          - cell "560" [ref=f1e1262]
          - cell "600" [ref=f1e1263]
          - cell "0" [ref=f1e1264]
          - cell "0" [ref=f1e1265]
          - cell "0" [ref=f1e1266]
          - cell "0" [ref=f1e1267]
          - cell "0" [ref=f1e1268]
        - row [ref=f1e1269]:
          - cell [ref=f1e1270]:
            - link "Offer" [ref=f1e1271] [cursor=pointer]:
              - /url: modules.php?name=FreeAgency&pa=negotiate&pid=31
          - cell "PG" [ref=f1e1272]
          - cell [ref=f1e1273]:
            - link "D.R. 2026" [ref=f1e1274] [cursor=pointer]:
              - /url: ./modules.php?name=Player&pa=showpage&pid=31
          - cell [ref=f1e1275]:
            - link "Stars" [ref=f1e1276] [cursor=pointer]:
              - /url: modules.php?name=Team&op=team&teamid=2
          - cell "20" [ref=f1e1278]
          - cell "0" [ref=f1e1279]
          - cell "0" [ref=f1e1280]
          - cell "0" [ref=f1e1281]
          - cell "0" [ref=f1e1282]
          - cell "0" [ref=f1e1283]
          - cell "0" [ref=f1e1284]
          - cell "0" [ref=f1e1285]
          - cell "0" [ref=f1e1286]
          - cell "0" [ref=f1e1287]
          - cell "0" [ref=f1e1288]
          - cell "0" [ref=f1e1289]
          - cell "0" [ref=f1e1290]
          - cell "0" [ref=f1e1291]
          - cell "65" [ref=f1e1292]
          - cell "55" [ref=f1e1293]
          - cell "62" [ref=f1e1294]
          - cell "60" [ref=f1e1295]
          - cell "60" [ref=f1e1296]
          - cell "50" [ref=f1e1297]
          - cell "58" [ref=f1e1298]
          - cell "55" [ref=f1e1299]
          - cell "0" [ref=f1e1300]
          - cell "0" [ref=f1e1301]
          - cell "0" [ref=f1e1302]
          - cell [ref=f1e1303]
          - cell [ref=f1e1304]
          - cell [ref=f1e1305]
          - cell [ref=f1e1306]
          - cell [ref=f1e1307]
          - cell [ref=f1e1308]
          - cell "0" [ref=f1e1309]
          - cell "0" [ref=f1e1310]
          - cell "0" [ref=f1e1311]
          - cell "0" [ref=f1e1312]
          - cell "0" [ref=f1e1313]
        - row [ref=f1e1314]:
          - cell [ref=f1e1315]:
            - link "Offer" [ref=f1e1316] [cursor=pointer]:
              - /url: modules.php?name=FreeAgency&pa=negotiate&pid=111
          - cell "SF" [ref=f1e1317]
          - cell [ref=f1e1318]:
            - link "D.U. B" [ref=f1e1319] [cursor=pointer]:
              - /url: ./modules.php?name=Player&pa=showpage&pid=111
          - cell [ref=f1e1320]:
            - link "Monarchs" [ref=f1e1321] [cursor=pointer]:
              - /url: modules.php?name=Team&op=team&teamid=8
          - cell "27" [ref=f1e1323]
          - cell "0" [ref=f1e1324]
          - cell "0" [ref=f1e1325]
          - cell "0" [ref=f1e1326]
          - cell "0" [ref=f1e1327]
          - cell "0" [ref=f1e1328]
          - cell "0" [ref=f1e1329]
          - cell "0" [ref=f1e1330]
          - cell "0" [ref=f1e1331]
          - cell "0" [ref=f1e1332]
          - cell "0" [ref=f1e1333]
          - cell "63" [ref=f1e1334]
          - cell "0" [ref=f1e1335]
          - cell "0" [ref=f1e1336]
          - cell "73" [ref=f1e1337]
          - cell "63" [ref=f1e1338]
          - cell "70" [ref=f1e1339]
          - cell "68" [ref=f1e1340]
          - cell "68" [ref=f1e1341]
          - cell "58" [ref=f1e1342]
          - cell "66" [ref=f1e1343]
          - cell "0" [ref=f1e1344]
          - cell "0" [ref=f1e1345]
          - cell "0" [ref=f1e1346]
          - cell "0" [ref=f1e1347]
          - cell [ref=f1e1348]
          - cell [ref=f1e1349]
          - cell [ref=f1e1350]
          - cell [ref=f1e1351]
          - cell [ref=f1e1352]
          - cell [ref=f1e1353]
          - cell "0" [ref=f1e1354]
          - cell "0" [ref=f1e1355]
          - cell "0" [ref=f1e1356]
          - cell "0" [ref=f1e1357]
          - cell "0" [ref=f1e1358]
```

# Test source

```ts
  99  |     writeFileSync(path, prev);
  100 |   }
  101 | }
  102 | 
  103 | async function captureSnapshot(
  104 |   page: Page,
  105 |   row: VrRow,
  106 |   state: StateVariant,
  107 |   viewport: Viewport,
  108 |   tab?: HtmxTab,
  109 | ): Promise<void> {
  110 |   if (viewport === 'mobile') {
  111 |     await page.setViewportSize({ width: 375, height: 812 });
  112 |   }
  113 | 
  114 |   const filename = snapshotFilename(row, state, viewport, tab);
  115 |   const title = filename.replace(/\.png$/, '');
  116 |   const anchor = page.locator(row.anchor).first();
  117 |   if (recordingOn()) await setVrCellCookie(page, row.name, title);
  118 | 
  119 |   // Re-establish the same visual state after a (re)load: wait for the anchor,
  120 |   // and re-trigger the HTMX tab swap if any. Runs after both the initial
  121 |   // navigation and the render-B reload. Late image/font loads settle inside
  122 |   // captureStable() (re-samples until two consecutive shots differ by at most
  123 |   // STABLE_MAX_DIFF_RATIO) and the toHaveScreenshot() gate.
  124 |   async function settle(): Promise<void> {
  125 |     await anchor.waitFor({ state: 'visible' });
  126 |     if (tab) {
  127 |       // The swap target already exists before the click, so waiting on its
  128 |       // visibility alone can pass against the old tab. Start the response wait
  129 |       // before the click so the HTMX GET is confirmed to have landed. The
  130 |       // module name keeps an unrelated API fetch from satisfying the wait.
  131 |       await Promise.all([
  132 |         page.waitForResponse(
  133 |           (r) =>
  134 |             r.url().includes('name=LeagueStarters') &&
  135 |             r.url().includes('op=api') &&
  136 |             r.request().method() === 'GET' &&
  137 |             r.status() === 200,
  138 |         ),
  139 |         page.locator(tab.trigger).first().click(),
  140 |       ]);
  141 |       await page.locator(tab.swapTarget).first().waitFor({ state: 'visible' });
  142 |     }
  143 |   }
  144 | 
  145 |   await gotoWithRetry(page, row.url);
  146 |   await assertNoPhpErrors(page, `on ${row.url}`);
  147 |   await settle();
  148 | 
  149 |   // What to screenshot, and whether it's a full-page capture (page only).
  150 |   const fullPage = !tab?.swapTarget && !row.elementScreenshot;
  151 |   const captureTarget: Locator | Page = tab?.swapTarget
  152 |     ? page.locator(tab.swapTarget).first()
  153 |     : row.elementScreenshot
  154 |       ? anchor
  155 |       : page;
  156 | 
  157 |   // Capture options for the raw PR renders. Deliberately EXCLUDE
  158 |   // maxDiffPixelRatio — that governs the toHaveScreenshot() gate below, not a
  159 |   // raw render capture.
  160 |   const captureOpts = {
  161 |     animations: 'disabled' as const,
  162 |     mask: buildMasks(page, row.extraMask),
  163 |     ...(fullPage ? { fullPage: true } : {}),
  164 |   };
  165 | 
  166 |   // Render A — the PR's actual render of this cell. captureStable retries a
  167 |   // thrown capture and re-samples until settled; if every attempt throws it
  168 |   // writes no .a.png and the gallery builder triages the cell as infra.
  169 |   await captureStable(page, captureTarget, `${ACTUALS_DIR}/${title}.a.png`, captureOpts);
  170 | 
  171 |   // Render B — an independent second render after a full reload, used to demote
  172 |   // self-disagreeing (flaky) cells out of the change gallery.
  173 |   try {
  174 |     await page.reload({ waitUntil: 'load' });
  175 |     await settle();
  176 |     await captureStable(page, captureTarget, `${ACTUALS_DIR}/${title}.b.png`, captureOpts);
  177 |   } catch {
  178 |     // A missing .b.png skips the self-stability check (gallery handles null B).
  179 |   }
  180 |   if (recordingOn()) assertCellRecorded(row.name, title);
  181 | 
  182 |   // The pass/fail gate stays LAST and unchanged — this is what the
  183 |   // `update-baselines` regen workflow signs off and what the green/red check
  184 |   // reflects. The gallery above is independent of this assertion's outcome.
  185 |   const screenshotOpts = {
  186 |     animations: 'disabled' as const,
  187 |     mask: buildMasks(page, row.extraMask),
  188 |     ...(row.extraMaxDiffPixelRatio !== undefined
  189 |       ? { maxDiffPixelRatio: row.extraMaxDiffPixelRatio }
  190 |       : {}),
  191 |   };
  192 | 
  193 |   if (tab?.swapTarget) {
  194 |     const target = page.locator(tab.swapTarget).first();
  195 |     await expect(target).toHaveScreenshot(filename, screenshotOpts);
  196 |   } else if (row.elementScreenshot) {
  197 |     await expect(anchor).toHaveScreenshot(filename, screenshotOpts);
  198 |   } else {
> 199 |     await expect(page).toHaveScreenshot(filename, {
      |                        ^ Error: expect(page).toHaveScreenshot(expected) failed
  200 |       fullPage: true,
  201 |       ...screenshotOpts,
  202 |     });
  203 |   }
  204 | }
  205 | 
  206 | function rowsByAuth(auth: AuthMode): VrRow[] {
  207 |   return VR_MANIFEST.filter((r) => r.auth === auth);
  208 | }
  209 | 
  210 | function expandRow(row: VrRow): Array<{
  211 |   state: StateVariant;
  212 |   viewport: Viewport;
  213 |   tab?: HtmxTab;
  214 |   testName: string;
  215 | }> {
  216 |   const states = row.states ?? [DEFAULT_STATE];
  217 |   const viewports = row.viewports ?? ['desktop'];
  218 |   const tabs: Array<HtmxTab | undefined> = [undefined, ...(row.htmxTabs ?? [])];
  219 |   const cells: Array<{
  220 |     state: StateVariant;
  221 |     viewport: Viewport;
  222 |     tab?: HtmxTab;
  223 |     testName: string;
  224 |   }> = [];
  225 | 
  226 |   for (const state of states) {
  227 |     for (const viewport of viewports) {
  228 |       for (const tab of tabs) {
  229 |         const filename = snapshotFilename(row, state, viewport, tab);
  230 |         cells.push({
  231 |           state,
  232 |           viewport,
  233 |           tab: tab ?? undefined,
  234 |           testName: filename.replace(/\.png$/, ''),
  235 |         });
  236 |       }
  237 |     }
  238 |   }
  239 |   return cells;
  240 | }
  241 | 
  242 | function registerTests(
  243 |   testFn: typeof publicTest,
  244 |   auth: AuthMode,
  245 |   label: string,
  246 |   beforeEachHook?: (fixtures: { appState: (s: Record<string, string>) => Promise<void> }) => Promise<void>,
  247 | ): void {
  248 |   testFn.describe(`Visual regression — ${label}`, () => {
  249 |     if (beforeEachHook) {
  250 |       testFn.beforeEach(async ({ appState }) => {
  251 |         await beforeEachHook({ appState });
  252 |       });
  253 |     }
  254 | 
  255 |     for (const row of rowsByAuth(auth)) {
  256 |       const cells = expandRow(row);
  257 |       for (const cell of cells) {
  258 |         testFn(cell.testName, async ({ appState, page }) => {
  259 |           if (cell.state.appState && Object.keys(cell.state.appState).length > 0) {
  260 |             await appState(cell.state.appState);
  261 |           }
  262 |           if (row.notes) {
  263 |             console.log(`[visual-regression] ${row.name}: ${row.notes}`);
  264 |           }
  265 |           await captureSnapshot(page, row, cell.state, cell.viewport, cell.tab);
  266 |         });
  267 |       }
  268 |     }
  269 |   });
  270 | }
  271 | 
  272 | // ============================================================
  273 | // Public visual regression — no authentication required
  274 | // ============================================================
  275 | 
  276 | registerTests(publicTest, 'public', 'public pages (full-page)', async ({ appState }) => {
  277 |   await appState({ 'Trivia Mode': 'Off' });
  278 | });
  279 | 
  280 | // ============================================================
  281 | // Authenticated visual regression — requires test user
  282 | // ============================================================
  283 | 
  284 | registerTests(authTest, 'auth', 'authenticated pages (full-page)');
  285 | 
  286 | // ============================================================
  287 | // Non-admin visual regression — roles_mask=0, no franchise
  288 | // ============================================================
  289 | 
  290 | registerTests(authRegularTest, 'auth-regular', 'non-admin authenticated pages');
  291 | 
```