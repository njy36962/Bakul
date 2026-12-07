"""Read-only FastAPI transport; ingestion and publication are CLI-only processes."""

import logging
import time
from contextlib import asynccontextmanager
from datetime import date
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import Depends, FastAPI, Path, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import Field
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from bakul_bijak.config import Settings, malaysia_today
from bakul_bijak.database import make_engine
from bakul_bijak.logging_config import configure_logging
from bakul_bijak.price_service import PriceService, ReadError
from bakul_bijak.repository import PriceRepository
from services.api.model_performance import (
    PerformanceResponse,
    PerformanceSettings,
    read_performance,
)
from services.api.schemas import (
    BasketItemsResponse,
    BasketRequest,
    BasketResponse,
    CatalogueResponse,
    ErrorResponse,
    ForecastResponse,
    HistoryResponse,
    ItemDetailsResponse,
    LocationsResponse,
    PricesResponse,
    StatusResponse,
    StoreLocationsResponse,
)

LOG = logging.getLogger("bakul.api")


def get_service(request: Request):
    engine = request.app.state.engine
    with engine.connect().execution_options(isolation_level="REPEATABLE READ") as connection:
        with connection.begin():
            connection.execute(text("SET TRANSACTION READ ONLY"))
            yield PriceService(
                PriceRepository(connection), request.app.state.settings, request.app.state.today
            )


Service = Annotated[PriceService, Depends(get_service)]
DistrictQuery = Annotated[
    str,
    Query(
        min_length=1,
        max_length=80,
        pattern=r"^[a-zA-Z0-9-]+$",
        description="District or whole-state ID from the locations response.",
    ),
]
ItemCode = Annotated[int, Path(gt=0)]
BasketItemCode = Annotated[int, Field(gt=0, le=9007199254740991)]


