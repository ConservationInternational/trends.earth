# Copilot Instructions for trends.earth

## GitHub Actions

Use the authenticated `gh` CLI for GitHub operations, including workflow investigations. Do not read a `GITHUB_TOKEN` environment variable, construct REST requests, or use PowerShell API calls. Check authentication with `gh auth status`; if it is not configured, ask the user to authenticate with `gh auth login`.

```bash
# List recent workflow runs
gh run list --repo ConservationInternational/trends.earth --limit 10

# Inspect a run and list its jobs
gh run view RUN_ID --repo ConservationInternational/trends.earth

# Show logs for a job, or only failed-step logs for a run
gh run view --job JOB_ID --log --repo ConservationInternational/trends.earth
gh run view RUN_ID --log-failed --repo ConservationInternational/trends.earth

# Download the per-QGIS Docker log artifact
gh run download RUN_ID --repo ConservationInternational/trends.earth \
  --name docker-compose-logs-4.2-trixie --dir ./workflow-logs
```

The test workflow uploads Compose logs as artifacts even when a job fails. Use `gh run download` when the job log does not contain enough container detail.

## Repository Structure

This is the main Trends.Earth QGIS plugin repository. Key directories:

- `.github/workflows/` - CI/CD pipeline definitions
- `docker/` - Docker configuration for testing
- `LDMP/` - Main plugin code
- `test/` - Unit and integration tests

## Testing

Related repositories are sibling checkouts: `../trends.earth-schemas` (`te_schemas`) and `../trends.earth-algorithms` (`te_algorithms`, which depends on `te_schemas`). Plugin tests need QGIS, so run them in Docker. The two library suites are plain pytest and run on the host.

### Python Environment

Use the venv at `trends.earth/venv` (Python 3.14 with GDAL, numpy, scipy, marshmallow, pytest and earthengine-api) for all host-side Python work, including tests for the sibling repositories. Call its interpreter directly (`/home/azvoleff/Code/LandDegradation/trends.earth/venv/bin/python`) because shell activation does not persist between commands. Use this absolute path: a relative `../trends.earth/venv/bin/python` emits a `sys.exec_prefix` warning. If a package is missing, install it into this venv with `venv/bin/python -m pip install <pkg>`. Never install packages system-wide (`sudo pip`, `pip install --user`, `--break-system-packages` or `apt` Python packages), and do not create new venvs. The sibling repos have their own copilot instructions with system-wide `pip`/`apt` setup; that is for CI and fresh machines, so do not follow it here. Do not use `trends.earth-algorithms/.venv`.

The venv has non-editable `te_schemas`/`te_algorithms` installs from the git branch pinned in `requirements-testing.txt`. To test local sibling checkouts, put them first on `PYTHONPATH`, as shown below. Do not replace the venv installs.

### te_schemas and te_algorithms (host pytest)

```bash
V=/home/azvoleff/Code/LandDegradation/trends.earth/venv/bin/python
SCHEMAS=/home/azvoleff/Code/LandDegradation/trends.earth-schemas
ALGS=/home/azvoleff/Code/LandDegradation/trends.earth-algorithms

# te_schemas (~200 tests, a few seconds)
cd "$SCHEMAS" && PYTHONPATH="$SCHEMAS" "$V" -m pytest -q

# te_algorithms (~650 tests, ~6 minutes; numba warnings are expected).
# Include $SCHEMAS so it runs against the local te_schemas checkout.
cd "$ALGS" && PYTHONPATH="$ALGS:$SCHEMAS" "$V" -m pytest -q
cd "$ALGS" && PYTHONPATH="$ALGS:$SCHEMAS" "$V" -m pytest -q tests/test_ldn_optimization.py
```

Run targeted files while iterating, and the full suite before finishing. CI for both repositories (`.github/workflows/test.yaml` in each) runs `pytest` on Python 3.12–3.14, plus an informational marshmallow 4 job. Lint them with `ruff check .` and `ruff format`; install `ruff` into the venv if needed. A `te_schemas` change can break `te_algorithms` and the plugin, so also run the downstream suites.

### Plugin Tests (Docker)

Run the Docker-based suite from the repository root. The Linux runner defaults to the QGIS tag in `.env` or `3.44`; pass a tag to select a matrix image:

```bash
./run_tests.sh 3.44
./run_tests.sh 4.2-trixie
./run_tests.sh 3.44 test_suite.test_planning   # LDN planning unit + integration tests only
```

Optional arguments are `[qgis-version-tag] [test-target]`. The target is a `module.function` passed to `qgis_testrunner.sh`. The default target is `test_suite.test_package` (the whole `test/` package). [test_suite.py](../test_suite.py) also defines `test_planning`, `test_e2e` and `test_e2e_custom`. Results appear in the unittest output (`Ran N tests ... OK`/`FAILED`). Use `SHOW_DOCKER_LOGS=true ./run_tests.sh 4.2-trixie` to print container logs after the run. Set `STARTUP_WAIT` (default `60` seconds) to change the wait after the container starts.

