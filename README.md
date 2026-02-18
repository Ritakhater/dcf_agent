# IR PDF Crawler - Credit Acceptance Corporation

A CLI tool that crawls the Credit Acceptance Corporation Investor Relations website, discovers all available PDF filings (10-K, 10-Q, proxy statements, earnings releases, presentations), and downloads them locally.

## Features

- **BFS Crawling**: Crawls HTML pages from seed URL with configurable max-depth and max-pages
- **PDF Discovery**: Detects PDFs via `.pdf` extension, `/static-files/` URLs, and `type="application/pdf"` attributes
- **Deduplication**: URL-level and SHA256 hash-based duplicate detection
- **Validation**: Validates PDFs using Content-Type headers and magic bytes (`%PDF-`)
- **Filing Classification**: Automatically categorizes files as 10-K, 10-Q, Proxy, Earnings, Presentation, or Other
- **Manifest Generation**: Writes `manifest.json` with download results and metadata
- **Console Summary**: Displays pages visited, PDFs found/downloaded, failures, and breakdown by type

## Setup

```bash
python -m venv .venv

# Windows:
.venv\Scripts\activate

# Linux/Mac:
source .venv/bin/activate

pip install -r requirements.txt
```

## Usage

```bash
# Default crawl (max-depth=3, max-pages=100)
python main.py

# Custom settings
python main.py --max-depth 5 --max-pages 200 --rate-limit 0.5

# Show all options
python main.py --help
```

### CLI Options

| Option | Default | Description |
|--------|---------|-------------|
| `--url, -u` | https://www.ir.creditacceptance.com | Seed URL |
| `--max-depth, -d` | 3 | Maximum crawl depth |
| `--max-pages, -p` | 100 | Maximum pages to visit |
| `--output, -o` | outputs/pdfs | PDF output directory |
| `--manifest, -m` | outputs/manifest.json | Manifest file path |
| `--rate-limit, -r` | 1.0 | Delay between requests (seconds) |
| `--timeout, -t` | 30 | Request timeout (seconds) |
| `--verbose, -v` | - | Enable debug logging |
| `--quiet, -q` | - | Suppress output except errors |

## Output

### PDFs
Downloaded to `outputs/pdfs/` with SHA256-based filenames (e.g., `a7de88cecf51d1ae.pdf`)

### Manifest Schema
```json
{
  "source_url": "https://...",
  "local_path": "outputs/pdfs/abc123.pdf",
  "downloaded_at": "2026-02-18T06:00:00+00:00",
  "http_status": 200,
  "filing_type": "10-K",
  "sha256": "a7de88cecf51d1ae...",
  "content_length": 179914,
  "error": null
}
```

## Project Structure

```
├── main.py              # CLI entry point
├── requirements.txt     # Dependencies (curl_cffi, beautifulsoup4, lxml)
├── scraper/
│   ├── __init__.py
│   └── ir_crawler.py    # Core crawler module
└── outputs/
    ├── pdfs/            # Downloaded PDFs
    └── manifest.json    # Download results
```
