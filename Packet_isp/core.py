#!/usr/bin/env python3
# Packet_isp/core.py - Packet manager

import sys
import subprocess
import json
import os
import time
import urllib.request
import urllib.parse
import urllib.error
import random
import hashlib
import threading
import shutil
from pathlib import Path
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor, as_completed
from shiroko_netai import TCC

DEFAULT_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"

DEFAULT_CONFIG = {
    "download_dir": str(Path.home() / ".isp_cache"),
    "ai_url": "http://127.0.0.1:11434/api/chat",
    "ai_model": "deepseek-r1:1.5b",
    "ai_key": "",
    "user_agent": DEFAULT_UA,
    "log_file": str(Path.home() / ".isp_log.json"),
    "mirrors": [
        "https://pypi.org/simple",
        "https://mirrors.tuna.tsinghua.edu.cn/pypi/web/simple",
        "https://mirrors.aliyun.com/pypi/simple",
    ],
    "current_mirror": 0,
    "max_threads": 4,
}

CONFIG_FILE = Path.home() / ".isp.json"


def load_config():
    if CONFIG_FILE.exists():
        try:
            with open(CONFIG_FILE, "r") as f:
                config = json.load(f)
            for key, default_value in DEFAULT_CONFIG.items():
                if key not in config:
                    config[key] = default_value
            return config
        except (json.JSONDecodeError, ValueError):
            print(f" 配置文件损坏: {CONFIG_FILE}")
            print("   请手动修复或删除后重新运行")
            sys.exit(1)

    with open(CONFIG_FILE, "w") as f:
        json.dump(DEFAULT_CONFIG, f, indent=2)
    print(f" 已创建默认配置文件: {CONFIG_FILE}")
    return DEFAULT_CONFIG.copy()


def save_config(config):
    with open(CONFIG_FILE, "w") as f:
        json.dump(config, f, indent=2)


CONFIG = load_config()
CONFIG["download_dir"] = Path(CONFIG["download_dir"]).expanduser()
CONFIG["log_file"] = Path(CONFIG["log_file"]).expanduser()
CONFIG["download_dir"].mkdir(parents=True, exist_ok=True)


def get_user_agent():
    return CONFIG.get("user_agent", DEFAULT_UA)


def save_config_to_file():
    config_to_save = CONFIG.copy()
    config_to_save["download_dir"] = str(config_to_save["download_dir"])
    config_to_save["log_file"] = str(config_to_save["log_file"])
    with open(CONFIG_FILE, "w") as f:
        json.dump(config_to_save, f, indent=2)


def init_ai():
    ai_url = CONFIG.get("ai_url", "http://127.0.0.1:11434/api/chat")
    ai_model = CONFIG.get("ai_model", "deepseek-r1:1.5b")
    ai_key = CONFIG.get("ai_key", "")
    if ai_url.startswith("http://127.0.0.1") or "localhost" in ai_url:
        return TCC(url=ai_url, model=ai_model)
    else:
        return TCC(url=ai_url, api_key=ai_key, model=ai_model)


ai = init_ai()


def cmd_config_ai(keyword, value):
    if keyword == "key":
        CONFIG["ai_key"] = value
        print(f" AI API Key 已设置")
    elif keyword == "url":
        CONFIG["ai_url"] = value
        print(f" AI API URL 已设置: {value}")
    elif keyword == "model":
        CONFIG["ai_model"] = value
        print(f" AI 模型已设置: {value}")
    else:
        print(f" 未知配置项: {keyword}")
        return
    save_config_to_file()
    global ai
    ai = init_ai()


def cmd_config_ua(ua):
    CONFIG["user_agent"] = ua
    save_config_to_file()
    print(f" User-Agent 已设置")


def cmd_config_threads(num):
    try:
        num = int(num)
        CONFIG["max_threads"] = max(1, min(16, num))
        save_config_to_file()
        print(f" 线程数已设置为: {CONFIG['max_threads']}")
    except:
        print(" 请输入数字")


def cmd_config_show():
    print("\n当前配置:")
    print(f"  User-Agent: {CONFIG.get('user_agent', DEFAULT_UA)[:60]}...")
    print(f"  线程数: {CONFIG.get('max_threads', 4)}")
    print(f"  AI URL: {CONFIG.get('ai_url', '未设置')}")
    print(f"  AI 模型: {CONFIG.get('ai_model', '未设置')}")
    print(f"  AI Key: {'已设置' if CONFIG.get('ai_key') else '未设置'}")
    print(f"  下载目录: {CONFIG.get('download_dir')}")
    print(f"  当前镜像: {CONFIG['mirrors'][CONFIG['current_mirror']]}")
    print(f"\n配置文件: {CONFIG_FILE}")


