"""
IR Website PDF Crawler - Downloads PDF filings from Credit Acceptance IR website.

Uses curl_cffi for TLS fingerprint impersonation to bypass bot protection.
"""

import os
import re
import json
import time
import hashlib
import logging
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from typing import Optional, Set, Dict, List, Tuple
from urllib.parse import urljoin, urlparse
from collections import deque

from curl_cffi import requests as curl_requests
from bs4 import BeautifulSoup

# Configure logging
logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
logger = logging.getLogger(__name__)


@dataclass
class CrawlerConfig:
    """Configuration for the IR crawler."""
    seed_url: str = "https://www.ir.creditacceptance.com"
    max_depth: int = 3
    max_pages: int = 100
    output_dir: str = "outputs/pdfs"
    manifest_path: str = "outputs/manifest.json"
    rate_limit_delay: float = 1.0
    request_timeout: int = 30
    allowed_domains: List[str] = field(default_factory=lambda: [
        "www.ir.creditacceptance.com",
        "ir.creditacceptance.com",
    ])


@dataclass
class PDFRecord:
    """Record of a downloaded PDF file."""
    source_url: str
    local_path: Optional[str]
    downloaded_at: str
    http_status: Optional[int]
    filing_type: str
    sha256: Optional[str]
    content_length: Optional[int]
    error: Optional[str] = None


@dataclass
class CrawlStats:
    """Statistics for the crawl operation."""
    pages_visited: int = 0
    pdfs_discovered: int = 0
    pdfs_downloaded: int = 0
    pdfs_failed: int = 0
    pdfs_duplicate: int = 0
    filing_type_counts: Dict[str, int] = field(default_factory=dict)
    failures: List[str] = field(default_factory=list)

    def add_filing_type(self, filing_type: str):
        self.filing_type_counts[filing_type] = self.filing_type_counts.get(filing_type, 0) + 1

    def add_failure(self, url: str, reason: str):
        self.failures.append(f"{url}: {reason}")