`te_schemas`/`te_algorithms` versions used in Docker: inside QGIS, the plugin puts `LDMP/ext-libs` at the front of `sys.path` (`LDMP/__init__.py`). Because the repository is bind-mounted at `/tests_directory`, a local git-ignored `LDMP/ext-libs` takes precedence over the image's packages and over `PYTHONPATH`. CI checkouts have no `ext-libs`, so CI uses the image's packages. Those are installed from the git branch pinned in `requirements-testing.txt`. That image layer is cached, so pushing new commits to that branch does not update an existing local image; run `docker compose -p trends-earth-tests build --no-cache qgis-testing-environment` to refresh it. To run the plugin tests against local, possibly uncommitted, sibling checkouts, copy the package folders into `ext-libs`. Do not symlink them, because links outside the mount do not resolve in the container:

```bash
rsync -a --delete ../trends.earth-schemas/te_schemas/ LDMP/ext-libs/te_schemas/
rsync -a --delete ../trends.earth-algorithms/te_algorithms/ LDMP/ext-libs/te_algorithms/
./run_tests.sh 3.44 test_suite.test_planning
```

Run `invoke plugin-setup` with the venv's `invoke` to rebuild `ext-libs` from the requirements files.

For manual inspection, start the service without running tests:

```bash
QGIS_VERSION_TAG=3.44 docker compose -p trends-earth-tests up -d --build qgis-testing-environment
docker compose -p trends-earth-tests exec -T qgis-testing-environment qgis_testrunner.sh test_suite.test_planning
docker compose -p trends-earth-tests down -v
```

On Windows, use the equivalent PowerShell runner:

```powershell
.\run_tests.ps1 -QgisVersion 3.44
.\run_tests.ps1 -QgisVersion 4.2-trixie
```

The Linux runner uses the isolated `trends-earth-tests` Compose project, reads only the needed image/tag settings from `.env`, builds the test image (`docker/test.Dockerfile`, which pulls the QGIS base image and preinstalls test dependencies), prints QGIS/GDAL/Python versions, runs the suite, and tears the project down. It does not source or print `.env`. Set `KEEP_TEST_CONTAINERS=true` to leave its service running. The PowerShell runner writes `.env` to select the image and uses the default Compose project for the repository; its default cleanup tears that project down, so avoid running it while another Compose stack from this checkout needs to remain up.

### End-to-end Tests (live API)

`test/e2e/` contains opt-in tests that drive the real plugin dialogs against the live Trends.Earth API. Per country, they run SDG 15.3.1 and drought (remote job → summary → summary JSON sanity checks in `test/e2e/summary_checks.py` → UNCCD/PRAIS package) and then build a combined package. They authenticate only with an OAuth2 client-credentials service credential (`TE_E2E_CLIENT_ID`/`TE_E2E_CLIENT_SECRET`, scopes `execution:read execution:write script:read user:read boundary:read`). They skip under `test_suite.test_package`. Run them with:

```bash
TE_E2E_CLIENT_ID=... TE_E2E_CLIENT_SECRET=... TE_E2E_COUNTRIES=STP ./run_tests.sh 3.44 test_suite.test_e2e
```

`.github/workflows/e2e.yaml` runs them on demand and every three days at 22:00 America/New_York, with one matrix job per ISO3 code from the `TE_E2E_COUNTRIES` repository variable (or the `countries` dispatch input). A `plan` job handles the DST and 3-day gating. Each job uploads `e2e-<ISO>-qgis-<tag>` with `summary.md`, the job JSON, summaries, packages and the Compose logs. Never print or log the client secret or access tokens.

### CI Testing

The workflow at `.github/workflows/test.yaml` tests `3.44` and `4.2-trixie` in Docker. The informational Marshmallow 4 job uses the same matrix.

Compose builds `docker/test.Dockerfile` on top of `${IMAGE}:${QGIS_VERSION_TAG}`. The image build installs `requirements-testing.txt` plus `pytest`, `python-dotenv` and `coverage`, so containers do not install packages at startup. The Dockerfile handles differences in the newer Debian-based images: PEP 668 pip installs and the `git`, `unbuffer` and `pip` utilities. The entrypoint falls back to Xvfb for images without `supervisord`. Compose configures Qt for offscreen operation and disables the WebEngine sandbox for root-run containers. Add new test dependencies to `requirements-testing.txt` or the Dockerfile, not to workflow steps.

Common failure points:
- Startup or dependency-installation failures should be diagnosed from the uploaded `docker-compose-logs-{qgis-version-tag}` artifact or by rerunning locally with `SHOW_DOCKER_LOGS=true`.