def load_log():
    if CONFIG["log_file"].exists():
        with open(CONFIG["log_file"]) as f:
            return json.load(f)
    return {"install": [], "download": []}


def save_log(log):
    with open(CONFIG["log_file"], "w") as f:
        json.dump(log, f, indent=2)


def log_install(package, version):
    log = load_log()
    log["install"].append({
        "package": package,
        "version": version,
        "time": datetime.now().isoformat()
    })
    save_log(log)


def log_download(url, dest, success=True):
    log = load_log()
    log["download"].append({
        "url": url,
        "dest": str(dest),
        "success": success,
        "time": datetime.now().isoformat()
    })
    save_log(log)


class DownloadProgress:
    def __init__(self, total_size):
        self.total = total_size
        self.downloaded = 0
        self.start_time = time.time()
        self.lock = threading.Lock()

    def update(self, size):
        with self.lock:
            self.downloaded += size

    def get_speed(self):
        elapsed = time.time() - self.start_time
        if elapsed == 0:
            return 0
        return self.downloaded / elapsed / 1024

    def get_percent(self):
        if self.total == 0:
            return 0
        return (self.downloaded / self.total) * 100


def download_chunk_with_retry(url, start, end, temp_path, chunk_index, ua, max_retries=3):
    for attempt in range(max_retries):
        try:
            req = urllib.request.Request(url)
            req.add_header('User-Agent', ua)
            req.add_header('Range', f'bytes={start}-{end}')
            with urllib.request.urlopen(req, timeout=30) as resp:
                with open(f"{temp_path}.part{chunk_index}", 'wb') as f:
                    while True:
                        chunk = resp.read(8192)
                        if not chunk:
                            break
                        f.write(chunk)
            return True
        except Exception as e:
            if attempt < max_retries - 1:
                time.sleep(2 ** attempt)
                continue
            print(f"\n❌ 分片 {chunk_index} 下载失败: {e}")
            return False
    return False


def merge_chunks(temp_path, num_chunks, dest_path):
    with open(dest_path, 'wb') as outfile:
        for i in range(num_chunks):
            chunk_file = f"{temp_path}.part{i}"
            if os.path.exists(chunk_file):
                with open(chunk_file, 'rb') as infile:
                    outfile.write(infile.read())
                os.remove(chunk_file)
    return True


def download_file_multithread(url, dest_path, num_threads=None, resume=True, ua=None):
    dest_path = Path(dest_path)
    temp_path = dest_path.with_suffix(dest_path.suffix + ".tmp")
    user_agent = ua or get_user_agent()
    if num_threads is None:
        num_threads = CONFIG.get("max_threads", 4)

    req = urllib.request.Request(url, method='HEAD')
    req.add_header('User-Agent', user_agent)
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            total_size = int(resp.headers.get('Content-Length', 0))
    except:
        total_size = 0

    if total_size == 0:
        return download_file_single(url, dest_path, ua=user_agent)

    downloaded = 0
    existing_chunks = []
    if resume:
        for i in range(num_threads):
            chunk_file = f"{temp_path}.part{i}"
            if os.path.exists(chunk_file):
                downloaded += os.path.getsize(chunk_file)
                existing_chunks.append(i)

    if downloaded >= total_size:
        merge_chunks(temp_path, num_threads, dest_path)
        print(f" 已完成: {dest_path}")
        return True

    print(f" 多线程下载: {url}")
    print(f" 保存: {dest_path}")
    print(f" 大小: {total_size / 1024 / 1024:.2f} MB")
    print(f" 线程数: {num_threads}")
    if downloaded:
        print(f" 续传: {downloaded / 1024 / 1024:.2f} MB")

    chunk_size = total_size // num_threads
    chunks = []
    for i in range(num_threads):
        start = i * chunk_size
        end = start + chunk_size - 1 if i < num_threads - 1 else total_size - 1
        if i not in existing_chunks:
            chunks.append((i, start, end))

    progress = DownloadProgress(total_size)
    progress.downloaded = downloaded

    with ThreadPoolExecutor(max_workers=num_threads) as executor:
        futures = {}
        for i, start, end in chunks:
            future = executor.submit(
                download_chunk_with_retry, url, start, end, temp_path, i, user_agent, 3)
            futures[future] = i

        for future in as_completed(futures):
            chunk_index = futures[future]
            if future.result():
                chunk_file = f"{temp_path}.part{chunk_index}"
                if os.path.exists(chunk_file):
                    progress.update(os.path.getsize(chunk_file))
            else:
                print(f" 分片 {chunk_index} 下载失败")
                return False

    for i in range(num_threads):
        chunk_file = f"{temp_path}.part{i}"
        if not os.path.exists(chunk_file):
            print(f" 分片 {i} 缺失")
            return False

    merge_chunks(temp_path, num_threads, dest_path)
    print(f" 下载完成: {dest_path}")
    log_download(url, dest_path, True)
    return True


