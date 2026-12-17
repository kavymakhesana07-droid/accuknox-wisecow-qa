from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent


def _load_yaml_docs(rel_path: str) -> list[dict]:
    path = REPO_ROOT / rel_path
    assert path.exists(), f"Missing YAML file: {rel_path}"
    with path.open("r", encoding="utf-8") as fh:
        docs = [doc for doc in yaml.safe_load_all(fh) if doc is not None]
    assert docs, f"No YAML documents found in {rel_path}"
    return docs


def test_wisecow_script_content_and_lf_endings() -> None:
    script = REPO_ROOT / "wisecow.sh"
    assert script.exists(), "Missing wisecow.sh"
    raw = script.read_bytes()
    assert b"\r\n" not in raw, "wisecow.sh must use LF line endings, not CRLF"
    text = raw.decode("utf-8")
    for token in (
        "SRVPORT=4499",
        "RSPFILE=/tmp/response",
        "mkfifo",
        "fortune",
        "cowsay",
        "nc -lN $SRVPORT",
    ):
        assert token in text, f"Missing expected token {token!r} in wisecow.sh"


def test_gitattributes_enforces_lf_for_shell_scripts() -> None:
    gitattributes = REPO_ROOT / ".gitattributes"
    assert gitattributes.exists(), "Missing .gitattributes"
    content = gitattributes.read_text(encoding="utf-8")
    assert "*.sh text eol=lf" in content


def test_dockerignore_excludes_non_runtime_files() -> None:
    dockerignore = REPO_ROOT / ".dockerignore"
    assert dockerignore.exists(), "Missing .dockerignore"
    lines = {
        line.strip()
        for line in dockerignore.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#")
    }
    for entry in (".git", "docs", "tests", "qa", "__pycache__", ".pytest_cache", "*.md"):
        assert entry in lines, f"Missing {entry!r} in .dockerignore"


def test_dockerfile_requirements() -> None:
    dockerfile = REPO_ROOT / "Dockerfile"
    assert dockerfile.exists(), "Missing Dockerfile"
    content = dockerfile.read_text(encoding="utf-8")
    assert "FROM ubuntu:24.04" in content
    for pkg in ("fortune-mod", "fortunes", "cowsay", "netcat-openbsd"):
        assert pkg in content, f"Missing package {pkg} in Dockerfile"
    assert "/usr/games" in content
    assert "10001" in content
    assert "WORKDIR /app" in content
    assert "USER wisecow" in content
    assert "EXPOSE 4499" in content
    assert 'CMD ["./wisecow.sh"]' in content


def test_k8s_namespace_manifest() -> None:
    docs = _load_yaml_docs("k8s/namespace.yaml")
    ns = docs[0]
    assert ns["kind"] == "Namespace"
    assert ns["metadata"]["name"] == "wisecow"


def test_k8s_deployment_manifest() -> None:
    docs = _load_yaml_docs("k8s/deployment.yaml")
    dep = docs[0]
    assert dep["kind"] == "Deployment"
    assert dep["metadata"]["name"] == "wisecow"
    assert dep["metadata"]["namespace"] == "wisecow"
    assert dep["spec"]["replicas"] == 2

    pod_spec = dep["spec"]["template"]["spec"]
    containers = pod_spec["containers"]
    assert len(containers) == 1
    container = containers[0]
    assert (
        container["image"]
        == "ghcr.io/kavymakhesana07-droid/accuknox-wisecow-qa:latest"
    )
    assert container["ports"][0]["containerPort"] == 4499
    assert container["readinessProbe"]["tcpSocket"]["port"] == 4499
    assert container["livenessProbe"]["tcpSocket"]["port"] == 4499

    sec = container.get("securityContext", {})
    pod_sec = pod_spec.get("securityContext", {})
    assert sec.get("runAsNonRoot") is True or pod_sec.get("runAsNonRoot") is True
    assert sec.get("runAsUser") == 10001 or pod_sec.get("runAsUser") == 10001
    assert sec.get("readOnlyRootFilesystem") is True
    assert sec.get("allowPrivilegeEscalation") is False
    assert "ALL" in sec.get("capabilities", {}).get("drop", [])
    assert pod_spec.get("automountServiceAccountToken") is False
    assert pod_sec.get("seccompProfile", {}).get("type") == "RuntimeDefault"

    resources = container.get("resources", {})
    assert "requests" in resources
    assert "limits" in resources


