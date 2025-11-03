from flask import Flask, render_template, request, jsonify, send_from_directory
import paramiko
import os
import uuid
from datetime import datetime

app = Flask(__name__)

# ---------- CONSTANTS ----------
LOG_DIR = "logs"
os.makedirs(LOG_DIR, exist_ok=True)

# ---------- SSH EXECUTION ----------
def ssh_exec(ip, user, password, cmd):
    try:
        ssh = paramiko.SSHClient()
        ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        ssh.connect(ip, username=user, password=password, timeout=10)
        stdin, stdout, stderr = ssh.exec_command(cmd, get_pty=True)
        if "sudo" in cmd:
            stdin.write(password + "\n")
            stdin.flush()
        out = stdout.read().decode(errors="ignore")
        err = stderr.read().decode(errors="ignore")
        ssh.close()
        return out.strip() or err.strip()
    except Exception as e:
        return f"SSH error: {e}"

# ---------- LOG CREATION ----------
def create_log_file(action, ip):
    folder_path = os.path.join(LOG_DIR, action)
    os.makedirs(folder_path, exist_ok=True)
    now = datetime.now()
    created_time = now.strftime("%Y-%m-%d %H:%M:%S")
    fname_time = now.strftime("%Y-%m-%d_%H-%M-%S")
    log_name = f"{fname_time}_{ip}.log"
    log_path = os.path.join(folder_path, log_name)
    open(log_path, "a").close()
    return created_time, log_path

# ---------- CHECK TOOLS ----------
@app.route("/check-tools", methods=["POST"])
def check_tools():
    data = request.get_json()
    ip, user, pwd = data["ip"], data["username"], data["password"]
    created_time, log_file = create_log_file("CHECK_TOOLS", ip)

    tools = ["lscpu", "free", "df", "top", "lsblk", "uname"]
    installed, missing = [], []

    for t in tools:
        res = ssh_exec(ip, user, pwd, f"which {t}")
        if "/usr" in res or "/bin" in res:
            installed.append(t)
        else:
            missing.append(t)

    with open(log_file, "w") as f:
        f.write(f"[{created_time}] API: CHECK_TOOLS\n")
        f.write(f"Remote IP: {ip}\n")
        f.write("------------------------------------------------------------\n")
        f.write(f"Installed Tools: {installed}\n")
        f.write(f"Missing Tools: {missing}\n")
        f.write("------------------------------------------------------------\n")

    return jsonify({
        "status": "success",
        "action": "CHECK_TOOLS",
        "created_time": created_time,
        "log_file": log_file,
        "installed_tools": installed,
        "missing_tools": missing
    })

# ---------- INSTALL TOOLS ----------
@app.route("/install-tools", methods=["POST"])
def install_tools():
    data = request.get_json()
    ip, user, pwd = data["ip"], data["username"], data["password"]
    created_time, log_file = create_log_file("INSTALL_TOOLS", ip)

    tools = ["lscpu", "free", "df", "top", "lsblk", "uname"]
    installed_before, missing_before = [], []

    for t in tools:
        res = ssh_exec(ip, user, pwd, f"which {t}")
        if "/usr" in res or "/bin" in res:
            installed_before.append(t)
        else:
            missing_before.append(t)

    if not missing_before:
        with open(log_file, "w") as f:
            f.write(f"[{created_time}] API: INSTALL_TOOLS\n")
            f.write(f"Remote IP: {ip}\nAll tools already installed.\n")
        return jsonify({
            "status": "success",
            "message": "All tools already installed",
            "created_time": created_time,
            "log_file": log_file
        })

    install_cmds = [
        f"echo '{pwd}' | sudo -S apt-get update -y",
        f"echo '{pwd}' | sudo -S apt-get install -y {' '.join(missing_before)}"
    ]
    output = ""
    for cmd in install_cmds:
        output += ssh_exec(ip, user, pwd, cmd) + "\n"

    installed_after, missing_after = [], []
    for t in tools:
        res = ssh_exec(ip, user, pwd, f"which {t}")
        if "/usr" in res or "/bin" in res:
            installed_after.append(t)
        else:
            missing_after.append(t)

    with open(log_file, "w") as f:
        f.write(f"[{created_time}] API: INSTALL_TOOLS\n")
        f.write(f"Remote IP: {ip}\n")
        f.write("------------------------------------------------------------\n")
        f.write(f"Installed After: {installed_after}\nMissing After: {missing_after}\n")
        f.write("------------------------------------------------------------\n")

    return jsonify({
        "status": "success",
        "message": "Tool installation complete",
        "created_time": created_time,
        "log_file": log_file,
        "installed_tools": installed_after,
        "missing_tools": missing_after
    })

