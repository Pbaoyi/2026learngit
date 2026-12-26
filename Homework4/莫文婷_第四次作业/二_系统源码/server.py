from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from urllib.parse import urlsplit,parse_qs
from pathlib import Path
import argparse
import re
import tempfile
import json
from api.app import route

def cookie_token(header):
    for part in (header or "").split(";"):
        name,_,value=part.strip().partition("=")
        if name=="sid":
            return value
    return None

class Handler(BaseHTTPRequestHandler):
    def dispatch(self):
        url=urlsplit(self.path)
        query = {}
        for key, values in parse_qs(url.query, keep_blank_values=True).items():
            keep_blanks = url.path == "/api/v1/deploy" or (
                key == "shift_start" and url.path in ("/api/v1/risk", "/tiles/basemap.geojson")
            )
            if not keep_blanks:
                values = [value for value in values if value]
            if values:
                query[key] = values[-1]
        body=None
        token=cookie_token(self.headers.get("Cookie"))
        upload_dir = None
        try:
            if self.command == "POST" and url.path == "/api/v1/import/upload":
                length = int(self.headers.get("Content-Length", 0) or 0)
                if length <= 0:
                    raise ValueError("没有收到文件")
                if length > 200 * 1024 * 1024:
                    raise ValueError("文件过大，上限 200 MB")
                name = Path(query.get("name") or "upload.csv").name
                name = re.sub(r"[^0-9A-Za-z_.\-\u4e00-\u9fff]", "_", name)[:100].rstrip(".") or "upload"
                if re.fullmatch(r"(?i:con|prn|aux|nul|com\d|lpt\d)(?:\..*)?", name):
                    name = "_" + name[:99]
                query["name"] = name
                upload_dir = tempfile.TemporaryDirectory(prefix="cw_upload_")
                target = Path(upload_dir.name) / name
                with target.open("xb") as output:
                    while length:
                        chunk = self.rfile.read(min(length, 65536))
                        if not chunk:
                            raise ValueError("上传文件不完整")
                        output.write(chunk)
                        length -= len(chunk)
                body = {"_upload": str(target)}
            elif self.command=="POST":
                length=int(self.headers.get("Content-Length",0))
                if not 0<=length<=65536:
                    raise ValueError("请求体过大")
                body=json.loads(self.rfile.read(length) or b"{}")
                if not isinstance(body,dict):
                    raise ValueError("请求体必须是对象")
            if self.command=="GET" and url.path=="/api/v1/stream":
                from api.live import stream
                self.send_response(200)
                self.send_header("Content-Type","text/event-stream")
                self.send_header("Cache-Control","no-cache")
                self.send_header("Connection","keep-alive")
                self.end_headers()
                try:
                    for frame in stream(self.headers.get("Last-Event-ID","")):
                        self.wfile.write(frame)
                        self.wfile.flush()
                except (BrokenPipeError,ConnectionResetError,ConnectionAbortedError):
                    pass
                finally:
                    self.close_connection=True
                return
            status,result=route(self.command,url.path,query,body,token)
        except ValueError as exc:
            status,result=400,{"message":str(exc)}
        except Exception as exc:  # noqa: BLE001
            # A routing bug must not kill the connection thread; report it as JSON.
            import traceback
            traceback.print_exc()
            status,result=500,{"code":"INTERNAL","message":type(exc).__name__+": "+str(exc)}
        finally:
            if upload_dir is not None:
                upload_dir.cleanup()
        if "_file" in result:
            file=Path(result["_file"])
            content=file.read_bytes()
            mime={".html":"text/html",".js":"application/javascript",".css":"text/css",".jpg":"image/jpeg"}.get(file.suffix,"application/octet-stream")
        elif "_csv" in result:
            content=result["_csv"].encode("utf-8")
            mime="text/csv"
        else:
            content=json.dumps(result,ensure_ascii=False).encode()
            mime="application/json"
        self.send_response(status)
        self.send_header("Content-Type",mime if mime=="image/jpeg" else mime+"; charset=utf-8")
        if mime=="text/csv":
            self.send_header("Content-Disposition",'attachment; filename="shift-risk.csv"')
        if "_cookie" in result:
            self.send_header("Set-Cookie",result["_cookie"])
        self.send_header("Content-Length",str(len(content)))
        self.send_header("Content-Security-Policy","default-src 'self'; connect-src 'self' blob:; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; worker-src blob:; script-src 'self'")
        self.end_headers()
        self.wfile.write(content)

    do_GET=dispatch
    do_POST=dispatch

def serve(port=8000):
    with ThreadingHTTPServer(("127.0.0.1",port),Handler) as http:
        print(f"http://127.0.0.1:{port}/  (Ctrl+C 停止)",flush=True)
        http.serve_forever()

