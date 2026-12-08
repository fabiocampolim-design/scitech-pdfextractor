# PDFEXTRACTOR walkthrough

A short, silent tour with English captions: command-line extraction, a real
Codex handoff, and source-based checking and editing in the local HTML reader.

- [Video](walkthrough.mp4)
- [English captions](walkthrough.en.vtt)
- [Text transcript and commands](transcript.md)

The sample is the project's generated
[`F01_formulas.pdf`](../../tests/fixtures/pdf/F01_formulas.pdf), renamed
`paper.pdf` for the demonstration. MinerU and Marker extracted the same source
in one new run. Their equation (2) readings genuinely differ: the MinerU
reading loses ket delimiters and a vector component, while the Marker
alternative retains them.

The terminal scene replays actual command output with extraction waits
removed. The agent scene displays an excerpt of a real Codex response;
its prompt and run identifiers are shortened for readability. The reader
scene records the working application with a visible pointer. The edit is
checked against the generated source, saved, undone, then replaced by the
source-checked alternative. The title section alone is approved; the paper
remains pending review and the final export dialog says so.

The video is a workflow demonstration. Agent preparation, engine agreement
and section approval are separate actions. The recording does not certify
an extraction or claim that the whole paper was reviewed.

For setup and commands, use the [Linux quickstart](../LINUX_QUICKSTART.md).
For the complete review workflow, use the
[reader guide](../USER_MANUAL.md#whole-paper-review).

Production uses existing Playwright Chromium and FFmpeg. The final MP4 uses
H.264 with `yuv420p`, fast-start playback and burned-in English captions.
Unedited recordings, machine logs, local paths and agent session details
stay outside the published tree. Media and text use the repository's
Apache-2.0 licence.
