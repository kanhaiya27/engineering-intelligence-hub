# audit-fixes-01: what each fix changes (old vs new)

> **Reviewers: read this only after you have recorded your own decisions in `calibration-01` and
> `r5-independent-01`.** Those blind R5 batches are the same 20 tasks in their original form, and this file
> shows what the audit found wrong with them. (The same findings are in `docs/BENCHMARK_AUDIT.md`.)

Generated on 2026-12-02 from `benchmark/data/review/queue/audit-fixes-01.json` (the proposals) and
`benchmark/data/meib_phase1_tasks.json` (the current tasks). Nothing was changed. All 20 are dev/val tasks;
no test task is read here.

**Who must approve each fix:** one decision by **Sanvi Bhardwaj or Aayan Mehrotra** (the batch is assigned to
them since 2026-12-02, WORK_PLAN C54; it was Sanvi or Aryan Gupta before, with no decision recorded; one approval
is enough for a dev/val item). **Not Avaneesh Kumar Verma:** he requested the fixes, so the tool refuses his
decision (no self-approval). The fixes were drafted by Claude Opus 5.5 (audit of 2026-10-06).

| # | Task | Split | Repo | Changes | Opens for nav labels after approval |
|---|---|---|---|---|---|
| 1 | `eih-phase1-code-015` | dev | flask | answer, alternatives, evidence | after `review.py audit-apply` (C54) |
| 2 | `eih-phase1-code-016` | val | fastapi | answer, alternatives, evidence | after `review.py audit-apply` (C54) |
| 3 | `eih-phase1-dev-023` | dev | flask | answer, alternatives, evidence | after `review.py audit-apply` (C54) |
| 4 | `eih-phase1-dev-026` | val | fastapi | answer, alternatives, evidence | after `review.py audit-apply` (C54) |
| 5 | `eih-phase1-ops-054` | dev | fastapi | answer, alternatives, evidence | after `review.py audit-apply` (C54) |
| 6 | `eih-phase1-ops-059` | dev | flask | question, answer, alternatives, evidence | after `review.py audit-apply` (C54) |
| 7 | `eih-phase1-test-038` | dev | fastapi | question, answer, alternatives, evidence | after `review.py audit-apply` (C54) |
| 8 | `eih-phase1-req-002` | val | fastapi | question, answer, alternatives, evidence | after `review.py audit-apply` (C54) |
| 9 | `eih-phase1-ops-058` | dev | fastapi | question, evidence | after `review.py audit-apply` (C54) |
| 10 | `eih-phase1-rev-046` | val | fastapi | evidence | after `review.py audit-apply` (C54; writes the new citations) |
| 11 | `eih-phase1-code-017` | dev | flask | evidence | after `review.py audit-apply` (C54; writes the new citations) |
| 12 | `eih-phase1-rev-043` | dev | flask | evidence | after `review.py audit-apply` (C54; writes the new citations) |
| 13 | `eih-phase1-rev-047` | val | flask | evidence | after `review.py audit-apply` (C54; writes the new citations) |
| 14 | `eih-phase1-req-005` | dev | flask | evidence | after `review.py audit-apply` (C54; writes the new citations) |
| 15 | `eih-phase1-req-010` | dev | fastapi | evidence | after `review.py audit-apply` (C54; writes the new citations) |
| 16 | `eih-phase1-dev-021` | val | flask | evidence | after `review.py audit-apply` (C54; writes the new citations) |
| 17 | `eih-phase1-dev-028` | dev | fastapi | evidence | after `review.py audit-apply` (C54; writes the new citations) |
| 18 | `eih-phase1-dev-030` | dev | fastapi | evidence | after `review.py audit-apply` (C54; writes the new citations) |
| 19 | `eih-phase1-req-008` | dev | fastapi | evidence | after `review.py audit-apply` (C54; writes the new citations) |
| 20 | `eih-phase1-test-034` | dev | fastapi | evidence | after `review.py audit-apply` (C54; writes the new citations) |

## Question or answer changes (9)

### `eih-phase1-code-015` (dev, pallets/flask) · item `eih-phase1-code-015-fix-v1.2`

