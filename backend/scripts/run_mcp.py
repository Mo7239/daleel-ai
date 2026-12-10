"""Run one MCP server over streamable HTTP (local development).

    python -m scripts.run_mcp pricing
    python -m scripts.run_mcp catalog
    python -m scripts.run_mcp booking
    python -m scripts.run_mcp crm
    python -m scripts.run_mcp knowledge
"""
from __future__ import annotations

import argparse
import asyncio

from fastmcp import FastMCP
from qdrant_client import QdrantClient

from daleel.core.clock import SystemClock
from daleel.core.config import McpServer, Settings, get_settings
from daleel.core.hours import WorkingHours
from daleel.core.logging import configure_logging, get_logger
from daleel.db.session import Database
from daleel.mcp_servers.auth import AgentTokenVerifier
from daleel.mcp_servers.booking import build_booking_server
from daleel.mcp_servers.catalog import build_catalog_server
from daleel.mcp_servers.crm import build_crm_server
from daleel.mcp_servers.knowledge import build_knowledge_server
from daleel.mcp_servers.pricing import build_pricing_server
from daleel.rag import wiring
from daleel.services.booking import BookingService
from daleel.services.catalog import CatalogService
from daleel.services.crm import CrmService
from daleel.services.flat_inside import InsideDesk
from daleel.services.hot_lead import HotLeadEvaluator
from daleel.services.knowledge import KnowledgeService
from daleel.services.leads import ProjectDirectory
from daleel.services.listings import ListingService
from daleel.services.pricing import PricingService
from daleel.services.project_knowledge import ProjectKnowledge
from daleel.services.search_trail import SearchTrail
from daleel.services.tickets import TicketDesk

log = get_logger(__name__)


def build(server: McpServer, settings: Settings, db: Database, qdrant: QdrantClient | None = None) -> FastMCP:
    clock = SystemClock(settings.app.tz)
    auth = AgentTokenVerifier(settings.mcp)
    pricing = PricingService(db, clock)
    desk = TicketDesk(clock, settings.crm, WorkingHours.of(settings.booking))
    hot_leads = HotLeadEvaluator(db, clock, settings.crm, desk)
    projects = ProjectDirectory(db, settings.app.project_code)
    match server:
        case McpServer.PRICING:
            return build_pricing_server(pricing, auth=auth)
        case McpServer.CATALOG:
            catalog = CatalogService(db, pricing, projects)
            return build_catalog_server(catalog, ListingService(db, pricing, catalog), InsideDesk(db), auth=auth,
                                        trail=SearchTrail(db, clock))
        case McpServer.BOOKING:
            return build_booking_server(BookingService(db, clock, settings.booking, hot_leads=hot_leads), auth=auth)
        case McpServer.CRM:
            crm = CrmService(db, clock, projects, desk, hot_leads)
            return build_crm_server(crm, auth=auth)
        case McpServer.KNOWLEDGE if qdrant is not None:
            knowledge = KnowledgeService(db, clock, projects, wiring.vector_index(settings, qdrant), settings.rag,
                                         reranker=wiring.reranker(settings))
            scoped = ProjectKnowledge(db, clock, knowledge, CatalogService(db, pricing, projects))
            return build_knowledge_server(scoped, auth=auth)
        case _:
            raise SystemExit(f"'{server}' server is not built yet")


async def main(server: McpServer) -> None:
    settings = get_settings()
    configure_logging(settings)
    if len(settings.mcp.service_secret.get_secret_value()) < 32:
        raise SystemExit("MCP__SERVICE_SECRET is missing or shorter than 32 characters (see .env.example)")
    db = Database(settings.db)
    qdrant = wiring.qdrant_client(settings) if server is McpServer.KNOWLEDGE else None
    try:
        mcp = build(server, settings, db, qdrant)
        log.info("mcp_server_starting", server=server.value, url=settings.mcp.url(server))
        await mcp.run_async(transport="http", host=settings.mcp.host, port=settings.mcp.port(server),
                            show_banner=False)
    finally:
        if qdrant is not None:
            qdrant.close()
        await db.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("server", type=McpServer, choices=list(McpServer))
    asyncio.run(main(parser.parse_args().server))
