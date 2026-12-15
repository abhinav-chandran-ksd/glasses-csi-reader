# Recording Session Checklist

Use this as a setup guide only. The current plan assumes one fixed room; recording dates and additional participants remain undecided.

## Before recording

- [ ] Put the transmitter and receiver 2–3 m apart, each about 1 m above the floor.
- [ ] Mark both device positions. Photograph the setup for the private project record; keep photos off GitHub, Notion, and public/shared folders.
- [ ] Keep device and furniture positions fixed for the whole session. Note the positions in the collection session metadata.
- [ ] Run the 20-second capture preflight. Use `--replay` for a sample-only check and `--port` for the receiver.
- [ ] Confirm preflight reports at least 1 GiB of free disk space before recording.
- [ ] For every fall trial, place a crash mat and have a spotter present. Stop immediately if anyone is unsure or uncomfortable.
- [ ] Obtain each participant's written consent before recording. Do not record anyone who has not agreed.

## Trial plan

The initial pipeline demo is Abhishek alone; treat it as a demo, not model evidence. Add at most three more people later if they are available and consent. Dates are TBD; this checklist does not schedule collection.

Suggested fixed order per participant: fall-forward, fall-backward, fall-sideways, sit, stand, walk, pick-up-object, lie-down, empty-room. A planning placeholder is **3 repetitions per trial type**; confirm or change counts before any collection. Write the actual order and count in the session notes. Keep each person and each recording session wholly in one split (train, val, or test); do not split overlapping clips randomly.

## Commands

From the repository root, run preflight for about 20 seconds:

```powershell
python -m tools.preflight --port COM5 --baud 921600
```

For a sample-only check, replace the source with:

```powershell
python -m tools.preflight --replay samples\esp32s3_raw.log
```

After setup and consent, the collection command (provided by `feature/collection`) is:

```powershell
python -m collection.session --port COM5 --baud 921600 --out .\sessions\session01.h5 --person P01 --env E01 --sender-position "shelf, 1 m high" --receiver-position "desk, 1 m high" --notes "fixed room; consent recorded privately" --trials fall-forward fall-backward fall-sideways sit stand walk pick-up-object lie-down empty-room
```

Export the kept event windows with:

```powershell
python -m esp32_stream.export .\sessions\session01.h5 --events .\sessions\session01.events.json --env E01 --split train --max-gap-ms 100 --out .\dataset
```

Replace `train` with the one split assigned to that person/session. Store recordings, consent forms, participant details, and setup photos in the approved private location only; never put them in GitHub, Notion, or a public/shared folder.
