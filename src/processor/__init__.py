"""
Signal processing modules.

- signal_processor: Stock news signal detection
- unified_processor: Combined stock + Polymarket processing
"""

from .signal_processor import StockSignalProcessor
from .unified_processor import UnifiedNewsProcessor, UnifiedConfig, ProcessingMode

__all__ = [
    "StockSignalProcessor",
    "UnifiedNewsProcessor",
    "UnifiedConfig",
    "ProcessingMode",
]