def download_file_single(url, dest_path, ua=None):
    dest_path = Path(dest_path)
    temp_path = dest_path.with_suffix(dest_path.suffix + ".part")
    user_agent = ua or get_user_agent()
    req = urllib.request.Request(url)
    req.add_header('User-Agent', user_agent)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            total_size = int(resp.headers.get('Content-Length', 0))
            downloaded = 0
            start_time = time.time()
            with open(temp_path, 'wb') as f:
                while True:
                    chunk = resp.read(8192)
                    if not chunk:
                        break
                    f.write(chunk)
                    downloaded += len(chunk)
                    if total_size:
                        percent = (downloaded / total_size) * 100
                        elapsed = time.time() - start_time
                        speed = downloaded / elapsed / 1024 if elapsed > 0 else 0
                        print(f"\r  进度: {percent:.1f}% | 速度: {speed:.1f} KB/s",
                              end="", flush=True)
        temp_path.rename(dest_path)
        print(f"\n 下载完成: {dest_path}")
        log_download(url, dest_path, True)
        return True
    except Exception as e:
        print(f"\n 下载失败: {e}")
        log_download(url, dest_path, False)
        return False


def auto_extract(filepath):
    filepath = Path(filepath)
    extract_dir = filepath.parent / filepath.stem
    if filepath.suffix in ['.zip', '.tar', '.gz', '.bz2']:
        print(f" 解压: {filepath}")
        import zipfile, tarfile
        try:
            if filepath.suffix == '.zip':
                with zipfile.ZipFile(filepath, 'r') as zf:
                    zf.extractall(extract_dir)
            elif filepath.suffix in ['.tar', '.gz', '.bz2']:
                mode = 'r:gz' if filepath.suffix == '.gz' else 'r:bz2' if filepath.suffix == '.bz2' else 'r'
                with tarfile.open(filepath, mode) as tf:
                    tf.extractall(extract_dir)
            print(f" 解压完成: {extract_dir}")
            return extract_dir
        except Exception as e:
            print(f" 解压失败: {e}")
    return None


def switch_mirror():
    CONFIG["current_mirror"] = (CONFIG["current_mirror"] + 1) % len(CONFIG["mirrors"])
    print(f" 切换到镜像: {CONFIG['mirrors'][CONFIG['current_mirror']]}")
    save_config_to_file()


def fetch_pypi_metadata(package):
    for i in range(len(CONFIG["mirrors"])):
        mirror = CONFIG["mirrors"][(CONFIG["current_mirror"] + i) % len(CONFIG["mirrors"])]
        url = mirror.replace("/simple", "") + f"/pypi/{package}/json"
        try:
            req = urllib.request.Request(url, headers={'User-Agent': get_user_agent()})
            with urllib.request.urlopen(req, timeout=10) as resp:
                return json.loads(resp.read().decode())
        except:
            continue
    return None


def install_package(package):
    metadata = fetch_pypi_metadata(package)
    if not metadata:
        print(f" 未找到包: {package}")
        return False
    version = metadata["info"]["version"]
    print(f" 安装 {package}=={version}")
    result = subprocess.run([sys.executable, "-m", "pip", "install", package])
    if result.returncode == 0:
        log_install(package, version)
        print(f" 安装成功")
        return True
    return False


def uninstall_package(package):
    print(f" 卸载 {package}")
    result = subprocess.run([sys.executable, "-m", "pip", "uninstall", package, "-y"])
    return result.returncode == 0


def get_all_versions(package):
    metadata = fetch_pypi_metadata(package)
    if not metadata:
        return []
    versions = list(metadata["releases"].keys())
    try:
        from packaging.version import Version
        versions.sort(key=Version, reverse=True)
    except:
        versions.sort(reverse=True)
    return versions


def update_all_packages():
    log = load_log()
    installed = log.get("install", [])
    if not installed:
        print("没有找到通过 isp 安装的包记录")
        return
    print(f"找到 {len(installed)} 个通过 isp 安装的包")
    for item in installed:
        package = item["package"]
        print(f"\n 检查更新: {package}")
        result = subprocess.run([sys.executable, "-m", "pip", "install", "--upgrade", package])
        if result.returncode == 0:
            print(f" {package} 已更新")
        else:
            print(f" {package} 更新失败")


