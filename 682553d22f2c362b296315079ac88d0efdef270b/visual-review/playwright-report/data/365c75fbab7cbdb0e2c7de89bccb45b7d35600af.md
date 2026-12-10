# Instructions

- Following Playwright test failed.
- Explain why, be concise, respect Playwright best practices.
- Provide a snippet of code with the fix, if possible.

# Test info

- Name: smoke/visual-regression.spec.ts >> Visual regression — authenticated pages (full-page) >> depth-chart-entry
- Location: tests/e2e/smoke/visual-regression.spec.ts:258:9

# Error details

```
Error: expect(page).toHaveScreenshot(expected) failed

  86845 pixels (ratio 0.03 of all image pixels) are different.

  Snapshot: depth-chart-entry.png

Call log:
  - Expect "toHaveScreenshot(depth-chart-entry.png)" with timeout 10000ms
    - verifying given screenshot expectation
  - taking page screenshot
    - disabled all CSS animations
  - waiting for fonts to load...
  - fonts loaded
  - 86845 pixels (ratio 0.03 of all image pixels) are different.
  - waiting 100ms before taking screenshot
  - taking page screenshot
    - disabled all CSS animations
  - waiting for fonts to load...
  - fonts loaded
  - captured a stable screenshot
  - 86845 pixels (ratio 0.03 of all image pixels) are different.

```

# Page snapshot

