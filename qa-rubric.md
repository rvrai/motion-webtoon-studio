# Chapter QA rubric (record on a local project)

Score 0 fail / 1 needs revision / 2 pass. Reference mode uses only lawful user-provided local pairs. Never copy recognizable art or reproduce a protected original beyond authorized materials.

| Dimension | Pass evidence |
|---|---|
| Identity (critical) | Same stable character ID, face/hair/body/proportion matching approved front/side/back reference, no accidental face change. |
| Source fidelity (critical) | All important events, emotional beats, cause/effect and dialogue preserve source intent; no invented critical plot outcomes. |
| Continuity | Timeline, injuries, clothing, accessories, props, time of day, scene geography and lighting agree across adjacent pages. |
| Vertical composition | Mobile scroll reads in intended order, clear panel gaps and focal points, usable negative space. |
| Dialogue (critical) | Written bubbles readable at phone width, natural reading order, no clipped text, correct speaker, no image-generated text. |
| Action choreography | Positions, movement, pose/gesture and camera changes are intelligible; spatial direction follows prior frame. |
| Color and light | Rich full-color intentional palette with stable skin tone, clothing and consistent scene lighting. |
| Motion / accessibility (critical) | Every intended motion is subtle, preserves text, no distracting flashing, reduced-motion and pause work. |

Rights gate independently required (ownership or permission for relevant source/asset/reference uses); no sensitive content or unlicensed external material. Approval threshold ≥14/16, no zero, all critical dimensions 2, rights gate pass. Record exact chapter/page, failure observation, suggested change, reviewer, asset hashes and regeneration result. If score fails, modify only affected layers, update versions, rerun same QA, then approve. A model score alone is not proof; human validation calibration is required for future automations.

## Public-domain practice pairs and local feedback records
Train design judgement first, not a claimed model fine-tune. For a lawful baseline, review Wilhelm Busch's historical **Max und Moritz** original text from Project Gutenberg ([ebook 17161](https://www.gutenberg.org/ebooks/17161)) and the Library of Congress's digitized antique hand-colored sequence ([LOC item 2021666776](https://www.loc.gov/item/2021666776/)). Verify the precise edition/date, local jurisdiction status and any repository notice before processing. Do not assume modern translations or restored artwork share that status. Neither reference is bundled or fetched by this prototype. Further public-domain historical illustrated tales may be added after equivalent edition/rights checks.

Keep reference examples in a separate local folder. For each paired excerpt, annotate scene beats, panel count and sequence, camera distance/angle, action transitions, costume/material consistency, line and color contrast, placement and length of written dialogue, scroll/pacing and suitable subtle movement. Preserve observations as JSON using `examples/qa-feedback.example.json`, link provenance and exact local source hashes, and keep per-panel rejection reasons. A later explicitly configured local provider can receive only authorized structured examples; validate on held-out original chapters and compare reviewer scores before calling it learned improvement. No model weights were fine-tuned or downloaded in this build.
