#!/usr/bin/env python3
"""
哔哩哔哩视频下载器
支持单视频 / 合集 / 番剧
使用方式: python bilibili_downloader.py
然后在浏览器打开 http://localhost:8080
"""

import os
import re
import sys
import json
import threading
import subprocess
from http.server import HTTPServer, BaseHTTPRequestHandler
from urllib.parse import parse_qs, urlparse, urlencode

# ── 配置区 ──────────────────────────────────────────────
PORT        = 8080
SAVE_DIR    = os.path.join(os.getcwd(), "downloads")   # 视频保存目录
COOKIE_FILE = os.path.join(os.getcwd(), "cookies.txt") # cookie 文件路径（Netscape 格式）
# ────────────────────────────────────────────────────────

os.makedirs(SAVE_DIR, exist_ok=True)

# 全局任务状态
task_log: list[str] = []
task_running = False


def log(msg: str):
    print(msg, flush=True)
    task_log.append(msg)


def get_cookie_args() -> list[str]:
    if os.path.isfile(COOKIE_FILE):
        log(f"[info] 使用 cookie: {COOKIE_FILE}")
        return ["--cookies", COOKIE_FILE]
    log(f"[warn] 未找到 cookie ({COOKIE_FILE})")
    return []


def probe_ugc_season(bv: str) -> tuple[str, str] | tuple[None, None]:
    """
    调 B站 API 查询 BV 视频所属的 ugc_season。
    返回 (mid, season_id) 或 (None, None)。
    """
    import urllib.request, ssl
    try:
        api = f"https://api.bilibili.com/x/web-interface/view?bvid={bv}"
        req = urllib.request.Request(api, headers={
            "User-Agent": "Mozilla/5.0",
            "Referer": "https://www.bilibili.com/",
        })
        ctx = ssl.create_default_context()
        with urllib.request.urlopen(req, context=ctx, timeout=10) as resp:
            data = json.loads(resp.read())
        d = data.get("data") or {}
        mid = str(d.get("owner", {}).get("mid", ""))
        season_id = str((d.get("ugc_season") or {}).get("id", ""))
        if mid and season_id:
            log(f"[API]  UP主 mid={mid}，合集 season_id={season_id}")
            return mid, season_id
    except Exception as e:
        log(f"[warn] API 查询失败: {e}")
    return None, None


def resolve_url(url: str) -> str:
    """
    把 B站链接转成 yt-dlp 能识别整个合集的 URL：

    新式合集 → https://space.bilibili.com/<mid>/lists/<sid>
               （BilibiliCollectionList 提取器，能下全部）
    老式分P  → https://www.bilibili.com/video/BVxxx/  + --yes-playlist
    番剧等   → 原样
    """
    log(f"[URL]  原始: {url}")

    bv_match = re.search(r'(BV[0-9A-Za-z]+)', url)
    if not bv_match:
        log("[识别] 非 BV 链接，原样使用")
        return url

    bv = bv_match.group(1)
    log(f"[识别] BV={bv}，查询合集信息…")
    mid, sid = probe_ugc_season(bv)

    if mid and sid:
        # space.bilibili.com/<mid>/lists/<sid> 是 CollectionList 提取器的正确入口
        final = f"https://space.bilibili.com/{mid}/lists/{sid}"
        log(f"[识别] 新式合集 → {final}")
        return final

    # 老式分P / 普通单视频
    clean = f"https://www.bilibili.com/video/{bv}/"
    log(f"[识别] 无合集，使用干净 URL → {clean}")
    return clean


def build_ydl_cmd(url: str) -> list[str]:
    """构造 yt-dlp 命令"""
    final_url = resolve_url(url)

    cmd = [
        sys.executable, "-m", "yt_dlp",
        "--no-warnings",
        "--progress",
        "--merge-output-format", "mp4",
        "-f", "bestvideo+bestaudio/best",
        # 合集放子目录，单视频直接放 downloads/
        "-o", os.path.join(SAVE_DIR, "%(playlist_title,)s%(playlist_title&/|)s%(playlist_index,)s%(playlist_index& - |)s%(title)s.%(ext)s"),
        "--yes-playlist",
    ]

    cmd += get_cookie_args()
    cmd.append(final_url)
    return cmd


def run_download(url: str):
    global task_running
    task_running = True
    task_log.clear()
    log(f"[开始] 目标地址: {url}")
    log(f"[保存至] {SAVE_DIR}")

    cmd = build_ydl_cmd(url)
    log(f"[命令] {' '.join(cmd)}\n")

    try:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        for line in proc.stdout:
            line = line.rstrip()
            if line:
                log(line)
        proc.wait()
        if proc.returncode == 0:
            log("\n✅ 下载完成！")
        else:
            log(f"\n❌ yt-dlp 退出码: {proc.returncode}")
    except Exception as e:
        log(f"\n❌ 错误: {e}")
    finally:
        task_running = False


