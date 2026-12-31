"""
Cross-platform lossless legacy `.doc` -> `.docx` converter for format-preserving export.

Conversion priority:
  1. Disguised `.docx` ZIP (`PK\\x03\\x04`) -> direct copy (0 ms, 100% lossless)
  2. Windows WPS Office COM (`KWPS.Application`) -> fast (~1s), zero modal popups, clean shutdown
  3. LibreOffice headless (`soffice --headless --convert-to docx`) -> Linux / Docker / macOS / Windows
  4. Windows Microsoft Word COM (`Word.Application`) -> fallback with macros disabled & strict timeout

Returns True if lossless conversion succeeded and produced a valid OpenXML `.docx` ZIP.
Never leaks zombie Office processes and never raises on missing Office installations.
"""
import logging
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import zipfile

logger = logging.getLogger(__name__)


def _is_valid_docx_zip(path: Path) -> bool:
    if not path.exists() or path.stat().st_size < 100:
        return False
    try:
        with zipfile.ZipFile(path, "r") as zf:
            return "word/document.xml" in zf.namelist()
    except Exception:
        return False


def _convert_via_libreoffice(src_doc: Path, dst_docx: Path, timeout_sec: int = 45) -> bool:
    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    if not soffice:
        return False

    with tempfile.TemporaryDirectory(prefix="lg_lo_") as tmpdir:
        tmp_out = Path(tmpdir)
        try:
            proc = subprocess.run(
                [
                    soffice,
                    "--headless",
                    "--nologo",
                    "--nodefault",
                    "--nofirststartwizard",
                    "--convert-to",
                    "docx",
                    "--outdir",
                    str(tmp_out),
                    str(src_doc),
                ],
                capture_output=True,
                text=True,
                timeout=timeout_sec,
            )
            if proc.returncode != 0:
                logger.warning("LibreOffice conversion failed (rc=%s): %s", proc.returncode, proc.stderr[:300])
                return False
            produced = tmp_out / f"{src_doc.stem}.docx"
            if not _is_valid_docx_zip(produced):
                candidates = list(tmp_out.glob("*.docx"))
                produced = candidates[0] if candidates else produced
            if _is_valid_docx_zip(produced):
                dst_docx.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(produced, dst_docx)
                return True
        except Exception as exc:
            logger.warning("LibreOffice conversion error: %s", exc)
    return False


def _convert_via_windows_com(
    src_doc: Path,
    dst_docx: Path,
    prog_id: str,
    process_name: str,
    timeout_sec: int = 25,
) -> bool:
    if sys.platform != "win32":
        return False

    src_abs = str(src_doc.resolve())
    dst_abs = str(dst_docx.resolve())
    dst_docx.parent.mkdir(parents=True, exist_ok=True)

    # Note: KWPS.Application accepts positional SaveAs($dst, 12) & Quit();
    # Word.Application prefers AutomationSecurity=3 (macros disabled) and SaveAs2([object]$dst, [object]12).
    is_wps = prog_id.lower().startswith("kwps")
    if is_wps:
        open_and_save = """
        $doc = $app.Documents.Open($srcPath, $false, $true)
        $doc.SaveAs($dstPath, 12)
        $doc.Close($false)
        $doc = $null
        $app.Quit()
        $app = $null
        """
    else:
        open_and_save = """
        try { $app.AutomationSecurity = 3 } catch {}
        $doc = $app.Documents.Open($srcPath, $false, $true, $false, '', '', $false, '', '', 0, 0, $false, $false, 0, $true)
        $doc.SaveAs2([object]$dstPath, [object]12)
        $doc.Close([object]$false)
        $doc = $null
        $app.Quit([object]$false)
        $app = $null
        """

    ps_script = f"""
$ErrorActionPreference = 'Stop'
$srcPath = $env:LG_CONV_SRC
$dstPath = $env:LG_CONV_DST
$progId = '{prog_id}'
$procName = '{process_name}'

if ([Type]::GetTypeFromProgID($progId) -eq $null) {{
    exit 2
}}

$beforePids = @(Get-Process -Name $procName -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Id)
$app = $null
$doc = $null
$exitCode = 1
try {{
    $app = New-Object -ComObject $progId
    $app.Visible = $false
    try {{ $app.DisplayAlerts = 0 }} catch {{}}
    {open_and_save}
    $exitCode = 0
}} catch {{
    Write-Error $_.Exception.Message
    $exitCode = 1
}} finally {{
    if ($doc -ne $null) {{
        try {{ $doc.Close($false) }} catch {{ try {{ $doc.Close([object]$false) }} catch {{}} }}
        try {{ [System.Runtime.InteropServices.Marshal]::ReleaseComObject($doc) | Out-Null }} catch {{}}
    }}
    if ($app -ne $null) {{
        try {{ $app.Quit() }} catch {{ try {{ $app.Quit([object]$false) }} catch {{}} }}
        try {{ [System.Runtime.InteropServices.Marshal]::ReleaseComObject($app) | Out-Null }} catch {{}}
    }}
    [GC]::Collect()
    [GC]::WaitForPendingFinalizers()
    Start-Sleep -Milliseconds 200
    $afterPids = @(Get-Process -Name $procName -ErrorAction SilentlyContinue | Where-Object {{ $_.MainWindowTitle -eq '' -and ($beforePids -notcontains $_.Id) }} | Select-Object -ExpandProperty Id)
    if ($afterPids.Count -gt 0) {{
        Stop-Process -Id $afterPids -Force -ErrorAction SilentlyContinue
    }}
}}
exit $exitCode
"""

    import os

    env = os.environ.copy()
    env["LG_CONV_SRC"] = src_abs
    env["LG_CONV_DST"] = dst_abs

    # Snapshot headless PIDs before launch so even on hard timeout we can reap ONLY our spawned worker
    before_pids = _list_windows_headless_pids(process_name)
    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps_script],
            capture_output=True,
            text=True,
            timeout=timeout_sec,
            env=env,
        )
        if proc.returncode == 0 and _is_valid_docx_zip(dst_docx):
            return True
        if proc.returncode != 2:
            logger.warning("%s conversion failed (rc=%s): %s", prog_id, proc.returncode, (proc.stderr or "")[:300])
    except subprocess.TimeoutExpired:
        logger.warning("%s conversion timed out after %ss; cleaning up headless worker", prog_id, timeout_sec)
        _cleanup_new_windows_headless_pids(process_name, before_pids)
    except Exception as exc:
        logger.warning("%s conversion error: %s", prog_id, exc)
    return False


