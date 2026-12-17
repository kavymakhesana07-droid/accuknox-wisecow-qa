# AccuKnox QA Trainee Practical Assessment Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build and verify the complete AccuKnox QA Trainee assessment repo (`wisecow` Docker + Kubernetes + TLS + GitHub Actions CI/CD, 2 Python health scripts with `pytest` tests, and QA test case docs) and push it to a public GitHub repository with green CI/CD.

**Architecture:** Three cleanly separated tracks: (1) `wisecow` containerization, Kubernetes manifests with Ingress TLS, and GitHub Actions CI/CD using `ghcr.io` + `kind`; (2) Python monitoring & app health-checking CLIs under `scripts/` verified by `pytest` under `tests/`; (3) QA test case matrix (`qa/test_cases.csv`) and `README.md` documentation.

**Tech Stack:** Bash (`wisecow.sh`), Docker (`ubuntu:24.04`), Kubernetes (`Deployment`, `Service`, `Ingress` + `ingress-nginx` TLS), GitHub Actions (`docker/build-push-action`, `helm/kind-action`), Python 3 (`psutil`, `requests`, `PyYAML`, `pytest`).

**Spec:** `docs/superpowers/specs/2026-12-17-accuknox-qa-assessment-design.md`

## Global Constraints

- Repository MUST be public on GitHub (`kavymakhesana07-droid/accuknox-wisecow-qa`).
- Wisecow listens on port `4499` via `wisecow.sh` (`fortune`, `cowsay`, `nc -lN $SRVPORT`, `mkfifo response`).
- Container must run non-root with `/usr/games` in `PATH` and `netcat-openbsd` installed.
- No private keys, credentials, or secrets committed to the repository.
- Both Problem Statement 2 scripts must be verifiable locally on Windows/Linux with `pytest` and runnable in CI on `ubuntu-latest`.

## Review Focus

- `wisecow.sh` named pipe (`mkfifo response`) fails if `WORKDIR` is read-only or owned by root when container runs non-root.
- Debian/Ubuntu installs `fortune` and `cowsay` into `/usr/games`, which is missing from default non-login `PATH`.
- `nc -lN` requires `netcat-openbsd` (`netcat-traditional` rejects `-N`).
- `app_health_checker.py` must distinguish HTTP 2xx/3xx (`up`) from HTTP 4xx/5xx, timeouts, connection errors, and TLS errors (`down`), and support `--insecure` for self-signed Ingress TLS in CI.
- `system_health_monitor.py` must handle threshold breaches deterministically (console alert + log file entry + non-zero exit code when requested) without crashing on inaccessible system processes (`psutil.AccessDenied`).

---

### Task 1: Wisecow Containerization, Kubernetes TLS Manifests & GitHub Actions CI/CD

**Files:**
- Create: `wisecow.sh`
- Create: `Dockerfile`
- Create: `.dockerignore`
- Create: `k8s/namespace.yaml`
- Create: `k8s/deployment.yaml`
- Create: `k8s/service.yaml`
- Create: `k8s/ingress-tls.yaml`
- Create: `.github/workflows/ci-cd.yml`
- Test: `tests/test_k8s_and_docker.py`

**Interfaces:**
- Produces: `wisecow` container on port `4499`; Kubernetes Service `wisecow-service` (`port: 80 -> targetPort: 4499`) in namespace `wisecow`; TLS Ingress host `wisecow.local` using secret `wisecow-tls`.

- [ ] **Step 1: Write failing validation tests (`tests/test_k8s_and_docker.py`)**
  Assert `Dockerfile` includes `fortune-mod`, `cowsay`, `netcat-openbsd`, `/usr/games` in `PATH`, non-root `USER`, and `EXPOSE 4499`; assert all `k8s/*.yaml` parse cleanly with `yaml.safe_load_all`, `Deployment` has probes & non-root `securityContext`, `Service` targets `4499`, and `Ingress` configures `tls` with `wisecow-tls`.
- [ ] **Step 2: Run test to verify it fails**
  Run: `pytest tests/test_k8s_and_docker.py -v`
- [ ] **Step 3: Implement `wisecow.sh`, `Dockerfile`, `.dockerignore`, `k8s/*.yaml`, and `.github/workflows/ci-cd.yml`**
  - `wisecow.sh`: exact upstream script from `nyrahul/wisecow`.
  - `Dockerfile`: `ubuntu:24.04`, installs `fortune-mod cowsay netcat-openbsd`, sets `ENV PATH="/usr/games:${PATH}"`, creates user `wisecow`, copies `wisecow.sh`, `chmod +x`, `USER wisecow`, `EXPOSE 4499`, `CMD ["./wisecow.sh"]`.
  - `k8s/`: `namespace.yaml`, `deployment.yaml` (image `ghcr.io/kavymakhesana07-droid/accuknox-wisecow-qa:latest`, 2 replicas, TCP probes on `4499`), `service.yaml` (`80 -> 4499`), `ingress-tls.yaml` (`ingressClassName: nginx`, host `wisecow.local`, `tls.secretName: wisecow-tls`).
  - `.github/workflows/ci-cd.yml`: `test` job (`pytest` + `ruff`), `build-and-push` job (GHCR), `deploy-and-verify` job (`kind` + `ingress-nginx` + ephemeral `openssl` TLS secret + `kubectl apply` + HTTPS curl & `app_health_checker.py` check).
