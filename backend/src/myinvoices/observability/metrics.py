"""Prometheus metrics, kept in a per-app registry so tests and multiple apps never clash."""

from prometheus_client import (
    CollectorRegistry,
    Counter,
    Gauge,
    Histogram,
    generate_latest,
)
from prometheus_client.gc_collector import GCCollector
from prometheus_client.platform_collector import PlatformCollector
from prometheus_client.process_collector import ProcessCollector

from myinvoices.observability.domain_metrics import DomainCollector, SessionFactoryGetter

# Buckets tuned for a local app: most requests should land well under 250 ms.
LATENCY_BUCKETS = (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0)


# Web vitals in seconds (CLS unitless): buckets follow the "good / needs improvement / poor" limits.
VITAL_BUCKETS: dict[str, tuple[float, ...]] = {
    "lcp": (0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 4.0, 6.0),
    "fcp": (0.3, 0.6, 1.0, 1.8, 3.0, 5.0),
    "inp": (0.05, 0.1, 0.2, 0.35, 0.5, 1.0),
    "cls": (0.01, 0.05, 0.1, 0.25, 0.5),
    "ttfb": (0.05, 0.1, 0.2, 0.5, 0.8, 1.8),
}
MAX_VITAL = {"lcp": 60.0, "fcp": 60.0, "inp": 60.0, "cls": 20.0, "ttfb": 60.0}


class Metrics:
    def __init__(self, version: str) -> None:
        self.registry = CollectorRegistry()
        ProcessCollector(registry=self.registry)
        PlatformCollector(registry=self.registry)
        GCCollector(registry=self.registry)

        self.requests = Counter(
            "http_requests_total",
            "HTTP requests by method, route template and status",
            ["method", "route", "status"],
            registry=self.registry,
        )
        self.duration = Histogram(
            "http_request_duration_seconds",
            "HTTP request duration by method and route template",
            ["method", "route"],
            buckets=LATENCY_BUCKETS,
            registry=self.registry,
        )
        self.in_progress = Gauge(
            "http_requests_in_progress",
            "HTTP requests currently being handled",
            registry=self.registry,
        )
        build_info = Gauge(
            "myinvoices_build_info",
            "Build information (value is always 1)",
            ["version"],
            registry=self.registry,
        )
        build_info.labels(version=version).set(1)

        # Browser Web Vitals reported by the beacon (seconds, CLS is unitless).
        self.vitals = {
            name: Histogram(
                f"web_vitals_{name}",
                f"Browser {name.upper()} reported by the page beacon",
                ["page"],
                buckets=buckets,
                registry=self.registry,
            )
            for name, buckets in VITAL_BUCKETS.items()
        }

    def bind_domain(self, get_session_factory: SessionFactoryGetter) -> None:
        """Expose business metrics read from the database at scrape time."""
        self.registry.register(DomainCollector(get_session_factory))

    def observe_vital(self, name: str, page: str, value: float) -> bool:
        """Record one web-vital sample; False when the name is unknown or the value implausible."""
        histogram = self.vitals.get(name)
        if histogram is None or not 0 <= value <= MAX_VITAL[name]:
            return False
        histogram.labels(page=page).observe(value)
        return True

    def render(self) -> bytes:
        return generate_latest(self.registry)
