# Buddy | Next stages after the wildlife integration

**Next milestone** — On a fresh Windows preview, watch Buddy discover an animal, read
about it in the journal, send a letter, and come back to exactly one reply in Buddy's
own words. Restart and find the same discovery and conversation. Keep the earlier
Town views available.

This is a proposed delivery sequence for [Plan 14](PLAN14_SMALL_BEGINNINGS.md).
The first three stages finish and verify existing work. Stage 4 resumes Plan 14 step 5.
The local review branch is `integration/plan14-wildlife`, based here on
`6084a5c458057af710536f24ee23941746608768`. No release or deployment is implied.

## What we can build on

The results below come from a local Windows rehearsal. The launcher, synthetic
fixtures and logs stay outside the repository.

- **Integration** — The wildlife build at `f2f8249` passed 29 Godot scenes
  and 130 Python tests with one skip. The packed fixture created 41 animated creature
  instances after all places were unlocked. Natural discovery still needs observation.
- **Preview** — The later export in `primary-preview-final` passed
  startup, closure, the 105-path pack check and headless bounds tests. The launcher
  deliberately stops before showing a window. The full suite needs a run on the
  eventual candidate.
- **Letters** — An unread letter persisted across a bounded host restart,
  which returned code 1. Two later pre-read fixtures used Nexus. Both produced
  a linked canned reply, even though each model returned two candidate letters.

## 1. Resolve two independent blockers in parallel

### 1A. Make the preview safe to open

1. Trace the creation of the first native window in the pinned Godot 4.2.2 Windows
   export. Determine whether it can stay hidden until Windows confirms primary bounds
   and constrain subsequent moves before they become visible. A check after a frame
   has appeared is too late. If this cannot be guaranteed, keep the launcher closed
   and continue headless work.
2. Test primary work-area coordinates, scaling, small work areas, oversized panels,
   stale positions and display changes with synthetic inputs. Fail closed on unknown
   bounds. Recheck the harmless path probe and file-based host isolation on each run.
3. Only after containment is proven, test the no-console launcher, drag, F8, Town,
   Letters, Settings, Help, nested menus, close and reopen. Use only the main monitor.
   Record window bounds and outcomes without capturing unrelated desktop content.

**Pass when** one click opens the isolated wildlife preview entirely on the primary
monitor from its first frame. All panels stay inside it. Unsafe configurations refuse
to open. No normal shortcut, save, host or monitor setting changes.

### 1B. Get one genuine letter through the exported host

1. Replay the four saved synthetic candidates offline through `parse_letter_reply`
   and `check_reply` with the corresponding known words. Record whether each failed
   parsing, introduced an unknown name, assumed a false premise or used a withheld
   word. Fix the smallest demonstrated cause. Keep the memory checks and retry limit.
2. Repeat a labelled pre-read fixture with an installed Nexus model. Compare parsed
   model text with stored text. Record model, timings, reply ID and fallback status.
   Verify that two rejected drafts produce a safe fallback and an unreachable model
   leaves work pending for retry.
3. Reproduce the earlier restart exit code in isolation. Check clean shutdown, host
   ownership and recovery. Interrupt a reply with a visit and verify that only the
   eligible writer can finish it.

**Pass when** a real accepted model reply matches the stored text, has the original
`reply_to` ID, clears `reply_due` and remains unique after restart. A prepared read
state proves writing only. Test natural reading separately in stage 2.

## 2. Play through one fresh life

Start after 1A and 1B pass. Use the exported app with a new, verified scratch profile.
Do not edit saves, force discoveries, pre-mark letters read or set a reply deadline.

- Open Town through Buddy's menu. Check that a new player can find Buddy, understand
  what it is doing and get back from orbit, follow and first-person views. Check the
  weather, journal, Read and Help controls during a walk and after reopening.
- Observe the first living thing Buddy notices. Record elapsed time, place, activity,
  appearance and journal entry. A later encounter can lead to Buddy's own name for
  it. Confirm that the first sight is recorded once and the UI does not give away
  names Buddy has yet to learn.
