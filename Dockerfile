# syntax=docker/dockerfile:1

# ---- Stage 1: compile the Go API into a static binary ----------------------
FROM golang:1.22-bookworm AS build
WORKDIR /src
COPY api/ ./api/
RUN cd api && CGO_ENABLED=0 GOOS=linux go build -trimpath -o /out/hotels-api .

# ---- Stage 2: lean runtime (Python for the pipeline + prebuilt API) --------
FROM python:3.12-slim
WORKDIR /app

# Source data, pipeline code, cached AI decisions, and the built API.
COPY run_pipeline.py ai_adjudicate.py ./
COPY pipeline/ ./pipeline/
COPY supplier_a.csv supplier_b.csv rooms_a.csv rooms_b.csv ai_decisions.csv ./
COPY api/static/ ./api/static/
COPY docker-entrypoint.sh ./
COPY --from=build /out/hotels-api ./api/hotels-api

RUN chmod +x /app/docker-entrypoint.sh /app/api/hotels-api

# API reads data from HOTELS_DATA_DIR and serves static/ from its own cwd.
ENV HOTELS_DATA_DIR=/app \
    ADDR=:8080 \
    PYTHONUNBUFFERED=1

EXPOSE 8080
ENTRYPOINT ["/app/docker-entrypoint.sh"]
