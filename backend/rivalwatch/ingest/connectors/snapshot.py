"""UserSnapshotConnector: user-supplied text or .html. No network, no robots (the user supplied the content)."""
from __future__ import annotations

from ..clean import html_to_markdown
from ..models import CollectionStatus, RawDocument, SourceType, make_doc


class UserSnapshotConnector:
    source_type = SourceType.USER_SNAPSHOT

    def collect(self, competitor_id: int | str, target: str, *, source_url: str = "user://snapshot") -> RawDocument:
        """`target` is pasted text or an HTML string."""
        if not target.strip():
            return make_doc(competitor_id, self.source_type, source_url, CollectionStatus.PARSE_ERROR,
                            metadata={"reason": "empty snapshot"})
        if "<" in target and ">" in target:  # looks like markup -> same cleaner as the web lane
            try:
                title, md = html_to_markdown(target)
            except Exception as e:  # noqa: BLE001
                return make_doc(competitor_id, self.source_type, source_url, CollectionStatus.PARSE_ERROR, raw=target,
                                metadata={"reason": f"parse failed: {type(e).__name__}"})
        else:
            title, md = "", "\n\n".join(p.strip() for p in target.splitlines() if p.strip())
        if not md:
            return make_doc(competitor_id, self.source_type, source_url, CollectionStatus.PARSE_ERROR, raw=target,
                            metadata={"reason": "no content after cleaning"})
        return make_doc(competitor_id, self.source_type, source_url, CollectionStatus.FETCHED, raw=target,
                        title=title, markdown=md, metadata={"provenance": "user_supplied"})
