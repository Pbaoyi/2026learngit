import io
import json
import os
import threading
import unittest
from collections import Counter
from http.client import HTTPConnection
from pathlib import Path
from unittest.mock import patch
from urllib.request import build_opener, ProxyHandler
from api.app import route
from api.live import stream
from db.conn import ROOT
from server import Handler

class GIS(unittest.TestCase):
    def test_ranks_and_geojson(self):
        rows=route("GET","/api/v1/risk",{"limit":"884"},None)[1]["items"]
        levels=Counter(r["level"] for r in rows)
        self.assertEqual(levels,{1:9,2:36,3:132,0:707})
        maximum=max(r["score"] for r in rows)
        for r in rows:
            self.assertAlmostEqual(r["height_m"],round(2200*r["score"]/maximum,1),places=1)
        print("levels",dict(sorted(levels.items())),"max_height_m",max(r["height_m"] for r in rows))
        tail=rows[-1]
        single=route("GET","/api/v1/risk",{"cell":tail["cell"]},None)[1]["items"][0]
        self.assertEqual(single,tail)
        at=rows[0]["shift_start"]
        status,fc=route("GET","/tiles/basemap.geojson",{"shift_start":at},None)
        self.assertEqual(status,200)
        keys={"score","level","height_m","lower","upper","cutoff","shift_start"}
        for f in fc["features"]:
            self.assertTrue(keys<=f["properties"].keys())
            if f["properties"]["kind"]=="hotspot":
                self.assertGreater(f["properties"]["z"],2.58)
        print("features",dict(Counter(f["properties"]["kind"] for f in fc["features"])))
        print("sample",json.dumps(fc["features"][0]["properties"],ensure_ascii=False))
        print("meta",json.dumps(fc["meta"],ensure_ascii=False))

    def test_scene(self):
        html=(ROOT/"web/map.html").read_text(encoding="utf8")
        tokens={t:html.count(t) for t in ("fill-extrusion","height_m","pitch:50","EventSource")}
        self.assertTrue(all(tokens.values()))
        print("map.html",tokens)
        js=(ROOT/"web/map.js").read_text(encoding="utf8")
        forbidden={t:js.count(t) for t in ("symbol","text-field")}
        self.assertFalse(any(forbidden.values()))
        print("map.js",forbidden)

    def test_http_stream_in_process(self):
        # Run the real urllib HTTP parser and server dispatch over an anonymous OS pipe.
        # Only the TCP transport is replaced. This test does not claim a loopback TCP pass.
        readfd,writefd=os.pipe()
        reader=os.fdopen(readfd,"rb")
        class Pipe:
            def makefile(self,*args,**kwargs):
                return reader
            def close(self):
                pass
            def sendall(self,data):
                def serve():
                    handler=Handler.__new__(Handler)
                    handler.client_address=("in-process",0)
                    handler.rfile=io.BytesIO(data)
                    handler.log_request=lambda *args:None
                    with os.fdopen(writefd,"wb",buffering=0) as handler.wfile:
                        handler.handle_one_request()
                threading.Thread(target=serve,daemon=True).start()
        real_stream=stream
        with patch.object(HTTPConnection,"connect",lambda conn:setattr(conn,"sock",Pipe())), \
             patch("api.live.stream",lambda last:real_stream(last,duration=.35,heartbeat=.05)), \
             build_opener(ProxyHandler({})).open("http://127.0.0.1:8000/api/v1/stream") as response:
            self.assertEqual(response.headers["Content-Type"],"text/event-stream")
            self.assertEqual(response.headers["Cache-Control"],"no-cache")
            self.assertEqual(response.headers["Connection"],"keep-alive")
            lines=response.read().decode().splitlines()
            idx=lines.index("event: risk")
            print("urllib (HTTP parser + pipe, no TCP)",response.status,response.headers["Content-Type"])
            print(lines[idx]);print(lines[idx+1])
            self.assertIn(": ping",lines)