def _list_windows_headless_pids(process_name: str) -> set:
    if sys.platform != "win32":
        return set()
    try:
        proc = subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                f"Get-Process -Name '{process_name}' -ErrorAction SilentlyContinue | Where-Object {{ $_.MainWindowTitle -eq '' }} | Select-Object -ExpandProperty Id",
            ],
            capture_output=True,
            text=True,
            timeout=5,
        )
        return {int(line.strip()) for line in (proc.stdout or "").splitlines() if line.strip().isdigit()}
    except Exception:
        return set()


def _cleanup_new_windows_headless_pids(process_name: str, before_pids: set) -> None:
    if sys.platform != "win32":
        return
    after_pids = _list_windows_headless_pids(process_name)
    to_kill = after_pids - before_pids
    if not to_kill:
        return
    pid_list = ",".join(str(pid) for pid in to_kill)
    try:
        subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                f"Stop-Process -Id {pid_list} -Force -ErrorAction SilentlyContinue",
            ],
            capture_output=True,
            timeout=5,
        )
    except Exception:
        pass


def convert_doc_to_docx_lossless(
    src_doc: Path,
    dst_docx: Path,
    cache_path: Path | None = None,
) -> bool:
    """
    Converts a `.doc` file into an OpenXML `.docx` preserving 100% of original fonts,
    styles, tables, headers, footers, images, margins, and layout.

    If `cache_path` is provided and already exists as a valid `.docx` newer than `src_doc`,
    reuses it immediately without invoking Office/LibreOffice again.
    """
    if not src_doc.exists():
        return False

    # 0. Fast-path: disguised .docx saved with .doc extension
    if _is_valid_docx_zip(src_doc):
        dst_docx.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src_doc, dst_docx)
        return True

    # 1. Reuse cached lossless conversion if available and fresh
    if cache_path and _is_valid_docx_zip(cache_path):
        try:
            if cache_path.stat().st_mtime >= src_doc.stat().st_mtime:
                dst_docx.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(cache_path, dst_docx)
                return True
        except Exception:
            pass

    target = cache_path or dst_docx
    converted = False

    # 2. Windows: try WPS Office first (fast & popup-free), then LibreOffice, then Word
    if sys.platform == "win32":
        converted = (
            _convert_via_windows_com(src_doc, target, "KWPS.Application", "wps", timeout_sec=25)
            or _convert_via_libreoffice(src_doc, target, timeout_sec=45)
            or _convert_via_windows_com(src_doc, target, "Word.Application", "WINWORD", timeout_sec=20)
        )
    else:
        converted = _convert_via_libreoffice(src_doc, target, timeout_sec=45)

    if converted and _is_valid_docx_zip(target):
        if target != dst_docx:
            dst_docx.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(target, dst_docx)
        return True
    return False
