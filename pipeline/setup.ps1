# One-time setup for the pdfextract pipeline.
# Requires: Miniconda or Anaconda already installed and on PATH
# (or run this from an Anaconda Prompt / after `conda init`).

$ErrorActionPreference = "Stop"

Write-Host "Creating conda env 'pdfextract' from environment.yml ..."
conda env create -f environment.yml
if ($LASTEXITCODE -ne 0) {
    Write-Host "Env may already exist -- updating instead ..."
    conda env update -f environment.yml --prune
}

Write-Host "Verifying install ..."
conda run -n pdfextract python -c "import mineru, pymupdf4llm, pdfplumber; print('OK: mineru, pymupdf4llm, pdfplumber all importable')"

Write-Host ""
Write-Host "Setup complete. Try it:"
Write-Host "  conda activate pdfextract"
Write-Host "  python extract.py path\to\paper.pdf"
Write-Host ""
Write-Host "Note: MinerU downloads its OCR/layout model weights (a few hundred MB,"
Write-Host "from Hugging Face or ModelScope) on its first real run, not during setup."
Write-Host "Make sure there's an internet connection the first time you run extract.py"
Write-Host "for real (not just this import check)."