def test_k8s_service_manifest() -> None:
    docs = _load_yaml_docs("k8s/service.yaml")
    svc = docs[0]
    assert svc["kind"] == "Service"
    assert svc["metadata"]["name"] == "wisecow-service"
    assert svc["metadata"]["namespace"] == "wisecow"
    assert svc["spec"]["type"] == "ClusterIP"
    port = svc["spec"]["ports"][0]
    assert port["port"] == 80
    assert port["targetPort"] == 4499


def test_k8s_ingress_tls_manifest() -> None:
    docs = _load_yaml_docs("k8s/ingress-tls.yaml")
    ing = docs[0]
    assert ing["apiVersion"] == "networking.k8s.io/v1"
    assert ing["kind"] == "Ingress"
    assert ing["metadata"]["name"] == "wisecow-ingress"
    assert ing["metadata"]["namespace"] == "wisecow"
    assert ing["metadata"]["annotations"]["nginx.ingress.kubernetes.io/ssl-redirect"] == "true"

    spec = ing["spec"]
    assert spec["ingressClassName"] == "nginx"
    tls = spec["tls"][0]
    assert "wisecow.local" in tls["hosts"]
    assert tls["secretName"] == "wisecow-tls"

    rule = spec["rules"][0]
    assert rule["host"] == "wisecow.local"
    path = rule["http"]["paths"][0]
    assert path["path"] == "/"
    backend_svc = path["backend"]["service"]
    assert backend_svc["name"] == "wisecow-service"
    assert backend_svc["port"]["number"] == 80


def test_k8s_networkpolicy_manifest() -> None:
    docs = _load_yaml_docs("k8s/networkpolicy.yaml")
    np = docs[0]
    assert np["kind"] == "NetworkPolicy"
    assert np["metadata"]["namespace"] == "wisecow"
    assert np["spec"]["podSelector"]["matchLabels"]["app"] == "wisecow"
    assert np["spec"]["ingress"][0]["ports"][0]["port"] == 4499


def test_github_actions_workflow() -> None:
    wf_path = REPO_ROOT / ".github/workflows/ci-cd.yml"
    assert wf_path.exists(), "Missing .github/workflows/ci-cd.yml"
    wf = yaml.safe_load(wf_path.read_text(encoding="utf-8"))

    # PyYAML 1.1 treats unquoted `on:` as boolean True unless quoted, handle both
    triggers = wf.get("on") if "on" in wf else wf.get(True)
    assert triggers is not None
    assert "push" in triggers
    assert "pull_request" in triggers
    assert "workflow_dispatch" in triggers

    assert wf["permissions"]["contents"] == "read"
    assert "packages" not in wf["permissions"]

    jobs = wf["jobs"]
    assert "test" in jobs
    assert "build-and-push" in jobs
    assert jobs["build-and-push"]["permissions"]["packages"] == "write"
    assert "deploy-and-verify" in jobs
    assert "deploy-external" in jobs
    assert "test" in jobs["build-and-push"]["needs"]
    assert "build-and-push" in jobs["deploy-and-verify"]["needs"]

    wf_text = wf_path.read_text(encoding="utf-8")
    for expected in (
        "helm/kind-action@v1",
        "cluster_name: kind",
        "ingress-ready=true",
        "controller-v1.15.1",
        "wisecow-tls",
        "wisecow.local",
        "--cacert /tmp/wisecow.crt",
        "scripts/app_health_checker.py",
        "ENABLE_EXTERNAL_CD",
    ):
        assert expected in wf_text, f"Missing {expected!r} in ci-cd.yml"
