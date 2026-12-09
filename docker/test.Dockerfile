# QGIS test image with the plugin's test dependencies preinstalled, so that
# containers do not need network access to PyPI or apt when they start.
ARG IMAGE=qgis/qgis
ARG QGIS_VERSION_TAG=3.44
FROM ${IMAGE}:${QGIS_VERSION_TAG}

ENV PIP_BREAK_SYSTEM_PACKAGES=1 \
    PIP_NO_CACHE_DIR=1

RUN set -eux; \
    missing="python3-scipy"; \
    command -v git >/dev/null 2>&1 || missing="$missing git"; \
    command -v unbuffer >/dev/null 2>&1 || missing="$missing expect"; \
    command -v pip3 >/dev/null 2>&1 || missing="$missing python3-pip"; \
    if [ -n "$missing" ]; then \
        apt-get update; \
        apt-get install -y --no-install-recommends $missing; \
        rm -rf /var/lib/apt/lists/*; \
    fi

# Older pip versions do not handle pyproject-only git requirements, and some
# QGIS images have distro-installed packages (e.g. blinker, or typing_extensions
# pulled in by python3-scipy) that pip cannot uninstall, hence --ignore-installed.
RUN python3 -m pip install --ignore-installed --upgrade pip setuptools packaging

COPY requirements-testing.txt /tmp/requirements-testing.txt
RUN python3 -m pip install --ignore-installed blinker typing_extensions \
    && python3 -m pip install -r /tmp/requirements-testing.txt pytest python-dotenv coverage \
    && rm /tmp/requirements-testing.txt
