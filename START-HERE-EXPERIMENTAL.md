> **Outdated.** This describes the first prototype. Use [README.md](README.md) and [HOW-TO-USE.md](HOW-TO-USE.md).

# Motion Webtoon Studio — EXPERIMENTAL local story test
**This is not the final autonomous modern-manhwa generator.** It is a usable local checkpoint and motion-reader test build. You can test one original or authorized TXT/MD story immediately if Python/Pillow are already available. It produces simple procedural illustrations, not professional neural manhwa art. The full-color sample included under `preview` uses original separately designed art, not locally generated neural art.

Nothing installs automatically, sets up background tasks, contacts the internet, spends money, uploads stories, or publishes externally. No keys/accounts needed.

## 1. Quick check (Windows)
Extract the whole ZIP to a new user-owned folder, open PowerShell in that folder, and use your already-installed/authorized Python 3.11+:
```powershell
py -3 --version
py -3 -c "import PIL; print(PIL.__version__)"
```
For the procedural and approved raster-art workflow, Pillow must be installed and permitted. The cloud build was tested with Python 3.12 and Pillow 13.0.0. If Python or Pillow is absent, obtain them through a normal authorized installation or device administrator; the build will not bypass App Control or download them. If the `py` launcher is absent, use the full path to your permitted python.exe.

## 2. Test an included ORIGINAL short story in one minute (not model quality)
```powershell
py -3 studio.py --project .\story-test import .\examples\original-story.txt
py -3 local_engine.py --project .\story-test identity .\examples\characters.original.json
```
Open `story-test\assets\identity\` and inspect the front/side/back PNGs. These are simple procedural character references. If you accept them for this test only, run:
```powershell
py -3 local_engine.py --project .\story-test lock-identity --reviewed
py -3 local_engine.py --project .\story-test auto-run --procedural --once
py -3 studio.py --project .\story-test status
```
When status shows one `done` chapter, open `story-test\chapters\0001\index.html` in your browser. A sealed ZIP appears in `story-test\exports\`. The text remains separate, with controls for movement; no audio. Actual browser playback and Windows startup have not been verified by us. Plug your laptop into AC; conservative memory/disk guards may hold work.

## 3. Test your own one short chapter
Provide your own story as UTF-8 .txt or .md. One chapter with short paragraphs or dialogue lines such as `Mira: Hello!` is best for this experimental version. Copy/edit `examples\characters.original.json` to define your own original character names and colors (hex values). Use a fresh project folder and the same commands above, changing the story path, characters JSON and project folder. Check the reference sheets before locking. The procedural engine preserves source paragraph/speaker text but is a limited fixed-layout demo. It does not understand arbitrary cinematic composition or generate professional illustrations.

The checkpoint records imported story, sealed identity, candidate and completed chapter; rerunning the same project resumes rather than replacing its story. If held, use `status` to see the reason. Do not mark a held chapter done or invent artwork. A different story/identity requires a new project folder.

## 4. Compare the separately designed visual target
Extract `preview\original-designer-sample.zip` and open its `volume.html` or chapter HTML. It contains actual original curated full-color plates, source-exact captions/speech bubbles and local motion layers. The GIF samples are real local 6s loops with verified stable dialogue pixels. The static contact sheet is **not** a browser screenshot. These samples illustrate the intended visual quality, not what the procedural engine can autonomously create.

For your own lawfully held actual art, see README.md for the assets registry and explicit plan approval. No protected/reference manga panels are bundled.

## 5. Authentic neural-art path is still held
The optional OpenVINO FLUX.2 Klein 4B reference-conditioned worker is code/tested contract only. No verified image-generation model/runtime is installed on our cloud host. The official pinned model inventory totals 4.4169 GB of files, excluding runtime memory. It needs independently authorized Windows packages, local weights and measured CPU/iGPU performance/quality; there is no automatic install, remote fallback, or paid API. See docs/flux-local-provider.md. The separately configured local model and QA workers would need to be running; a real local art inference and target Windows verification are mandatory before final delivery. Do not lower security gates or fake its quality.

**Verified:** 40/40 Linux tests including exact source/asset seals, restart, lease and QA regressions; one original procedural chapter run, and a separately designed full-color benchmark. **Not verified:** actual Windows execution, browser/CSS playback, FLUX neural inference, professional autonomous novel-to-art quality, target throughput or broad training.