Changes: answer, alternatives, evidence. Audit reason: Answer said url_for calls url_map.bind_to_environ/bind itself and takes positional values; the pinned code delegates to current_app.url_for and takes keyword-only values. Evidence L180-260 did not match the function.

- **Question (unchanged):** How does Flask's url_for function in src/flask/helpers.py build endpoint URLs?
- **Old answer:** Flask's `url_for(endpoint, **values)` resolves the endpoint against the routing URL map (`current_app.url_map.bind_to_environ(...)` or `bind(...)`). It converts positional/keyword arguments into path parameters or appends excess arguments as query string parameters.
- **New answer:** `flask.url_for` (helpers.py) delegates to `current_app.url_for`. That method takes the URL adapter of the active request or app context (built from `url_map`), applies URL defaults (`inject_url_defaults`) and calls `url_adapter.build(endpoint, values, method=_method, url_scheme=_scheme, force_external=_external)`. Arguments after `endpoint` are keyword-only; values not used by the rule become query-string arguments; `_anchor` is appended as `#anchor`; build errors go to `handle_url_build_error`.
- **Old also-accepted:** url_for calls url_map.bind_to_environ and builds URLs matching endpoint rules with provided values.
- **New also-accepted:** helpers.url_for calls current_app.url_for, which builds the URL with the context's URL adapter (url_adapter.build) after applying URL defaults; extra keyword values become the query string.
- **Old evidence:** src/flask/helpers.py L180-L260
- **New evidence:** src/flask/helpers.py L176-L227; src/flask/app.py L966-L1090

### `eih-phase1-code-016` (val, fastapi/fastapi) · item `eih-phase1-code-016-fix-v1.2`

Changes: answer, alternatives, evidence. Audit reason: 'Subclassed to allow passing extra headers' is not supported: FastAPI passes headers straight to Starlette's __init__ (exceptions.py L65). Evidence L1-35 was the docstring only.

- **Question (unchanged):** How does FastAPI handle HTTPException vs Starlette HTTPException in fastapi/exceptions.py?
- **Old answer:** FastAPI subclassed `starlette.exceptions.HTTPException` to allow passing extra headers and arbitrary JSON-serializable `detail` objects, registering a default exception handler `http_exception_handler` that converts it into a JSONResponse with status code and detail payload.
- **New answer:** FastAPI's `HTTPException` subclasses Starlette's `HTTPException`; it accepts any JSON-serialisable `detail` and optional `headers`, which it passes to Starlette's constructor. FastAPI registers `http_exception_handler` for Starlette's `HTTPException` class, so both FastAPI and Starlette HTTP exceptions become a JSON `{"detail": ...}` response with the status code and headers (no body when the status code does not allow one).
- **Old also-accepted:** FastAPI's HTTPException extends Starlette's HTTPException with headers and custom detail payloads handled by default exception handlers.
- **New also-accepted:** FastAPI's HTTPException extends Starlette's (any JSON detail, optional headers) and one default handler registered for Starlette's HTTPException returns {'detail': ...} as JSON.
- **Old evidence:** fastapi/exceptions.py L1-L35
- **New evidence:** fastapi/exceptions.py L9-L65; fastapi/exception_handlers.py L11-L17; fastapi/applications.py L948-L950; docs/en/docs/tutorial/handling-errors.md L22-L71

### `eih-phase1-dev-023` (dev, pallets/flask) · item `eih-phase1-dev-023-fix-v1.2`

Changes: answer, alternatives, evidence. Audit reason: Question asks for group db_cli and command init_db; answer registered 'db' and 'init'. Evidence L400-460 missed with_appcontext.