# ---------- RUN DIAGNOSTICS ----------
@app.route("/run-commands", methods=["POST"])
def run_commands():
    data = request.get_json()
    ip, user, pwd = data["ip"], data["username"], data["password"]

    task_id = str(uuid.uuid4())[:8]
    created_time, log_file = create_log_file("RUN_DIAGNOSTICS", f"{task_id}_on_{ip}")

    commands = {
        "cpu": "top -bn1 | grep 'Cpu(s)'",
        "mem": "free -m | grep Mem",
        "disk": "df / | tail -1"
    }

    results = {key: ssh_exec(ip, user, pwd, cmd) for key, cmd in commands.items()}
    cpu_usage = parse_cpu(results["cpu"])
    mem_usage = parse_mem(results["mem"])
    disk_usage = parse_disk(results["disk"])

    health_report = {
        "CPU": "FAIL" if cpu_usage > 50 else "OK",
        "Memory": "FAIL" if mem_usage > 75 else "OK",
        "Disk": "FAIL" if disk_usage > 75 else "OK"
    }

    with open(log_file, "w") as f:
        f.write(f"[{created_time}] Task ID: {task_id}\n")
        f.write(f"Remote IP: {ip}\n")
        f.write("------------------------------------------------------------\n")
        f.write(f"CPU Usage: {cpu_usage}%\nMemory Usage: {mem_usage}%\nDisk Usage: {disk_usage}%\n")
        f.write("------------------------------------------------------------\n")
        f.write("Health Report:\n")
        for k, v in health_report.items():
            f.write(f"{k}: {v}\n")

    return jsonify({
        "status": "success",
        "task_id": task_id,
        "created_time": created_time,
        "log_file": log_file,
        "report": {
            "CPU (%)": cpu_usage,
            "Memory (%)": mem_usage,
            "Disk (%)": disk_usage
        },
        "health": health_report
    })

# ---------- DISPLAY LOGS ----------
@app.route("/display-logs", methods=["POST"])
def display_logs():
    data = request.get_json()
    filename = data.get("filename", "").strip()
    found_file = None
    for root, _, files in os.walk(LOG_DIR):
        if filename in files:
            found_file = os.path.join(root, filename)
            break
    if not found_file:
        return jsonify({"status": "failed", "error": "Log file not found"})
    with open(found_file, "r") as f:
        content = f.read()
    return jsonify({"status": "success", "filename": filename, "content": content})

# ---------- PARSERS ----------
def parse_cpu(out):
    try:
        for p in out.split(","):
            if "id" in p:
                idle = float(p.strip().split()[0])
                return round(100 - idle, 2)
    except Exception:
        pass
    return 0.0

def parse_mem(out):
    try:
        parts = out.split()
        total, used = float(parts[1]), float(parts[2])
        return round((used / total) * 100, 2)
    except Exception:
        return 0.0

def parse_disk(out):
    try:
        return float(out.split()[4].replace("%", ""))
    except Exception:
        return 0.0

# ---------- HOME ROUTE ----------
@app.route("/")
def home():
    return send_from_directory(".", "index.html")

# ---------- MAIN ----------
if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=True)
