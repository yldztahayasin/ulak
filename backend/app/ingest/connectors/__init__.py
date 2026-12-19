from app.ingest.connectors.base import Connector, ConnectorConfigError, ConnectorResult, FetchedItem, SourceSpec
from app.ingest.connectors.dvids import DVIDSConnector
from app.ingest.connectors.gdelt import GDELTDocConnector
from app.ingest.connectors.gdelt_events import GDELTEventsConnector
from app.ingest.connectors.rss import RSSConnector

REGISTRY: dict[str, Connector] = {
    c.key: c for c in (RSSConnector(), GDELTDocConnector(), GDELTEventsConnector(), DVIDSConnector())
}


def get_connector(key: str) -> Connector:
    try:
        return REGISTRY[key]
    except KeyError:
        raise ConnectorConfigError(f"connector not implemented: {key!r}") from None


__all__ = [
    "REGISTRY",
    "Connector",
    "ConnectorConfigError",
    "ConnectorResult",
    "FetchedItem",
    "SourceSpec",
    "get_connector",
]
