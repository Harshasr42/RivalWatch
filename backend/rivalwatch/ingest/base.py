from __future__ import annotations

from typing import Protocol

from .models import RawDocument, SourceType


class Connector(Protocol):
    source_type: SourceType

    def collect(self, competitor_id: int | str, target: str) -> RawDocument:
        """Never raises for expected failures; they come back as a RawDocument with a non-FETCHED status."""
        ...


class ConnectorRegistry:
    def __init__(self) -> None:
        self._by_type: dict[SourceType, Connector] = {}

    def register(self, connector: Connector) -> None:
        self._by_type[connector.source_type] = connector

    def get(self, source_type: SourceType) -> Connector:
        try:
            return self._by_type[source_type]
        except KeyError:
            raise KeyError(f"no connector registered for {source_type}") from None

    def collect(self, competitor_id: int | str, source_type: SourceType, target: str) -> RawDocument:
        return self.get(source_type).collect(competitor_id, target)