- **Question (unchanged):** Write a custom Flask CLI command group `db_cli` with a command `init_db` that uses `with_appcontext`.
- **Old answer:** ```python
import click
from flask import current_app
from flask.cli import with_appcontext, AppGroup

db_cli = AppGroup('db', help='Database management commands.')

@db_cli.command('init')
@with_appcontext
def init_db_command():
    click.echo(f'Initialized database for {current_app.name}')
```
- **New answer:** ```python
import click
from flask import current_app
from flask.cli import AppGroup, with_appcontext

db_cli = AppGroup('db_cli', help='Database management commands.')

@db_cli.command('init_db')
@with_appcontext
def init_db():
    click.echo(f'Initialized database for {current_app.name}')
```
`AppGroup.command` already wraps each callback in `with_appcontext`, so the explicit decorator is optional (harmless).
- **Old also-accepted:** Using AppGroup('db') with @db_cli.command('init') and @with_appcontext.
- **New also-accepted:** AppGroup('db_cli') with @db_cli.command('init_db'); with_appcontext is applied by AppGroup.command (explicit @with_appcontext optional).
- **Old evidence:** src/flask/cli.py L400-L460
- **New evidence:** src/flask/cli.py L366-L388; src/flask/cli.py L391-L413

### `eih-phase1-dev-026` (val, fastapi/fastapi) · item `eih-phase1-dev-026-fix-v1.2`

Changes: answer, alternatives, evidence. Audit reason: Question asks for regex; at the pinned version regex is deprecated (params.py L45-50) and the answer silently used pattern.

- **Question (unchanged):** Write a FastAPI endpoint demonstrating `Query` validation with `min_length`, `max_length`, and `regex`.
- **Old answer:** ```python
from fastapi import FastAPI, Query

app = FastAPI()

@app.get('/search/')
async def search(
    q: str = Query(
        ...,
        min_length=3,
        max_length=50,
        pattern=r'^[a-zA-Z0-9_-]+$',
        description='Search query term'
    )
):
    return {'q': q}
```
- **New answer:** ```python
from fastapi import FastAPI, Query

app = FastAPI()

@app.get('/search/')
async def search(q: str = Query(..., min_length=3, max_length=50, pattern=r'^[a-zA-Z0-9_-]+$')):
    return {'q': q}
```
At this FastAPI version the `regex` argument is deprecated ("Deprecated in FastAPI 0.100.0 and Pydantic v2, use `pattern` instead."); use `pattern`.
- **Old also-accepted:** Using Query(..., min_length=3, max_length=50, pattern=...) in a path operation function.
- **New also-accepted:** Query(..., min_length=3, max_length=50, pattern=...) ; regex= is deprecated since 0.100.0 in favour of pattern.
- **Old evidence:** fastapi/params.py L20-L60
- **New evidence:** docs/en/docs/tutorial/query-params-str-validations.md L238-L276; docs/en/docs/tutorial/query-params-str-validations.md L278-L340; docs_src/query_params_str_validations/tutorial004.py L1-L17; fastapi/params.py L44-L50

### `eih-phase1-ops-054` (dev, fastapi/fastapi) · item `eih-phase1-ops-054-fix-v1.2`

Changes: answer, alternatives, evidence. Audit reason: The question asks how the requirements changed; the answer did not state them.

- **Question (unchanged):** How did FastAPI update its dependency requirements for Pydantic V2 compatibility in version 0.100.0+?
- **Old answer:** Starting in version 0.100.0, FastAPI added support for Pydantic V2 while retaining backward compatibility with Pydantic V1 using internal adapter utilities in `fastapi._compat`.
- **New answer:** From 0.100.0 FastAPI supports both Pydantic v1 and v2: its requirement is `pydantic>=1.7.4,!=1.8,!=1.8.1,!=2.0.0,!=2.0.1,!=2.1.0,<3.0.0`, and internal compatibility code in `fastapi._compat` detects the installed version (`PYDANTIC_V2 = PYDANTIC_VERSION.startswith("2.")`) and switches implementation. The 0.100.0 release notes state the focus was compatibility with Pydantic v1 and v2.
- **Old also-accepted:** FastAPI 0.100+ introduced Pydantic v2 support alongside v1 backwards compatibility via _compat layer.
- **New also-accepted:** 0.100.0 widened the requirement to pydantic >=1.7.4 ... <3.0.0 (both v1 and v2, excluding a few versions) with fastapi._compat switching on PYDANTIC_V2.
- **Old evidence:** fastapi/_compat.py L1-L50
- **New evidence:** pyproject.toml L45-L45; fastapi/_compat.py L28-L29; docs/en/docs/release-notes.md L1021-L1038