class IRCrawler:
    """Crawler for Investor Relations websites to download PDF filings."""

    def __init__(self, config: CrawlerConfig):
        self.config = config
        self.visited_urls: Set[str] = set()
        self.pdf_urls: Set[str] = set()
        self.pdf_contexts: Dict[str, str] = {}  # URL -> link text context
        self.downloaded_hashes: Set[str] = set()
        self.records: List[PDFRecord] = []
        self.stats = CrawlStats()

        # Clean output directory (fresh start each run)
        self._clean_output_dir()
        
        # Ensure output directories exist
        os.makedirs(self.config.output_dir, exist_ok=True)
        manifest_dir = os.path.dirname(self.config.manifest_path)
        if manifest_dir:
            os.makedirs(manifest_dir, exist_ok=True)

    def _clean_output_dir(self):
        """Remove existing PDFs and manifest for a fresh run."""
        import shutil
        if os.path.exists(self.config.output_dir):
            shutil.rmtree(self.config.output_dir)
            logger.info(f"Cleaned output directory: {self.config.output_dir}")
        if os.path.exists(self.config.manifest_path):
            os.remove(self.config.manifest_path)
            logger.info(f"Removed old manifest: {self.config.manifest_path}")

    def _normalize_url(self, url: str) -> str:
        """Normalize URL by removing fragments."""
        parsed = urlparse(url)
        return f"{parsed.scheme}://{parsed.netloc}{parsed.path}"

    def _is_allowed_domain(self, url: str) -> bool:
        """Check if URL is within allowed domain scope."""
        parsed = urlparse(url)
        return parsed.netloc in self.config.allowed_domains

    def _is_pdf_url(self, url: str, tag=None) -> bool:
        """Check if URL points to a PDF file."""
        url_lower = url.lower()
        
        # Check .pdf extension
        if url_lower.endswith(".pdf"):
            return True
        
        # Check /static-files/ pattern (common in IR sites)
        if "/static-files/" in url_lower:
            return True
        
        # Check tag type attribute
        if tag and tag.get("type") == "application/pdf":
            return True
        
        return False

    def _classify_filing_type(self, url: str, context: str = "") -> str:
        """Classify the filing type based on URL and context."""
        # Combine URL and context for pattern matching
        text = f"{url} {context}".lower()
        
        patterns = [
            # SEC Annual Reports
            (r"10-?k|10k|form\s*10-?k|annual.?report", "10-K"),
            # SEC Quarterly Reports  
            (r"10-?q|10q|form\s*10-?q|quarterly.?report", "10-Q"),
            # Proxy statements
            (r"proxy|def.?14|defa14|def14a|annual.?meeting|shareholder.?meeting", "Proxy"),
            # Earnings releases (prioritize over 8-K for earnings)
            (r"earnings|financial.?results|quarterly.?results|press.?release.*quarter", "Earnings"),
            # 8-K current reports (after earnings check)
            (r"8-?k|form\s*8-?k|current.?report", "Earnings"),
            # Presentations and investor materials
            (r"presentation|investor.?day|slides|deck|conference|roadshow", "Presentation"),
            # Transcripts
            (r"transcript|call.?transcript", "Earnings"),
            # Shareholder letters
            (r"shareholder.?letter|letter.?to.?shareholders", "Presentation"),
        ]
        
        for pattern, filing_type in patterns:
            if re.search(pattern, text):
                return filing_type
        
        return "Other"

    def _validate_pdf(self, content: bytes, content_type: str) -> bool:
        """Validate that content is a valid PDF."""
        # Check Content-Type header
        if content_type and "application/pdf" in content_type.lower():
            return True
        
        # Check PDF magic bytes
        if content[:5] == b"%PDF-":
            return True
        
        return False

    def _calculate_sha256(self, content: bytes) -> str:
        """Calculate SHA256 hash of content."""
        return hashlib.sha256(content).hexdigest()

    def _iso_now(self) -> str:
        """Get current timestamp in ISO 8601 format."""
        return datetime.now(timezone.utc).isoformat()

    def _rate_limit(self):
        """Apply rate limiting delay."""
        time.sleep(self.config.rate_limit_delay)

    def _fetch_page(self, url: str) -> Tuple[Optional[str], int]:
        """Fetch a page using curl_cffi with browser impersonation."""
        try:
            response = curl_requests.get(
                url,
                impersonate="chrome",
                timeout=self.config.request_timeout,
                allow_redirects=True
            )
            return response.text, response.status_code
        except Exception as e:
            logger.warning(f"Failed to fetch {url}: {e}")
            return None, 0

    def _extract_links(self, html: str, base_url: str) -> Tuple[Set[str], Set[str]]:
        """Extract internal links and PDF links from HTML."""
        soup = BeautifulSoup(html, "html.parser")
        internal_links = set()
        pdf_links = set()

        for tag in soup.find_all("a", href=True):
            href = tag["href"].strip()
            
            # Skip empty, javascript, and mailto links
            if not href or href.startswith(("javascript:", "mailto:", "tel:", "#")):
                continue
            
            # Resolve relative URLs
            full_url = urljoin(base_url, href)
            normalized_url = self._normalize_url(full_url)
            
            # Check if it's a PDF
            if self._is_pdf_url(normalized_url, tag):
                pdf_links.add(normalized_url)
                # Capture context: link text + parent text + title attribute
                link_text = tag.get_text(strip=True)
                title = tag.get("title", "")
                # Get parent text for context
                parent = tag.find_parent()
                parent_text = parent.get_text(strip=True)[:200] if parent else ""
                context = f"{link_text} {title} {parent_text}"
                # Store context for later classification
                if normalized_url not in self.pdf_contexts:
                    self.pdf_contexts[normalized_url] = context
            # Check if it's an internal link to crawl
            elif self._is_allowed_domain(normalized_url):
                internal_links.add(normalized_url)

        return internal_links, pdf_links

    def crawl(self) -> None:
        """Perform BFS crawl starting from seed URL."""
        logger.info(f"Starting crawl from {self.config.seed_url}")
        
        # BFS queue: (url, depth)
        queue = deque([(self.config.seed_url, 0)])
        
        while queue and self.stats.pages_visited < self.config.max_pages:
            url, depth = queue.popleft()
            
            # Skip if already visited or exceeds max depth
            if url in self.visited_urls:
                continue
            if depth > self.config.max_depth:
                continue
            
            self.visited_urls.add(url)
            self.stats.pages_visited += 1
            
            logger.info(f"[{self.stats.pages_visited}/{self.config.max_pages}] "
                       f"Crawling (depth={depth}): {url}")
            
            # Fetch page
            html_content, status_code = self._fetch_page(url)
            if not html_content:
                continue
            
            # Extract links
            internal_links, pdf_links = self._extract_links(html_content, url)
            
            # Add PDF links to collection
            new_pdfs = pdf_links - self.pdf_urls
            self.pdf_urls.update(pdf_links)
            if new_pdfs:
                logger.info(f"  Found {len(new_pdfs)} new PDF links")
            
            # Queue internal links for crawling
            for link in internal_links:
                if link not in self.visited_urls:
                    queue.append((link, depth + 1))
            
            self._rate_limit()
        
        self.stats.pdfs_discovered = len(self.pdf_urls)
        logger.info(f"Crawl complete. Pages visited: {self.stats.pages_visited}, "
                   f"PDFs discovered: {self.stats.pdfs_discovered}")

    def download_pdfs(self) -> None:
        """Download all discovered PDFs."""
        logger.info(f"Starting download of {len(self.pdf_urls)} PDFs")
        
        for i, url in enumerate(self.pdf_urls, 1):
            logger.info(f"[{i}/{len(self.pdf_urls)}] Downloading: {url}")
            record = self._download_pdf(url)
            self.records.append(record)
            
            if record.error:
                self.stats.pdfs_failed += 1
                self.stats.add_failure(url, record.error)
            elif record.sha256 and record.local_path:
                self.stats.pdfs_downloaded += 1
                self.stats.add_filing_type(record.filing_type)
            
            self._rate_limit()

    def _download_pdf(self, url: str) -> PDFRecord:
        """Download a single PDF file."""
        context = self.pdf_contexts.get(url, "")
        filing_type = self._classify_filing_type(url, context)
        
        try:
            response = curl_requests.get(
                url,
                impersonate="chrome",
                timeout=self.config.request_timeout,
                allow_redirects=True
            )
            
            http_status = response.status_code
            
            if response.status_code != 200:
                return PDFRecord(
                    source_url=url,
                    local_path=None,
                    downloaded_at=self._iso_now(),
                    http_status=http_status,
                    filing_type=filing_type,
                    sha256=None,
                    content_length=None,
                    error=f"HTTP {response.status_code}"
                )
            
            content = response.content
            content_type = response.headers.get("Content-Type", "")
            
            # Validate PDF
            if not self._validate_pdf(content, content_type):
                return PDFRecord(
                    source_url=url,
                    local_path=None,
                    downloaded_at=self._iso_now(),
                    http_status=http_status,
                    filing_type=filing_type,
                    sha256=None,
                    content_length=len(content),
                    error="Invalid PDF: failed Content-Type and magic bytes validation"
                )
            
            # Calculate hash
            sha256_hash = self._calculate_sha256(content)
            
            # Check for duplicate
            if sha256_hash in self.downloaded_hashes:
                self.stats.pdfs_duplicate += 1
                logger.info(f"  Skipping duplicate (hash: {sha256_hash[:12]})")
                return PDFRecord(
                    source_url=url,
                    local_path=None,
                    downloaded_at=self._iso_now(),
                    http_status=http_status,
                    filing_type=filing_type,
                    sha256=sha256_hash,
                    content_length=len(content),
                    error="Duplicate file (same SHA256 hash)"
                )
            
            self.downloaded_hashes.add(sha256_hash)
            
            # Generate filename and save
            filename = f"{sha256_hash[:16]}.pdf"
            local_path = os.path.join(self.config.output_dir, filename)
            
            with open(local_path, "wb") as f:
                f.write(content)
            
            logger.info(f"  Saved: {filename} ({len(content)} bytes, type: {filing_type})")
            
            return PDFRecord(
                source_url=url,
                local_path=local_path,
                downloaded_at=self._iso_now(),
                http_status=http_status,
                filing_type=filing_type,
                sha256=sha256_hash,
                content_length=len(content),
                error=None
            )
            
        except Exception as e:
            return PDFRecord(
                source_url=url,
                local_path=None,
                downloaded_at=self._iso_now(),
                http_status=None,
                filing_type=filing_type,
                sha256=None,
                content_length=None,
                error=str(e)
            )

    def write_manifest(self) -> None:
        """Write manifest.json with all records."""
        manifest = {
            "seed_url": self.config.seed_url,
            "run_at": self._iso_now(),
            "config": {
                "max_depth": self.config.max_depth,
                "max_pages": self.config.max_pages,
            },
            "stats": {
                "pages_visited": self.stats.pages_visited,
                "pdfs_discovered": self.stats.pdfs_discovered,
                "pdfs_downloaded": self.stats.pdfs_downloaded,
                "pdfs_failed": self.stats.pdfs_failed,
                "pdfs_duplicate": self.stats.pdfs_duplicate,
                "filing_type_breakdown": self.stats.filing_type_counts,
            },
            "records": [asdict(r) for r in self.records],
        }
        
        with open(self.config.manifest_path, "w", encoding="utf-8") as f:
            json.dump(manifest, f, indent=2)
        
        logger.info(f"Manifest written to {self.config.manifest_path}")

    def print_summary(self) -> None:
        """Print console summary of the crawl."""
        print("\n" + "=" * 60)
        print("                    CRAWLER SUMMARY")
        print("=" * 60)
        print(f"  Total pages visited:          {self.stats.pages_visited}")
        print(f"  PDFs discovered:              {self.stats.pdfs_discovered}")
        print(f"  PDFs successfully downloaded: {self.stats.pdfs_downloaded}")
        print(f"  PDFs skipped (duplicates):    {self.stats.pdfs_duplicate}")
        print(f"  Failures:                     {self.stats.pdfs_failed}")
        print("-" * 60)
        print("  Breakdown by Filing Type:")
        if self.stats.filing_type_counts:
            for filing_type, count in sorted(self.stats.filing_type_counts.items()):
                print(f"    {filing_type:<20} {count}")
        else:
            print("    (none)")
        
        if self.stats.failures:
            print("-" * 60)
            print("  Failures:")
            for failure in self.stats.failures[:10]:  # Show first 10
                print(f"    - {failure[:70]}...")
            if len(self.stats.failures) > 10:
                print(f"    ... and {len(self.stats.failures) - 10} more")
        
        print("=" * 60 + "\n")

    def run(self) -> CrawlStats:
        """Execute the full crawl and download workflow."""
        self.crawl()
        self.download_pdfs()
        self.write_manifest()
        self.print_summary()
        return self.stats
