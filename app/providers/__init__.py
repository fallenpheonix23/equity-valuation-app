"""Data providers.

A ``DataProvider`` abstract interface (base.py) with concrete adapters:
EdgarProvider (fundamentals) and YFinanceProvider (market data, price history).
All adapters emit the single normalized schema in ``app.schema`` so adding new
sources later (TwelveData/Finnhub/FMP) requires no engine changes.

Implemented in build steps 2 (EDGAR) and 3 (yfinance).
"""