### `eih-phase1-ops-059` (dev, pallets/flask) · item `eih-phase1-ops-059-fix-v1.2`

Changes: question, answer, alternatives, evidence. Audit reason: Premise 'replace' is wrong (subclass); get_json is Werkzeug's, not added by Flask.

- **Old question:** How did Flask replace `werkzeug.wrappers.Request` with `flask.wrappers.Request`?
- **New question:** How does `flask.wrappers.Request` extend Werkzeug's `Request` class?
- **Old answer:** `flask.wrappers.Request` subclasses Werkzeug's `Request` to inject Flask-specific conveniences such as `blueprint` name detection, endpoint resolution, JSON parsing helpers (`get_json`), and max content length enforcement.
- **New answer:** `flask.wrappers.Request` subclasses Werkzeug's `Request` (it is not a replacement). It adds `url_rule`, `view_args` and `routing_exception` from URL matching; `max_content_length` read from the app's `MAX_CONTENT_LENGTH` config; `endpoint`, `blueprint` and `blueprints` derived from the matched rule; a debug-aware `_load_form_data`; and `on_json_loading_failed`, which raises `BadRequest`. It sets `json_module` to Flask's `json`. `get_json` itself comes from Werkzeug.
- **Old also-accepted:** flask.Request inherits from werkzeug Request and adds json helpers and blueprint routing metadata.
- **New also-accepted:** Flask's Request subclasses Werkzeug's Request adding url_rule/view_args/routing_exception, max_content_length from config, endpoint/blueprint(s), and JSON error handling; get_json is Werkzeug's.
- **Old evidence:** src/flask/wrappers.py L15-L50
- **New evidence:** src/flask/wrappers.py L18-L136

### `eih-phase1-test-038` (dev, fastapi/fastapi) · item `eih-phase1-test-038-fix-v1.2`

Changes: question, answer, alternatives, evidence. Audit reason: The answer's ASGITransport + pytest.mark.asyncio appear nowhere in the pinned corpus; aligned to the pinned docs (ASGITransport kept as an acceptable alternative).

- **Old question:** Write an asynchronous pytest test for a FastAPI async endpoint using `httpx.AsyncClient` and `ASGITransport`.
- **New question:** Write an asynchronous pytest test for a FastAPI async endpoint using `httpx.AsyncClient`, following the approach in FastAPI's async testing docs.
- **Old answer:** ```python
import pytest
import httpx
from fastapi import FastAPI

app = FastAPI()

@app.get('/async-hello')
async def async_hello():
    return {'message': 'async world'}

@pytest.mark.asyncio
async def test_async_endpoint():
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url='http://test') as client:
        response = await client.get('/async-hello')
        assert response.status_code == 200
        assert response.json() == {'message': 'async world'}
```
- **New answer:** ```python
import pytest
from httpx import AsyncClient

from .main import app

@pytest.mark.anyio
async def test_root():
    async with AsyncClient(app=app, base_url='http://test') as ac:
        response = await ac.get('/')
    assert response.status_code == 200
    assert response.json() == {'message': 'Tomato'}
```
- **Old also-accepted:** Async test using httpx.AsyncClient with ASGITransport(app=app) asserting async endpoint response.
- **New also-accepted:** @pytest.mark.anyio async test using httpx.AsyncClient(app=app, base_url='http://test') (or transport=httpx.ASGITransport(app=app)) and awaiting client.get.
- **Old evidence:** docs/en/docs/advanced/async-tests.md (no lines)
- **New evidence:** docs/en/docs/advanced/async-tests.md L21-L43; docs_src/async_tests/test_main.py L1-L12; docs_src/async_tests/main.py L1-L8

### `eih-phase1-req-002` (val, fastapi/fastapi) · item `eih-phase1-req-002-fix-v1.2`

Changes: question, answer, alternatives, evidence. Audit reason: The original question ('requirements for automatic OpenAPI documentation') was vague and the answer overstated that Pydantic models are required.

