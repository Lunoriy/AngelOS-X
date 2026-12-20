"""QEMU VM driver (monitor + serial console) and serial guest shell."""
from __future__ import annotations

import os
import re
import shutil
import signal
import socket
import subprocess
import threading
import time
from pathlib import Path

from .iso import find_ovmf, kvm_usable
from .result import Result


class QemuVm:
    def __init__(self, *, iso: Path, esp: Path, work: Path, out: Path,
                 mem_mb: int, cpus: int, target_disk: Path | None = None,
                 target_format: str = "qcow2", boot_from_target: bool = False,
                 name: str = "angelos-qemu-smoke", qmp: bool = False,
                 root_squashfs: Path | None = None) -> None:
        self.iso = iso
        self.esp = esp
        self.root_squashfs = root_squashfs
        self.work = work
        self.out = out
        self.mem_mb = mem_mb
        self.cpus = cpus
        self.target_disk = target_disk
        self.target_format = target_format
        self.boot_from_target = boot_from_target
        self.name = name
        self.proc: subprocess.Popen | None = None
        self.serial_sock = work / "serial.sock"
        self.mon_sock = work / "monitor.sock"
        self.qmp_enabled = qmp
        self.qmp_sock = work / "qmp.sock"
        self.qmp = None
        self.buf = ""
        self.lock = threading.Lock()
        self.ser: socket.socket | None = None
        self.logf = None
        self.kvm = kvm_usable()
        self.cmd: list[str] = []
        self.screenshot_n = 0

    def build_cmd(self) -> list[str]:
        ovmf_code, ovmf_vars = find_ovmf()
        vars_copy = self.work / "OVMF_VARS.fd"
        shutil.copyfile(ovmf_vars, vars_copy)
        accel = ["-enable-kvm", "-cpu", "host"] if self.kvm else \
                ["-accel", "tcg,thread=multi", "-cpu", "max"]
        cmd = [
            "qemu-system-x86_64",
            "-name", self.name,
            "-machine", "q35",
            "-m", str(self.mem_mb),
            "-smp", str(self.cpus),
            *accel,
            "-drive", f"if=pflash,format=raw,readonly=on,file={ovmf_code}",
            "-drive", f"if=pflash,format=raw,file={vars_copy}",
        ]
        if self.boot_from_target:
            if self.target_disk is None:
                raise RuntimeError("boot_from_target requires target_disk")
            # Installed target disk as the only boot source (OVMF UEFI).
            cmd += [
                "-drive", f"file={self.target_disk},format={self.target_format},if=none,id=target0",
                "-device", "virtio-blk-pci,drive=target0,bootindex=1",
            ]
        else:
            # Test ESP (systemd-boot + patched entries + kernel/initramfs)
            cmd += [
                "-drive", f"file={self.esp},format=raw,if=none,id=esp0",
                "-device", "virtio-blk-pci,drive=esp0,bootindex=1",
            ]
            if self.root_squashfs is not None:
                # Live root filesystem from the ISO as a raw squashfs disk (/dev/vdb).
                cmd += [
                    "-drive", f"file={self.root_squashfs},format=raw,if=none,id=root0,readonly=on",
                    "-device", "virtio-blk-pci,drive=root0",
                ]
            if self.target_disk is not None:
                # Second disk used as the unattended installation target.
                cmd += [
                    "-drive", f"file={self.target_disk},format={self.target_format},if=none,id=target0",
                    "-device", "virtio-blk-pci,drive=target0,bootindex=3",
                ]
            # Original ISO as CD-ROM, found by the initramfs via archisosearchuuid
            cmd += [
                "-drive", f"file={self.iso},media=cdrom,readonly=on,if=none,id=cd0",
                "-device", "virtio-scsi-pci,id=scsi0",
                "-device", "scsi-cd,drive=cd0,bootindex=2",
            ]
        cmd += [
            "-device", "virtio-vga",
            "-device", "virtio-rng-pci",
            "-netdev", "user,id=n0",
            "-device", "virtio-net-pci,netdev=n0",
            "-device", "qemu-xhci",
            "-device", "usb-tablet",
            "-display", "none",
            "-no-reboot",
            "-chardev", f"socket,id=ser0,path={self.serial_sock},server=on,wait=on",
            "-serial", "chardev:ser0",
            "-monitor", f"unix:{self.mon_sock},server=on,wait=off",
            "-pidfile", str(self.work / "qemu.pid"),
        ]
        if self.qmp_enabled:
            cmd += ["-qmp", f"unix:{self.qmp_sock},server=on,wait=off"]
        return cmd

    def _early_exit_error(self) -> str:
        return (
            f"QEMU exited early (status {self.proc.returncode if self.proc else '?'}): "
            f"{(self.out / 'qemu.log').read_text(errors='replace')[-800:]}"
        )

    def start(self) -> None:
        self.cmd = self.build_cmd()
        qemu_log = open(self.out / "qemu.log", "w")
        self.proc = subprocess.Popen(self.cmd, stdout=qemu_log, stderr=subprocess.STDOUT,
                                     start_new_session=True)
        # The serial chardev uses wait=on: QEMU blocks with the VM created until
        # our client connects, so no early boot output is lost. Connect to it
        # first, then wait for the monitor socket.
        deadline = time.time() + 30
        while True:
            if self.proc.poll() is not None:
                raise RuntimeError(self._early_exit_error())
            if self.serial_sock.exists():
                try:
                    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                    s.settimeout(1.0)
                    s.connect(str(self.serial_sock))
                    self.ser = s
                    break
                except OSError:
                    pass
            if time.time() > deadline:
                raise RuntimeError("QEMU serial socket did not become connectable within 30 s")
            time.sleep(0.1)
        self.logf = open(self.out / "serial.log", "a")
        threading.Thread(target=self._reader, daemon=True).start()
        deadline = time.time() + 30
        while not self.mon_sock.exists():
            if self.proc.poll() is not None:
                raise RuntimeError(self._early_exit_error())
            if time.time() > deadline:
                raise RuntimeError("QEMU monitor socket did not appear within 30 s")
            time.sleep(0.1)

    def _reader(self) -> None:
        assert self.ser is not None
        while True:
            try:
                data = self.ser.recv(4096)
            except socket.timeout:
                continue
            except OSError:
                break
            if not data:
                break
            text = data.decode("utf-8", "replace")
            with self.lock:
                self.buf += text
            if self.logf:
                self.logf.write(text)
                self.logf.flush()

    def text(self) -> str:
        with self.lock:
            return self.buf

    def send(self, data: str) -> None:
        if self.ser is None:
            raise RuntimeError("serial socket is not connected")
        self.ser.sendall(data.encode("utf-8", "replace"))

    def wait_for(self, pattern: str, timeout: float,
                 start: int = 0) -> re.Match | None:
        regex = re.compile(pattern)
        deadline = time.time() + timeout
        last_hb = time.time()
        while time.time() < deadline:
            m = regex.search(self.text()[start:])
            if m:
                return m
            if self.proc is not None and self.proc.poll() is not None:
                return None
            if time.time() - last_hb > 30:
                tail = self.text()[-200:].replace("\r", " ").replace("\n", " ")
                print(f"... still waiting for /{pattern}/ ({int(timeout)}s budget; "
                      f"tail: {tail!r})", flush=True)
                last_hb = time.time()
            time.sleep(0.3)
        return None

    def monitor(self, command: str, timeout: float = 15) -> str:
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(timeout)
        s.connect(str(self.mon_sock))
        buf = b""
        try:
            # read greeting up to the first prompt
            while b"(qemu) " not in buf:
                chunk = s.recv(4096)
                if not chunk:
                    break
                buf += chunk
            s.sendall(command.encode() + b"\n")
            if command.strip() in ("quit", "q"):
                return ""
            buf = b""
            deadline = time.time() + timeout
            while b"(qemu) " not in buf and time.time() < deadline:
                try:
                    chunk = s.recv(4096)
                except socket.timeout:
                    break
                if not chunk:
                    break
                buf += chunk
            return buf.decode("utf-8", "replace")
        finally:
            s.close()

    def screenshot(self, name: str, result: Result) -> None:
        screens = self.out / "screens"
        screens.mkdir(parents=True, exist_ok=True)
        self.screenshot_n += 1
        stem = f"{self.screenshot_n:02d}-{name}"
        ppm = screens / f"{stem}.ppm"
        png = screens / f"{stem}.png"
        try:
            self.monitor(f"screendump {ppm}")
            time.sleep(0.4)
            if not ppm.is_file() or ppm.stat().st_size == 0:
                raise RuntimeError("screendump produced no file")
            converted = False
            if shutil.which("pnmtopng"):
                r = subprocess.run(["pnmtopng", str(ppm), str(png)],
                                   capture_output=True, timeout=60)
                converted = r.returncode == 0 and png.is_file()
            if not converted and shutil.which("convert"):
                r = subprocess.run(["convert", str(ppm), str(png)],
                                   capture_output=True, timeout=60)
                converted = r.returncode == 0 and png.is_file()
            if converted:
                ppm.unlink(missing_ok=True)
                result.screenshots.append(png.name)
            else:
                result.screenshots.append(ppm.name)
        except Exception as exc:  # screenshots are best effort
            result.add("WARN", f"screenshot {name}", str(exc))

    def stop(self) -> None:
        if self.proc is None:
            return
        try:
            if self.qmp is not None:
                self.qmp.close()
                self.qmp = None
        except Exception:
            pass
        try:
            if self.proc.poll() is None:
                try:
                    self.monitor("quit", timeout=5)
                except OSError:
                    pass
                try:
                    self.proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    os.killpg(os.getpgid(self.proc.pid), signal.SIGTERM)
                    try:
                        self.proc.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        os.killpg(os.getpgid(self.proc.pid), signal.SIGKILL)
        except Exception:
            pass
        try:
            if self.ser:
                self.ser.close()
        except OSError:
            pass
        if self.logf:
            try:
                self.logf.close()
            except OSError:
                pass