```yaml
- generic [active] [ref=f1e1]:
  - navigation [ref=f1e2]:
    - link "Switch to localhost" [ref=f1e5] [cursor=pointer]:
      - /url: http://localhost/ibl5/modules.php?name=DepthChartEntry
    - generic [ref=f1e10]:
      - link "IBL Sim League" [ref=f1e11] [cursor=pointer]:
        - /url: index.php
        - generic [ref=f1e18]:
          - generic [ref=f1e19]: IBL
          - generic [ref=f1e20]: Sim League
      - generic [ref=f1e21]:
        - button "Debug" [ref=f1e23]
        - generic [ref=f1e30]:
          - button "Season" [ref=f1e31]
          - option "IBL" [selected]
          - option "Olympics"
        - button "Stats" [ref=f1e39]
        - button "History" [ref=f1e47]
        - button "Community" [ref=f1e55]
        - generic [ref=f1e62]:
          - button "Teams" [ref=f1e64]
          - button "Team Logo My Team" [ref=f1e74]:
            - img "Team Logo" [ref=f1e76]
            - generic [ref=f1e77]: My Team
  - main [ref=f1e80]:
    - heading "Depth Chart Entry" [level=1] [ref=f1e81]
    - img "Team Logo" [ref=f1e83]
    - generic [ref=f1e84]:
      - generic [ref=f1e85]: "Load Saved Depth Chart:"
      - generic [ref=f1e86]:
        - combobox "Load Saved Depth Chart:" [ref=f1e87] [cursor=pointer]:
          - option "Current (Live) ∙ Sim 1 ∙ Mar 1 - Mar 7" [selected]
          - option "Defensive Config | Sim 1 | Mar 1 - ? | (1-1)"
          - option "Offensive Config | Sim 1 | Mar 1 - ? | (1-1)"
        - button "✎" [ref=f1e88] [cursor=pointer]
    - group [ref=f1e89]:
      - generic "How Depth Charts Work" [ref=f1e90] [cursor=pointer]
    - generic [ref=f1e91]:
      - generic [ref=f1e92]: Projected Lineup
      - table [ref=f1e93]:
        - rowgroup [ref=f1e94]:
          - row [ref=f1e95]:
            - columnheader "Depth tier" [ref=f1e96]
            - columnheader "PG" [ref=f1e98]
            - columnheader "SG" [ref=f1e99]
            - columnheader "SF" [ref=f1e100]
            - columnheader "PF" [ref=f1e101]
            - columnheader "C" [ref=f1e102]
        - rowgroup [ref=f1e103]:
          - row [ref=f1e104]:
            - cell "Starting" [ref=f1e105]
            - cell [ref=f1e106]:
              - link "M. PG 0m" [ref=f1e107] [cursor=pointer]:
                - /url: ./modules.php?name=Player&pa=showpage&pid=20
                - text: M. PG
                - generic [ref=f1e108]: 0m
            - cell [ref=f1e109]:
              - link "T. Player 0m" [ref=f1e110] [cursor=pointer]:
                - /url: ./modules.php?name=Player&pa=showpage&pid=1
                - text: T. Player
                - generic [ref=f1e111]: 0m
            - cell [ref=f1e112]:
              - link "M. SF 0m" [ref=f1e113] [cursor=pointer]:
                - /url: ./modules.php?name=Player&pa=showpage&pid=21
                - text: M. SF
                - generic [ref=f1e114]: 0m
            - cell [ref=f1e115]:
              - link "T. Player Two 0m" [ref=f1e116] [cursor=pointer]:
                - /url: ./modules.php?name=Player&pa=showpage&pid=2
                - text: T. Player Two
                - generic [ref=f1e117]: 0m
            - cell [ref=f1e118]:
              - link "M. Center 0m" [ref=f1e119] [cursor=pointer]:
                - /url: ./modules.php?name=Player&pa=showpage&pid=22
                - text: M. Center
                - generic [ref=f1e120]: 0m
          - row [ref=f1e121]:
            - cell "2nd" [ref=f1e122]
            - cell [ref=f1e123]:
              - link "M. Backup PG 0m" [ref=f1e124] [cursor=pointer]:
                - /url: ./modules.php?name=Player&pa=showpage&pid=25
                - text: M. Backup PG
                - generic [ref=f1e125]: 0m
            - cell [ref=f1e126]:
              - link "F. Guard 0m" [ref=f1e127] [cursor=pointer]:
                - /url: ./modules.php?name=Player&pa=showpage&pid=10
                - text: F. Guard
                - generic [ref=f1e128]: 0m
            - cell [ref=f1e129]:
              - link "M. Backup SF 0m" [ref=f1e130] [cursor=pointer]:
                - /url: ./modules.php?name=Player&pa=showpage&pid=26
                - text: M. Backup SF
                - generic [ref=f1e131]: 0m
            - cell [ref=f1e132]:
              - link "M. Utility 0m" [ref=f1e133] [cursor=pointer]:
                - /url: ./modules.php?name=Player&pa=showpage&pid=27
                - text: M. Utility
                - generic [ref=f1e134]: 0m
            - cell [ref=f1e135]:
              - link "K. Papadopoulos 0m" [ref=f1e136] [cursor=pointer]:
                - /url: ./modules.php?name=Player&pa=showpage&pid=200000030
                - text: K. Papadopoulos
                - generic [ref=f1e137]: 0m
          - row [ref=f1e138]:
            - cell "3rd" [ref=f1e139]
            - cell [ref=f1e140]:
              - link "M. Utility 0m" [ref=f1e141] [cursor=pointer]:
                - /url: ./modules.php?name=Player&pa=showpage&pid=27
                - text: M. Utility
                - generic [ref=f1e142]: 0m
            - cell [ref=f1e143]:
              - link "M. Backup PG 0m" [ref=f1e144] [cursor=pointer]:
                - /url: ./modules.php?name=Player&pa=showpage&pid=25
                - text: M. Backup PG
                - generic [ref=f1e145]: 0m
            - cell [ref=f1e146]:
              - link "M. Backup SF2 0m" [ref=f1e147] [cursor=pointer]:
                - /url: ./modules.php?name=Player&pa=showpage&pid=28
                - text: M. Backup SF2
                - generic [ref=f1e148]: 0m
            - cell [ref=f1e149]:
              - link "M. Backup PF 0m" [ref=f1e150] [cursor=pointer]:
                - /url: ./modules.php?name=Player&pa=showpage&pid=29
                - text: M. Backup PF
                - generic [ref=f1e151]: 0m
            - cell [ref=f1e152]:
              - link "M. Utility 0m" [ref=f1e153] [cursor=pointer]:
                - /url: ./modules.php?name=Player&pa=showpage&pid=27
                - text: M. Utility
                - generic [ref=f1e154]: 0m
          - row [ref=f1e155]:
            - cell "4th" [ref=f1e156]
            - cell [ref=f1e157]:
              - link "R. Option Target 48m" [ref=f1e158] [cursor=pointer]:
                - /url: ./modules.php?name=Player&pa=showpage&pid=200000032
                - text: R. Option Target
                - generic [ref=f1e159]: 48m
            - cell [ref=f1e160]:
              - link "E. Vet 48m" [ref=f1e161] [cursor=pointer]:
                - /url: ./modules.php?name=Player&pa=showpage&pid=30
                - text: E. Vet
                - generic [ref=f1e162]: 48m
            - cell [ref=f1e163]:
              - link "W. Target 48m" [ref=f1e164] [cursor=pointer]:
                - /url: ./modules.php?name=Player&pa=showpage&pid=200000031
                - text: W. Target
                - generic [ref=f1e165]: 48m
            - cell [ref=f1e166]:
              - link "F. Guard 48m" [ref=f1e167] [cursor=pointer]:
                - /url: ./modules.php?name=Player&pa=showpage&pid=10
                - text: F. Guard
                - generic [ref=f1e168]: 48m
            - cell [ref=f1e169]:
              - link "F. Guard 48m" [ref=f1e170] [cursor=pointer]:
                - /url: ./modules.php?name=Player&pa=showpage&pid=10
                - text: F. Guard
                - generic [ref=f1e171]: 48m
    - table [ref=f1e174]:
      - rowgroup [ref=f1e175]:
        - row [ref=f1e176]:
          - columnheader "Pos" [ref=f1e177]
          - columnheader "Player" [ref=f1e178]
          - columnheader "Active" [ref=f1e179]
          - columnheader "PG" [ref=f1e180]
          - columnheader "SG" [ref=f1e181]
          - columnheader "SF" [ref=f1e182]
          - columnheader "PF" [ref=f1e183]
          - columnheader "C" [ref=f1e184]
          - columnheader "Min" [ref=f1e185]
      - rowgroup [ref=f1e186]:
        - row [ref=f1e187]:
          - cell "SG" [ref=f1e188]
          - cell [ref=f1e189]:
            - link "Test Player" [ref=f1e190] [cursor=pointer]:
              - /url: ./modules.php?name=Player&pa=showpage&pid=1
          - cell [ref=f1e191]:
            - checkbox "Active status for Test Player" [checked] [ref=f1e192] [cursor=pointer]
          - cell "No" [ref=f1e193]:
            - combobox "PG depth for Test Player" [ref=f1e194]:
              - option "No" [selected]
              - option "1st"
              - option "2nd"
              - option "3rd"
              - option "4th"
              - option "ok"
          - cell "1st" [ref=f1e195]:
            - combobox "SG depth for Test Player" [ref=f1e196]:
              - option "No"
              - option "1st" [selected]
              - option "2nd"
              - option "3rd"
              - option "4th"
              - option "ok"
          - cell "No" [ref=f1e197]:
            - combobox "SF depth for Test Player" [ref=f1e198]:
              - option "No" [selected]
              - option "1st"
              - option "2nd"
              - option "3rd"
              - option "4th"
              - option "ok"
          - cell "No" [ref=f1e199]:
            - combobox "PF depth for Test Player" [ref=f1e200]:
              - option "No" [selected]
              - option "1st"
              - option "2nd"
              - option "3rd"
              - option "4th"
              - option "ok"
          - cell "No" [ref=f1e201]:
            - combobox "C depth for Test Player" [ref=f1e202]:
              - option "No" [selected]
              - option "1st"
              - option "2nd"
              - option "3rd"
              - option "4th"
              - option "ok"
          - cell [ref=f1e203]:
            - spinbutton "Minutes for Test Player" [ref=f1e204]: "0"
        - row [ref=f1e205]:
          - cell "PF" [ref=f1e206]
          - cell [ref=f1e207]:
            - link "Test Player Two" [ref=f1e208] [cursor=pointer]:
              - /url: ./modules.php?name=Player&pa=showpage&pid=2
          - cell [ref=f1e209]:
            - checkbox "Active status for Test Player Two" [checked] [ref=f1e210] [cursor=pointer]
          - cell "No" [ref=f1e211]:
            - combobox "PG depth for Test Player Two" [ref=f1e212]:
              - option "No" [selected]
              - option "1st"
              - option "2nd"
              - option "3rd"
              - option "4th"
              - option "ok"
          - cell "No" [ref=f1e213]:
            - combobox "SG depth for Test Player Two" [ref=f1e214]:
              - option "No" [selected]
              - option "1st"
              - option "2nd"
              - option "3rd"
              - option "4th"
              - option "ok"
          - cell "No" [ref=f1e215]:
            - combobox "SF depth for Test Player Two" [ref=f1e216]:
              - option "No" [selected]
              - option "1st"
              - option "2nd"
              - option "3rd"
              - option "4th"
              - option "ok"
          - cell "1st" [ref=f1e217]:
            - combobox "PF depth for Test Player Two" [ref=f1e218]:
              - option "No"
              - option "1st" [selected]
              - option "2nd"
              - option "3rd"
              - option "4th"
              - option "ok"
          - cell "No" [ref=f1e219]:
            - combobox "C depth for Test Player Two" [ref=f1e220]:
              - option "No" [selected]
              - option "1st"
              - option "2nd"
              - option "3rd"
              - option "4th"
              - option "ok"
          - cell [ref=f1e221]:
            - spinbutton "Minutes for Test Player Two" [ref=f1e222]: "0"
        - row [ref=f1e223]:
          - cell "SG" [ref=f1e224]
          - cell [ref=f1e225]:
            - link "FA Guard" [ref=f1e226] [cursor=pointer]:
              - /url: ./modules.php?name=Player&pa=showpage&pid=10
          - cell [ref=f1e227]:
            - checkbox "Active status for FA Guard" [checked] [ref=f1e228] [cursor=pointer]
          - cell "No" [ref=f1e229]:
            - combobox "PG depth for FA Guard" [ref=f1e230]:
              - option "No" [selected]
              - option "1st"
              - option "2nd"
              - option "3rd"
              - option "4th"
              - option "ok"
          - cell "2nd" [ref=f1e231]:
            - combobox "SG depth for FA Guard" [ref=f1e232]:
              - option "No"
              - option "1st"
              - option "2nd" [selected]
              - option "3rd"
              - option "4th"
              - option "ok"
          - cell "No" [ref=f1e233]:
            - combobox "SF depth for FA Guard" [ref=f1e234]:
              - option "No" [selected]
              - option "1st"
              - option "2nd"
              - option "3rd"
              - option "4th"
              - option "ok"
          - cell "No" [ref=f1e235]:
            - combobox "PF depth for FA Guard" [ref=f1e236]:
              - option "No" [selected]
              - option "1st"
              - option "2nd"
              - option "3rd"
              - option "4th"
              - option "ok"
          - cell "No" [ref=f1e237]:
            - combobox "C depth for FA Guard" [ref=f1e238]:
              - option "No" [selected]
              - option "1st"
              - option "2nd"
              - option "3rd"
              - option "4th"
              - option "ok"
          - cell [ref=f1e239]:
            - spinbutton "Minutes for FA Guard" [ref=f1e240]: "0"
        - row [ref=f1e241]:
          - cell "PG" [ref=f1e242]
          - cell [ref=f1e243]:
            - link "Metros PG" [ref=f1e244] [cursor=pointer]:
              - /url: ./modules.php?name=Player&pa=showpage&pid=20
          - cell [ref=f1e245]:
            - checkbox "Active status for Metros PG" [checked] [ref=f1e246] [cursor=pointer]
          - cell "1st" [ref=f1e247]:
            - combobox "PG depth for Metros PG" [ref=f1e248]:
              - option "No"
              - option "1st" [selected]
              - option "2nd"
              - option "3rd"
              - option "4th"
              - option "ok"
          - cell "No" [ref=f1e249]:
            - combobox "SG depth for Metros PG" [ref=f1e250]:
              - option "No" [selected]
              - option "1st"
              - option "2nd"
              - option "3rd"
              - option "4th"
              - option "ok"
          - cell "No" [ref=f1e251]:
            - combobox "SF depth for Metros PG" [ref=f1e252]:
              - option "No" [selected]
              - option "1st"
              - option "2nd"
              - option "3rd"
              - option "4th"
              - option "ok"
          - cell "No" [ref=f1e253]:
            - combobox "PF depth for Metros PG" [ref=f1e254]:
              - option "No" [selected]
              - option "1st"
              - option "2nd"
              - option "3rd"
              - option "4th"
              - option "ok"
          - cell "No" [ref=f1e255]:
            - combobox "C depth for Metros PG" [ref=f1e256]:
              - option "No" [selected]
              - option "1st"
              - option "2nd"
              - option "3rd"
              - option "4th"
              - option "ok"
          - cell [ref=f1e257]:
            - spinbutton "Minutes for Metros PG" [ref=f1e258]: "0"
        - row [ref=f1e259]:
          - cell "SF" [ref=f1e260]
          - cell [ref=f1e261]:
            - link "Metros SF" [ref=f1e262] [cursor=pointer]:
              - /url: ./modules.php?name=Player&pa=showpage&pid=21
          - cell [ref=f1e263]:
            - checkbox "Active status for Metros SF" [checked] [ref=f1e264] [cursor=pointer]
          - cell "No" [ref=f1e265]:
            - combobox "PG depth for Metros SF" [ref=f1e266]:
              - option "No" [selected]
              - option "1st"
              - option "2nd"
              - option "3rd"
              - option "4th"
              - option "ok"
          - cell "No" [ref=f1e267]:
            - combobox "SG depth for Metros SF" [ref=f1e268]:
              - option "No" [selected]
              - option "1st"
              - option "2nd"
              - option "3rd"
              - option "4th"
              - option "ok"
          - cell "1st" [ref=f1e269]:
            - combobox "SF depth for Metros SF" [ref=f1e270]:
              - option "No"
              - option "1st" [selected]
              - option "2nd"
              - option "3rd"
              - option "4th"
              - option "ok"
          - cell "No" [ref=f1e271]:
            - combobox "PF depth for Metros SF" [ref=f1e272]:
              - option "No" [selected]
              - option "1st"
              - option "2nd"
              - option "3rd"
              - option "4th"
              - option "ok"
          - cell "No" [ref=f1e273]:
            - combobox "C depth for Metros SF" [ref=f1e274]:
              - option "No" [selected]
              - option "1st"
              - option "2nd"
              - option "3rd"
              - option "4th"
              - option "ok"
          - cell [ref=f1e275]:
            - spinbutton "Minutes for Metros SF" [ref=f1e276]: "0"
        - row [ref=f1e277]:
          - cell "C" [ref=f1e278]
          - cell [ref=f1e279]:
            - link "Metros Center" [ref=f1e280] [cursor=pointer]:
              - /url: ./modules.php?name=Player&pa=showpage&pid=22
          - cell [ref=f1e281]:
            - checkbox "Active status for Metros Center" [checked] [ref=f1e282] [cursor=pointer]
          - cell "No" [ref=f1e283]:
            - combobox "PG depth for Metros Center" [ref=f1e284]:
              - option "No" [selected]
              - option "1st"
              - option "2nd"
              - option "3rd"
              - option "4th"
              - option "ok"
          - cell "No" [ref=f1e285]:
            - combobox "SG depth for Metros Center" [ref=f1e286]:
              - option "No" [selected]
              - option "1st"
              - option "2nd"
              - option "3rd"
              - option "4th"
              - option "ok"
          - cell "No" [ref=f1e287]:
            - combobox "SF depth for Metros Center" [ref=f1e288]:
              - option "No" [selected]
              - option "1st"
              - option "2nd"
              - option "3rd"
              - option "4th"
              - option "ok"
          - cell "No" [ref=f1e289]:
            - combobox "PF depth for Metros Center" [ref=f1e290]:
              - option "No" [selected]
              - option "1st"
              - option "2nd"
              - option "3rd"
              - option "4th"
              - option "ok"
          - cell "1st" [ref=f1e291]:
            - combobox "C depth for Metros Center" [ref=f1e292]:
              - option "No"
              - option "1st" [selected]
              - option "2nd"
              - option "3rd"
              - option "4th"
              - option "ok"
          - cell [ref=f1e293]:
            - spinbutton "Minutes for Metros Center" [ref=f1e294]: "0"
        - row [ref=f1e295]:
          - cell "PG" [ref=f1e296]
          - cell [ref=f1e297]:
            - link "Metros Backup PG" [ref=f1e298] [cursor=pointer]:
              - /url: ./modules.php?name=Player&pa=showpage&pid=25
          - cell [ref=f1e299]:
            - checkbox "Active status for Metros Backup PG" [checked] [ref=f1e300] [cursor=pointer]
          - cell "2nd" [ref=f1e301]:
            - combobox "PG depth for Metros Backup PG" [ref=f1e302]:
              - option "No"
              - option "1st"
              - option "2nd" [selected]
              - option "3rd"
              - option "4th"
              - option "ok"
          - cell "3rd" [ref=f1e303]:
            - combobox "SG depth for Metros Backup PG" [ref=f1e304]:
              - option "No"
              - option "1st"
              - option "2nd"
              - option "3rd" [selected]
              - option "4th"
              - option "ok"
          - cell "No" [ref=f1e305]:
            - combobox "SF depth for Metros Backup PG" [ref=f1e306]:
              - option "No" [selected]
              - option "1st"
              - option "2nd"
              - option "3rd"
              - option "4th"
              - option "ok"
          - cell "No" [ref=f1e307]:
            - combobox "PF depth for Metros Backup PG" [ref=f1e308]:
              - option "No" [selected]
              - option "1st"
              - option "2nd"
              - option "3rd"
              - option "4th"
              - option "ok"
          - cell "No" [ref=f1e309]:
            - combobox "C depth for Metros Backup PG" [ref=f1e310]:
              - option "No" [selected]
              - option "1st"
              - option "2nd"
              - option "3rd"
              - option "4th"
              - option "ok"
          - cell [ref=f1e311]:
            - spinbutton "Minutes for Metros Backup PG" [ref=f1e312]: "0"
        - row [ref=f1e313]:
          - cell "SG" [ref=f1e314]
          - cell [ref=f1e315]:
            - link "Extension Vet" [ref=f1e316] [cursor=pointer]:
              - /url: ./modules.php?name=Player&pa=showpage&pid=30
          - cell [ref=f1e317]:
            - checkbox "Active status for Extension Vet" [checked] [ref=f1e318] [cursor=pointer]
          - cell "No" [ref=f1e319]:
            - combobox "PG depth for Extension Vet" [ref=f1e320]:
              - option "No" [selected]
              - option "1st"
              - option "2nd"
              - option "3rd"
              - option "4th"
              - option "ok"
          - cell "No" [ref=f1e321]:
            - combobox "SG depth for Extension Vet" [ref=f1e322]:
              - option "No" [selected]
              - option "1st"
              - option "2nd"
              - option "3rd"
              - option "4th"
              - option "ok"
          - cell "No" [ref=f1e323]:
            - combobox "SF depth for Extension Vet" [ref=f1e324]:
              - option "No" [selected]
              - option "1st"
              - option "2nd"
              - option "3rd"
              - option "4th"
              - option "ok"
          - cell "No" [ref=f1e325]:
            - combobox "PF depth for Extension Vet" [ref=f1e326]:
              - option "No" [selected]
              - option "1st"
              - option "2nd"
              - option "3rd"
              - option "4th"
              - option "ok"
          - cell "No" [ref=f1e327]:
            - combobox "C depth for Extension Vet" [ref=f1e328]:
              - option "No" [selected]
              - option "1st"
              - option "2nd"
              - option "3rd"
              - option "4th"
              - option "ok"
          - cell [ref=f1e329]:
            - spinbutton "Minutes for Extension Vet" [ref=f1e330]: "0"
        - row [ref=f1e331]:
          - cell "C" [ref=f1e332]
          - cell [ref=f1e333]:
            - link "Konstantinos Papadopoulos" [ref=f1e334] [cursor=pointer]:
              - /url: ./modules.php?name=Player&pa=showpage&pid=200000030
          - cell [ref=f1e335]:
            - checkbox "Active status for Konstantinos Papadopoulos" [checked] [ref=f1e336] [cursor=pointer]
          - cell "No" [ref=f1e337]:
            - combobox "PG depth for Konstantinos Papadopoulos" [ref=f1e338]:
              - option "No" [selected]
              - option "1st"
              - option "2nd"
              - option "3rd"
              - option "4th"
              - option "ok"
          - cell "No" [ref=f1e339]:
            - combobox "SG depth for Konstantinos Papadopoulos" [ref=f1e340]:
              - option "No" [selected]
              - option "1st"
              - option "2nd"
              - option "3rd"
              - option "4th"
              - option "ok"
          - cell "No" [ref=f1e341]:
            - combobox "SF depth for Konstantinos Papadopoulos" [ref=f1e342]:
              - option "No" [selected]
              - option "1st"
              - option "2nd"
              - option "3rd"
              - option "4th"
              - option "ok"
          - cell "No" [ref=f1e343]:
            - combobox "PF depth for Konstantinos Papadopoulos" [ref=f1e344]:
              - option "No" [selected]
              - option "1st"
              - option "2nd"
              - option "3rd"
              - option "4th"
              - option "ok"
          - cell "2nd" [ref=f1e345]:
            - combobox "C depth for Konstantinos Papadopoulos" [ref=f1e346]:
              - option "No"
              - option "1st"
              - option "2nd" [selected]
              - option "3rd"
              - option "4th"
              - option "ok"
          - cell [ref=f1e347]:
            - spinbutton "Minutes for Konstantinos Papadopoulos" [ref=f1e348]: "0"
        - row [ref=f1e349]:
          - cell "SF" [ref=f1e350]
          - cell [ref=f1e351]:
            - link "Metros Backup SF" [ref=f1e352] [cursor=pointer]:
              - /url: ./modules.php?name=Player&pa=showpage&pid=26
          - cell [ref=f1e353]:
            - checkbox "Active status for Metros Backup SF" [checked] [ref=f1e354] [cursor=pointer]
          - cell "No" [ref=f1e355]:
            - combobox "PG depth for Metros Backup SF" [ref=f1e356]:
              - option "No" [selected]
              - option "1st"
              - option "2nd"
              - option "3rd"
              - option "4th"
              - option "ok"
          - cell "No" [ref=f1e357]:
            - combobox "SG depth for Metros Backup SF" [ref=f1e358]:
              - option "No" [selected]
              - option "1st"
              - option "2nd"
              - option "3rd"
              - option "4th"
              - option "ok"
          - cell "2nd" [ref=f1e359]:
            - combobox "SF depth for Metros Backup SF" [ref=f1e360]:
              - option "No"
              - option "1st"
              - option "2nd" [selected]
              - option "3rd"
              - option "4th"
              - option "ok"
          - cell "No" [ref=f1e361]:
            - combobox "PF depth for Metros Backup SF" [ref=f1e362]:
              - option "No" [selected]
              - option "1st"
              - option "2nd"
              - option "3rd"
              - option "4th"
              - option "ok"
          - cell "No" [ref=f1e363]:
            - combobox "C depth for Metros Backup SF" [ref=f1e364]:
              - option "No" [selected]
              - option "1st"
              - option "2nd"
              - option "3rd"
              - option "4th"
              - option "ok"
          - cell [ref=f1e365]:
            - spinbutton "Minutes for Metros Backup SF" [ref=f1e366]: "0"
        - row [ref=f1e367]:
          - cell "PF" [ref=f1e368]
          - cell [ref=f1e369]:
            - link "Metros Utility" [ref=f1e370] [cursor=pointer]:
              - /url: ./modules.php?name=Player&pa=showpage&pid=27
          - cell [ref=f1e371]:
            - checkbox "Active status for Metros Utility" [checked] [ref=f1e372] [cursor=pointer]
          - cell "3rd" [ref=f1e373]:
            - combobox "PG depth for Metros Utility" [ref=f1e374]:
              - option "No"
              - option "1st"
              - option "2nd"
              - option "3rd" [selected]
              - option "4th"
              - option "ok"
          - cell "No" [ref=f1e375]:
            - combobox "SG depth for Metros Utility" [ref=f1e376]:
              - option "No" [selected]
              - option "1st"
              - option "2nd"
              - option "3rd"
              - option "4th"
              - option "ok"
          - cell "No" [ref=f1e377]:
            - combobox "SF depth for Metros Utility" [ref=f1e378]:
              - option "No" [selected]
              - option "1st"
              - option "2nd"
              - option "3rd"
              - option "4th"
              - option "ok"
          - cell "2nd" [ref=f1e379]:
            - combobox "PF depth for Metros Utility" [ref=f1e380]:
              - option "No"
              - option "1st"
              - option "2nd" [selected]
              - option "3rd"
              - option "4th"
              - option "ok"
          - cell "3rd" [ref=f1e381]:
            - combobox "C depth for Metros Utility" [ref=f1e382]:
              - option "No"
              - option "1st"
              - option "2nd"
              - option "3rd" [selected]
              - option "4th"
              - option "ok"
          - cell [ref=f1e383]:
            - spinbutton "Minutes for Metros Utility" [ref=f1e384]: "0"
        - row [ref=f1e385]:
          - cell "SF" [ref=f1e386]
          - cell [ref=f1e387]:
            - link "Metros Backup SF2" [ref=f1e388] [cursor=pointer]:
              - /url: ./modules.php?name=Player&pa=showpage&pid=28
          - cell [ref=f1e389]:
            - checkbox "Active status for Metros Backup SF2" [checked] [ref=f1e390] [cursor=pointer]
          - cell "No" [ref=f1e391]:
            - combobox "PG depth for Metros Backup SF2" [ref=f1e392]:
              - option "No" [selected]
              - option "1st"
              - option "2nd"
              - option "3rd"
              - option "4th"
              - option "ok"
          - cell "No" [ref=f1e393]:
            - combobox "SG depth for Metros Backup SF2" [ref=f1e394]:
              - option "No" [selected]
              - option "1st"
              - option "2nd"
              - option "3rd"
              - option "4th"
              - option "ok"
          - cell "3rd" [ref=f1e395]:
            - combobox "SF depth for Metros Backup SF2" [ref=f1e396]:
              - option "No"
              - option "1st"
              - option "2nd"
              - option "3rd" [selected]
              - option "4th"
              - option "ok"
          - cell "No" [ref=f1e397]:
            - combobox "PF depth for Metros Backup SF2" [ref=f1e398]:
              - option "No" [selected]
              - option "1st"
              - option "2nd"
              - option "3rd"
              - option "4th"
              - option "ok"
          - cell "No" [ref=f1e399]:
            - combobox "C depth for Metros Backup SF2" [ref=f1e400]:
              - option "No" [selected]
              - option "1st"
              - option "2nd"
              - option "3rd"
              - option "4th"
              - option "ok"
          - cell [ref=f1e401]:
            - spinbutton "Minutes for Metros Backup SF2" [ref=f1e402]: "0"
        - row [ref=f1e403]:
          - cell "PF" [ref=f1e404]
          - cell [ref=f1e405]:
            - link "Metros Backup PF" [ref=f1e406] [cursor=pointer]:
              - /url: ./modules.php?name=Player&pa=showpage&pid=29
          - cell [ref=f1e407]:
            - checkbox "Active status for Metros Backup PF" [checked] [ref=f1e408] [cursor=pointer]
          - cell "No" [ref=f1e409]:
            - combobox "PG depth for Metros Backup PF" [ref=f1e410]:
              - option "No" [selected]
              - option "1st"
              - option "2nd"
              - option "3rd"
              - option "4th"
              - option "ok"
          - cell "No" [ref=f1e411]:
            - combobox "SG depth for Metros Backup PF" [ref=f1e412]:
              - option "No" [selected]
              - option "1st"
              - option "2nd"
              - option "3rd"
              - option "4th"
              - option "ok"
          - cell "No" [ref=f1e413]:
            - combobox "SF depth for Metros Backup PF" [ref=f1e414]:
              - option "No" [selected]
              - option "1st"
              - option "2nd"
              - option "3rd"
              - option "4th"
              - option "ok"
          - cell "3rd" [ref=f1e415]:
            - combobox "PF depth for Metros Backup PF" [ref=f1e416]:
              - option "No"
              - option "1st"
              - option "2nd"
              - option "3rd" [selected]
              - option "4th"
              - option "ok"
          - cell "No" [ref=f1e417]:
            - combobox "C depth for Metros Backup PF" [ref=f1e418]:
              - option "No" [selected]
              - option "1st"
              - option "2nd"
              - option "3rd"
              - option "4th"
              - option "ok"
          - cell [ref=f1e419]:
            - spinbutton "Minutes for Metros Backup PF" [ref=f1e420]: "0"
        - row [ref=f1e421]:
          - cell "SF" [ref=f1e422]
          - cell [ref=f1e423]:
            - link "Waive Target" [ref=f1e424] [cursor=pointer]:
              - /url: ./modules.php?name=Player&pa=showpage&pid=200000031
          - cell [ref=f1e425]:
            - checkbox "Active status for Waive Target" [checked] [ref=f1e426] [cursor=pointer]
          - cell "No" [ref=f1e427]:
            - combobox "PG depth for Waive Target" [ref=f1e428]:
              - option "No" [selected]
              - option "1st"
              - option "2nd"
              - option "3rd"
              - option "4th"
              - option "ok"
          - cell "No" [ref=f1e429]:
            - combobox "SG depth for Waive Target" [ref=f1e430]:
              - option "No" [selected]
              - option "1st"
              - option "2nd"
              - option "3rd"
              - option "4th"
              - option "ok"
          - cell "No" [ref=f1e431]:
            - combobox "SF depth for Waive Target" [ref=f1e432]:
              - option "No" [selected]
              - option "1st"
              - option "2nd"
              - option "3rd"
              - option "4th"
              - option "ok"
          - cell "No" [ref=f1e433]:
            - combobox "PF depth for Waive Target" [ref=f1e434]:
              - option "No" [selected]
              - option "1st"
              - option "2nd"
              - option "3rd"
              - option "4th"
              - option "ok"
          - cell "No" [ref=f1e435]:
            - combobox "C depth for Waive Target" [ref=f1e436]:
              - option "No" [selected]
              - option "1st"
              - option "2nd"
              - option "3rd"
              - option "4th"
              - option "ok"
          - cell [ref=f1e437]:
            - spinbutton "Minutes for Waive Target" [ref=f1e438]: "0"
        - row [ref=f1e439]:
          - cell "PG" [ref=f1e440]
          - cell [ref=f1e441]:
            - link "Rookie Option Target" [ref=f1e442] [cursor=pointer]:
              - /url: ./modules.php?name=Player&pa=showpage&pid=200000032
          - cell [ref=f1e443]:
            - checkbox "Active status for Rookie Option Target" [checked] [ref=f1e444] [cursor=pointer]
          - cell "No" [ref=f1e445]:
            - combobox "PG depth for Rookie Option Target" [ref=f1e446]:
              - option "No" [selected]
              - option "1st"
              - option "2nd"
              - option "3rd"
              - option "4th"
              - option "ok"
          - cell "No" [ref=f1e447]:
            - combobox "SG depth for Rookie Option Target" [ref=f1e448]:
              - option "No" [selected]
              - option "1st"
              - option "2nd"
              - option "3rd"
              - option "4th"
              - option "ok"
          - cell "No" [ref=f1e449]:
            - combobox "SF depth for Rookie Option Target" [ref=f1e450]:
              - option "No" [selected]
              - option "1st"
              - option "2nd"
              - option "3rd"
              - option "4th"
              - option "ok"
          - cell "No" [ref=f1e451]:
            - combobox "PF depth for Rookie Option Target" [ref=f1e452]:
              - option "No" [selected]
              - option "1st"
              - option "2nd"
              - option "3rd"
              - option "4th"
              - option "ok"
          - cell "No" [ref=f1e453]:
            - combobox "C depth for Rookie Option Target" [ref=f1e454]:
              - option "No" [selected]
              - option "1st"
              - option "2nd"
              - option "3rd"
              - option "4th"
              - option "ok"
          - cell [ref=f1e455]:
            - spinbutton "Minutes for Rookie Option Target" [ref=f1e456]: "0"
        - row [ref=f1e457]:
          - cell "SG" [ref=f1e458]
          - cell [ref=f1e459]:
            - link "Extension Card Target" [ref=f1e460] [cursor=pointer]:
              - /url: ./modules.php?name=Player&pa=showpage&pid=200000033
          - cell [ref=f1e461]:
            - checkbox "Active status for Extension Card Target" [ref=f1e462] [cursor=pointer]
          - cell "No" [ref=f1e463]:
            - combobox "PG depth for Extension Card Target" [ref=f1e464]:
              - option "No" [selected]
              - option "1st"
              - option "2nd"
              - option "3rd"
              - option "4th"
              - option "ok"
          - cell "No" [ref=f1e465]:
            - combobox "SG depth for Extension Card Target" [ref=f1e466]:
              - option "No" [selected]
              - option "1st"
              - option "2nd"
              - option "3rd"
              - option "4th"
              - option "ok"
          - cell "No" [ref=f1e467]:
            - combobox "SF depth for Extension Card Target" [ref=f1e468]:
              - option "No" [selected]
              - option "1st"
              - option "2nd"
              - option "3rd"
              - option "4th"
              - option "ok"
          - cell "No" [ref=f1e469]:
            - combobox "PF depth for Extension Card Target" [ref=f1e470]:
              - option "No" [selected]
              - option "1st"
              - option "2nd"
              - option "3rd"
              - option "4th"
              - option "ok"
          - cell "No" [ref=f1e471]:
            - combobox "C depth for Extension Card Target" [ref=f1e472]:
              - option "No" [selected]
              - option "1st"
              - option "2nd"
              - option "3rd"
              - option "4th"
              - option "ok"
          - cell [ref=f1e473]:
            - spinbutton "Minutes for Extension Card Target" [ref=f1e474]: "0"
      - rowgroup [ref=f1e475]:
        - row [ref=f1e476]:
          - cell [ref=f1e477]:
            - button "Reset" [ref=f1e478] [cursor=pointer]
            - button "Submit Depth Chart" [ref=f1e479] [cursor=pointer]
    - region "Player ratings" [ref=f1e481]:
      - table "Ratings" [ref=f1e482]:
        - caption [ref=f1e483]:
          - combobox "Stats display" [ref=f1e485] [cursor=pointer]:
            - option "Ratings" [selected]
            - option "Season Totals"
            - option "Season Averages"
            - option "Per 36 Minutes"
            - option "Sim Averages"
            - option "Playoffs Averages"
            - option "Contracts"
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
        - rowgroup [ref=f1e486]:
          - row [ref=f1e487]:
            - columnheader "Player" [ref=f1e488] [cursor=pointer]
            - columnheader "Pos" [ref=f1e489] [cursor=pointer]
            - columnheader "Age" [ref=f1e490] [cursor=pointer]
            - columnheader "2ga" [ref=f1e491] [cursor=pointer]
            - columnheader "2g%" [ref=f1e492] [cursor=pointer]
            - columnheader "fta" [ref=f1e493] [cursor=pointer]
            - columnheader "ft%" [ref=f1e494] [cursor=pointer]
            - columnheader "3ga" [ref=f1e495] [cursor=pointer]
            - columnheader "3g%" [ref=f1e496] [cursor=pointer]
            - columnheader "orb" [ref=f1e497] [cursor=pointer]
            - columnheader "drb" [ref=f1e498] [cursor=pointer]
            - columnheader "ast" [ref=f1e499] [cursor=pointer]
            - columnheader "stl" [ref=f1e500] [cursor=pointer]
            - columnheader "tvr" [ref=f1e501] [cursor=pointer]
            - columnheader "blk" [ref=f1e502] [cursor=pointer]
            - columnheader "foul" [ref=f1e503] [cursor=pointer]
            - columnheader "oo" [ref=f1e504] [cursor=pointer]
            - columnheader "do" [ref=f1e505] [cursor=pointer]
            - columnheader "po" [ref=f1e506] [cursor=pointer]
            - columnheader "to" [ref=f1e507] [cursor=pointer]
            - columnheader "od" [ref=f1e508] [cursor=pointer]
            - columnheader "dd" [ref=f1e509] [cursor=pointer]
            - columnheader "pd" [ref=f1e510] [cursor=pointer]
            - columnheader "td" [ref=f1e511] [cursor=pointer]
            - columnheader "Clu" [ref=f1e512] [cursor=pointer]
            - columnheader "Con" [ref=f1e513] [cursor=pointer]
            - columnheader "Days Injured" [ref=f1e514] [cursor=pointer]
        - rowgroup [ref=f1e515]:
          - row [ref=f1e516]:
            - cell [ref=f1e517]:
              - link "Konstantinos Papadopoulos" [ref=f1e518] [cursor=pointer]:
                - /url: ./modules.php?name=Player&pa=showpage&pid=200000030
            - cell "C" [ref=f1e520]
            - cell "27" [ref=f1e521]
            - cell "0" [ref=f1e522]
            - cell "0" [ref=f1e523]
            - cell "0" [ref=f1e524]
            - cell "0" [ref=f1e525]
            - cell "0" [ref=f1e526]
            - cell "0" [ref=f1e527]
            - cell "0" [ref=f1e528]
            - cell "0" [ref=f1e529]
            - cell "0" [ref=f1e530]
            - cell "0" [ref=f1e531]
            - cell "0" [ref=f1e532]
            - cell "0" [ref=f1e533]
            - cell "0" [ref=f1e534]
            - cell "70" [ref=f1e535]
            - cell "60" [ref=f1e536]
            - cell "68" [ref=f1e537]
            - cell "66" [ref=f1e538]
            - cell "65" [ref=f1e539]
            - cell "55" [ref=f1e540]
            - cell "64" [ref=f1e541]
            - cell "61" [ref=f1e542]
            - cell "0" [ref=f1e543]
            - cell "0" [ref=f1e544]
            - cell "0" [ref=f1e545]
          - row [ref=f1e546]:
            - cell [ref=f1e547]:
              - link "Metros Backup PF" [ref=f1e548] [cursor=pointer]:
                - /url: ./modules.php?name=Player&pa=showpage&pid=29
            - cell "PF" [ref=f1e550]
            - cell "27" [ref=f1e551]
            - cell "0" [ref=f1e552]
            - cell "0" [ref=f1e553]
            - cell "0" [ref=f1e554]
            - cell "0" [ref=f1e555]
            - cell "0" [ref=f1e556]
            - cell "0" [ref=f1e557]
            - cell "0" [ref=f1e558]
            - cell "0" [ref=f1e559]
            - cell "0" [ref=f1e560]
            - cell "0" [ref=f1e561]
            - cell "62" [ref=f1e562]
            - cell "0" [ref=f1e563]
            - cell "0" [ref=f1e564]
            - cell "72" [ref=f1e565]
            - cell "62" [ref=f1e566]
            - cell "69" [ref=f1e567]
            - cell "67" [ref=f1e568]
            - cell "67" [ref=f1e569]
            - cell "57" [ref=f1e570]
            - cell "65" [ref=f1e571]
            - cell "0" [ref=f1e572]
            - cell "0" [ref=f1e573]
            - cell "0" [ref=f1e574]
            - cell "0" [ref=f1e575]
          - row [ref=f1e576]:
            - cell [ref=f1e577]:
              - link "Metros Backup PG" [ref=f1e578] [cursor=pointer]:
                - /url: ./modules.php?name=Player&pa=showpage&pid=25
            - cell "PG" [ref=f1e580]
            - cell "24" [ref=f1e581]
            - cell "0" [ref=f1e582]
            - cell "0" [ref=f1e583]
            - cell "0" [ref=f1e584]
            - cell "0" [ref=f1e585]
            - cell "0" [ref=f1e586]
            - cell "0" [ref=f1e587]
            - cell "0" [ref=f1e588]
            - cell "0" [ref=f1e589]
            - cell "0" [ref=f1e590]
            - cell "0" [ref=f1e591]
            - cell "60" [ref=f1e592]
            - cell "0" [ref=f1e593]
            - cell "0" [ref=f1e594]
            - cell "70" [ref=f1e595]
            - cell "60" [ref=f1e596]
            - cell "67" [ref=f1e597]
            - cell "65" [ref=f1e598]
            - cell "65" [ref=f1e599]
            - cell "55" [ref=f1e600]
            - cell "63" [ref=f1e601]
            - cell "0" [ref=f1e602]
            - cell "0" [ref=f1e603]
            - cell "0" [ref=f1e604]
            - cell "0" [ref=f1e605]
          - row [ref=f1e606]:
            - cell [ref=f1e607]:
              - link "Metros Backup SF" [ref=f1e608] [cursor=pointer]:
                - /url: ./modules.php?name=Player&pa=showpage&pid=26
            - cell "SF" [ref=f1e610]
            - cell "25" [ref=f1e611]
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
            - cell "59" [ref=f1e622]
            - cell "0" [ref=f1e623]
            - cell "0" [ref=f1e624]
            - cell "69" [ref=f1e625]
            - cell "59" [ref=f1e626]
            - cell "66" [ref=f1e627]
            - cell "64" [ref=f1e628]
            - cell "64" [ref=f1e629]
            - cell "54" [ref=f1e630]
            - cell "62" [ref=f1e631]
            - cell "0" [ref=f1e632]
            - cell "0" [ref=f1e633]
            - cell "0" [ref=f1e634]
            - cell "0" [ref=f1e635]
          - row [ref=f1e636]:
            - cell [ref=f1e637]:
              - link "Metros Center" [ref=f1e638] [cursor=pointer]:
                - /url: ./modules.php?name=Player&pa=showpage&pid=22
            - cell "C" [ref=f1e640]
            - cell "29" [ref=f1e641]
            - cell "0" [ref=f1e642]
            - cell "0" [ref=f1e643]
            - cell "0" [ref=f1e644]
            - cell "0" [ref=f1e645]
            - cell "0" [ref=f1e646]
            - cell "0" [ref=f1e647]
            - cell "0" [ref=f1e648]
            - cell "0" [ref=f1e649]
            - cell "0" [ref=f1e650]
            - cell "0" [ref=f1e651]
            - cell "69" [ref=f1e652]
            - cell "0" [ref=f1e653]
            - cell "0" [ref=f1e654]
            - cell "78" [ref=f1e655]
            - cell "68" [ref=f1e656]
            - cell "76" [ref=f1e657]
            - cell "74" [ref=f1e658]
            - cell "72" [ref=f1e659]
            - cell "64" [ref=f1e660]
            - cell "72" [ref=f1e661]
            - cell "0" [ref=f1e662]
            - cell "0" [ref=f1e663]
            - cell "0" [ref=f1e664]
            - cell "0" [ref=f1e665]
          - row [ref=f1e666]:
            - cell [ref=f1e667]:
              - link "Metros PG" [ref=f1e668] [cursor=pointer]:
                - /url: ./modules.php?name=Player&pa=showpage&pid=20
            - cell "PG" [ref=f1e670]
            - cell "27" [ref=f1e671]
            - cell "0" [ref=f1e672]
            - cell "0" [ref=f1e673]
            - cell "0" [ref=f1e674]
            - cell "0" [ref=f1e675]
            - cell "0" [ref=f1e676]
            - cell "0" [ref=f1e677]
            - cell "0" [ref=f1e678]
            - cell "0" [ref=f1e679]
            - cell "0" [ref=f1e680]
            - cell "0" [ref=f1e681]
            - cell "65" [ref=f1e682]
            - cell "0" [ref=f1e683]
            - cell "0" [ref=f1e684]
            - cell "76" [ref=f1e685]
            - cell "66" [ref=f1e686]
            - cell "72" [ref=f1e687]
            - cell "70" [ref=f1e688]
            - cell "70" [ref=f1e689]
            - cell "60" [ref=f1e690]
            - cell "68" [ref=f1e691]
            - cell "0" [ref=f1e692]
            - cell "0" [ref=f1e693]
            - cell "0" [ref=f1e694]
            - cell "0" [ref=f1e695]
          - row [ref=f1e696]:
            - cell [ref=f1e697]:
              - link "Metros SF" [ref=f1e698] [cursor=pointer]:
                - /url: ./modules.php?name=Player&pa=showpage&pid=21
            - cell "SF" [ref=f1e700]
            - cell "26" [ref=f1e701]
            - cell "0" [ref=f1e702]
            - cell "0" [ref=f1e703]
            - cell "0" [ref=f1e704]
            - cell "0" [ref=f1e705]
            - cell "0" [ref=f1e706]
            - cell "0" [ref=f1e707]
            - cell "0" [ref=f1e708]
            - cell "0" [ref=f1e709]
            - cell "0" [ref=f1e710]
            - cell "0" [ref=f1e711]
            - cell "63" [ref=f1e712]
            - cell "0" [ref=f1e713]
            - cell "0" [ref=f1e714]
            - cell "74" [ref=f1e715]
            - cell "64" [ref=f1e716]
            - cell "70" [ref=f1e717]
            - cell "68" [ref=f1e718]
            - cell "68" [ref=f1e719]
            - cell "58" [ref=f1e720]
            - cell "66" [ref=f1e721]
            - cell "0" [ref=f1e722]
            - cell "0" [ref=f1e723]
            - cell "0" [ref=f1e724]
            - cell "0" [ref=f1e725]
          - row [ref=f1e726]:
            - cell [ref=f1e727]:
              - link "Metros Utility" [ref=f1e728] [cursor=pointer]:
                - /url: ./modules.php?name=Player&pa=showpage&pid=27
            - cell "PF" [ref=f1e730]
            - cell "26" [ref=f1e731]
            - cell "0" [ref=f1e732]
            - cell "0" [ref=f1e733]
            - cell "0" [ref=f1e734]
            - cell "0" [ref=f1e735]
            - cell "0" [ref=f1e736]
            - cell "0" [ref=f1e737]
            - cell "0" [ref=f1e738]
            - cell "0" [ref=f1e739]
            - cell "0" [ref=f1e740]
            - cell "0" [ref=f1e741]
            - cell "61" [ref=f1e742]
            - cell "0" [ref=f1e743]
            - cell "0" [ref=f1e744]
            - cell "71" [ref=f1e745]
            - cell "61" [ref=f1e746]
            - cell "68" [ref=f1e747]
            - cell "66" [ref=f1e748]
            - cell "66" [ref=f1e749]
            - cell "56" [ref=f1e750]
            - cell "64" [ref=f1e751]
            - cell "0" [ref=f1e752]
            - cell "0" [ref=f1e753]
            - cell "0" [ref=f1e754]
            - cell "0" [ref=f1e755]
          - row [ref=f1e756]:
            - cell [ref=f1e757]:
              - link "Rookie Option Target" [ref=f1e758] [cursor=pointer]:
                - /url: ./modules.php?name=Player&pa=showpage&pid=200000032
            - cell "PG" [ref=f1e760]
            - cell "23" [ref=f1e761]
            - cell "0" [ref=f1e762]
            - cell "0" [ref=f1e763]
            - cell "0" [ref=f1e764]
            - cell "0" [ref=f1e765]
            - cell "0" [ref=f1e766]
            - cell "0" [ref=f1e767]
            - cell "0" [ref=f1e768]
            - cell "0" [ref=f1e769]
            - cell "0" [ref=f1e770]
            - cell "0" [ref=f1e771]
            - cell "64" [ref=f1e772]
            - cell "0" [ref=f1e773]
            - cell "0" [ref=f1e774]
            - cell "74" [ref=f1e775]
            - cell "64" [ref=f1e776]
            - cell "71" [ref=f1e777]
            - cell "69" [ref=f1e778]
            - cell "69" [ref=f1e779]
            - cell "59" [ref=f1e780]
            - cell "67" [ref=f1e781]
            - cell "0" [ref=f1e782]
            - cell "0" [ref=f1e783]
            - cell "0" [ref=f1e784]
            - cell "0" [ref=f1e785]
          - row [ref=f1e786]:
            - cell [ref=f1e787]:
              - link "Test Player" [ref=f1e788] [cursor=pointer]:
                - /url: ./modules.php?name=Player&pa=showpage&pid=1
            - cell "SG" [ref=f1e790]
            - cell "28" [ref=f1e791]
            - cell "0" [ref=f1e792]
            - cell "0" [ref=f1e793]
            - cell "0" [ref=f1e794]
            - cell "0" [ref=f1e795]
            - cell "0" [ref=f1e796]
            - cell "0" [ref=f1e797]
            - cell "0" [ref=f1e798]
            - cell "0" [ref=f1e799]
            - cell "0" [ref=f1e800]
            - cell "0" [ref=f1e801]
            - cell "65" [ref=f1e802]
            - cell "0" [ref=f1e803]
            - cell "0" [ref=f1e804]
            - cell "75" [ref=f1e805]
            - cell "65" [ref=f1e806]
            - cell "72" [ref=f1e807]
            - cell "70" [ref=f1e808]
            - cell "70" [ref=f1e809]
            - cell "60" [ref=f1e810]
            - cell "68" [ref=f1e811]
            - cell "0" [ref=f1e812]
            - cell "0" [ref=f1e813]
            - cell "0" [ref=f1e814]
            - cell "0" [ref=f1e815]
          - row [ref=f1e816]:
            - cell [ref=f1e817]:
              - link "Test Player Two" [ref=f1e818] [cursor=pointer]:
                - /url: ./modules.php?name=Player&pa=showpage&pid=2
            - cell "PF" [ref=f1e820]
            - cell "26" [ref=f1e821]
            - cell "0" [ref=f1e822]
            - cell "0" [ref=f1e823]
            - cell "0" [ref=f1e824]
            - cell "0" [ref=f1e825]
            - cell "0" [ref=f1e826]
            - cell "0" [ref=f1e827]
            - cell "0" [ref=f1e828]
            - cell "0" [ref=f1e829]
            - cell "0" [ref=f1e830]
            - cell "0" [ref=f1e831]
            - cell "63" [ref=f1e832]
            - cell "0" [ref=f1e833]
            - cell "0" [ref=f1e834]
            - cell "72" [ref=f1e835]
            - cell "63" [ref=f1e836]
            - cell "70" [ref=f1e837]
            - cell "68" [ref=f1e838]
            - cell "68" [ref=f1e839]
            - cell "58" [ref=f1e840]
            - cell "66" [ref=f1e841]
            - cell "0" [ref=f1e842]
            - cell "0" [ref=f1e843]
            - cell "0" [ref=f1e844]
            - cell "0" [ref=f1e845]
          - row [ref=f1e846]:
            - cell [ref=f1e847]:
              - link "Waive Target" [ref=f1e848] [cursor=pointer]:
                - /url: ./modules.php?name=Player&pa=showpage&pid=200000031
            - cell "SF" [ref=f1e850]
            - cell "27" [ref=f1e851]
            - cell "0" [ref=f1e852]
            - cell "0" [ref=f1e853]
            - cell "0" [ref=f1e854]
            - cell "0" [ref=f1e855]
            - cell "0" [ref=f1e856]
            - cell "0" [ref=f1e857]
            - cell "0" [ref=f1e858]
            - cell "0" [ref=f1e859]
            - cell "0" [ref=f1e860]
            - cell "0" [ref=f1e861]
            - cell "63" [ref=f1e862]
            - cell "0" [ref=f1e863]
            - cell "0" [ref=f1e864]
            - cell "72" [ref=f1e865]
            - cell "63" [ref=f1e866]
            - cell "70" [ref=f1e867]
            - cell "68" [ref=f1e868]
            - cell "68" [ref=f1e869]
            - cell "58" [ref=f1e870]
            - cell "66" [ref=f1e871]
            - cell "0" [ref=f1e872]
            - cell "0" [ref=f1e873]
            - cell "0" [ref=f1e874]
            - cell "0" [ref=f1e875]
    - generic [ref=f1e876]:
      - heading "Next Sim" [level=2] [ref=f1e877]
      - generic [ref=f1e878]:
        - generic [ref=f1e879]:
          - generic [ref=f1e880]: 2026-03-08
          - generic [ref=f1e881]: Day 1 @
          - link "Stars" [ref=f1e882] [cursor=pointer]:
            - /url: modules.php?name=Team&op=team&teamid=2
          - generic [ref=f1e883]:
            - text: 20-20
            - generic [ref=f1e884]: Strong
        - generic [ref=f1e885]:
          - generic [ref=f1e886]: 2026-03-10
          - generic [ref=f1e887]: Day 3 vs
          - link "Cougars" [ref=f1e888] [cursor=pointer]:
            - /url: modules.php?name=Team&op=team&teamid=3
          - generic [ref=f1e889]:
            - text: 20-20
            - generic [ref=f1e890]: Average
        - generic [ref=f1e891]:
          - generic [ref=f1e892]: 2026-03-12
          - generic [ref=f1e893]: Day 5 @
          - link "Phoenixes" [ref=f1e894] [cursor=pointer]:
            - /url: modules.php?name=Team&op=team&teamid=14
          - generic [ref=f1e895]:
            - text: 20-20
            - generic [ref=f1e896]: Bottom
      - table "Point Guards" [ref=f1e899]:
        - caption [ref=f1e900]:
          - generic [ref=f1e901]:
            - link "Point Guards" [ref=f1e902] [cursor=pointer]:
              - /url: modules.php?name=NextSim&display=PG
            - link "Shooting Guards" [ref=f1e903] [cursor=pointer]:
              - /url: modules.php?name=NextSim&display=SG
            - link "Small Forwards" [ref=f1e904] [cursor=pointer]:
              - /url: modules.php?name=NextSim&display=SF
            - link "Power Forwards" [ref=f1e905] [cursor=pointer]:
              - /url: modules.php?name=NextSim&display=PF
            - link "Centers" [ref=f1e906] [cursor=pointer]:
              - /url: modules.php?name=NextSim&display=C
        - rowgroup [ref=f1e914]:
          - row [ref=f1e915]:
            - columnheader "Game" [ref=f1e916]
            - columnheader "Player" [ref=f1e917]
            - columnheader "Pos" [ref=f1e918]
            - columnheader "Age" [ref=f1e919]
            - columnheader "Separator" [ref=f1e920]
            - columnheader "2ga" [ref=f1e922]
            - columnheader "2g%" [ref=f1e923]
            - columnheader "Separator" [ref=f1e924]
            - columnheader "fta" [ref=f1e926]
            - columnheader "ft%" [ref=f1e927]
            - columnheader "Separator" [ref=f1e928]
            - columnheader "3ga" [ref=f1e930]
            - columnheader "3g%" [ref=f1e931]
            - columnheader "Separator" [ref=f1e932]
            - columnheader "orb" [ref=f1e934]
            - columnheader "drb" [ref=f1e935]
            - columnheader "ast" [ref=f1e936]
            - columnheader "stl" [ref=f1e937]
            - columnheader "tvr" [ref=f1e938]
            - columnheader "blk" [ref=f1e939]
            - columnheader "foul" [ref=f1e940]
            - columnheader "Separator" [ref=f1e941]
            - columnheader "oo" [ref=f1e943]
            - columnheader "do" [ref=f1e944]
            - columnheader "po" [ref=f1e945]
            - columnheader "to" [ref=f1e946]
            - columnheader "Separator" [ref=f1e947]
            - columnheader "od" [ref=f1e949]
            - columnheader "dd" [ref=f1e950]
            - columnheader "pd" [ref=f1e951]
            - columnheader "td" [ref=f1e952]
            - columnheader "Separator" [ref=f1e953]
            - columnheader "Clu" [ref=f1e955]
            - columnheader "Con" [ref=f1e956]
            - columnheader "Separator" [ref=f1e957]
            - columnheader "Days Injured" [ref=f1e959]
        - rowgroup [ref=f1e960]:
          - row [ref=f1e961]:
            - cell [ref=f1e962]:
              - link "Metros" [ref=f1e964] [cursor=pointer]:
                - /url: modules.php?name=Team&op=team&teamid=1
            - cell [ref=f1e965]:
              - link "Metros PG" [ref=f1e966] [cursor=pointer]:
                - /url: ./modules.php?name=Player&pa=showpage&pid=20
            - cell "PG" [ref=f1e968]
            - cell "27" [ref=f1e969]
            - cell [ref=f1e970]
            - cell "0" [ref=f1e971]
            - cell "0" [ref=f1e972]
            - cell [ref=f1e973]
            - cell "0" [ref=f1e974]
            - cell "0" [ref=f1e975]
            - cell [ref=f1e976]
            - cell "0" [ref=f1e977]
            - cell "0" [ref=f1e978]
            - cell [ref=f1e979]
            - cell "0" [ref=f1e980]
            - cell "0" [ref=f1e981]
            - cell "0" [ref=f1e982]
            - cell "0" [ref=f1e983]
            - cell "65" [ref=f1e984]
            - cell "0" [ref=f1e985]
            - cell "0" [ref=f1e986]
            - cell [ref=f1e987]
            - cell "76" [ref=f1e988]
            - cell "66" [ref=f1e989]
            - cell "72" [ref=f1e990]
            - cell "70" [ref=f1e991]
            - cell [ref=f1e992]
            - cell "70" [ref=f1e993]
            - cell "60" [ref=f1e994]
            - cell "68" [ref=f1e995]
            - cell "0" [ref=f1e996]
            - cell [ref=f1e997]
            - cell "0" [ref=f1e998]
            - cell "0" [ref=f1e999]
            - cell [ref=f1e1000]
            - cell "0" [ref=f1e1001]
          - row [ref=f1e1002]:
            - cell [ref=f1e1003]:
              - generic [ref=f1e1004]:
                - text: "@"
                - link "Stars" [ref=f1e1005] [cursor=pointer]:
                  - /url: modules.php?name=Team&op=team&teamid=2
            - cell [ref=f1e1006]:
              - link "Stars Guard" [ref=f1e1007] [cursor=pointer]:
                - /url: ./modules.php?name=Player&pa=showpage&pid=4
            - cell "PG" [ref=f1e1009]
            - cell "25" [ref=f1e1010]
            - cell [ref=f1e1011]
            - cell "0" [ref=f1e1012]
            - cell "0" [ref=f1e1013]
            - cell [ref=f1e1014]
            - cell "0" [ref=f1e1015]
            - cell "0" [ref=f1e1016]
            - cell [ref=f1e1017]
            - cell "0" [ref=f1e1018]
            - cell "0" [ref=f1e1019]
            - cell [ref=f1e1020]
            - cell "0" [ref=f1e1021]
            - cell "0" [ref=f1e1022]
            - cell "0" [ref=f1e1023]
            - cell "0" [ref=f1e1024]
            - cell "67" [ref=f1e1025]
            - cell "0" [ref=f1e1026]
            - cell "0" [ref=f1e1027]
            - cell [ref=f1e1028]
            - cell "78" [ref=f1e1029]
            - cell "66" [ref=f1e1030]
            - cell "74" [ref=f1e1031]
            - cell "72" [ref=f1e1032]
            - cell [ref=f1e1033]
            - cell "72" [ref=f1e1034]
            - cell "62" [ref=f1e1035]
            - cell "70" [ref=f1e1036]
            - cell "0" [ref=f1e1037]
            - cell [ref=f1e1038]
            - cell "0" [ref=f1e1039]
            - cell "0" [ref=f1e1040]
            - cell [ref=f1e1041]
            - cell "0" [ref=f1e1042]
          - row [ref=f1e1043]:
            - cell [ref=f1e1044]:
              - generic [ref=f1e1045]:
                - text: vs
                - link "Cougars" [ref=f1e1046] [cursor=pointer]:
                  - /url: modules.php?name=Team&op=team&teamid=3
            - cell [ref=f1e1047]:
              - link "Cougars Guard" [ref=f1e1048] [cursor=pointer]:
                - /url: ./modules.php?name=Player&pa=showpage&pid=23
            - cell "PG" [ref=f1e1050]
            - cell "26" [ref=f1e1051]
            - cell [ref=f1e1052]
            - cell "0" [ref=f1e1053]
            - cell "0" [ref=f1e1054]
            - cell [ref=f1e1055]
            - cell "0" [ref=f1e1056]
            - cell "0" [ref=f1e1057]
            - cell [ref=f1e1058]
            - cell "0" [ref=f1e1059]
            - cell "0" [ref=f1e1060]
            - cell [ref=f1e1061]
            - cell "0" [ref=f1e1062]
            - cell "0" [ref=f1e1063]
            - cell "0" [ref=f1e1064]
            - cell "0" [ref=f1e1065]
            - cell "64" [ref=f1e1066]
            - cell "0" [ref=f1e1067]
            - cell "0" [ref=f1e1068]
            - cell [ref=f1e1069]
            - cell "74" [ref=f1e1070]
            - cell "64" [ref=f1e1071]
            - cell "71" [ref=f1e1072]
            - cell "69" [ref=f1e1073]
            - cell [ref=f1e1074]
            - cell "69" [ref=f1e1075]
            - cell "59" [ref=f1e1076]
            - cell "67" [ref=f1e1077]
            - cell "0" [ref=f1e1078]
            - cell [ref=f1e1079]
            - cell "0" [ref=f1e1080]
            - cell "0" [ref=f1e1081]
            - cell [ref=f1e1082]
            - cell "0" [ref=f1e1083]
          - row [ref=f1e1084]:
            - cell [ref=f1e1085]:
              - generic [ref=f1e1086]:
                - text: "@"
                - link "Phoenixes" [ref=f1e1087] [cursor=pointer]:
                  - /url: modules.php?name=Team&op=team&teamid=14
            - cell [ref=f1e1088]:
              - link "Phoenixes Guard" [ref=f1e1089] [cursor=pointer]:
                - /url: ./modules.php?name=Player&pa=showpage&pid=6
            - cell "PG" [ref=f1e1091]
            - cell "26" [ref=f1e1092]
            - cell [ref=f1e1093]
            - cell "0" [ref=f1e1094]
            - cell "0" [ref=f1e1095]
            - cell [ref=f1e1096]
            - cell "0" [ref=f1e1097]
            - cell "0" [ref=f1e1098]
            - cell [ref=f1e1099]
            - cell "0" [ref=f1e1100]
            - cell "0" [ref=f1e1101]
            - cell [ref=f1e1102]
            - cell "0" [ref=f1e1103]
            - cell "0" [ref=f1e1104]
            - cell "0" [ref=f1e1105]
            - cell "0" [ref=f1e1106]
            - cell "66" [ref=f1e1107]
            - cell "0" [ref=f1e1108]
            - cell "0" [ref=f1e1109]
            - cell [ref=f1e1110]
            - cell "76" [ref=f1e1111]
            - cell "65" [ref=f1e1112]
            - cell "73" [ref=f1e1113]
            - cell "71" [ref=f1e1114]
            - cell [ref=f1e1115]
            - cell "71" [ref=f1e1116]
            - cell "61" [ref=f1e1117]
            - cell "69" [ref=f1e1118]
            - cell "0" [ref=f1e1119]
            - cell [ref=f1e1120]
            - cell "0" [ref=f1e1121]
            - cell "0" [ref=f1e1122]
            - cell [ref=f1e1123]
            - cell "0" [ref=f1e1124]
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