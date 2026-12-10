"""FastAPI application assembly."""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import etf_shares, market, pcr, scan, stocks, theme_ext, theme_node, themes, volatility

app = FastAPI(title="MarketLens API")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

for route_module in (pcr, market, scan, stocks, volatility, etf_shares, themes, theme_ext, theme_node):
    app.include_router(route_module.router)