class Guest:
    """Runs commands through a login shell on the serial console."""

    def __init__(self, vm: QemuVm, result: Result) -> None:
        self.vm = vm
        self.result = result
        self.cmd_id = 0

    def run(self, command: str, timeout: float = 90) -> tuple[int, str]:
        self.cmd_id += 1
        cid = self.cmd_id
        # Split sentinel literals so the echoed command line never matches
        # the sentinel printed by the shell.
        line = (
            f"printf '\\n__QS''B_{cid}__\\n'; {{ {command} ; }} 2>&1; "
            f"printf '\\n__QS''E_{cid}__=%s\\n' \"$?\"\n"
        )
        mark = len(self.vm.text())
        self.vm.send(line)
        m = self.vm.wait_for(rf"__QSE_{cid}__:?=(\d+)", timeout, start=mark)
        if not m:
            return 124, f"<timeout after {int(timeout)}s waiting for command output>"
        status = int(m.group(1))
        # wait_for searched text()[start:], so m.end() is relative to mark.
        chunk = self.vm.text()[mark:mark + m.end()]
        b = re.search(rf"__QSB_{cid}__\r?\n", chunk)
        body = chunk[b.end():] if b else chunk
        e = re.search(rf"\n?__QSE_{cid}__:?=", body)
        if e:
            body = body[:e.start()]
        body = body.replace("\r\n", "\n").replace("\r", "\n")
        return status, body.strip("\n")

    def login(self, user: str = "angel", attempts: int = 3,
              password: str | None = None) -> bool:
        for attempt in range(1, attempts + 1):
            if not self.vm.wait_for(r"login: ", 60 if attempt > 1 else 120):
                self.result.add("WARN", "serial login", f"no login prompt (attempt {attempt})")
                continue
            self.vm.send(user + "\n")
            mark = len(self.vm.text())
            if not self.vm.wait_for(r"Password:", 20, start=mark):
                if self.vm.wait_for(r"Login incorrect|login: ", 3, start=mark):
                    time.sleep(2)
                    continue
                self.vm.send("\n")
            else:
                # The live user `angel` has an empty password; an installed
                # system requires the password chosen by the installer.
                self.vm.send((password or "") + "\n")
            # Probe for the shell prompt until the ready marker comes back.
            probe_mark = len(self.vm.text())
            for _ in range(20):
                self.vm.send("echo __QEMU_SMOKE_REA''DY__\n")
                if self.vm.wait_for(r"__QEMU_SMOKE_READY__", 3, start=probe_mark):
                    return True
                if re.search(r"Login incorrect|Login timed out", self.vm.text()[probe_mark:]):
                    break
                time.sleep(1)
            time.sleep(3)
        return False
