from abc import ABC, abstractmethod
from dataclasses import dataclass


class AdapterBlockedError(Exception):
    pass


class AdapterSchemaError(Exception):
    pass


@dataclass
class ProductHit:
    retailer: str
    product_id: str
    name: str
    price: float
    url: str
    image_url: str
    category: str
    available: bool


class RetailerAdapter(ABC):
    name: str

    @abstractmethod
    def search(self, keyword: str, category: str) -> list[ProductHit]:
        """Run one keyword search (paginated internally, max 2 pages),
        sleeping random.uniform(3,6) seconds before EVERY request.
        Must raise AdapterBlockedError on HTTP 403/429,
        AdapterSchemaError if expected JSON fields are missing."""
