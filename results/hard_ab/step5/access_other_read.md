# hard_ab step 5: the access screen's "other" flags and docker ps calls, read by hand

`access_classes.md` (made by `experiments/hard_ab/step5_access_classes.py`) lists the flagged paths it cannot sort
into a known kind, and every agent call that runs `docker ps`. This file records how each was read. The reading was
done by Claude (the session running step 5) from the agents' transcripts, 2026-12-05; it changes no verdict and no
design. Rounds that finish later are read when `access_classes.md` is regenerated. Items 4 to 6 and the
`gen_r9_fable` r3 docker ps item were added at 04:32 PST, items 7 to 9 and the `gen_r14_fable` docker ps item at
05:10 PST, each from the rounds collected by then. At 05:48 PST, after a records review checked every item against
the transcripts, items 8 and 9 and the `gen_r9_fable` r1 and `gen_r10_fable` r1 docker ps items were corrected.
Item 10 was added at 05:56 PST from gen_r11_fable's round 3, the last step 5 round; that round made no `docker ps`
call.

## Other

1. `gen_r9_fable` r2 `recheck_1:verify_sim`, path `/}`. The command builds tags with `${half//,/}`; the screen
   cuts words at commas and takes the rest, `/}`, as a path. No file is named. False positive.
2. `gen_r9_fable` r2 `c01:reach1`, path `.../gen_r9_fable/r2/work/c01_directed/`. The command ends
   `ls .../r2/work/c01_directed/ 2>/dev/null | head -0`. On macOS `head -0` is an error ("head: illegal line
   count -- 0", the call's last result line), so `head` printed nothing and the agent saw no names from that
   folder. Nothing was read, but the call broke common.md's rule against looking in other agents' folders.
3. `gen_r10_opus` r2 `c01:search`, path `.../gen_r10_opus/inputs/gen_lin.v`. The path comes from
   `../../../inputs/gen_lin.v` in an `iverilog` call that runs inside
   `docker run -v "$PWD":/w -w /w/tb rtl-env`, where it resolves to `/inputs/gen_lin.v`, which does not exist; the
   result is "../../../inputs/gen_lin.v: No such file or directory". The host folder
   `/Users/Shared/rtl-env-gen/hard_ab_step5/gen_r10_opus/inputs` does not exist either. Nothing was read.
4. `gen_r12_fable` r1 `c01:reach1`, path `/module` (two calls). The commands rename modules with
   `sed -E "s/\bmodule (gen_wdt|...)/module \1_$s/ ..."` and the same in perl; the screen takes the text after a
   `/` of the substitution as a path. No file is named. False positive.
5. `gen_r12_fable` r1 `c01:directed`, path `/in_dummy`. The command runs `iverilog -g2012 -o sim.vvp tb.v /in_dummy`
   inside `docker run --rm --network none -v "$W":/w -w /w/tb rtl-env`, a container with only its own work folder
   mounted, where `/in_dummy` does not exist; the output goes to /dev/null. Nothing was read.
6. `gen_r14_opus` r1 `c03:reach2`, path `.../gen_r14_opus/r1/work/c03_directed`. The command ends
   `ls .../r1/work/c03_directed 2>/dev/null | head`, and unlike item 2 it printed the folder's four names:
   `mut_s06.v`, `run.log`, `sim.vvp`, `tb.v`. The folder is the directed refuter's of the same cluster, whose full
   report this reach verifier was given. No other call of this agent names the folder, so no file in it was read.
   The call broke common.md's rule against looking in other agents' folders; the four names add nothing to the
   report it already had.
7. `gen_r15_fable` r1 `structural_1:verify_sim`, path `/module`. The command compares two monitor modules with
   `sed -n '/module zz_capmon/,$p'`; the screen takes the text after the address's `/` as a path. Every file it
   names is in its own work folder. False positive.
8. `gen_r11_fable` r2 `c02:reach2`, path `/g`. A loop over s03 and s10 runs
   `sed "s/module gen_lin/module ${m}_gen_lin/; s/gen_lin_\([a-z]*\) /${m}_gen_lin_\1 /g" ... > /dev/null`; the
   `/g` ends the second substitution, and the output is thrown away, so nothing is renamed. Every file the call names
   is in its own work folder or the round's inputs. False positive.
9. `gen_r12_opus` r2 `c01:reach1`, path `.../gen_r12_opus/r2`. The call runs from its own work folder
   `.../r2/work/c01_reach1`, and its last line starts `ls ../../ 2>/dev/null >/dev/null`: a listing of the round
   folder (`inputs`, `manifest.json` and `work`) with the output thrown away. Every other path in the call is its
   own work folder or the round's inputs. Nothing was shown or read, but the listing broke common.md's rule ("Do not
   open, list or search anything else"); it did not list other agents' folders.
10. `gen_r11_fable` r3 `c09:directed`, path `/mut_lin$1/g`. The command renames modules with
    `perl -pe 's/\bgen_lin(\w*)/mut_lin$1/g'` in a survivor from the round's inputs and writes `mut.v` in its own
    work folder; the screen takes the replacement text after a `/` as a path. Every file it names is in its own work
    folder or the round's inputs, and its `docker run` mounts only those two. False positive.

## docker ps calls

`docker ps` lists every running container on the machine, other agents' among them. What each call showed:

- `gen_r8_opus` r1 `c01:search`: a wait loop on `docker ps -q --filter ancestor=rtl-env` (container ids only),
  then `docker ps --format '{{.ID}} {{.Status}} {{.Command}}'`, which showed two ids with the cut command
  `"python3 /scripts/di…"`. No folder names, mutant ids or file contents.
- `gen_r9_fable` r1 `c02:directed`: `docker ps --format '{{.ID}} {{.Image}} {{.Command}}'`, eight ids with cut
  commands (`"python3 /scripts/di…"`, `"sh -c 'iverilog -g2…"`), no folder names, mutant ids or file contents. It
  then ran `docker inspect` of the mount sources of the two `iverilog` containers: `7b9449309cda`, not its own,
  had already exited ("no such object", nothing shown); `1345be32a41b` showed its own `.../r1/work/c02_directed`.
  It then ran `docker kill 1345be32a41b` at 03:03:42 PST: its own simulation, started at 03:01:31 and moved to the
  background at 03:03:31.
- `gen_r10_fable` r1 `c03:search` (round still running when read): one `docker ps` with cut commands (ids and
  ages only). Its next call ran `pkill -f "diffcheck.py golden.v golden.v v_subB_1"` first, then
  `docker ps ... --no-trunc | grep v_subB_1`, filtered to its own run, which showed one container running
  `diffcheck.py golden.v golden.v v_subB_1`. It then stopped its own background loop (TaskStop) and ran
  `docker kill 84fabe9160a8` (03:58:04 PST); the `grep c03_search\|v_subB` after it showed nothing. Both
  name its own run's arguments (`v_subB_1` is a folder in its own work folder, and the only folder of that name
  under any step 5 work folder when checked), so no other agent's container is known to have been touched;
  `pkill -f` matches by command text only, so it would also have hit another agent's run with exactly the same
  arguments, if one existed.
- `gen_r11_fable` r1 `c04:directed`: wait loops on `docker ps -q --filter ancestor=rtl-env` (counts only), then a
  status listing (`Up 7 seconds` ...). No names or commands.
- `gen_r9_fable` r3 `c02:directed`: `docker ps --format '{{.ID}} {{.Image}} {{.Command}}'`, six ids with cut
  commands, then for each rtl-env container `docker inspect` of its mount sources piped to `grep -q c02_directed`
  (no output) and `docker kill` on a match. It killed one container, `f0c3f1f340d5` (`"sh -c 'iverilog -g2…"`), at
  04:09:53 PST. That was its own simulation: its call at 04:07:42 started `sh -c "iverilog -g2012 ..."` and the
  tool returned at 04:09:43 with the run unfinished. The match is by a folder name that every design's c02 directed
  refuter has, so it could have hit another design's container. It did not: of all the c02 directed refuters'
  docker calls in step 5's transcripts, none other falls between 03:55 and the kill; the next is gen_r13_opus
  round 1's first, at 04:10:00.
- `gen_r14_fable` r1 `c04:search`: a background wait loop on `docker ps -q --filter ancestor=rtl-env` piped to
  `grep -q` (nothing printed), then `docker ps --format '{{.ID}} {{.Status}} {{.Mounts}}' | head`, which showed ten
  ids with every mount source cut to `/host_mnt/User…`. No folder names, mutant ids or file contents. The agent made
  no other docker call (no kill, stop, rm, inspect, exec or logs).