- [ ] **Step 4: Run test to verify it passes**
  Run: `pytest tests/test_k8s_and_docker.py -v`

---

### Task 2: Problem Statement 2 — System Health Monitoring Script (`scripts/system_health_monitor.py`)

**Files:**
- Create: `scripts/__init__.py`
- Create: `scripts/system_health_monitor.py`
- Create: `requirements.txt`
- Test: `tests/test_system_health_monitor.py`

**Interfaces:**
- Produces: `collect_metrics(top_n: int = 5) -> dict`, `evaluate_alerts(metrics: dict, thresholds: dict) -> list[str]`, `run_once(thresholds: dict, log_file: str | None = None, as_json: bool = False) -> tuple[dict, list[str], int]`, CLI entrypoint `main(argv: list[str] | None = None) -> int`.

- [ ] **Step 1: Write failing unit tests (`tests/test_system_health_monitor.py`)**
  Test: (a) healthy metrics return 0 alerts and exit code `0`; (b) CPU/memory/disk/process count exceeding thresholds return specific alert strings, write to log file, and return exit code `1`; (c) `psutil.AccessDenied` during process enumeration is skipped cleanly without crashing; (d) CLI `--once --json` outputs valid JSON with metrics and alerts.
- [ ] **Step 2: Run test to verify it fails**
  Run: `pytest tests/test_system_health_monitor.py -v`
- [ ] **Step 3: Implement `scripts/system_health_monitor.py` and `requirements.txt`**
  Use `psutil` (`cpu_percent(interval=0.1)`, `virtual_memory().percent`, `disk_usage(...)`, `process_iter`), handle `AccessDenied`/`NoSuchProcess`, format console + rotating/appended log alerts, support `--cpu-threshold`, `--mem-threshold`, `--disk-threshold`, `--proc-threshold`, `--disk-path`, `--log-file`, `--json`, `--once`, `--interval`.
- [ ] **Step 4: Run test to verify it passes**
  Run: `pytest tests/test_system_health_monitor.py -v`

---

### Task 3: Problem Statement 2 — Application Health Checker Script (`scripts/app_health_checker.py`)

**Files:**
- Create: `scripts/app_health_checker.py`
- Test: `tests/test_app_health_checker.py`

**Interfaces:**
- Produces: `check_endpoint(url: str, timeout: float = 5.0, expected_statuses: tuple[int, ...] = (200,), verify_tls: bool = True, contains: str | None = None) -> dict`, `check_all(urls: list[str], ...) -> tuple[list[dict], int]`, CLI entrypoint `main(argv: list[str] | None = None) -> int`.

- [ ] **Step 1: Write failing unit & HTTP server integration tests (`tests/test_app_health_checker.py`)**
  Spin up a real `http.server.ThreadingHTTPServer` on `127.0.0.1:0` in pytest fixture:
  - Test `200` OK -> `status == "up"`, exit code `0`.
  - Test `503` Service Unavailable -> `status == "down"`, exit code `1`.
  - Test unreachable port / timeout -> `status == "down"`, error captured cleanly, exit code `1`.
  - Test `--contains "<pre>"` mismatch -> `status == "down"`, exit code `1`.
  - Test `--log-file` and `--json` output.
- [ ] **Step 2: Run test to verify it fails**
  Run: `pytest tests/test_app_health_checker.py -v`
- [ ] **Step 3: Implement `scripts/app_health_checker.py`**
  Use `requests.get`, measure elapsed ms, verify status code and optional body substring, classify `"up"` vs `"down"`, emit clear console summary + optional log file + JSON output.
- [ ] **Step 4: Run test to verify it passes**
  Run: `pytest tests/test_app_health_checker.py -v`

---

### Task 4: QA Test Case Suite & Repository Documentation

**Files:**
- Create: `qa/test_cases.csv`
- Create: `qa/TEST_PLAN.md`
- Create: `README.md`

- [ ] **Step 1: Write `qa/test_cases.csv`**
  Include >= 18 comprehensive QA test cases covering Docker build & non-root execution, Wisecow HTTP output, K8s Deployment/Service/Probes, TLS Ingress handshake & HTTP->HTTPS behavior, GitHub Actions CI/CD & GHCR push, System Health Monitor positive/negative/edge cases, and App Health Checker `up`/`down`/timeout/TLS cases.
- [ ] **Step 2: Write `qa/TEST_PLAN.md` and `README.md`**
  Document architecture, requirements traceability matrix, exact local + Kubernetes + TLS commands, and script CLI usage.
- [ ] **Step 3: Validate CSV structure and full test suite**
  Run: `python -c "import csv; rows=list(csv.DictReader(open('qa/test_cases.csv', encoding='utf-8'))); assert len(rows) >= 18; print('CSV rows:', len(rows))"` and `pytest -v`.