# ── HTTP 服务器 ──────────────────────────────────────────
HTML_PAGE = """<!DOCTYPE html>
<html lang="zh">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>哔哩哔哩下载器</title>
<style>
  *{box-sizing:border-box;margin:0;padding:0}
  body{font-family:"Segoe UI",sans-serif;background:#0f0f1a;color:#e0e0f0;min-height:100vh;display:flex;flex-direction:column;align-items:center;padding:40px 16px}
  h1{font-size:1.8rem;margin-bottom:8px;color:#fb7299}
  .sub{color:#888;margin-bottom:32px;font-size:.9rem}
  .card{background:#1a1a2e;border-radius:16px;padding:28px;width:100%;max-width:680px;box-shadow:0 8px 32px #0006}
  label{display:block;margin-bottom:8px;color:#aaa;font-size:.85rem;letter-spacing:.5px}
  input{width:100%;padding:12px 16px;border-radius:10px;border:1px solid #333;background:#11111f;color:#e0e0f0;font-size:1rem;outline:none;transition:border .2s}
  input:focus{border-color:#fb7299}
  .row{display:flex;gap:12px;margin-top:16px}
  button{padding:12px 28px;border-radius:10px;border:none;cursor:pointer;font-size:.95rem;font-weight:600;transition:opacity .2s}
  .btn-dl{background:#fb7299;color:#fff;flex:1}
  .btn-dl:hover{opacity:.85}
  .btn-dl:disabled{background:#555;cursor:not-allowed}
  .btn-clear{background:#2a2a3e;color:#aaa}
  .btn-clear:hover{background:#333}
  .log-box{margin-top:24px;background:#0a0a15;border-radius:10px;padding:16px;height:320px;overflow-y:auto;font-family:"Courier New",monospace;font-size:.8rem;line-height:1.6;border:1px solid #222;white-space:pre-wrap;word-break:break-all}
  .status{margin-top:12px;font-size:.85rem;color:#888}
  .status.running{color:#fb7299;animation:pulse 1.2s infinite}
  @keyframes pulse{0%,100%{opacity:1}50%{opacity:.4}}
  a{color:#fb7299;text-decoration:none}
</style>
</head>
<body>
<h1>🎬 哔哩哔哩下载器</h1>
<p class="sub">支持单视频 · 合集 · 番剧 &nbsp;|&nbsp; 保存至 <code style="color:#fb7299">SAVE_DIR_PLACEHOLDER</code></p>
<div class="card">
  <label>B站视频链接</label>
  <input id="url" type="text" placeholder="https://www.bilibili.com/video/BV... 或合集链接">
  <div class="row">
    <button class="btn-dl" id="dlBtn" onclick="startDownload()">⬇ 开始下载</button>
    <button class="btn-clear" onclick="clearLog()">清空日志</button>
  </div>
  <div class="status" id="status">待机中</div>
  <div class="log-box" id="log"></div>
</div>

<script>
let polling = null;

function startDownload(){
  const url = document.getElementById('url').value.trim();
  if(!url){alert('请输入链接');return;}
  document.getElementById('dlBtn').disabled = true;
  document.getElementById('status').textContent = '下载中...';
  document.getElementById('status').className = 'status running';
  fetch('/start',{method:'POST',headers:{'Content-Type':'application/x-www-form-urlencoded'},body:'url='+encodeURIComponent(url)})
    .then(r=>r.json()).then(()=>{ startPolling(); });
}

function startPolling(){
  if(polling) clearInterval(polling);
  polling = setInterval(fetchLog, 800);
}

function fetchLog(){
  fetch('/log').then(r=>r.json()).then(data=>{
    const box = document.getElementById('log');
    box.textContent = data.log;
    box.scrollTop = box.scrollHeight;
    if(!data.running){
      clearInterval(polling);
      document.getElementById('dlBtn').disabled = false;
      document.getElementById('status').textContent = '完成';
      document.getElementById('status').className = 'status';
    }
  });
}

function clearLog(){
  document.getElementById('log').textContent = '';
}

// 页面加载时如果任务正在跑，自动接管
fetch('/log').then(r=>r.json()).then(data=>{
  if(data.running){ startPolling(); document.getElementById('dlBtn').disabled=true; }
  if(data.log){ document.getElementById('log').textContent = data.log; }
});
</script>
</body>
</html>
""".replace("SAVE_DIR_PLACEHOLDER", SAVE_DIR)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass  # 静默 access log

    def send_json(self, data: dict, code=200):
        body = json.dumps(data, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", len(body))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path in ("/", "/index.html"):
            body = HTML_PAGE.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", len(body))
            self.end_headers()
            self.wfile.write(body)

        elif self.path == "/log":
            self.send_json({
                "log": "\n".join(task_log),
                "running": task_running,
            })
        else:
            self.send_response(404)
            self.end_headers()

    def do_POST(self):
        if self.path == "/start":
            length = int(self.headers.get("Content-Length", 0))
            body = self.rfile.read(length).decode()
            params = parse_qs(body)
            url = params.get("url", [""])[0].strip()
            if url and not task_running:
                threading.Thread(target=run_download, args=(url,), daemon=True).start()
                self.send_json({"ok": True})
            else:
                self.send_json({"ok": False, "reason": "already running or no url"})
        else:
            self.send_response(404)
            self.end_headers()


if __name__ == "__main__":
    server = HTTPServer(("0.0.0.0", PORT), Handler)
    print(f"✅ 下载器已启动 → 打开浏览器访问 http://localhost:{PORT}")
    print(f"   视频保存目录: {SAVE_DIR}")
    print(f"   Cookie 文件 : {COOKIE_FILE}")
    print("   按 Ctrl+C 停止\n")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止。")