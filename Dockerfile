FROM mambaorg/micromamba:1.5.10

ARG MAMBA_DOCKERFILE_ACTIVATE=1

WORKDIR /app

ENV PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/app/.venv \
    LD_LIBRARY_PATH="/opt/conda/lib:${LD_LIBRARY_PATH}" \
    PATH="/app/.venv/bin:/opt/conda/bin:${PATH}"

COPY --chown=$MAMBA_USER:$MAMBA_USER environment.su2.yml /tmp/environment.su2.yml
RUN micromamba install -y -n base -f /tmp/environment.su2.yml \
    && micromamba clean -a -y

COPY --chown=$MAMBA_USER:$MAMBA_USER pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project --python /opt/conda/bin/python

COPY --chown=$MAMBA_USER:$MAMBA_USER README.md ./
COPY --chown=$MAMBA_USER:$MAMBA_USER cfd_server ./cfd_server
RUN mkdir -p /app/jobs

EXPOSE 8765

USER root

HEALTHCHECK --interval=30s --timeout=10s --start-period=30s --retries=3 \
    CMD /app/.venv/bin/python -c "import shutil; import cfd_server.server; assert shutil.which('SU2_CFD'); assert shutil.which('gmsh')" || exit 1

CMD ["/app/.venv/bin/python", "-m", "cfd_server.server"]