- **Old question:** What are FastAPI's requirements for automatic OpenAPI documentation generation?
- **New question:** Which open standards does FastAPI build on to generate API documentation automatically, and which documentation interfaces does it serve by default?
- **Old answer:** FastAPI requires standard Python type hints, Pydantic models for request/response payloads, and route decorators (@app.get, @app.post) to automatically build OpenAPI schemas and interactive Swagger UI/ReDoc endpoints at /docs and /redoc.
- **New answer:** FastAPI generates an OpenAPI schema (with JSON Schema for data models) from the path operations and type declarations, and serves two interactive documentation UIs by default: Swagger UI at `/docs` and ReDoc at `/redoc`.
- **Old also-accepted:** FastAPI leverages Python type hints and Pydantic models with OpenAPI and JSON Schema standards to generate interactive documentation.
- **New also-accepted:** OpenAPI + JSON Schema; Swagger UI at /docs and ReDoc at /redoc by default.
- **Old evidence:** docs/en/docs/features.md (no lines)
- **New evidence:** docs/en/docs/features.md L12-L29; fastapi/applications.py L399-L446

### `eih-phase1-ops-058` (dev, fastapi/fastapi) · item `eih-phase1-ops-058-fix-v1.2`

Changes: question, evidence. Audit reason: The question quoted the error without the quotation marks of the real message (utils.py L67-71); evidence had no line numbers.

- **Old question:** Diagnose this FastAPI error: `RuntimeError: Form data requires python-multipart to be installed`.
- **New question:** Diagnose this FastAPI error: `RuntimeError: Form data requires "python-multipart" to be installed.`
- **Old evidence:** docs/en/docs/tutorial/request-forms.md (no lines)
- **New evidence:** fastapi/dependencies/utils.py L67-L71; fastapi/dependencies/utils.py L82-L100; docs/en/docs/tutorial/request-forms.md L5-L8

## Evidence-only changes (11)

Question and answer stay exactly as they are; only the cited files and lines change.

| Task | Old evidence | New evidence |
|---|---|---|
| `eih-phase1-rev-046` | docs/en/docs/async.md (no lines) | docs/en/docs/async.md L5-L52; docs/en/docs/async.md L404-L404 |
| `eih-phase1-code-017` | src/flask/helpers.py L300-L370 | src/flask/helpers.py L299-L330; src/flask/helpers.py L333-L372 |
| `eih-phase1-rev-043` | src/flask/templating.py L120-L160 | src/flask/templating.py L153-L162 |
| `eih-phase1-rev-047` | src/flask/sessions.py L30-L70 | docs/config.rst L114-L126; src/flask/sessions.py L307-L318 |
| `eih-phase1-req-005` | src/flask/config.py L20-L50 | docs/config.rst L68-L78; docs/config.rst L45-L60; src/flask/sansio/app.py L549-L567; src/flask/helpers.py L27-L32 |
| `eih-phase1-req-010` | fastapi/security/oauth2.py L40-L90 | fastapi/security/oauth2.py L391-L485; fastapi/security/oauth2.py L16-L149 |
| `eih-phase1-dev-021` | docs/tutorial/factory.rst (no lines) | docs/tutorial/factory.rst L23-L122 |
| `eih-phase1-dev-028` | docs/en/docs/tutorial/middleware.md (no lines) | docs/en/docs/tutorial/middleware.md L19-L55; docs_src/middleware/tutorial001.py L1-L14 |
| `eih-phase1-dev-030` | docs/en/docs/advanced/events.md (no lines) | docs/en/docs/advanced/events.md L25-L90; docs_src/events/tutorial003.py L1-L28 |
| `eih-phase1-req-008` | docs/en/docs/tutorial/background-tasks.md (no lines) | docs/en/docs/tutorial/background-tasks.md L14-L22; docs/en/docs/tutorial/background-tasks.md L40-L52; docs_src/background_tasks/tutorial001.py L1-L15 |
| `eih-phase1-test-034` | docs/en/docs/advanced/testing-dependencies.md (no lines) | docs/en/docs/advanced/testing-dependencies.md L23-L81; docs_src/dependency_testing/tutorial001.py L1-L59 |
