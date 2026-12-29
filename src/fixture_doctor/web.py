import functools
import http.server
import json
import re
import threading
from pathlib import Path
from urllib.parse import urlsplit


IDENTIFIER = re.compile(r"[A-Za-z_$][A-Za-z0-9_$]*")


class BundleHandler(http.server.SimpleHTTPRequestHandler):
    def end_headers(self):
        self.send_header("Cross-Origin-Opener-Policy", "same-origin")
        self.send_header("Cross-Origin-Embedder-Policy", "require-corp")
        super().end_headers()

    def send_head(self):
        root = Path(self.directory)
        path = Path(self.translate_path(self.path)).resolve()
        if not path.is_relative_to(root) or not path.is_file():
            self.send_error(404)
            return None
        return super().send_head()

    def log_message(self, format, *args):
        pass


def add_failed_request(report, entry):
    rows = report["failed_requests"]
    for row in rows:
        if all(row.get(key) == value for key, value in entry.items()) and set(row) - {"count"} == entry.keys():
            row["count"] += 1
            return
    if len(rows) < 50:
        rows.append({**entry, "count": 1})
    else:
        report["omitted_failed_requests"] += 1


def test_bundle(args):
    result = {"schema_version": 1, "status": "ERROR", "reason": None, "exit_code": 2, "failed_requests": [], "console_errors": [], "browser_version": None, "blocked_external_hosts": [], "omitted_failed_requests": 0}
    index = args.entry
    if Path(index).name != index or index in {".", ".."} or not IDENTIFIER.fullmatch(args.ready) or args.timeout <= 0:
        return {**result, "reason": "invalid_entry_readiness_or_timeout"}
    directory = args.bundle.resolve()
    if not directory.is_dir():
        return {**result, "reason": "bundle_missing"}
    try:
        from playwright.sync_api import Error, TimeoutError, sync_playwright
    except ImportError:
        return {**result, "reason": "install_fixture_doctor_web_extra"}
    try:
        handler = functools.partial(BundleHandler, directory=str(directory))
        with http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
            listener = threading.Thread(target=server.serve_forever, daemon=True)
            listener.start()
            origin = f"http://127.0.0.1:{server.server_port}"
            try:
                with sync_playwright() as playwright:
                    executable = str(args.chromium.resolve()) if args.chromium else None
                    with playwright.chromium.launch(executable_path=executable, headless=True) as browser:
                        result["browser_version"] = browser.version
                        context = browser.new_context(service_workers="block")
                        def route_request(route):
                            url = route.request.url
                            if url.startswith(origin + "/"):
                                route.continue_()
                            else:
                                host = urlsplit(url).hostname
                                hosts = result["blocked_external_hosts"]
                                if host and host not in hosts and len(hosts) < 20:
                                    hosts.append(host)
                                route.abort()

                        context.route("**/*", route_request)
                        page = context.new_page()
                        errors = []
                        failed = result["failed_requests"]

                        def on_response(response):
                            if response.status >= 400 and response.url.startswith(origin + "/"):
                                add_failed_request(result, {"path": urlsplit(response.url).path, "status": response.status})

                        def on_failure(request):
                            if request.url.startswith(origin + "/"):
                                add_failed_request(result, {"path": urlsplit(request.url).path, "failure": request.failure})

                        page.on("response", on_response)
                        page.on("requestfailed", on_failure)
                        page.on("pageerror", lambda error: errors.append(str(error)))

                        def on_console(message):
                            if message.type == "error" and len(result["console_errors"]) < 20:
                                result["console_errors"].append(message.text[:512])

                        page.on("console", on_console)
                        reason = None
                        try:
                            page.goto(origin + "/" + index, wait_until="load", timeout=args.timeout * 1000)
                            if not failed:
                                page.wait_for_function("(key) => globalThis[key] === true", arg=args.ready,
                                                       timeout=args.timeout * 1000)
                        except TimeoutError:
                            reason = "timeout"
                        except Error as error:
                            reason = str(error)
                        if failed or errors or reason or result["console_errors"]:
                            return {**result, "status": "FAIL", "exit_code": 1, "page_errors": errors,
                                    "reason": ("boot_file_failed" if failed else "page_error" if errors else
                                               reason or "console_error")}
                        return {**result, "status": "PASS", "reason": "ready", "exit_code": 0}
            finally:
                server.shutdown()
                listener.join(timeout=5)
    except (OSError, Error) as error:
        return {**result, "reason": "browser_or_server_unavailable", "detail": str(error)}


def add_command(commands):
    parser = commands.add_parser("test-web", help="Test a trusted Web export over local HTTP in Chromium")
    parser.add_argument("bundle", type=Path)
    parser.add_argument("--entry", default="index.html")
    parser.add_argument("--ready", required=True, help="Global JavaScript property that becomes true when ready")
    parser.add_argument("--chromium", type=Path, help="Explicit Chromium executable")
    parser.add_argument("--timeout", type=int, default=30)
    parser.add_argument("--trusted", action="store_true", required=True)


def run_cli(args):
    report = test_bundle(args)
    print(json.dumps(report, ensure_ascii=True, indent=2))
    return report["exit_code"]
