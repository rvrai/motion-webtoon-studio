# Motion Webtoon Studio v0 (portable local prototype)

A free, offline-first, chapter-based pipeline for vertical scrolling motion comics. **Current version assembles actual approved art assets, not automatic AI illustrated chapters.** Novel-to-art model generation is not included. The original demo art is handcrafted vector art to show the real pipeline, not a quality comparison to commercial webtoons.

## Windows setup (no administrator, no install performed by us)
1. Unzip to a user-owned folder. Python 3.11+ must already be available and allowed by your organisation. The project uses only the Python standard library. Do not bypass your App Control policy.
2. Open PowerShell/Terminal in this directory. The following uses `py -3`; if unavailable, use your existing approved `python.exe` absolute path.

```powershell
py -3 studio.py --project .\demo-project demo --chapters 17
py -3 studio.py --project .\demo-project run
py -3 studio.py --project .\demo-project status
```

Open `demo-project\exports\chapters_0001-0010.zip` and `chapters_0011-0017.zip` after extraction; double-click `volume.html` or an individual chapter's `index.html`. Reader renders static text on separate layers and CSS motion, with pause and system reduced-motion. The vectors are original and fixed; character pose variations in the reference sheet are intentionally simple, not professional illustrations.

## Your own book

```powershell
py -3 studio.py --project .\my-book import .\my-novel.txt
py -3 studio.py --project .\my-book status
```

Use UTF-8 TXT/MD, with headings `# Chapter 1`, `# Chapter 2` (or Hindi `# अध्याय 1`). Maximum 1,017. Keep one folder per book. Add your **lawfully held** actual local artwork under `my-book/assets/`, and create `registry.json` using `examples/registry.example.json` as a schema example (replace placeholders with actual hashes, version identifiers and art files; no placeholder is accepted as output). Use `Get-FileHash -Algorithm SHA256 <file>` to get a real hash; lowercase is recommended. A registry revision changes the approval digest and requires candidate review. A source chapter cannot be swapped silently.

```powershell
py -3 studio.py --project .\my-book template-plan 1
# Edit candidates\0001.json using examples/plan-page.example.json; add actual pages, layers, dialogue, continuity.
# Check QA rubric and review actual approved art. Then:
py -3 studio.py --project .\my-book approve-plan 1 --reviewed
py -3 studio.py --project .\my-book run
```

Repeat candidate approval for as many chapters as you have actual approved assets. The worker will process all available contiguous approved chapters in order, emitting a ZIP every 10 and the last partial volume at end-of-book. If a later chapter is missing assets or approval, the worker records `blocked` with the reason and stops; it does not copy/pad demo output. Fix that chapter, approve its candidate or explicitly use `unblock CHAPTER` when the actual problem is resolved, then run again. `status` shows counts, reasons and volume digests. `pause` stops future work, `resume` clears deliberate pause; run the worker after resume. `run --once` processes at most one chapter. Existing reviewed or done files are not overwritten silently. Copy the entire project folder while the worker is stopped for backup (including checkpoint DB and SQLite sidecars if present).

### Optional local text adapter
Only after you have independently set up a **local, offline** JSON worker:

```powershell
py -3 studio.py --project .\my-book suggest-plan 1 --worker-url http://127.0.0.1:8765/plan --approve-local-worker
```

This is a bounded direct loopback HTTP request to your server, never a remote API. It supplies that chapter's text and registry, receives an unapproved JSON candidate. Review and add real images before explicit approval. The service is not bundled and the startup task never calls it. Image model selection/setup and inference remain future work. Keep sensitive or copyrighted materials only in authorized local folders.

### Historical opt-in login continuation (not included in this experimental repository)

```powershell
# Give the actual path to your allowed Python executable, after you import/create a project.
.\install-at-logon.ps1 -Project .\my-book -PythonExe 'C:\Path\To\python.exe' -ConfirmInstall
# Remove only this project task; book files stay.
.\uninstall-at-logon.ps1 -Project .\my-book -ConfirmUninstall
```

