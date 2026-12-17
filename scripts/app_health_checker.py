"""Application Health Checker CLI (Problem Statement 2 — Objective 4).

Checks HTTP/HTTPS endpoints for expected status codes, optional body substring
presence, and request latency, reporting ``up`` vs ``down``.
"""

from __future__ import annotations

import argparse
import json
import time
import warnings
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests
import urllib3


def _utc_timestamp() -> str:
    return datetime.now(timezone.utc).isoformat()


def _append_log(log_file: str | None, lines: list[str]) -> None:
    if not log_file:
        return
    target = Path(log_file)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("a", encoding="utf-8") as fh:
        for line in lines:
            fh.write(f"{line}\n")


def _sanitize_log_text(value: Any) -> str:
    if value is None:
        return "None"
    return str(value).replace("\r", " ").replace("\n", " ")


def check_endpoint(
    url: str,
    timeout: float = 5.0,
    expected_statuses: tuple[int, ...] = (200,),
    verify_tls: bool = True,
    contains: str | None = None,
    headers: dict[str, str] | None = None,
    cacert: str | None = None,
) -> dict[str, Any]:
    """Check a single HTTP/HTTPS URL and classify its health as 'up' or 'down'."""
    ts = _utc_timestamp()
    start = time.perf_counter()
    verify_arg: bool | str = cacert if cacert else verify_tls

    try:
        with warnings.catch_warnings():
            if not verify_tls and not cacert:
                warnings.simplefilter(
                    "ignore", urllib3.exceptions.InsecureRequestWarning
                )
            resp = requests.get(
                url,
                timeout=timeout,
                verify=verify_arg,
                headers=headers or {},
            )
    except requests.exceptions.RequestException as exc:
        latency_ms = round((time.perf_counter() - start) * 1000.0, 2)
        return {
            "url": url,
            "status": "down",
            "http_status": None,
            "latency_ms": latency_ms,
            "error": str(exc),
            "timestamp": ts,
        }

    latency_ms = round((time.perf_counter() - start) * 1000.0, 2)
    http_status = int(resp.status_code)

    if http_status not in expected_statuses:
        return {
            "url": url,
            "status": "down",
            "http_status": http_status,
            "latency_ms": latency_ms,
            "error": f"Unexpected HTTP status {http_status} (expected {expected_statuses})",
            "timestamp": ts,
        }

    if contains is not None and contains not in resp.text:
        return {
            "url": url,
            "status": "down",
            "http_status": http_status,
            "latency_ms": latency_ms,
            "error": f"Response body missing expected text: {contains!r}",
            "timestamp": ts,
        }

    return {
        "url": url,
        "status": "up",
        "http_status": http_status,
        "latency_ms": latency_ms,
        "error": None,
        "timestamp": ts,
    }


def check_all(
    urls: list[str],
    timeout: float = 5.0,
    expected_statuses: tuple[int, ...] = (200,),
    verify_tls: bool = True,
    contains: str | None = None,
    headers: dict[str, str] | None = None,
    log_file: str | None = None,
    as_json: bool = False,
    cacert: str | None = None,
) -> tuple[list[dict[str, Any]], int]:
    """Check a list of URLs, optionally log/print results, and return (results, exit_code)."""
    results = [
        check_endpoint(
            url,
            timeout=timeout,
            expected_statuses=expected_statuses,
            verify_tls=verify_tls,
            contains=contains,
            headers=headers,
            cacert=cacert,
        )
        for url in urls
    ]

    all_up = bool(results) and all(item["status"] == "up" for item in results)
    exit_code = 0 if all_up else 1
    overall_status = "up" if all_up else "down"

    log_lines = [
        (
            f"[{item['timestamp']}] {item['status'].upper()} {_sanitize_log_text(item['url'])} "
            f"http_status={item['http_status']} latency_ms={item['latency_ms']} "
            f"error={_sanitize_log_text(item['error'])}"
        )
        for item in results
    ]
    _append_log(log_file, log_lines)

    if as_json:
        print(json.dumps({"overall_status": overall_status, "results": results}))
    else:
        for line in log_lines:
            print(line)

    return results, exit_code


def _parse_expected_statuses(raw_values: list[str] | None) -> tuple[int, ...]:
    if not raw_values:
        return (200,)
    statuses: list[int] = []
    for item in raw_values:
        for token in item.split(","):
            stripped = token.strip()
            if stripped:
                statuses.append(int(stripped))
    return tuple(statuses) if statuses else (200,)


def _parse_headers(raw_headers: list[str] | None, parser: argparse.ArgumentParser) -> dict[str, str]:
    headers: dict[str, str] = {}
    for item in raw_headers or []:
        if ":" not in item:
            parser.error(f"Invalid --header value {item!r}; expected 'Key: Value'")
        key, val = item.split(":", 1)
        headers[key.strip()] = val.strip()
    return headers


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Check HTTP/HTTPS application endpoints and report up/down status."
    )
    parser.add_argument("--url", action="append", required=True, dest="urls")
    parser.add_argument("--expected-status", action="append", dest="expected_statuses")
    parser.add_argument("--timeout", type=float, default=5.0)
    parser.add_argument("--insecure", action="store_true")
    parser.add_argument("--cacert", type=str, default=None)
    parser.add_argument("--contains", type=str, default=None)
    parser.add_argument("--header", action="append", dest="headers")
    parser.add_argument("--log-file", type=str, default=None)
    parser.add_argument("--json", action="store_true", dest="as_json")
    return parser


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for application health checking."""
    parser = _build_parser()
    args = parser.parse_args(argv)

    try:
        expected_statuses = _parse_expected_statuses(args.expected_statuses)
    except ValueError as exc:
        parser.error(f"Invalid --expected-status value: {exc}")

    headers = _parse_headers(args.headers, parser)

    _, exit_code = check_all(
        args.urls,
        timeout=args.timeout,
        expected_statuses=expected_statuses,
        verify_tls=not args.insecure,
        contains=args.contains,
        headers=headers or None,
        log_file=args.log_file,
        as_json=args.as_json,
        cacert=args.cacert,
    )
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
