#!/usr/bin/env python3
"""
IR PDF Crawler CLI

A command-line tool to crawl Credit Acceptance IR website and download PDF filings.

Usage:
    python main.py [OPTIONS]

Examples:
    python main.py
    python main.py --max-depth 5 --max-pages 200
    python main.py --rate-limit 2.0
"""

import argparse
import sys
import logging

from scraper.ir_crawler import IRCrawler, CrawlerConfig


def parse_args() -> argparse.Namespace:
    """Parse command-line arguments."""
    parser = argparse.ArgumentParser(
        prog="ir-pdf-crawler",
        description="Crawl Investor Relations websites and download PDF filings.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  %(prog)s
      Crawl ir.creditacceptance.com with default settings

  %(prog)s --max-depth 5 --max-pages 200
      Increase crawl depth and page limit

  %(prog)s --url https://ir.example.com --output ./downloads
      Crawl a different IR site and save to custom directory

  %(prog)s --rate-limit 2.0 --verbose
      Slower crawling with verbose logging
        """
    )

    parser.add_argument(
        "--url", "-u",
        type=str,
        default="https://www.ir.creditacceptance.com",
        help="Seed URL to start crawling (default: https://www.ir.creditacceptance.com)"
    )

    parser.add_argument(
        "--max-depth", "-d",
        type=int,
        default=3,
        help="Maximum link depth to follow from seed URL (default: 3)"
    )

    parser.add_argument(
        "--max-pages", "-p",
        type=int,
        default=100,
        help="Maximum number of pages to visit (default: 100)"
    )

    parser.add_argument(
        "--output", "-o",
        type=str,
        default="outputs/pdfs",
        help="Directory to save downloaded PDFs (default: outputs/pdfs)"
    )

    parser.add_argument(
        "--manifest", "-m",
        type=str,
        default="outputs/manifest.json",
        help="Path for the manifest JSON file (default: outputs/manifest.json)"
    )

    parser.add_argument(
        "--rate-limit", "-r",
        type=float,
        default=1.0,
        help="Delay between requests in seconds (default: 1.0)"
    )

    parser.add_argument(
        "--timeout", "-t",
        type=int,
        default=30,
        help="Request timeout in seconds (default: 30)"
    )

    parser.add_argument(
        "--domains",
        type=str,
        nargs="+",
        default=None,
        help="Additional allowed domains to crawl"
    )

    parser.add_argument(
        "--verbose", "-v",
        action="store_true",
        help="Enable verbose/debug logging"
    )

    parser.add_argument(
        "--quiet", "-q",
        action="store_true",
        help="Suppress all output except errors and final summary"
    )

    return parser.parse_args()


def setup_logging(verbose: bool = False, quiet: bool = False) -> None:
    """Configure logging based on verbosity settings."""
    if quiet:
        level = logging.ERROR
    elif verbose:
        level = logging.DEBUG
    else:
        level = logging.INFO

    logging.basicConfig(
        level=level,
        format="%(asctime)s - %(levelname)s - %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        force=True
    )


def extract_domain(url: str) -> str:
    """Extract domain from URL."""
    from urllib.parse import urlparse
    parsed = urlparse(url)
    return parsed.netloc


def main() -> int:
    """Main entry point for the CLI."""
    args = parse_args()

    # Setup logging
    setup_logging(verbose=args.verbose, quiet=args.quiet)
    logger = logging.getLogger(__name__)

    # Build allowed domains list
    seed_domain = extract_domain(args.url)
    allowed_domains = [seed_domain]
    
    # Add www. variant if not present
    if not seed_domain.startswith("www."):
        allowed_domains.append(f"www.{seed_domain}")
    else:
        allowed_domains.append(seed_domain[4:])  # Remove www.
    
    # Add any extra domains specified
    if args.domains:
        allowed_domains.extend(args.domains)

    # Create configuration
    config = CrawlerConfig(
        seed_url=args.url,
        max_depth=args.max_depth,
        max_pages=args.max_pages,
        output_dir=args.output,
        manifest_path=args.manifest,
        rate_limit_delay=args.rate_limit,
        request_timeout=args.timeout,
        allowed_domains=list(set(allowed_domains)),
    )

    logger.info("=" * 60)
    logger.info("IR PDF Crawler")
    logger.info("=" * 60)
    logger.info(f"Seed URL:      {config.seed_url}")
    logger.info(f"Max Depth:     {config.max_depth}")
    logger.info(f"Max Pages:     {config.max_pages}")
    logger.info(f"Output Dir:    {config.output_dir}")
    logger.info(f"Rate Limit:    {config.rate_limit_delay}s")
    logger.info(f"Domains:       {', '.join(config.allowed_domains)}")
    logger.info("=" * 60)

    try:
        # Create and run crawler
        crawler = IRCrawler(config)
        stats = crawler.run()

        # Return exit code based on results
        if stats.pdfs_downloaded > 0:
            return 0  # Success
        elif stats.pdfs_discovered > 0 and stats.pdfs_downloaded == 0:
            logger.warning("PDFs were discovered but none could be downloaded")
            return 1
        else:
            logger.warning("No PDFs were discovered")
            return 1

    except KeyboardInterrupt:
        logger.info("\nCrawl interrupted by user")
        return 130  # Standard exit code for SIGINT

    except Exception as e:
        logger.error(f"Crawler failed with error: {e}")
        if args.verbose:
            import traceback
            traceback.print_exc()
        return 1


if __name__ == "__main__":
    sys.exit(main())
