# GitHub Walkthrough Production Plan

> **For agentic workers:** Execute the capture and verification steps in this session. This is a media and documentation change; it does not change extractor behavior.

**Goal:** Publish a short, silent walkthrough with English captions showing the CLI, agent use and local HTML review.

**Architecture:** Capture real extraction output and a real agent handoff using a project-generated PDF. Record the existing reader, then edit the captures into a short H.264 MP4 with captions and a linked README poster. A small static player in `docs/index.html` serves the video through GitHub Pages from `main:/docs`; `docs/.nojekyll` keeps the existing documentation source files untouched.

**Tech Stack:** Existing Python engine environment, Codex CLI, Playwright Chromium and FFmpeg.

**Spec:** The requested three scenes and the chosen silent English-caption format are the production brief.

## Global Constraints

- Use only project-generated fixture content; publish no personal paths, account details, private papers or raw machine logs.
- Keep unedited captures and extraction artifacts in ignored `audits/`; final media belongs under `docs/demo/`.
- Real command results and reader state are authoritative. Label shortened waits and replayed terminal output.
- Engine agreement and agent preparation do not approve scientific content. Demonstrate reviewer choices separately.
- Target 75–90 seconds, readable 16:9 frames, H.264/yuv420p, no audio and a file below 10 MB.
- Preserve the independent sanitized public checkout and push only its `main` branch.

## Review Focus

- CLI and agent text must remain readable at normal playback size.
- No private path, username, authentication detail or unrelated browser surface may enter the video or metadata.
- Every illustrated action must use the working application; no invented extraction results or agent responses.
- Captions must accurately distinguish a saved edit, undo, section approval and unreviewed export.
- The README link, media decoding, duration and public availability must be checked after publication.

## Capture and publication

- [x] Extract the generated formula fixture with MinerU and Marker; retain the original logs and fingerprints privately.
- [x] Ask Codex to verify the saved draft and prepare a bounded human-review handoff; retain the actual response.
- [x] Capture source highlighting, competing readings, a source-checked edit, undo, approval and export controls in the HTML reader.
- [x] Edit the real captures with English captions, a short introduction and project end card. Save MP4, poster and text transcript under `docs/demo/`.
- [x] Inspect frames throughout the video, decode every frame, verify codec/duration/size, scan text and metadata for private material, and check the README link and player locally.
- [x] Prepare the verified media/documentation bundle for the independent sanitized public checkout. Publication and a public playback check are the final operations.

The resulting clip is 82.08 seconds, 1600 by 900 pixels, H.264/yuv420p with no
audio, and 2,144,965 bytes. Browser verification covers video decoding, chapter
seeking, 15 English caption cues and a narrow mobile layout. The title section
alone is approved in the recording; the other three remain pending.
