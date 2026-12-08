#!/usr/bin/env python3
"""
Core module: Endpoint Fuzzer
Fuzzes REST API endpoints with different IDs, methods, query params, headers.
Integrated into main pipeline after api_endpoint_mapper.
"""
import json
import sys
from pathlib import Path
from typing import Dict, List, Optional

import requests
from rich.console import Console
from rich.table import Table

console = Console()


class EndpointFuzzer:
    """Fuzzes REST API endpoints for hidden functionality."""

    def __init__(self, base_url: str, token: Optional[str] = None,
                 email: Optional[str] = None, password: Optional[str] = None,
                 timeout: int = 10):
        self.base_url = base_url.rstrip("/")
        if not self.base_url.endswith("/api"):
            self.base_url = f"{self.base_url}/api"
        self.token = token
        self.timeout = timeout
        self.results: Dict[str, List[Dict]] = {
            "id_variants": [],
            "method_variants": [],
            "query_params": [],
            "headers": [],
            "path_traversal": [],
            "encoding": [],
        }
        self._ensure_auth(email, password)

    def _ensure_auth(self, email, password):
        if self.token:
            return
        if not email or not password:
            raise ValueError("Provide either token or email+password")
        for ep in ["auth/register", "auth/login"]:
            try:
                r = requests.post(f"{self.base_url}/{ep}",
                                  json={"email": email, "password": password},
                                  timeout=self.timeout)
                data = r.json()
                if data.get("success") and data.get("token"):
                    self.token = data["token"]
                    console.print(f"[green]Auth OK via {ep}[/green]")
                    return
            except Exception as e:
                console.print(f"[red]{ep} failed: {e}[/red]")
        raise RuntimeError("Authentication failed")

    def _headers(self, extra: Optional[Dict] = None) -> Dict[str, str]:
        h = {}
        if self.token:
            h["Authorization"] = f"Bearer {self.token}"
        if extra:
            h.update(extra)
        return h

    def _req(self, method: str, path: str, extra_headers: Optional[Dict] = None,
             body: Optional[Dict] = None) -> Optional[requests.Response]:
        try:
            url = f"{self.base_url}{path}"
            h = self._headers(extra_headers)
            if method == "GET":
                return requests.get(url, headers=h, timeout=self.timeout)
            elif method == "POST":
                return requests.post(url, headers=h, json=body or {}, timeout=self.timeout)
            elif method == "PUT":
                return requests.put(url, headers=h, json=body or {}, timeout=self.timeout)
            elif method == "PATCH":
                return requests.patch(url, headers=h, json=body or {}, timeout=self.timeout)
            elif method == "DELETE":
                return requests.delete(url, headers=h, timeout=self.timeout)
            elif method == "OPTIONS":
                return requests.options(url, headers=h, timeout=self.timeout)
            elif method == "HEAD":
                return requests.head(url, headers=h, timeout=self.timeout)
        except Exception:
            return None

    def _record(self, category: str, method: str, path: str, status: int, body: str,
                note: str = ""):
        entry = {"method": method, "path": path, "status": status,
                 "body": body[:300], "note": note}
        self.results[category].append(entry)
        color = "green" if status in (200, 201) else "yellow" if status == 403 else "dim"
        console.print(f"  [{color}][{status}][/{color}] {method:6s} {path} {note}")

    def fuzz_ids(self, endpoints: List[str],
                 ids: Optional[List[str]] = None) -> List[Dict]:
        if not ids:
            ids = ["1", "2", "3", "admin", "flag", "secret", "root",
                   "test", "user", "0", "-1", "null", "undefined",
                   "admin-note-1", "admin-note-2",
                   "00000000-0000-0000-0000-000000000001"]
        console.print(f"\n[bold cyan][1/6] ID variants ({len(ids)} ids × {len(endpoints)} endpoints)[/bold cyan]")
        for ep in endpoints:
            for i in ids:
                path = ep.replace("{id}", i)
                r = self._req("GET", path)
                if r and r.status_code in (200, 201, 403):
                    self._record("id_variants", "GET", path, r.status_code, r.text)
        return self.results["id_variants"]

    def fuzz_methods(self, endpoints: List[str],
                     methods: Optional[List[str]] = None) -> List[Dict]:
        if not methods:
            methods = ["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "HEAD"]
        console.print(f"\n[bold cyan][2/6] HTTP methods ({len(methods)} methods × {len(endpoints)} endpoints)[/bold cyan]")
        for ep in endpoints:
            path = ep.replace("{id}", "1")
            for m in methods:
                r = self._req(m, path)
                if r and r.status_code in (200, 201, 405, 403):
                    self._record("method_variants", m, path, r.status_code, r.text)
        return self.results["method_variants"]

    def fuzz_query_params(self, endpoints: List[str],
                          params: Optional[List[str]] = None) -> List[Dict]:
        if not params:
            params = ["?all=true", "?admin=true", "?userId=admin",
                      "?include=all", "?role=admin", "?isAdmin=1",
                      "?debug=1", "?test=1", "?format=json",
                      "?view=admin", "?type=all", "?limit=9999",
                      "?offset=0", "?sort=id", "?order=asc",
                      "?fields=*", "?expand=all", "?verbose=1"]
        console.print(f"\n[bold cyan][3/6] Query params ({len(params)} params)[/bold cyan]")
        for ep in endpoints:
            base = ep.replace("/{id}", "").replace("{id}", "")
            for p in params:
                r = self._req("GET", f"{base}{p}")
                if r and r.status_code in (200, 201):
                    self._record("query_params", "GET", f"{base}{p}", r.status_code, r.text)
        return self.results["query_params"]

    def fuzz_headers(self, endpoints: List[str],
                     headers_list: Optional[List[Dict]] = None) -> List[Dict]:
        if not headers_list:
            headers_list = [
                {"X-Admin": "true"}, {"X-Admin": "1"},
                {"X-User-Id": "admin"}, {"X-User-Role": "admin"},
                {"X-Forwarded-For": "127.0.0.1"},
                {"X-Original-URL": "/api/admin"},
                {"X-Rewrite-URL": "/api/admin"},
                {"X-Host": "localhost"},
                {"X-Forwarded-Host": "localhost"},
                {"Referer": "http://localhost/"},
                {"Origin": "http://localhost"},
            ]
        console.print(f"\n[bold cyan][4/6] Custom headers ({len(headers_list)} headers)[/bold cyan]")
        for ep in endpoints:
            path = ep.replace("{id}", "1")
            for h in headers_list:
                r = self._req("GET", path, extra_headers=h)
                if r and r.status_code in (200, 201, 403):
                    self._record("headers", "GET", path, r.status_code, r.text,
                                 note=f"headers={h}")
        return self.results["headers"]

    def fuzz_path_traversal(self, endpoints: List[str],
                            payloads: Optional[List[str]] = None) -> List[Dict]:
        if not payloads:
            payloads = ["../flag", "../../flag", "....//flag",
                        "%2e%2e/flag", "..%2f..%2fflag",
                        "/etc/passwd", "/proc/self/environ",
                        "flag%00", "flag.json", "flag.bak",
                        "flag.old", "flag~", ".flag", "_flag"]
        console.print(f"\n[bold cyan][5/6] Path traversal ({len(payloads)} payloads)[/bold cyan]")
        for ep in endpoints:
            for p in payloads:
                path = ep.replace("{id}", p)
                r = self._req("GET", path)
                if r and r.status_code not in (404, 400):
                    self._record("path_traversal", "GET", path, r.status_code, r.text)
        return self.results["path_traversal"]

    def fuzz_encoding(self, endpoints: List[str],
                      ids: Optional[List[str]] = None) -> List[Dict]:
        if not ids:
            ids = ["flag", "admin", "secret"]
        console.print(f"\n[bold cyan][6/6] Encoding variants ({len(ids)} ids)[/bold cyan]")
        for ep in endpoints:
            for i in ids:
                variants = [
                    i.upper(), i.lower(), i.capitalize(),
                    f"{i}.json", f"{i}.xml", f"{i}.bak",
                    f"{i}~", f".{i}", f"_{i}",
                    f"{i}/", f"//{i}",
                ]
                for v in variants:
                    path = ep.replace("{id}", v)
                    r = self._req("GET", path)
                    if r and r.status_code in (200, 201, 403):
                        self._record("encoding", "GET", path, r.status_code, r.text)
        return self.results["encoding"]

    def run(self, endpoints: Optional[List[str]] = None) -> Dict:
        if not endpoints:
            endpoints = ["/notes/{id}", "/users/{id}", "/api/{id}"]
        console.print(f"\n[bold magenta]=== Endpoint Fuzz: {self.base_url} ===[/bold magenta]")
        self.fuzz_ids(endpoints)
        self.fuzz_methods(endpoints)
        self.fuzz_query_params(endpoints)
        self.fuzz_headers(endpoints)
        self.fuzz_path_traversal(endpoints)
        self.fuzz_encoding(endpoints)
        return self.results

    def save_report(self, output_path: str) -> str:
        Path(output_path).parent.mkdir(parents=True, exist_ok=True)
        with open(output_path, "w") as f:
            json.dump(self.results, f, indent=2)
        console.print(f"\n[green]Report saved: {output_path}[/green]")
        return output_path

    def print_summary(self):
        table = Table(title="Endpoint Fuzz Summary")
        table.add_column("Category", style="cyan")
        table.add_column("Hits", justify="right", style="green")
        for cat, hits in self.results.items():
            table.add_row(cat, str(len(hits)))
        console.print(table)


def run_from_cli():
    import argparse
    p = argparse.ArgumentParser(description="Endpoint fuzzer")
    p.add_argument("--base-url", required=True)
    p.add_argument("--token", default=None)
    p.add_argument("--email", default=None)
    p.add_argument("--password", default=None)
    p.add_argument("--endpoints", nargs="+", default=["/notes/{id}"])
    p.add_argument("--output", default="reports/endpoint_fuzz.json")
    args = p.parse_args()

    fuzzer = EndpointFuzzer(
        base_url=args.base_url,
        token=args.token,
        email=args.email,
        password=args.password,
    )
    fuzzer.run(endpoints=args.endpoints)
    fuzzer.print_summary()
    fuzzer.save_report(args.output)


if __name__ == "__main__":
    run_from_cli()