The optional scheduler design is not included in this experimental repository. Current-user, standard privileges, one instance, no forced wake, no hidden service and no automatic cloud access. Windows scripts are provided but not executed/tested on the cloud Linux environment. If App Control blocks them, ask your authorised administrator rather than bypass policy. Scheduler starts on next login. For sleep/offline, the expired chapter lease is reclaimed on next run. By default worker checks available RAM (3 GiB), disk (2 GiB) and AC power every iteration; on low resources or battery it stops; wait until plugged in and rerun/relogin. `--allow-battery` is an explicit opt-in only. Do not expect 1,017-chapter model processing speed from this laptop without a real benchmark.

## Verification
`python -m unittest discover -s tests -v`. Tests run on Linux/Python 3.12; see `TEST-EVIDENCE.txt` for exact results. Source file archive excludes local demo database and copyrighted/user data. See `design.md` and `qa-rubric.md` for architecture and reference QA. No paid cloud APIs, hidden downloads or background process installation were performed.

## Current internal next-generation implementation (not a finished release)

The original v0 demo remains deliberately simple. An additional development engine now generates bounded story layouts using a configured local text worker (strict source beat IDs; the original dialogue is preserved rather than invented), locks three-view character assets, creates or accepts actual PNG layers, and produces the same sealed chapter outputs. The explicit procedural mode uses original generated vector/raster shapes and is **not** commercial manhwa quality. Real image-worker mode requires an independent local QA endpoint or holds the first candidate for review. Pillow is required for raster validation, procedural creation, and image-worker integration; install only through an independently authorized method. A local OpenVINO background/approved-sprite adapter is implemented but neither the OpenVINO runtime nor image weights are present here, and runtime performance is not verified.

An existing offline Qwen3-0.6B model was actually tested on original sample fiction. A tiny five-panel public-domain annotation set fitted a supervised event-to-camera rule; in one held-out original sample camera selection improved 2/3 to 3/3, but leave-one-out abstained on all five annotations. This is narrow calibration, not neural art model training or a broad performance result. See `local-qwen-validation` for the internal evidence. The designer-art benchmark uses separate original, manually approved art plates, not automated local image generation.

For a manually reviewed/locked identity and opt-in procedural demonstration:

```powershell
py -3 local_engine.py --project .\my-book identity .\my-characters.json
py -3 local_engine.py --project .\my-book lock-identity --reviewed
py -3 local_engine.py --project .\my-book auto-run --procedural --wait-resources
```

An independent local text/image/QA service can be explicitly configured with `--text-worker-url`, `--image-worker-url`, `--qa-worker-url`, and `--approve-local-worker`. Endpoints must be numeric localhost HTTP URLs, no external endpoints/redirects. Actual model weights, package licenses, pinned local executables and their offline behavior must be verified separately. The Windows opt-in login task can take `-AutoProcedural` or `-LocalImageWorker` plus `-LocalQaWorker`, optional `-LocalTextWorker`, `-LayoutCalibration`, and `-ApproveLocalWorkers`; it does NOT launch a hidden model host or download models. It sleeps/rechecks low resources instead of claiming an unfinished chapter complete. Windows script execution remains untested.

**Not production-ready:** a real local autonomous image engine that generates consistent high-quality characters and compositions from arbitrary novel-only input, its wider quality benchmark, and the target laptop's practical throughput, must still be demonstrated before delivery.

### Optional full-panel reference-conditioned adapter (internal)
A distinct `flux_ref_worker.py` adapter now supports the official OpenVINO FLUX.2 Klein 4B INT4 candidate through reference-conditioned Image2ImagePipeline (not the earlier empty-background/fixed-sprite compositor). Exact character reference and scene digests plus full-panel and subtle ambient PNG output are contract-tested using a synthetic stub. No neural art model runtime, weights or Windows iGPU inference have been installed or verified. See [the pinned model, source license, bounded local configuration and target verification plan](docs/flux-local-provider.md). No automatic download, remote fallback, paid service or production readiness claim.