def create_app(settings=None, *, engine=None, today=malaysia_today, performance_settings=None):
    configure_logging()
    settings = settings or Settings()
    owned_engine = engine is None
    engine = engine or make_engine(settings.database_url)

    @asynccontextmanager
    async def lifespan(_app):
        yield
        if owned_engine:
            engine.dispose()

    app = FastAPI(
        title="Bakul Bijak price API",
        version="0.1.0",
        lifespan=lifespan,
        description="Recorded exact-item prices from KPDN/DOSM via data.gov.my, CC BY 4.0. "
        "Independent transformations; prices do not guarantee stock or live quotes.",
    )
    app.state.engine, app.state.settings, app.state.today = engine, settings, today
    performance_settings = performance_settings or PerformanceSettings()

    @app.middleware("http")
    async def request_context(request, call_next):
        request_id = str(uuid4())
        started = time.perf_counter()
        request.state.request_id = request_id
        response = await call_next(request)
        response.headers["X-Request-ID"] = request_id
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        LOG.info(
            "http_request",
            extra={
                "request_id": request_id,
                "method": request.method,
                "path": request.url.path,
                "status": response.status_code,
                "duration_ms": round((time.perf_counter() - started) * 1000, 2),
            },
        )
        return response

    @app.exception_handler(ReadError)
    async def domain_error(_request, error):
        return JSONResponse(
            status_code=error.status_code,
            content={"error": {"code": error.code, "message": error.message}},
        )

    @app.exception_handler(RequestValidationError)
    async def invalid_request(_request, error):
        message = "; ".join(
            ".".join(str(part) for part in issue["loc"]) + ": " + issue["msg"]
            for issue in error.errors()
        )
        return JSONResponse(
            status_code=422, content={"error": {"code": "validation_error", "message": message}}
        )

    @app.exception_handler(SQLAlchemyError)
    async def database_error(request, _error):
        LOG.exception("database_read_failed", extra={"request_id": request.state.request_id})
        return JSONResponse(
            status_code=503,
            content={
                "error": {
                    "code": "database_unavailable",
                    "message": "The price dataset is temporarily unavailable",
                }
            },
        )

    errors = {
        404: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    }

    @app.get("/api/v1/model-performance", response_model=PerformanceResponse, responses=errors)
    def model_performance(
        request: Request,
        district: Annotated[
            str | None, Query(min_length=1, max_length=80, pattern=r"^[a-zA-Z0-9-]+$")
        ] = None,
        item_code: Annotated[int | None, Query(gt=0)] = None,
    ):
        if any(key not in {"district", "item_code"} for key in request.query_params) or any(
            len(request.query_params.getlist(key)) != 1 for key in request.query_params
        ):
            raise ReadError("invalid_performance_query", "Unsupported performance query", 422)
        return read_performance(
            performance_settings.model_performance_path,
            today(),
            district=district,
            item_code=item_code,
        )

    @app.get("/api/v1/basket/items", response_model=BasketItemsResponse, responses=errors)
    def basket_items(
        service: Service,
        release_id: UUID,
        item_code: Annotated[list[BasketItemCode], Query(min_length=1, max_length=50)],
    ):
        return service.basket_items(str(release_id), item_code)

    @app.post("/api/v1/basket/compare", response_model=BasketResponse, responses=errors)
    def basket_compare(body: BasketRequest, service: Service):
        return service.compare_basket(
            body.district,
            [line.model_dump() for line in body.items],
            as_of=body.as_of,
            release_id=str(body.release_id) if body.release_id else None,
            limit=body.limit,
            nearby=body.nearby.model_dump() if body.nearby else None,
        )

    @app.get("/api/v1/store-locations", response_model=StoreLocationsResponse, responses=errors)
    def store_locations(service: Service, district: DistrictQuery, release_id: UUID | None = None):
        return service.store_locations(district, release_id=str(release_id) if release_id else None)

    @app.get("/api/v1/data-status", response_model=StatusResponse, responses=errors)
    def data_status(service: Service, release_id: UUID | None = None):
        return service.status(str(release_id) if release_id else None)

    @app.get("/api/v1/locations", response_model=LocationsResponse, responses=errors)
    def locations(
        service: Service,
        state: Annotated[str | None, Query(min_length=1, max_length=100)] = None,
        release_id: UUID | None = None,
    ):
        return service.locations(state=state, release_id=str(release_id) if release_id else None)

    @app.get("/api/v1/items", response_model=CatalogueResponse, responses=errors)
    def item_search(
        district: DistrictQuery,
        service: Service,
        q: Annotated[str, Query(max_length=120)] = "",
        category: Annotated[str | None, Query(min_length=1, max_length=100)] = None,
        as_of: date | None = None,
        limit: Annotated[int, Query(ge=1, le=100)] = 25,
        cursor: Annotated[str | None, Query(min_length=1, max_length=1024)] = None,
        release_id: UUID | None = None,
    ):
        return service.catalogue(
            district,
            q=q,
            category=category,
            as_of=as_of,
            limit=limit,
            cursor=cursor,
            release_id=str(release_id) if release_id else None,
        )

    @app.get("/api/v1/items/{item_code}", response_model=ItemDetailsResponse, responses=errors)
    def item_details(
        item_code: ItemCode,
        district: DistrictQuery,
        service: Service,
        as_of: date | None = None,
        release_id: UUID | None = None,
    ):
        return service.item_details(
            item_code,
            district,
            as_of=as_of,
            release_id=str(release_id) if release_id else None,
        )

    @app.get(
        "/api/v1/items/{item_code}/forecast", response_model=ForecastResponse, responses=errors
    )
    def item_forecast(
        request: Request,
        item_code: ItemCode,
        district: DistrictQuery,
        service: Service,
        as_of: date | None = None,
        release_id: UUID | None = None,
    ):
        if any(key not in {"district", "as_of", "release_id"} for key in request.query_params):
            raise ReadError("invalid_forecast_query", "Unsupported forecast query parameter", 422)
        if any(len(request.query_params.getlist(key)) != 1 for key in request.query_params):
            raise ReadError("invalid_forecast_query", "Repeated forecast query parameter", 422)
        return service.forecast(
            item_code,
            district,
            as_of=as_of,
            release_id=str(release_id) if release_id else None,
        )

    @app.get("/api/v1/items/{item_code}/history", response_model=HistoryResponse, responses=errors)
    def item_history(
        item_code: ItemCode,
        district: DistrictQuery,
        service: Service,
        start: date | None = None,
        end: date | None = None,
        series_kind: Literal["observed_median"] = "observed_median",
        release_id: UUID | None = None,
    ):
        return service.history(
            item_code,
            district,
            start=start,
            end=end,
            series_kind=series_kind,
            release_id=str(release_id) if release_id else None,
        )

    @app.get("/api/v1/items/{item_code}/prices", response_model=PricesResponse, responses=errors)
    def item_prices(
        item_code: ItemCode,
        district: DistrictQuery,
        service: Service,
        as_of: date | None = None,
        max_age_days: Annotated[int | None, Query(ge=0, le=3)] = None,
        limit: Annotated[int, Query(ge=1, le=100)] = 25,
        offset: Annotated[int, Query(ge=0, le=10000)] = 0,
        release_id: UUID | None = None,
    ):
        return service.prices(
            item_code,
            district,
            as_of=as_of,
            max_age_days=max_age_days,
            limit=limit,
            offset=offset,
            release_id=str(release_id) if release_id else None,
        )

    @app.get("/api/v1/health/live")
    def live():
        return {"status": "ok"}

    @app.get("/api/v1/health/ready", responses=errors)
    def ready(service: Service):
        release = service.release()
        return {"status": "ready", "release_id": release["id"]}

    return app


app = create_app()
