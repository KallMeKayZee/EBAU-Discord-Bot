
### Fixed

- **The Auto Farm no longer gets stuck just short of a level-up.** A kill count right at the edge (about 65,000 on the author's account) gives 98, 99 or 100 XP from match to match, and with learning off nothing ever changed it, so after a few good matches every match ended at 97 to 99 XP. Now a match that misses raises the next count by as much as the missing XP suggests plus 6% (at least 8%, at most 60%), with learning on or off (**Raise kills after a miss**). A level-up keeps the count, and trying fewer kills only starts after 3 level-ups in a row and never comes within 8% of a count that missed. If more kills stop bringing more XP, the count is kept and a notification says so. See "How many kills" in [`docs/AUTO-FARM.md`](docs/AUTO-FARM.md).
- **The Online button could stay dead** on some starts (the game logged "Failed to highlight PlayOnlineButton"): the earlier fix for it stopped checking after the first time the button was on, and the game could switch it off again later. It now keeps checking while the Play screen is open and turns the button and the menu's other startup buttons back on.

### Added

- **The Auto Farm can run all night without you.**
  - **Never stop on errors** (on): failures are retried for as long as it takes, waiting 5 s, 15 s, 30 s, 1, 2 and then 5 minutes between tries, instead of stopping after 6 in a row.
  - **Resume after a game restart** (on): if the game closes or crashes while the farm runs, the farm starts again by itself on the next main menu, after a 10 second countdown that STOP cancels.
  - **`EBAU FARM WATCHDOG.bat`** in the `EBAU Switch` folder (or `ebau.cmd watch`): restarts Among Us if it closes, crashes, or hangs for 3 minutes while the farm runs, at most 5 times an hour. It does nothing after STOP.
  - A match that goes wrong, or a lobby where you are not alone or not the host, now gets a new lobby instead of stopping the farm. A connection that hangs (no kill packet for 20 seconds) gives up on that match.
  - New settings on the Settings tab (**RELIABILITY**): Raise kills after a miss, Never stop on errors, Resume after a game restart, **Hold each match** (32 to 300 s) and **Most kills** (the highest count a raise may reach, 300,000).
  - A lobby that is not glitched (a level-up there needs thousands of XP) no longer changes the kill count. After 3 in a row, a notification asks whether the platform spoof is on.
- **Match records that survive restarts**, in `Better_Data\AutoFarm`: `matches.csv` (one line per match: kills, seconds, XP granted and needed, level-up, the next count and why) and `farm-log.txt` (every step with a timestamp). `BepInEx/LogOutput.log` starts over on every launch, which is how the record of the 97 to 99 XP matches was lost.
- **`MOUSE LAG TEST.bat`** in the `EBAU Switch` folder (or `ebau.cmd mousetest`): shows your mouse's reports per second, whether Windows stalls while it moves fast, and which running programs commonly hook the mouse.
- **Hitch log** for finding stutters (off by default): `HitchLog`, `HitchMs` and `HitchDeep` in the new `Diagnostics` section of the config write every slow frame to `Better_Data\Diagnostics\hitches.log`, with the button under the mouse, how long the scripts took against drawing and input, and the slowest methods.

### Investigated: stutter when circling the mouse over the Online buttons

Not caused by EBAU or Among Us, and nothing in the mod can fix it. Measured on the author's PC: with the mouse sending 1,000 reports a second, fast movement made the game skip frames for up to 480 ms, over the buttons or over empty space alike. In those frames, the game's and EBAU's code ran for under 1 ms together; the time was spent in Windows handing over the mouse reports. A plain test window with nothing to do with Among Us stalled the same way. At 125 and 250 reports a second everything was smooth. A program that hooks the mouse (an overlay, a clip recorder or a macro tool) is too slow for a fast mouse. Lowering the mouse's polling rate to 250 or 500 Hz, or closing that program, fixes it. `MOUSE LAG TEST.bat` checks your PC. Details are in [`docs/AUTO-FARM.md`](docs/AUTO-FARM.md).

### Changed

- The game shows `EvenBAU` version `1.17.0`.
- After a level-up the farm keeps its kill target instead of the kills actually sent (the last packet overshoots by up to about 40), so the count no longer creeps up over a long run.
- Match numbers in the records start again at 1 after the game restarts; the date and time tell the runs apart.

### Tested and not tested

- **Tested in the game on the author's PC (Steam, PlayStation spoof, custom server):** 64,950 kills gave 100 XP (level-up), then 98 XP with the same count (no level-up, exactly the reported bug); the farm raised the next match to 71,000, which gave 103 XP (level-up). Among Us was killed in the middle of a match: the watchdog started it again 20 seconds later and the farm resumed by itself in a new lobby, without a click. `matches.csv` and `farm-log.txt` recorded every match across the restarts. The Online button opened on every start. The final 1.17.0 build loaded with no errors and resumed the farm.
- **The mouse stutter** was measured with the hitch log and with synthetic mouse input at 125, 250, 500 and 1,000 reports a second, in the game and in a plain window. `MOUSE LAG TEST.bat` was run with synthetic 250 and 1,000 Hz input, not with a real mouse.
- **Not tested:** a whole night; the watchdog's hang detection (3 minutes without responding) and its limit of 5 starts an hour; retries while the server is down; a lobby that is not glitched; the "more kills, no more XP" guard; trying fewer kills after 3 level-ups; the RELIABILITY settings were changed in the config, not clicked in the menu.

