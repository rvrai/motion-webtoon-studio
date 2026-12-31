# Motion Webtoon Studio

Turns a light novel (EPUB, PDF or text) into a vertical-scroll webtoon with moving GIF pages, on one Windows laptop.
Speech is in bubbles inside the picture next to the speaker; narration is below it. Each novel gets its own folder,
in parts of 10-20 chapters. Nothing is uploaded, and nothing runs unless you start it.

**Public experimental project, early version.** See "Known limits".

## Install
Needs Windows 11, Python 3.12, about 32 GB of memory, an Intel GPU, and 20 GB of free disk for setup.

1. Download this repository, or `Source code (zip)` from the release, and unpack it.
2. Create a folder `model-parts` inside it and download every `*.zip.00N` file and `SHA256SUMS.txt` from the release into it.
3. Double-click **Setup.cmd**. When it says Ready you may delete `model-parts`.

## Run
Double-click **Start Webtoon Studio.cmd**, or in PowerShell:

    .\.venv\Scripts\python.exe panel.py

Pick a novel, choose the chapters, press **Start**. Full steps: [HOW-TO-USE.md](HOW-TO-USE.md).

## How it works
| Step | File | Model |
|---|---|---|
| Read the book, split it into scenes | `book_import.py`, `scenes.py` | - |
| Plan scenes, characters, outfits, speakers | `planner.py`, `produce.py` | Qwen3-8B |
| Design characters, draw scenes | `pipeline.py`, `flux_ref_worker.py` | FLUX.2-klein-4B |
| Place bubbles, build GIF pages | `bubbles.py`, `library.py` | - |
| Window | `panel.py` | - |

The models are used as published. **This project has not trained or tuned any model, so there is no training data.**
Sources and licences: [docs/licenses/MODELS.md](docs/licenses/MODELS.md). More: [design.md](design.md).

## Tests
    .\.venv\Scripts\python.exe -m unittest discover -s tests -t .

## Known limits
- Motion is camera drift and light effects added to a still painting. Characters do not move by themselves yet.
- The planner names the right speaker about 9 times in 10 (33 of 38 lines in the one chapter checked by hand).
- Small drawing slips happen (clothes, props). Use **Redraw...** for a page.
- Hindi text in GIFs, novels over 1,017 chapters, an installer/uninstaller and start-at-login are not done.
- Books and finished pages stay in `Library\`, which is never committed.

## License
The project's original software source code and associated project documentation are available under the [MIT License](LICENSE). Third-party models, dependencies, and their notices remain governed by their own licenses; see [model licenses](docs/licenses/MODELS.md). Sample preview artwork and media are not covered by this software license. Import only books and reference material that you own, have permission to use, or that are in the public domain.

## Help Us Build New

If you found this project useful, you can buy me a coffee via UPI (India). It is completely optional; access to the project does not depend on contributing.

<img src=".github/upi-support.png" width="180" height="180" alt="UPI payment QR for voluntary support" />

**UPI ID:** `rvrai1998@oksbi` · **Recipient:** RAJ VAIBHAV RAI

Choose any amount and verify the recipient name in your UPI app before paying. [Support page](https://vedzora.com/#support).
