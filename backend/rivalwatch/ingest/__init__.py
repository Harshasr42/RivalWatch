"""Multi-lane ingestion: connectors normalise every source into RawDocument; discovery finds the sources."""
from __future__ import annotations

import httpx

from ..collector import PoliteDelay, RobotsPolicy
from .base import Connector, ConnectorRegistry
from .connectors.ats import AtsJobsConnector
from .connectors.feed import RssChangelogConnector
from .connectors.snapshot import UserSnapshotConnector
from .connectors.web import Fetcher, WebPageConnector
from .discover import discover_competitor_sources
from .models import CollectionStatus, DiscoveredSource, DiscoveryReport, RawDocument, SourceType


def default_registry(fetch: Fetcher, http: httpx.Client, robots: RobotsPolicy, delay: PoliteDelay) -> ConnectorRegistry:
    reg = ConnectorRegistry()
    reg.register(WebPageConnector(fetch, robots, delay))
    reg.register(WebPageConnector(fetch, robots, delay, source_type=SourceType.SITEMAP_PAGE))
    reg.register(RssChangelogConnector(http, robots, delay))
    reg.register(AtsJobsConnector(http, robots, delay))
    reg.register(UserSnapshotConnector())
    return reg


__all__ = ["AtsJobsConnector", "CollectionStatus", "Connector", "ConnectorRegistry", "DiscoveredSource",
           "DiscoveryReport", "RawDocument", "RssChangelogConnector", "SourceType", "UserSnapshotConnector",
           "WebPageConnector", "default_registry", "discover_competitor_sources"]