- Send one ordinary letter. Let Buddy find and use the console on its own schedule.
  Close the desktop while the isolated host remains active. Verify the transition
  from unread to read, a single accepted reply while home, then reopen and restart.
  Check visits and returns, retained discoveries, journal and mailbox.
- Save one short test record with the build hash, event times, IDs, result of each
  check and any waiting or confusing moments. If allowed, use an app-only crop.
  Stop only the scratch processes started by the test.

**Reference for debugging** — In the seed 21 simulation, Buddy
noticed ants in the yard at 07:20, understood the console at 08:00, read the letter at
10:00 and called the ants “the carrying crowd” at 18:00. These are simulated events.
A fresh player's seed, route, words and timing can differ. To reproduce the baseline,
run the [simulator](../../apps/runtime-godot/tools/simulate_days.py) with Godot 4.2.2,
using `--world land --days 3 --seed 21 --letter "1:10:00:Hello, how is your day?"`.

**Decision after the playthrough** — Keep wildlife opt-in until the owner reviews the
experience. If approved, make it a discoverable Town view choice while retaining the
existing 3D diorama and flat map. Decide separately whether it should be the default.

## 3. Qualify the Windows build

- Separate the presentation review from the shared exploration, journal and memory
  changes. Run the same seeds across views and compare decisions, knowledge and
  pacing. Changing the camera or opening a panel must not alter Buddy's life.
- On the exact candidate, repeat the pinned suite with the 90-second land-life
  limit intact, validator tests, Windows export, PE metadata, EXE and PCK hashes,
  pack inventory, closure and startup. Investigate skips and shutdown warnings.
- Complete all nine [Windows scenarios](RC_SCENARIO_SUITE.md) in
  isolated profiles. A preview that blocks dragging cannot certify normal dragging.
  Leave any unsafe scenario pending until a suitable test environment is available.
- Measure actual exported runtime idle for 10 minutes and three hours. Compare Town
  closed, open and closed again. Record frame rate, worst frame time and memory drift.
  The [source-only probe](PERF_BASELINE.md) is useful for diagnosis.

**Pass when** the same build has a complete evidence sheet, no unexplained restart
failure, and every applicable [release check](../../RELEASE_CHECKLIST.md) is accounted
for. Keep any missing result visible. Review the candidate before any change to main.

## 4. Let people watch the world safely | Plan 14 step 5

Start locally with a read-only snapshot of the land, buildings, weather and current
activity. Reuse the 3D view. Exclude chat, letters, private memories, gift details,
user-derived prose and anything of uncertain origin. Plant a unique synthetic fact,
then verify it is absent from exported data and rendered UI, including paraphrases.
Withhold publication if any source cannot be traced. Hardlight publication and a
persistent host move to Nexus are separate decisions requiring explicit approval.

## 5. Give Buddy a reason to change the land | Steps 6–8

Build one complete story first. Rain exposes a roof problem. Buddy tries a material,
learns why it failed, changes its plan, makes a tool and repairs the roof. The player
can see the repair and read the reasoning. Test failure, recovery and persistence
across multiple seeds using 30- and 90-day simulations. Plan 14's tuning targets
include a first tool around days 3–10 and dry shelter by day 21. Let choices drive
the pace instead of scheduling milestones by calendar day.

## 6. Expand from that story | Steps 9–15

1. Let Buddy ask for a missing material by letter, decide how to use it and remember
   the outcome. Develop interests and habits with a source for each.
2. Let Buddy choose to build a library. Prove offline that a reading can lead to a
   testable belief and hostile article text cannot issue commands. Keep any future
   online research limited, visible and switchable.
3. Add licensed models for learned objects, a market for what Buddy makes, a Mind
   view that explains decisions and objects people can leave for Buddy to discover.
   Apply the same privacy tests to every new public field.

Keep preview data and logs outside the repository in isolated scratch storage.
Using a live profile, cloud model or new model download requires separate approval.
Infrastructure changes, pushing and publishing also require separate approval.
