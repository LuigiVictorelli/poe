---
name: verify-poe
description: Verify the PoE2 item verdict CLI after changes to build loading, item parsing, ranking or output. Compare the level 34 Stormweaver belt swap with stock Path of Building 2.
---

# Verify the PoE2 CLI

## Launch

Use PowerShell at the repo root with Git and 64-bit Python 3.11 or newer on Windows.
The repo includes the saved builds and copied items. Install the engine once.

```powershell
if (!(Test-Path .pob)) {
    git clone --depth 1 --branch v0.26.0 https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2.git .pob
}
$build = "builds/UigBot-Stormweaver.xml"
if (!(Test-Path $build)) { $build = "fixtures/stormweaver.xml" }
```

Use the original when available. A fresh checkout uses the sanitized snapshot of the same character.
If a requested original is absent, report that gap. Label the snapshot result separately.
Each invocation starts its own Lua state and exits. No account, server or game client is required.

## Doctor

Run this first when setup looks wrong. Stop on a nonzero exit.

```powershell
python -B verify.py --doctor $build
```

Expect PoB2 commit `3d6df1a6600976d50131baa5698e606f31e51db5`, level 34 Stormweaver and the selected file.
Leave a mismatched checkout intact. See [engine installation](../../../README.md#install-the-engine-in-a-fresh-checkout).

## Drive

Read the [feature map](features/README.md). Use a separate PowerShell session per run.
For the belt swap, capture the CLI and stock comparison together.

```powershell
$proof = ".audit/verify-$([guid]::NewGuid()).log"
New-Item -ItemType Directory -Force .audit | Out-Null
python verify.py $build 2>&1 | Tee-Object -FilePath $proof
$code = $LASTEXITCODE
"exit $code" | Add-Content -Path $proof
if ($code -ne 0) { throw "Verification failed. See $proof" }
```

## Evidence

Keep the command, build path, stdout, stderr, exit code and final PASS line.
Require an upgrade on the saved build and a downgrade on the temporary copy without the staff's mana regeneration modifier.
Both swaps must give +86 effective hit pool and +36 life. Only mana regeneration changes between the two sets of comparison stats.
The verifier checks the stat tables, JSON snapshots, and every tooltip line against fresh stock PoB2 calculations. It checks the inputs for changes.
Report any warnings. For other journeys record each entry point separately. Run the real CLI with the pinned engine and no mocks.

## Cleanup

Run this after success or failure. The commands leave no running service or temporary build.
Keep the shared engine and the transcript. Confirm the log still exists and ends with the recorded exit code.

```powershell
Get-Item $proof
Get-Content $proof -Tail 2
```

## Helpers

`python verify.py fixtures/stormweaver.xml` repeats the PR check explicitly.
`python -m unittest -v` runs the other fixture and error cases.
