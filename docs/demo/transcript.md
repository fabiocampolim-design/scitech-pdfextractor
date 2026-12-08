# Walkthrough transcript

The silent video has burned-in English captions. Terminal output is replayed
from a real extraction; the 2 minute 21 second extraction wait is shortened.
Local paths and long run identifiers are abbreviated on screen. The agent
prompt is condensed on screen; its complete text appears below.

## Chapters and captions

- **00:00:00 — PDF → Markdown:** Extract a paper, prepare it with an agent, then check the reading against the PDF.
- **00:00:05 — 01  Command line:** Choose MinerU and Marker to compare their equation readings.
- **00:00:10 — 01  Command line:** This is the recorded extraction result. Model waits are shortened; paths are abbreviated.
- **00:00:18 — 02  With an agent:** The agent reads the shipped skill, verifies the saved run and prepares a human-review handoff.
- **00:00:22 — 02  With an agent:** Real Codex response: provenance and an uncertain equation stay visible. Approval stays with you.
- **00:00:35 — 03  Check and edit:** Open the local HTML reader: the original PDF and rendered Markdown stay side by side.
- **00:00:38 — 03  Check and edit:** After checking the title and author against the source, approve just that section.
- **00:00:44 — 03  Check and edit:** Select an excerpt to highlight its original location. Here, equation (2) lost symbols.
- **00:00:49 — 03  Check and edit:** Readings shows both engines. Check the bra-ket and the two-row vector against the source.
- **00:00:56 — 03  Check and edit:** Press Enter to edit the LaTeX. The preview updates before you save.
- **00:01:01 — 03  Check and edit:** Save the corrected reading. Your revision is retained inside this extraction run.
- **00:01:04 — 03  Check and edit:** Ctrl+Z reverses a saved review change. Original engine readings remain available.
- **00:01:09 — 03  Check and edit:** You can also select a source-checked alternative. An engine does not make the decision for you.
- **00:01:13 — 03  Check and edit:** Draft export stays separate. Approve every section before exporting a reviewed Markdown-and-images ZIP.
- **00:01:17 — Start here:** Open the repository for the Linux quickstart, agent prompts and complete reader guide.

## Commands

Use a configured launcher environment with PyMuPDF for the local reader.
`PDFEXTRACT_HOME` is your checkout. `PDFEXTRACT_PY` is that environment's
Python interpreter; `python` in the recording refers to the same interpreter.

```bash
"$PDFEXTRACT_PY" "$PDFEXTRACT_HOME/pipeline/extract.py" paper.pdf \
  --engines mineru,marker --out results
"$PDFEXTRACT_PY" "$PDFEXTRACT_HOME/pipeline/review.py" results/paper.md
```

Both engines completed successfully. The recorded run reported 9 disagreeing
comparison spots and 10 agreeing spots. These counts describe this generated
sample and this run, rather than an accuracy measure.

## Actual prompt to Codex

> Read SKILL.md and LINUX_QUICKSTART.md. Verify the saved run behind results/paper.md before reuse: source SHA-256, successful status, producing engines, page coverage, nonempty Markdown and block evidence. Report the equation (2) disagreement on page 1 and give the command to open the local reader. Keep scientific choices and approvals with the human reviewer. Use relative paths, do not change files, do not extract again, and limit the handoff to 120 words.

## Actual Codex response excerpt

The following wording is unchanged. The video abbreviates its long source
hash and run identifier. The final command in the original response used
the machine's local interpreter path; the portable reader command is above.

Verified `results/paper.md` against `run.json` in run `20261208T134928.080067Z-30803b3fc5454298a13d8f998eb2832a`. Status `succeeded`. MinerU produced the primary draft and Marker produced an alternative. Both Markdown readings are nonempty. The run covers the entire one-page PDF, with 20 blocks in `results/paper.blocks.json`.

Source SHA-256 `17e8f830b506127e6d604d5087dac3ba74ee838f32df58515365b0b0bdd89189`

Page 1, equation (2) is disputed. MinerU shows only ψₙᵃ and drops the ket delimiters. Marker shows a two-row column with ψₙᵃ and ψₙᵇ and includes |χ⟩ and |0⟩. Scientific choices and section approvals remain pending with the human reviewer.

## Reader actions

1. Open the completed run and check the title and fixture author against the PDF.
2. Approve that title section only. The other three sections remain pending.
3. Hide the outline, select equation (2), and zoom the source pane to 150%.
4. Open **Readings** and inspect the differing MinerU and Marker expressions.
5. Press **Enter**, enter the source-checked LaTeX below, inspect its preview,
   then choose **Save reading**.
6. Press **Ctrl+Z** outside the editor to undo the saved edit.
7. Open **Readings** again and choose **Use this reading** for Marker after
   checking it against the source.
8. Open **Export**. The draft is available, while the reviewed ZIP still
   requires approval of every section. The demonstration ends with those
   sections pending; it does not claim a fully reviewed export.

```latex
|\chi\rangle = \sum_{n=1}^{L} \left( a_n^\dagger \;\; b_n^\dagger \right)
\begin{pmatrix} \psi_n^a \\ \psi_n^b \end{pmatrix} |0\rangle \tag{2}
```

Sample source: [`F01_formulas.pdf`](../../tests/fixtures/pdf/F01_formulas.pdf).
Source SHA-256: `17e8f830b506127e6d604d5087dac3ba74ee838f32df58515365b0b0bdd89189`.