def self_update():
    print(" 正在检查 isp 更新...")
    try:
        req = urllib.request.Request(
            "https://api.github.com/repos/shiroko973/Packet_isp/releases/latest",
            headers={'User-Agent': get_user_agent()})
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read().decode())
            download_url = None
            for asset in data.get("assets", []):
                if asset.get("name", "").endswith(".whl") or asset.get("name", "").endswith(".tar.gz"):
                    download_url = asset.get("browser_download_url")
                    break
        if download_url:
            print(f"发现新版本: {data.get('tag_name', '')}")
            confirm = input("是否更新 isp？(y/n): ").strip().lower()
            if confirm == 'y':
                dest = CONFIG["download_dir"] / "isp_update.whl"
                if download_file_multithread(download_url, dest):
                    subprocess.run([sys.executable, "-m", "pip", "install", "--upgrade", str(dest)])
                    print(" isp 已更新，请重新运行")
                    return True
        else:
            print("已经是最新版本")
        return False
    except Exception as e:
        print(f" 检查更新失败: {e}")
        return False


def search_pypi(keyword):
    url = f"https://pypi.org/search/?q={keyword}&o=json"
    try:
        req = urllib.request.Request(url, headers={'User-Agent': get_user_agent()})
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read().decode())
            results = data.get("results", [])[:10]
            if not results:
                print(f"未找到相关包: {keyword}")
                return
            print(f"\n搜索结果 ({keyword}):")
            for r in results:
                print(f"  {r['name']} - {r.get('summary', '无描述')[:60]}")
    except Exception as e:
        print(f"搜索失败: {e}")


def batch_download_concurrent(url_file):
    try:
        with open(url_file, 'r') as f:
            urls = [line.strip() for line in f if line.strip() and not line.startswith('#')]
        if not urls:
            print("没有找到有效的 URL")
            return
        print(f"找到 {len(urls)} 个 URL，开始并发下载...")

        def download_one(url):
            filename = url.split("/")[-1].split("?")[0] or "download"
            dest = CONFIG["download_dir"] / filename
            return url, download_file_multithread(url, dest)

        with ThreadPoolExecutor(max_workers=CONFIG.get("max_threads", 4)) as executor:
            futures = {executor.submit(download_one, url): url for url in urls}
            for future in as_completed(futures):
                url, success = future.result()
                status = "✅" if success else "❌"
                print(f"{status} {url[:80]}...")
    except Exception as e:
        print(f"批量下载失败: {e}")


def ai_search_and_install(requirement):
    print(f" AI 搜索: {requirement}")
    prompt = f"用户需求: {requirement}\n推荐一个最合适的 PyPI 包名，只返回包名。"
    package = ai.send(prompt).strip().lower()
    print(f" AI 推荐: {package}")
    confirm = input(f"是否安装 {package}？(y/n): ").strip().lower()
    if confirm == 'y':
        install_package(package)


def ai_download(description, ua=None):
    print(f" AI 分析: {description}")
    prompt = f"用户想下载: {description}\n请返回一个可以直接下载的 URL。"
    url = ai.send(prompt).strip()
    if not url.startswith("http"):
        print(" AI 未能生成有效链接")
        return
    print(f" AI 链接: {url}")
    filename = url.split("/")[-1].split("?")[0] or "download"
    dest = CONFIG["download_dir"] / filename
    if download_file_multithread(url, dest, ua=ua):
        auto_extract(dest)


def show_log():
    log = load_log()
    print("\n 安装记录:")
    for item in log["install"][-10:]:
        print(f"  {item['time'][:19]} - {item['package']}=={item['version']}")
    print("\n 下载记录:")
    for item in log["download"][-10:]:
        print(f"  {item['time'][:19]} - {'✅' if item['success'] else '❌'} {item['url'][:50]}...")


