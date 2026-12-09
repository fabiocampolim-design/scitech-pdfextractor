# Installing the tested Linux CPU stack

The maintained backend is MinerU 3.4.5 `pipeline`. The conda file pins the
tested Python 3.11, MinerU, six, NumPy, PyMuPDF and CPU PyTorch versions;
installing unpinned `mineru[core]` can select an incompatible major release.
The recipe below describes the tested components. Dependency resolution and
live extraction were checked; a clean conda installation on another machine
has not been certified. Model directories should remain immutable after
provisioning: retry/checkpoint identities hash configuration and relevant
environment settings, rather than reading every model weight on every request.

## Launcher and MinerU

From the checkout root, create a small launcher environment and choose a
durable data location outside the Git tree:

```bash
PDFEXTRACT_HOME="$PWD"
PDFEXTRACT_DATA="$HOME/bulk/pdfextractor"
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
PDFEXTRACT_PY="$PDFEXTRACT_HOME/.venv/bin/python"
mkdir -p "$PDFEXTRACT_DATA/envs" "$PDFEXTRACT_DATA/models" "$PDFEXTRACT_DATA/runtime"
conda env create --prefix "$PDFEXTRACT_DATA/envs/mineru" -f pipeline/environment.yml
PDFEXTRACT_HF="$PDFEXTRACT_DATA/envs/mineru/bin/hf"
```

The explicit `six==1.17.0` covers an import required by the tested MinerU
stack. NumPy is also a declared MinerU dependency. The pinned CPU recipe is
for x86-64 Linux; GPU wheels require a separately verified installation.

The MinerU download helper supports
`mineru-models-download --source huggingface --model_type pipeline`, but
does not pin a model revision. To reproduce the tested snapshot, use the
`hf` executable from an environment with `huggingface-hub` installed:

```bash
"$PDFEXTRACT_HF" download opendatalab/PDF-Extract-Kit-1.0 \
  --revision ed6b654c018d742e65a17671e379c5e6ecc87ec9 \
  --include 'models/**' --local-dir "$PDFEXTRACT_DATA/models/mineru"
```

Create a `mineru.json` outside the checkout with this structure, replacing
the absolute model path:

```json
{"models-dir": {"pipeline": "/absolute/durable/data/models/mineru"}}
```

Copy `engines.toml` to `~/.config/pdfextractor/engines.toml` (or the
`pdfextractor` directory under an absolute `XDG_CONFIG_HOME`). The shipped
file has an example `[python]` table. Set its `pdfextract` interpreter to
the new MinerU environment. Add an `[engines.environment]` table to the MinerU entry, before
its benchmark table, set:

```toml
MINERU_MODEL_SOURCE = "local"
MINERU_TOOLS_CONFIG_JSON = "/absolute/durable/data/mineru.json"
CUDA_VISIBLE_DEVICES = ""
```

A relative `MINERU_TOOLS_CONFIG_JSON` is resolved against the effective user
home, matching MinerU. Prefer an absolute path. For an inherited variable
outside the recognized vendor/runtime settings, list its name in the engine's
`identity_environment` array; saved identities hash the value. Marker health
checks bypass HTTP proxies and verify ownership of the local listener through
Linux `/proc` before sending extraction requests.

Quick can share this environment. To configure a registered MinerU language,
retry count or omitted block output, append the adapter's `--lang LANGUAGE`,
`--retries N` or `--no-blocks` options to its registry command. Direct-only
extractor flags remain rejected on registry runs; settings belong to the
registered command.

## Optional Docling

Use a separate Python 3.11 environment with `docling==2.120.1`,
`rapidocr==3.9.2`, `torch==2.13.0+cpu` and `torchvision==0.28.0+cpu`.
The CPU wheels are available from `https://download.pytorch.org/whl/cpu`.
Set `[python].pdfx-docling` to that environment's interpreter.

```bash
python3.11 -m venv "$PDFEXTRACT_DATA/envs/docling"
"$PDFEXTRACT_DATA/envs/docling/bin/python" -m pip install \
  --extra-index-url https://download.pytorch.org/whl/cpu \
  docling==2.120.1 rapidocr==3.9.2 torch==2.13.0+cpu torchvision==0.28.0+cpu
```

Its installed model CLI supports:

```bash
"$PDFEXTRACT_DATA/envs/docling/bin/python" -m docling.cli.models download \
  --output-dir "$PDFEXTRACT_DATA/models/docling" layout tableformer rapidocr
```

Append `--artifacts-path /absolute/durable/data/models/docling` to its
registry command for that downloaded layout. The tested Hugging Face model
revisions were `docling-project/docling-layout-heron` at
`8f39ad3c0b4c58e9c2d2c84a38465abf757272d8` and
`docling-project/docling-models` at
`fc0f2d45e2218ea24bce5045f58a389aed16dc23` (v2.3.0). Keep the downloader's
directory layout and RapidOCR files together. Formula enrichment is disabled
in the shipped CPU command; compare formulas with another engine.

## Optional Marker fast mode

Use a separate Python 3.11 environment with `marker-pdf==2.0.0`,
`surya-ocr==0.22.1` and the same tested CPU PyTorch versions. Set
`[python].pdfx-marker` to its interpreter. The shipped command invokes
`tools/marker_service.py`, which starts layout, OCR-error and llama.cpp
services on private loopback ports for the current extraction, waits for
health checks and stops only its own children. Logs stay in the engine run.

```bash
python3.11 -m venv "$PDFEXTRACT_DATA/envs/marker"
"$PDFEXTRACT_DATA/envs/marker/bin/python" -m pip install \
  --extra-index-url https://download.pytorch.org/whl/cpu \
  marker-pdf==2.0.0 surya-ocr==0.22.1 torch==2.13.0+cpu torchvision==0.28.0+cpu
```

Provision the tested model revisions:

```bash
marker_models="$PDFEXTRACT_DATA/models/marker"
"$PDFEXTRACT_HF" download datalab-to/surya-ocr-2-gguf \
  --revision 9e84705eba309a1db6799078fb55566bade873c2 \
  --local-dir "$marker_models/gguf" --include surya-2.gguf surya-2-mmproj.gguf
"$PDFEXTRACT_HF" download datalab-to/surya_layout2 \
  --revision 0aee81d5fd9275c0582e545bf3a56944b1e75679 \
  --local-dir "$marker_models/layout"
ocr="$marker_models/cache/ocr_error_detection/2025_02_18"
mkdir -p "$ocr"
for file in manifest.json model.safetensors tokenizer_config.json special_tokens_map.json \
            config.json tokenizer.json README.md vocab.txt .gitattributes; do
  curl -fL "https://models.datalab.to/ocr_error_detection/2025_02_18/$file" -o "$ocr/$file"
done
(cd "$ocr" && sha256sum -c "$PDFEXTRACT_HOME/docs/marker-ocr-error.sha256")
```

The tested llama.cpp binary is release `b12774`, archive
[`llama-b12774-bin-ubuntu-x64.tar.gz`](https://github.com/ggml-org/llama.cpp/releases/download/b12774/llama-b12774-bin-ubuntu-x64.tar.gz).
Extract the whole archive under the durable runtime directory, preserving
the libraries beside `llama-server`. In the registry's `[paths]`, set
`llama_server` to that executable and `marker_models` to the provisioned root.
Neither a server binary nor downloaded weights belong in a temporary directory.
Model weights retain their upstream licences; they are not bundled here.

The service CLI accepts `--llama-server`, `--models`, `--threads` (2),
`--startup-timeout` (120 seconds per service), `--timeout` (3600 total), then
`--` and the `marker_single` command. Normal extraction uses the registry
wrapper automatically. Missing model files or an unavailable service produce
a failed attempt with logs.

## Verify the configured route

```bash
"$PDFEXTRACT_PY" tools/engines.py
"$PDFEXTRACT_PY" pipeline/extract.py tests/fixtures/pdf/F01_formulas.pdf \
  --engines mineru --keep-raw --out extracted
"$PDFEXTRACT_PY" pipeline/review.py extracted/F01_formulas.md
```

For direct mode, activate the MinerU environment and run
`python pipeline/extract.py --selftest`. This verifies that interpreter's
matching executable, rather than certifying every registered engine. The
launcher and registered interpreter metadata are labeled separately in logs.

Install Pandoc, pdfLaTeX, XeLaTeX, Linux bubblewrap and TeX's `standalone`/
`preview` packages to exercise compiler validation. Then run the suite with
the launcher Python; [the release recipe](LINUX_CPU_TEST.md#repeating-the-test)
checks all four engines on the controlled five-PDF set.
