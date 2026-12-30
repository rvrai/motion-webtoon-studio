# How to use Motion Webtoon Studio

Turns a light novel into a scrolling webtoon with moving GIF pages. Everything runs on this laptop.
Nothing is uploaded, and nothing runs unless you start it.

## Start
1. Plug the laptop in and close heavy programs (it needs about 9 GB of free memory).
2. Double-click **Start Webtoon Studio.cmd**. A window opens. Nothing is running yet.

## Make a webtoon
1. **Novel** - pick one from the list, or press **Add novel...** and choose an EPUB, PDF or text file.
   For a CorelDRAW (.cdr) file, first use File > Publish to PDF in CorelDRAW.
2. **Chapters** - choose from and to, for example 1 to 10.
3. **Finish without my review** -
   - *Off:* it stops when new characters or chapters are ready, and waits for you under **Needs you**.
   - *On:* it approves everything itself and keeps going. Use this for long runs. Only automatic checks are
     made, so expect some drawing mistakes. Approved characters cannot be redesigned later.
4. Press **Start**.

## When something is under "Needs you"
Select the line, then:
- **Look** - see the character, or the chapter as finished pages (takes 1-2 minutes to build).
- **Approve** - accept it.
- **Redraw...** - for a character, design it again. For a chapter, give the page number and, if you like,
  describe the picture you want. Only that page is drawn again.

Then press **Resume** to continue. "Set aside" chapters could not be finished; the reason is shown, the other
chapters carry on, and pressing **Resume** retries them, reusing every picture that is already finished.

## Stop
Press **Stop** or close the window. All work ends at once. Finished pictures and chapters are saved, and
**Resume** continues from there with the same chapters and choices, even after you close and reopen the window. At most the picture being drawn is lost.

## Where the pages are
**Open pages folder**, or `Library\<novel>\Webtoon\Part 01 (Chapters 1-10)\Chapter 0001\index.html`.
Open `index.html` in a browser and scroll.

## Good to know
- The laptop is kept awake only while work is running. Closing the lid may still put it to sleep.
- It stops by itself on battery (unless you allow it) and when less than 5 GB of disk space is left.
- A finished chapter needs roughly 110-180 MB, more when there is a lot of talking.
- If the window reports a problem, look at `panel-error.log` and `Library\<novel>\picture-worker.log`.

## First-time setup (already done on this laptop)
On another computer: put the model files from the release in a folder called `model-parts` here, then double-click
**Setup.cmd**. It needs Python 3.12. To check the models at any time: `.venv\Scripts\python models_setup.py check`.