def main():
    import argparse
    parser = argparse.ArgumentParser(description="ISP - 全能下载工具 + 包管理器", add_help=False)
    parser.add_argument("cmd", nargs="?", help="命令")
    parser.add_argument("args", nargs="*", help="参数")
    parser.add_argument("--ua", help="自定义 User-Agent")
    parser.add_argument("--threads", "-t", type=int, help="线程数（覆盖配置）")
    parser.add_argument("--help", "-h", action="store_true", help="帮助")

    args_list = sys.argv[1:]

    custom_ua = None
    custom_threads = None
    filtered_args = []
    i = 0
    while i < len(args_list):
        if args_list[i] == "--ua" and i + 1 < len(args_list):
            custom_ua = args_list[i + 1]
            i += 2
        elif args_list[i] == "--threads" and i + 1 < len(args_list):
            custom_threads = args_list[i + 1]
            i += 2
        elif args_list[i] == "-t" and i + 1 < len(args_list):
            custom_threads = args_list[i + 1]
            i += 2
        else:
            filtered_args.append(args_list[i])
            i += 1

    if not filtered_args or "--help" in filtered_args or "-h" in filtered_args:
        print("=" * 50)
        print("ISP - Packet manager")
        print("=" * 50)
        print("\n用法:\n  包管理:\n    isp install <包名>                安装\n    isp uninstall <包名>              卸载\n    isp update --all                  批量更新\n    isp search <关键词>               搜索 PyPI 包\n    isp versions <包名>               查看版本\n    isp list                          已安装列表\n\n  下载:\n    isp download <URL>                下载文件（多线程）\n    isp download -r <文件>            并发批量下载\n    isp download -a <描述>            AI 下载\n\n  自更新:\n    isp self-update                   更新 isp 自身\n\n  AI:\n    isp ai install <需求>             AI 搜索并安装\n    isp ai api key/url/model <值>     配置 AI\n    isp ai api show                   查看 AI 配置\n\n  配置:\n    isp config ua <UA>                设置默认 User-Agent\n    isp config threads <数量>         设置线程数 (1-16)\n    isp config show                   查看所有配置\n\n  其他:\n    isp mirror                        切换镜像\n    isp log                           查看日志\n    isp clear                         清空缓存\n\n  选项:\n    --ua <UA>                         临时自定义 User-Agent\n    --threads / -t <数量>             临时设置线程数")
        return

    cmd = filtered_args[0]
    args = filtered_args[1:]

    threads = custom_threads or CONFIG.get("max_threads", 4)

    if cmd == "install" and args:
        for pkg in args:
            install_package(pkg)
    elif cmd == "uninstall" and args:
        for pkg in args:
            uninstall_package(pkg)
    elif cmd == "update" and args and args[0] == "--all":
        update_all_packages()
    elif cmd == "search" and args:
        search_pypi(" ".join(args))
    elif cmd == "versions" and args:
        for pkg in args:
            versions = get_all_versions(pkg)
            if versions:
                print(f"\n{pkg} 所有版本:")
                for v in versions[:15]:
                    print(f"  {v}")
    elif cmd == "list":
        subprocess.run([sys.executable, "-m", "pip", "list"])
    elif cmd == "self-update":
        self_update()
    elif cmd == "download":
        if not args:
            print("请指定 URL、-a 或 -r")
        elif args[0] == "-a" and len(args) > 1:
            ai_download(" ".join(args[1:]), ua=custom_ua)
        elif args[0] == "-r" and len(args) > 1:
            batch_download_concurrent(args[1])
        else:
            url = args[0]
            filename = args[1] if len(args) > 1 else url.split("/")[-1].split("?")[0]
            dest = CONFIG["download_dir"] / filename
            download_file_multithread(url, dest, num_threads=threads, ua=custom_ua)
    elif cmd == "ai":
        if len(args) < 2:
            print("用法: isp ai install <需求> 或 isp ai api <key|url|model> <值>")
        elif args[0] == "install":
            ai_search_and_install(" ".join(args[1:]))
        elif args[0] == "api":
            if len(args) < 3:
                print("用法: isp ai api key/url/model <值>")
            elif args[1] == "key":
                cmd_config_ai("key", args[2])
            elif args[1] == "url":
                cmd_config_ai("url", args[2])
            elif args[1] == "model":
                cmd_config_ai("model", args[2])
            elif args[1] == "show":
                cmd_config_show()
            else:
                print(f"未知配置: {args[1]}")
        else:
            print(f"未知 AI 命令: {args[0]}")
    elif cmd == "config":
        if len(args) < 2:
            print("用法: isp config ua/threads/show <值>")
        elif args[0] == "ua":
            cmd_config_ua(" ".join(args[1:]))
        elif args[0] == "threads":
            cmd_config_threads(args[1])
        elif args[0] == "show":
            cmd_config_show()
        else:
            print(f"未知配置: {args[0]}")
    elif cmd == "mirror":
        switch_mirror()
    elif cmd == "log":
        show_log()
    elif cmd == "clear":
        shutil.rmtree(CONFIG["download_dir"])
        CONFIG["download_dir"].mkdir()
        print(" 已清空缓存")
    else:
        print(f"未知命令: {cmd}\n使用 'isp --help' 查看帮助")


if __name__ == "__main__":
    main()