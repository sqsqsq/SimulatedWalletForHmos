"""在新的 DSH ACP 会话中核对一份已获授权的摘录，不提供客户端工具。"""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading


def request(process, number, method, **params):
    def send(**message):
        line = json.dumps({"jsonrpc": "2.0", **message}) + "\n"
        process.stdin.write(line.encode())
        process.stdin.flush()

    send(id=number, method=method, params=params)
    answer = []
    for line in process.stdout:
        message = json.loads(line)
        if "method" in message:
            if "id" in message:
                if message["method"] != "session/request_permission":
                    raise RuntimeError("不支持客户端工具请求")
                send(id=message["id"], result={"outcome": {"outcome": "cancelled"}})
            if message["method"] == "session/update":
                data = message["params"]
                if data["sessionId"] != params.get("sessionId"):
                    continue
                update = data["update"]
                if update["sessionUpdate"] == "tool_call":
                    raise RuntimeError("摘录核对出现工具调用，未签收")
                if update["sessionUpdate"] == "agent_message_chunk" and update["content"]["type"] == "text":
                    answer.append(update["content"]["text"])
            continue
        if message.get("id") == number:
            if "error" in message:
                raise RuntimeError(f"{method} 错误 {message['error']['code']}")
            return message["result"], "".join(answer).strip()
    raise RuntimeError(f"{method} 在收到终态前断开")


def model_option(result):
    return next(option for option in result["configOptions"] if option["id"] == "model")


def discuss(process, cwd, args, task):
    request(process, 1, "initialize", protocolVersion=1, clientCapabilities={
        "fs": {"readTextFile": False, "writeTextFile": False}, "terminal": False})
    session, _ = request(process, 2, "session/new", cwd=cwd, mcpServers=[])
    sid = session["sessionId"]
    options = [item["value"] for group in model_option(session)["options"]
               if group.get("group") == args.provider for item in group["options"]
               if json.loads(item["value"]) == [args.provider, args.model]]
    if len(options) != 1:
        raise RuntimeError("当前 ACP 未唯一匹配指定供应商和型号，未发送")
    chosen, _ = request(process, 3, "session/set_config_option", sessionId=sid,
                        configId="model", value=options[0])
    if model_option(chosen)["currentValue"] != options[0]:
        raise RuntimeError("模型回显不一致，未发送")
    print(f"{args.marker} {sid} {options[0]}", file=sys.stderr, flush=True)
    prompt = f"{args.marker} 仅分析下列摘录，不用工具、不委派。回答以 {args.marker} 开头。\n{task}"
    result, text = request(process, 4, "session/prompt", sessionId=sid,
                           prompt=[{"type": "text", "text": prompt}])
    if result.get("stopReason") != "end_turn" or not text.startswith(args.marker) or not text[len(args.marker):].strip():
        raise RuntimeError(f"未签收，终态 {result.get('stopReason')}，请核原会话")
    print(json.dumps({"session": sid, "model": json.loads(options[0]), "answer": text}, ensure_ascii=False))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("provider", choices=["volcengine", "bailian"])
    parser.add_argument("model")
    parser.add_argument("marker")
    parser.add_argument("--timeout", type=int, default=300)
    args = parser.parse_args()
    task = sys.stdin.buffer.read().decode("utf-8-sig").strip()
    dsh = shutil.which("dsh")
    if not task or not args.marker.strip() or args.timeout <= 0 or not dsh:
        parser.error("请核 dsh 命令、标记、UTF-8 任务正文和超时时间")
    with tempfile.TemporaryDirectory() as cwd:
        patch = Path(cwd) / "readonly.yml"
        patch.write_text("- id: permission\n  name: '@deepseek-ai/dsh-permission-presets'\n"
                         "  config: {defaultPreset: read-only}\n", encoding="utf8")
        with subprocess.Popen([dsh, "--profile", "acp", "--patch", str(patch)], cwd=cwd,
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as process:
            timer = threading.Timer(args.timeout, process.kill)
            timer.start()
            try:
                discuss(process, cwd, args, task)
            finally:
                timer.cancel()
                process.stdin.close()
                try:
                    process.wait(5)
                except subprocess.TimeoutExpired:
                    process.kill()


if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError, UnicodeError, json.JSONDecodeError) as exc:
        sys.exit(str(exc))
