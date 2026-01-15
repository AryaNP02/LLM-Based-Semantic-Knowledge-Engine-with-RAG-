"""
Utilities Module - Helper Functions and Integrations

This module provides:
1. Crawler integration for knowledge base updates
2. Additional utility functions
"""

try:
    from .crawler_integration import CrawlerIntegration
except ImportError:
    from crawler_integration import CrawlerIntegration

__all__ = ['CrawlerIntegration']
