# Instructions

- Following Playwright test failed.
- Explain why, be concise, respect Playwright best practices.
- Provide a snippet of code with the fix, if possible.

# Test info

- Name: smoke/visual-regression.spec.ts >> Visual regression — public pages (full-page) >> team-contracts-mobile
- Location: tests/e2e/smoke/visual-regression.spec.ts:258:9

# Error details

```
Error: expect(page).toHaveScreenshot(expected) failed

  27143 pixels (ratio 0.03 of all image pixels) are different.

  Snapshot: team-contracts-mobile.png

Call log:
  - Expect "toHaveScreenshot(team-contracts-mobile.png)" with timeout 10000ms
    - verifying given screenshot expectation
  - taking page screenshot
    - disabled all CSS animations
  - waiting for fonts to load...
  - fonts loaded
  - 27143 pixels (ratio 0.03 of all image pixels) are different.
  - waiting 100ms before taking screenshot
  - taking page screenshot
    - disabled all CSS animations
  - waiting for fonts to load...
  - fonts loaded
  - captured a stable screenshot
  - 27143 pixels (ratio 0.03 of all image pixels) are different.

```

# Page snapshot

```yaml
- generic [active] [ref=f1e1]:
  - navigation [ref=f1e2]:
    - generic [ref=f1e6]:
      - link "IBL Sim League" [ref=f1e7] [cursor=pointer]:
        - /url: index.php
        - generic [ref=f1e14]:
          - generic [ref=f1e15]: IBL
          - generic [ref=f1e16]: Sim League
      - generic [ref=f1e17]:
        - button "Switch to desktop view" [ref=f1e18]
        - button "Toggle menu" [ref=f1e21]
  - main [ref=f1e26]:
    - generic [ref=f1e28]:
      - generic [ref=f1e29]:
        - generic [ref=f1e30]:
          - link [ref=f1e31] [cursor=pointer]:
            - /url: modules.php?name=Schedule&teamid=1
            - img "Schedule" [ref=f1e32]
          - heading [level=1] [ref=f1e34]:
            - img "Metros" [ref=f1e35]
          - link [ref=f1e36] [cursor=pointer]:
            - /url: modules.php?name=DraftInfo&tab=history&teamid=1
            - img "Draft History" [ref=f1e37]
        - region "Team roster" [ref=f1e39]:
          - table "Contracts" [ref=f1e40]:
            - caption [ref=f1e41]:
              - combobox "Stats display" [ref=f1e43] [cursor=pointer]:
                - option "Ratings"
                - option "Season Totals"
                - option "Season Averages"
                - option "Per 36 Minutes"
                - option "Sim Averages"
                - option "Playoffs Averages"
                - option "Contracts" [selected]
                - option "Home"
                - option "Road"
                - option "Wins"
                - option "Losses"
                - option "Pre All-Star"
                - option "Post All-Star"
                - option "November"
                - option "December"
                - option "January"
                - option "February"
                - option "March"
                - option "April"
                - option "May"
                - option "vs. Atlantic"
                - option "vs. Central"
                - option "vs. Midwest"
                - option "vs. Pacific"
                - option "vs. Eastern"
                - option "vs. Western"
                - option "vs. Apollos"
                - option "vs. Blizzard"
                - option "vs. Blues"
                - option "vs. Bucks"
                - option "vs. Cavaliers"
                - option "vs. Cougars"
                - option "vs. Diesels"
                - option "vs. Flames"
                - option "vs. Generals"
                - option "vs. Huskies"
                - option "vs. Jazz"
                - option "vs. Mavericks"
                - option "vs. Metros"
                - option "vs. Minutemen"
                - option "vs. Monarchs"
                - option "vs. Nets"
                - option "vs. Nuggets"
                - option "vs. Pacers"
                - option "vs. Phoenixes"
                - option "vs. Pilots"
                - option "vs. Pioneers"
                - option "vs. Rage"
                - option "vs. Royals"
                - option "vs. Spurs"
                - option "vs. Stars"
                - option "vs. Supersonics"
                - option "vs. Thunder"
                - option "vs. Tropics"
            - rowgroup [ref=f1e44]:
              - row [ref=f1e45]:
                - columnheader "Pos" [ref=f1e46] [cursor=pointer]
                - columnheader "Player" [ref=f1e47] [cursor=pointer]
                - columnheader "Age" [ref=f1e48] [cursor=pointer]
                - columnheader "Exp" [ref=f1e49] [cursor=pointer]
                - columnheader "Bird" [ref=f1e50] [cursor=pointer]
                - columnheader "26-27" [ref=f1e51] [cursor=pointer]
                - columnheader "27-28" [ref=f1e52] [cursor=pointer]
                - columnheader "28-29" [ref=f1e53] [cursor=pointer]
                - columnheader "29-30" [ref=f1e54] [cursor=pointer]
                - columnheader "30-31" [ref=f1e55] [cursor=pointer]
                - columnheader "31-32" [ref=f1e56] [cursor=pointer]
                - columnheader "Tal" [ref=f1e57] [cursor=pointer]
                - columnheader "Skl" [ref=f1e58] [cursor=pointer]
                - columnheader "Int" [ref=f1e59] [cursor=pointer]
                - columnheader "Loy" [ref=f1e60] [cursor=pointer]
                - columnheader "PFW" [ref=f1e61] [cursor=pointer]
                - columnheader "PT" [ref=f1e62] [cursor=pointer]
                - columnheader "Sec" [ref=f1e63] [cursor=pointer]
                - columnheader "Trd" [ref=f1e64] [cursor=pointer]
            - rowgroup [ref=f1e65]:
              - row [ref=f1e66]:
                - cell "SG" [ref=f1e67]
                - cell [ref=f1e68]:
                  - link "E. Card Target^" [ref=f1e69] [cursor=pointer]:
                    - /url: ./modules.php?name=Player&pa=showpage&pid=200000033
                    - text: ^
                - cell "30" [ref=f1e71]
                - cell "8" [ref=f1e72]
                - cell "0" [ref=f1e73]
                - cell "0" [ref=f1e74]
                - cell "0*" [ref=f1e75] [cursor=pointer]
                - cell "0" [ref=f1e76] [cursor=pointer]
                - cell "0" [ref=f1e77] [cursor=pointer]
                - cell "0" [ref=f1e78] [cursor=pointer]
                - cell "0" [ref=f1e79] [cursor=pointer]
                - cell "0" [ref=f1e80]
                - cell "0" [ref=f1e81]
                - cell "0" [ref=f1e82]
                - cell "0" [ref=f1e83]
                - cell "0" [ref=f1e84]
                - cell "0" [ref=f1e85]
                - cell "0" [ref=f1e86]
                - cell "0" [ref=f1e87]
              - row [ref=f1e88]:
                - cell "SG" [ref=f1e89]
                - cell [ref=f1e90]:
                  - link "E. Vet^" [ref=f1e91] [cursor=pointer]:
                    - /url: ./modules.php?name=Player&pa=showpage&pid=30
                    - text: ^
                - cell "30" [ref=f1e93]
                - cell "8" [ref=f1e94]
                - cell "0" [ref=f1e95]
                - cell "0" [ref=f1e96]
                - cell "0*" [ref=f1e97] [cursor=pointer]
                - cell "0" [ref=f1e98] [cursor=pointer]
                - cell "0" [ref=f1e99] [cursor=pointer]
                - cell "0" [ref=f1e100] [cursor=pointer]
                - cell "0" [ref=f1e101] [cursor=pointer]
                - cell "0" [ref=f1e102]
                - cell "0" [ref=f1e103]
                - cell "0" [ref=f1e104]
                - cell "0" [ref=f1e105]
                - cell "0" [ref=f1e106]
                - cell "0" [ref=f1e107]
                - cell "0" [ref=f1e108]
                - cell "0" [ref=f1e109]
              - row [ref=f1e110]:
                - cell "SG" [ref=f1e111]
                - cell [ref=f1e112]:
                  - link "F. Guard^" [ref=f1e113] [cursor=pointer]:
                    - /url: ./modules.php?name=Player&pa=showpage&pid=10
                    - text: ^
                - cell "26" [ref=f1e115]
                - cell "5" [ref=f1e116]
                - cell "4" [ref=f1e117]
                - cell "0" [ref=f1e118]
                - cell "0*" [ref=f1e119] [cursor=pointer]
                - cell "0" [ref=f1e120] [cursor=pointer]
                - cell "0" [ref=f1e121] [cursor=pointer]
                - cell "0" [ref=f1e122] [cursor=pointer]
                - cell "0" [ref=f1e123] [cursor=pointer]
                - cell "0" [ref=f1e124]
                - cell "0" [ref=f1e125]
                - cell "0" [ref=f1e126]
                - cell "0" [ref=f1e127]
                - cell "0" [ref=f1e128]
                - cell "0" [ref=f1e129]
                - cell "0" [ref=f1e130]
                - cell "0" [ref=f1e131]
              - row [ref=f1e132]:
                - cell "C" [ref=f1e133]
                - cell [ref=f1e134]:
                  - link "K. Papadopoulos" [ref=f1e135] [cursor=pointer]:
                    - /url: ./modules.php?name=Player&pa=showpage&pid=200000030
                - cell "27" [ref=f1e137]
                - cell "4" [ref=f1e138]
                - cell "2" [ref=f1e139]
                - cell "440" [ref=f1e140]
                - cell "0*" [ref=f1e141] [cursor=pointer]
                - cell "0" [ref=f1e142] [cursor=pointer]
                - cell "0" [ref=f1e143] [cursor=pointer]
                - cell "0" [ref=f1e144] [cursor=pointer]
                - cell "0" [ref=f1e145] [cursor=pointer]
                - cell "0" [ref=f1e146]
                - cell "0" [ref=f1e147]
                - cell "0" [ref=f1e148]
                - cell "0" [ref=f1e149]
                - cell "0" [ref=f1e150]
                - cell "0" [ref=f1e151]
                - cell "0" [ref=f1e152]
                - cell "0" [ref=f1e153]
              - row [ref=f1e154]:
                - cell "PF" [ref=f1e155]
                - cell [ref=f1e156]:
                  - link "M. Backup PF" [ref=f1e157] [cursor=pointer]:
                    - /url: ./modules.php?name=Player&pa=showpage&pid=29
                - cell "27" [ref=f1e159]
                - cell "4" [ref=f1e160]
                - cell "0" [ref=f1e161]
                - cell "155" [ref=f1e162]
                - cell "0*" [ref=f1e163] [cursor=pointer]
                - cell "0" [ref=f1e164] [cursor=pointer]
                - cell "0" [ref=f1e165] [cursor=pointer]
                - cell "0" [ref=f1e166] [cursor=pointer]
                - cell "0" [ref=f1e167] [cursor=pointer]
                - cell "0" [ref=f1e168]
                - cell "0" [ref=f1e169]
                - cell "0" [ref=f1e170]
                - cell "0" [ref=f1e171]
                - cell "0" [ref=f1e172]
                - cell "0" [ref=f1e173]
                - cell "0" [ref=f1e174]
                - cell "0" [ref=f1e175]
              - row [ref=f1e176]:
                - cell "PG" [ref=f1e177]
                - cell [ref=f1e178]:
                  - link "M. Backup PG" [ref=f1e179] [cursor=pointer]:
                    - /url: ./modules.php?name=Player&pa=showpage&pid=25
                - cell "24" [ref=f1e181]
                - cell "2" [ref=f1e182]
                - cell "0" [ref=f1e183]
                - cell "110" [ref=f1e184]
                - cell "0*" [ref=f1e185] [cursor=pointer]
                - cell "0" [ref=f1e186] [cursor=pointer]
                - cell "0" [ref=f1e187] [cursor=pointer]
                - cell "0" [ref=f1e188] [cursor=pointer]
                - cell "0" [ref=f1e189] [cursor=pointer]
                - cell "0" [ref=f1e190]
                - cell "0" [ref=f1e191]
                - cell "0" [ref=f1e192]
                - cell "0" [ref=f1e193]
                - cell "0" [ref=f1e194]
                - cell "0" [ref=f1e195]
                - cell "0" [ref=f1e196]
                - cell "0" [ref=f1e197]
              - row [ref=f1e198]:
                - cell "SF" [ref=f1e199]
                - cell [ref=f1e200]:
                  - link "M. Backup SF" [ref=f1e201] [cursor=pointer]:
                    - /url: ./modules.php?name=Player&pa=showpage&pid=26
                - cell "25" [ref=f1e203]
                - cell "2" [ref=f1e204]
                - cell "0" [ref=f1e205]
                - cell "110" [ref=f1e206]
                - cell "0*" [ref=f1e207] [cursor=pointer]
                - cell "0" [ref=f1e208] [cursor=pointer]
                - cell "0" [ref=f1e209] [cursor=pointer]
                - cell "0" [ref=f1e210] [cursor=pointer]
                - cell "0" [ref=f1e211] [cursor=pointer]
                - cell "0" [ref=f1e212]
                - cell "0" [ref=f1e213]
                - cell "0" [ref=f1e214]
                - cell "0" [ref=f1e215]
                - cell "0" [ref=f1e216]
                - cell "0" [ref=f1e217]
                - cell "0" [ref=f1e218]
                - cell "0" [ref=f1e219]
              - row [ref=f1e220]:
                - cell "SF" [ref=f1e221]
                - cell [ref=f1e222]:
                  - link "M. Backup SF2^" [ref=f1e223] [cursor=pointer]:
                    - /url: ./modules.php?name=Player&pa=showpage&pid=28
                    - text: ^
                - cell "23" [ref=f1e225]
                - cell "1" [ref=f1e226]
                - cell "0" [ref=f1e227]
                - cell "88" [ref=f1e228]
                - cell "0*" [ref=f1e229] [cursor=pointer]
                - cell "0" [ref=f1e230] [cursor=pointer]
                - cell "0" [ref=f1e231] [cursor=pointer]
                - cell "0" [ref=f1e232] [cursor=pointer]
                - cell "0" [ref=f1e233] [cursor=pointer]
                - cell "0" [ref=f1e234]
                - cell "0" [ref=f1e235]
                - cell "0" [ref=f1e236]
                - cell "0" [ref=f1e237]
                - cell "0" [ref=f1e238]
                - cell "0" [ref=f1e239]
                - cell "0" [ref=f1e240]
                - cell "0" [ref=f1e241]
              - row [ref=f1e242]:
                - cell "C" [ref=f1e243]
                - cell [ref=f1e244]:
                  - link "M. Center" [ref=f1e245] [cursor=pointer]:
                    - /url: ./modules.php?name=Player&pa=showpage&pid=22
                - cell "29" [ref=f1e247]
                - cell "6" [ref=f1e248]
                - cell "0" [ref=f1e249]
                - cell "330" [ref=f1e250]
                - cell "0*" [ref=f1e251] [cursor=pointer]
                - cell "0" [ref=f1e252] [cursor=pointer]
                - cell "0" [ref=f1e253] [cursor=pointer]
                - cell "0" [ref=f1e254] [cursor=pointer]
                - cell "0" [ref=f1e255] [cursor=pointer]
                - cell "0" [ref=f1e256]
                - cell "0" [ref=f1e257]
                - cell "0" [ref=f1e258]
                - cell "0" [ref=f1e259]
                - cell "0" [ref=f1e260]
                - cell "0" [ref=f1e261]
                - cell "0" [ref=f1e262]
                - cell "0" [ref=f1e263]
              - row [ref=f1e264]:
                - cell "PG" [ref=f1e265]
                - cell [ref=f1e266]:
                  - link "M. PG" [ref=f1e267] [cursor=pointer]:
                    - /url: ./modules.php?name=Player&pa=showpage&pid=20
                - cell "27" [ref=f1e269]
                - cell "4" [ref=f1e270]
                - cell "0" [ref=f1e271]
                - cell "330" [ref=f1e272]
                - cell "0*" [ref=f1e273] [cursor=pointer]
                - cell "0" [ref=f1e274] [cursor=pointer]
                - cell "0" [ref=f1e275] [cursor=pointer]
                - cell "0" [ref=f1e276] [cursor=pointer]
                - cell "0" [ref=f1e277] [cursor=pointer]
                - cell "0" [ref=f1e278]
                - cell "0" [ref=f1e279]
                - cell "0" [ref=f1e280]
                - cell "0" [ref=f1e281]
                - cell "0" [ref=f1e282]
                - cell "0" [ref=f1e283]
                - cell "0" [ref=f1e284]
                - cell "0" [ref=f1e285]
              - row [ref=f1e286]:
                - cell "SF" [ref=f1e287]
                - cell [ref=f1e288]:
                  - link "M. SF" [ref=f1e289] [cursor=pointer]:
                    - /url: ./modules.php?name=Player&pa=showpage&pid=21
                - cell "26" [ref=f1e291]
                - cell "3" [ref=f1e292]
                - cell "0" [ref=f1e293]
                - cell "220" [ref=f1e294]
                - cell "0*" [ref=f1e295] [cursor=pointer]
                - cell "0" [ref=f1e296] [cursor=pointer]
                - cell "0" [ref=f1e297] [cursor=pointer]
                - cell "0" [ref=f1e298] [cursor=pointer]
                - cell "0" [ref=f1e299] [cursor=pointer]
                - cell "0" [ref=f1e300]
                - cell "0" [ref=f1e301]
                - cell "0" [ref=f1e302]
                - cell "0" [ref=f1e303]
                - cell "0" [ref=f1e304]
                - cell "0" [ref=f1e305]
                - cell "0" [ref=f1e306]
                - cell "0" [ref=f1e307]
              - row [ref=f1e308]:
                - cell "PF" [ref=f1e309]
                - cell [ref=f1e310]:
                  - link "M. Utility" [ref=f1e311] [cursor=pointer]:
                    - /url: ./modules.php?name=Player&pa=showpage&pid=27
                - cell "26" [ref=f1e313]
                - cell "3" [ref=f1e314]
                - cell "0" [ref=f1e315]
                - cell "130" [ref=f1e316]
                - cell "0*" [ref=f1e317] [cursor=pointer]
                - cell "0" [ref=f1e318] [cursor=pointer]
                - cell "0" [ref=f1e319] [cursor=pointer]
                - cell "0" [ref=f1e320] [cursor=pointer]
                - cell "0" [ref=f1e321] [cursor=pointer]
                - cell "0" [ref=f1e322]
                - cell "0" [ref=f1e323]
                - cell "0" [ref=f1e324]
                - cell "0" [ref=f1e325]
                - cell "0" [ref=f1e326]
                - cell "0" [ref=f1e327]
                - cell "0" [ref=f1e328]
                - cell "0" [ref=f1e329]
              - row [ref=f1e330]:
                - cell "PG" [ref=f1e331]
                - cell [ref=f1e332]:
                  - link "R. Option Target" [ref=f1e333] [cursor=pointer]:
                    - /url: ./modules.php?name=Player&pa=showpage&pid=200000032
                - cell "23" [ref=f1e335]
                - cell "2" [ref=f1e336]
                - cell "0" [ref=f1e337]
                - cell "1" [ref=f1e338]
                - cell "500" [ref=f1e339] [cursor=pointer]
                - cell "0" [ref=f1e340] [cursor=pointer]
                - cell "0" [ref=f1e341] [cursor=pointer]
                - cell "0" [ref=f1e342] [cursor=pointer]
                - cell "0" [ref=f1e343] [cursor=pointer]
                - cell "0" [ref=f1e344]
                - cell "0" [ref=f1e345]
                - cell "0" [ref=f1e346]
                - cell "0" [ref=f1e347]
                - cell "0" [ref=f1e348]
                - cell "0" [ref=f1e349]
                - cell "0" [ref=f1e350]
                - cell "0" [ref=f1e351]
              - row [ref=f1e352]:
                - cell "SG" [ref=f1e353]
                - cell [ref=f1e354]:
                  - link "T. Player" [ref=f1e355] [cursor=pointer]:
                    - /url: ./modules.php?name=Player&pa=showpage&pid=1
                - cell "28" [ref=f1e357]
                - cell "5" [ref=f1e358]
                - cell "0" [ref=f1e359]
                - cell "880" [ref=f1e360]
                - cell "0*" [ref=f1e361] [cursor=pointer]
                - cell "0" [ref=f1e362] [cursor=pointer]
                - cell "0" [ref=f1e363] [cursor=pointer]
                - cell "0" [ref=f1e364] [cursor=pointer]
                - cell "0" [ref=f1e365] [cursor=pointer]
                - cell "0" [ref=f1e366]
                - cell "0" [ref=f1e367]
                - cell "0" [ref=f1e368]
                - cell "0" [ref=f1e369]
                - cell "0" [ref=f1e370]
                - cell "0" [ref=f1e371]
                - cell "0" [ref=f1e372]
                - cell "0" [ref=f1e373]
              - row [ref=f1e374]:
                - cell "PF" [ref=f1e375]
                - cell [ref=f1e376]:
                  - link "T. Player Two" [ref=f1e377] [cursor=pointer]:
                    - /url: ./modules.php?name=Player&pa=showpage&pid=2
                - cell "26" [ref=f1e379]
                - cell "3" [ref=f1e380]
                - cell "0" [ref=f1e381]
                - cell "660" [ref=f1e382]
                - cell "0*" [ref=f1e383] [cursor=pointer]
                - cell "0" [ref=f1e384] [cursor=pointer]
                - cell "0" [ref=f1e385] [cursor=pointer]
                - cell "0" [ref=f1e386] [cursor=pointer]
                - cell "0" [ref=f1e387] [cursor=pointer]
                - cell "0" [ref=f1e388]
                - cell "0" [ref=f1e389]
                - cell "0" [ref=f1e390]
                - cell "0" [ref=f1e391]
                - cell "0" [ref=f1e392]
                - cell "0" [ref=f1e393]
                - cell "0" [ref=f1e394]
                - cell "0" [ref=f1e395]
              - row [ref=f1e396]:
                - cell "SF" [ref=f1e397]
                - cell [ref=f1e398]:
                  - link "W. Target" [ref=f1e399] [cursor=pointer]:
                    - /url: ./modules.php?name=Player&pa=showpage&pid=200000031
                - cell "27" [ref=f1e401]
                - cell "4" [ref=f1e402]
                - cell "0" [ref=f1e403]
                - cell "1" [ref=f1e404]
                - cell "0*" [ref=f1e405] [cursor=pointer]
                - cell "0" [ref=f1e406] [cursor=pointer]
                - cell "0" [ref=f1e407] [cursor=pointer]
                - cell "0" [ref=f1e408] [cursor=pointer]
                - cell "0" [ref=f1e409] [cursor=pointer]
                - cell "0" [ref=f1e410]
                - cell "0" [ref=f1e411]
                - cell "0" [ref=f1e412]
                - cell "0" [ref=f1e413]
                - cell "0" [ref=f1e414]
                - cell "0" [ref=f1e415]
                - cell "0" [ref=f1e416]
                - cell "0" [ref=f1e417]
              - row [ref=f1e418]:
                - cell [ref=f1e419]
                - cell "Cash from Trade*" [ref=f1e420]
                - cell "0" [ref=f1e421]
                - cell "1" [ref=f1e422]
                - cell "0" [ref=f1e423]
                - cell "0" [ref=f1e424]
                - cell "0" [ref=f1e425]
                - cell "0" [ref=f1e426]
                - cell "0" [ref=f1e427]
                - cell "0" [ref=f1e428]
                - cell "0" [ref=f1e429]
                - cell "0" [ref=f1e430]
                - cell "0" [ref=f1e431]
                - cell "0" [ref=f1e432]
                - cell "0" [ref=f1e433]
                - cell "0" [ref=f1e434]
                - cell "0" [ref=f1e435]
                - cell "0" [ref=f1e436]
                - cell "0" [ref=f1e437]
            - rowgroup [ref=f1e438]:
              - row [ref=f1e439]:
                - cell [ref=f1e440]
                - cell "Cap Totals" [ref=f1e441]
                - cell [ref=f1e442]
                - cell [ref=f1e443]
                - cell [ref=f1e444]
                - cell "3455" [ref=f1e445]
                - cell "500" [ref=f1e446]
                - cell "0" [ref=f1e447]
                - cell "0" [ref=f1e448]
                - cell "0" [ref=f1e449]
                - cell "0" [ref=f1e450]
                - cell [ref=f1e451]
                - cell [ref=f1e452]
                - cell [ref=f1e453]
                - cell [ref=f1e454]
                - cell [ref=f1e455]
                - cell [ref=f1e456]
                - cell [ref=f1e457]
                - cell [ref=f1e458]
              - row [ref=f1e459]:
                - cell [ref=f1e460]:
                  - text: "Key:"
                  - emphasis [ref=f1e461]: (Waived)*
                  - text: Becomes Free Agent^ Eligible for Rookie Option/Extension 0* (hover/tap to reveal link)
      - generic [ref=f1e462]:
        - generic [ref=f1e463]:
          - heading "Current Season" [level=2] [ref=f1e465]
          - generic [ref=f1e467]:
            - generic [ref=f1e468]: Team
            - generic [ref=f1e469]: Metros
            - generic [ref=f1e470]: Record
            - generic [ref=f1e471]: 20-20
            - generic [ref=f1e472]: Arena
            - generic [ref=f1e474]: Conference
            - generic [ref=f1e475]: Eastern (2nd)
            - generic [ref=f1e476]: Division
            - generic [ref=f1e477]: Atlantic (1st)
            - generic [ref=f1e478]: Games Back
            - generic [ref=f1e479]: "0"
            - generic [ref=f1e480]: Home
            - generic [ref=f1e482]: Road
            - generic [ref=f1e484]: Last 10
            - generic [ref=f1e485]: 7-3
        - generic [ref=f1e486]:
          - heading "Draft Picks" [level=2] [ref=f1e488]
          - list [ref=f1e490]:
            - listitem [ref=f1e491]:
              - link [ref=f1e492] [cursor=pointer]:
                - /url: modules.php?name=Team&op=team&teamid=1
                - img "Metros" [ref=f1e493]
              - link "2026 R1 New York Metros" [ref=f1e495] [cursor=pointer]:
                - /url: modules.php?name=Team&op=team&teamid=1
            - listitem [ref=f1e496]:
              - link [ref=f1e497] [cursor=pointer]:
                - /url: modules.php?name=Team&op=team&teamid=1
                - img "Metros" [ref=f1e498]
              - link "2026 R2 New York Metros" [ref=f1e500] [cursor=pointer]:
                - /url: modules.php?name=Team&op=team&teamid=1
        - generic [ref=f1e501]:
          - heading "Awards" [level=2] [ref=f1e503]
          - strong [ref=f1e505]: GM History
          - list [ref=f1e507]:
            - listitem [ref=f1e508]: 2020-2025 GM TestUser
            - listitem [ref=f1e509]: 2025-Present GM TestUser
          - strong [ref=f1e511]: Team Accomplishments
          - list [ref=f1e513]:
            - listitem [ref=f1e514]: 2025 IBL HEAT Champions
            - listitem [ref=f1e515]: 2003 IBL HEAT Champions
      - generic [ref=f1e517]:
        - heading "Franchise History" [level=2] [ref=f1e519]
        - generic [ref=f1e520]:
          - generic [ref=f1e521]:
            - heading "H.E.A.T." [level=3] [ref=f1e522]
            - list
            - generic [ref=f1e523]: "Totals: 0-0 (0.000)"
          - generic [ref=f1e524]:
            - heading "Regular Season" [level=3] [ref=f1e525]
            - list [ref=f1e526]:
              - listitem [ref=f1e527]:
                - strong [ref=f1e528]:
                  - link "2025-2026 Metros" [ref=f1e529] [cursor=pointer]:
                    - /url: ./modules.php?name=Team&op=team&teamid=1&yr=2026
                  - text: 3-1 (0.750)
            - generic [ref=f1e530]: "Totals: 3-1 (0.750)"
          - generic [ref=f1e531]:
            - heading "Playoffs" [level=3] [ref=f1e532]
            - generic [ref=f1e533]: "Post-Season: 0-0 (0.000) · Series: 0-0 (0.000)"
      - generic [ref=f1e535]:
        - heading "Top Rivals" [level=2] [ref=f1e537]
        - generic [ref=f1e539]:
          - strong [ref=f1e541]: Team
          - list [ref=f1e543]:
            - listitem [ref=f1e544]:
              - generic [ref=f1e545]: 7-3
              - link "Los Angeles Stars" [ref=f1e546] [cursor=pointer]:
                - /url: modules.php?name=Rivalries&op=teams&a=1&b=2
        - link "See all rivalries" [ref=f1e548] [cursor=pointer]:
          - /url: modules.php?name=Rivalries&op=team&team=1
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