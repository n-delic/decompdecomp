# Dev boot: start the port straight into gameplay

A dev boot starts the PC port in a chosen state (gameplay, say) without the menus, so a test, a screenshot or a
lockstep comparison gets there in seconds, the same way every run. A community port did it by making the boot loop's
menu-overlay entry jump to the function that builds the gameplay state, after writing the settings the menus would
have written (the level, the player count, a difficulty). You find the same three things for this game and record
them as a recipe: data, never a change to the game's C or its build setup.

What to find, in this order
1. The state word. A word of RAM that says what the game is doing: one value in the menus, another in a level.
   `watch_in_emulator(kind="write", target=<candidate>)` with a controller script that plays through the menus
   ("vi:START,vi:A,..." two VIs a frame for a 30 fps game) lists the code that writes it and the retrace of each
   write. A word that is written once when a level starts and holds is the one. `search_code` and `get_function` on
   the writers show which function does it.
2. The entry. The function the menus' last step calls to start the level (get_callers walks up from the writer of
   the state word). The boot loop reaches it through a function pointer or a thread's entry when the game picks its
   next overlay by a table: that is the call a recipe can redirect. `redirect: {from, to}` makes every call through
   a pointer to `from` (the menu overlay's entry) go to `to` (the function that builds gameplay). A direct call in the
   game's own C can't be redirected: then write the settings and let the game's own flow reach the state.
3. The settings. What the menus wrote before they started the level: watch the words the entry function reads
   (kind="call" on it shows its arguments and what they point at). Each becomes a `writes` entry:
   `{address, size (1, 2 or 4), value, at}`, `at` the retrace the port writes it (after the game has cleared its own
   variables; a write too early is overwritten, which a refusal shows as the word being wrong).

The recipe
    {"state": "gameplay",
     "redirect": {"from": "0x80123450", "to": "0x80145670"},
     "writes": [{"address": "0x800F1230", "size": 4, "value": "0x00000003", "at": 120}],
     "inputs": "",
     "reach": {"vi": 600, "checks": [{"address": "0x800F1234", "size": 4, "equals": "0x00000002"}]},
     "note": "level 3, one player"}
Addresses are KSEG0 (0x80000000 and up) in hex. `inputs` is a controller script for a state that needs a press
(press START on a screen the recipe can't skip); leave it empty when the recipe alone does it. `reach.checks` are the
evidence: the words of RAM that hold gameplay's values in the real game (read them with watch_in_emulator at a
retrace inside a level). Give at least the state word, and a second word that only a running level has (a timer
that counts, a player's position: use `mask` to compare part of a word).

How it is judged
`record_dev_boot(recipe)` builds the port, runs it headless with the recipe and writes the game's RAM at
`reach.vi` and 120 retraces later; every check must hold at both. Then it runs the port without the recipe: if the
checks hold there too, the recipe proves nothing (the checks are a word the menus have too) and is refused. It
takes a minute or two: a call that outlasts its wait answers "still judging"; call it again with the same recipe.
A refusal names the word that was wrong and its value. Only an accepted recipe becomes the project's dev boot
(`get_dev_boot` lists it and your last tries). Pick `reach.vi` after the level has started and held (a few seconds
past the last write), not at the first retrace the state flickers through.

Don't
- Edit the game's C, the header or anything in the build: this task has no edit tools on purpose.
- Pick a check the title screen shares (a zero word, a counter that is always running).
- Record a recipe you haven't a reason for: the evidence goes in `note` (which writer, which retrace, what the
  entry's arguments were), so the next person can tell why it works.
