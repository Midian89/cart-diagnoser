# Cart Diagnoser Round 1 -- GUI visual-state screenshot harness.
#
# For every (state x scale) pair: launch the packaged exe in
# --gui-state harness mode against a prepared CARTDIAG_HOME, wait
# for its ready marker, screenshot the real window, drop the done
# marker, and record the shot (path, SHA-256, byte size) plus the
# app's own audit JSON into a manifest. Shots + manifest are the
# release artifacts for the visual-state gate.
#
# Usage:
#   powershell -ExecutionPolicy Bypass -File gui_states.ps1 `
#     -ExePath C:\Pax\cart-diagnoser\dist-v3\CartDiagnoser.exe `
#     -AppHome C:\Pax\cart-diagnoser\harness-home `
#     -OutDir  C:\Pax\cart-diagnoser\shots-r1
param(
    [Parameter(Mandatory = $true)][string]$ExePath,
    [Parameter(Mandatory = $true)][string]$AppHome,
    [Parameter(Mandatory = $true)][string]$OutDir,
    [string[]]$States = @('no_cartridge', 'family_detected', 'redzone',
                          'batman', 'analysis_in_progress',
                          'partial_acquisition', 'error_recovery'),
    [string[]]$Scales = @('1.0', '1.5', '2.0')
)
$ErrorActionPreference = 'Continue'
Add-Type -AssemblyName System.Drawing
Add-Type @"
using System;
using System.Text;
using System.Runtime.InteropServices;
public class WinRect {
    [DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr h, out RECT r);
    [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr h);
    [DllImport("user32.dll")] public static extern bool PrintWindow(IntPtr h, IntPtr hdc, uint flags);
    public struct RECT { public int Left, Top, Right, Bottom; }
}
public class WinFind {
    delegate bool EnumProc(IntPtr h, IntPtr p);
    [DllImport("user32.dll")] static extern bool EnumWindows(EnumProc cb, IntPtr p);
    [DllImport("user32.dll")] static extern int GetWindowText(IntPtr h, StringBuilder s, int n);
    [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr h, out uint pid);
    // FindWindow() returns 0 in this session even for windows that
    // demonstrably exist (verified by enumeration), so windows are
    // located by enumeration + exact title comparison instead.
    public static IntPtr FindByTitle(string title, out uint pid) {
        IntPtr found = IntPtr.Zero;
        uint foundPid = 0;
        EnumWindows((h, p) => {
            var sb = new StringBuilder(512);
            GetWindowText(h, sb, 512);
            if (sb.ToString() == title) {
                uint wp;
                GetWindowThreadProcessId(h, out wp);
                found = h; foundPid = wp;
                return false;
            }
            return true;
        }, IntPtr.Zero);
        pid = foundPid;
        return found;
    }
}
"@

# Orphan cleanup: harness windows from an interrupted run would
# duplicate this run's titles. Only processes whose window title
# carries the harness marker are touched -- the user's own Cart
# Diagnoser windows (plain title) are never matched.
Get-Process CartDiagnoser -ErrorAction SilentlyContinue |
    Where-Object { $_.MainWindowTitle.StartsWith('Cart Diagnoser [harness') } |
    ForEach-Object { Stop-Process -Id $_.Id -Force -ErrorAction SilentlyContinue }

New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
$env:CARTDIAG_HOME = $AppHome
$manifest = @()

foreach ($scale in $Scales) {
    foreach ($state in $States) {
        $tag = "$state`_$($scale -replace '\.', 'p')"
        $ready = Join-Path $OutDir "ready-$tag.txt"
        $done = Join-Path $OutDir "done-$tag.txt"
        $auditPath = Join-Path $OutDir "audit-$tag.json"
        Remove-Item $ready, $done, $auditPath -ErrorAction SilentlyContinue
        $shot = Join-Path $OutDir "shot-$tag.png"
        $args = @('--gui-state', $state, '--gui-scale', $scale,
                  '--gui-harness-dir', $OutDir)
        $proc = Start-Process -FilePath $ExePath -ArgumentList $args `
            -WorkingDirectory $AppHome -PassThru
        $waited = 0
        while (-not (Test-Path $ready) -and $waited -lt 150) {
            Start-Sleep -Seconds 2
            $waited += 2
            if ($proc.HasExited) { break }
        }
        $entry = [ordered]@{ state = $state; scale = $scale; tag = $tag }
        $winPid = 0
        if (Test-Path $ready) {
            # Find THIS harness window by its unique title (other
            # Cart Diagnoser windows may be open on the desktop),
            # then capture the window's own surface with
            # PrintWindow (PW_RENDERFULLCONTENT) so overlapping
            # windows cannot contaminate the shot.
            $title = "Cart Diagnoser [harness $tag]"
            $h = [IntPtr]::Zero
            $winPid = 0
            $rect = New-Object WinRect+RECT
            $w = 0; $ht = 0
            for ($try = 0; $try -lt 20; $try++) {
                $pidOut = 0
                $found = [WinFind]::FindByTitle($title, [ref]$pidOut)
                if ($found -ne [IntPtr]::Zero) {
                    $winPid = $pidOut
                    $cand = New-Object WinRect+RECT
                    if ([WinRect]::GetWindowRect($found, [ref]$cand)) {
                        $cw = $cand.Right - $cand.Left
                        $ch = $cand.Bottom - $cand.Top
                        if ($cw -gt 200 -and $ch -gt 200) {
                            $h = $found; $rect = $cand
                            $w = $cw; $ht = $ch
                            break
                        }
                    }
                }
                Start-Sleep -Milliseconds 750
            }
            if ($h -eq [IntPtr]::Zero) {
                $entry.status = 'FAILED: harness window not found'
            } else {
                try {
                    [WinRect]::SetForegroundWindow($h) | Out-Null
                    Start-Sleep -Milliseconds 600
                    $bmp = New-Object System.Drawing.Bitmap $w, $ht
                    $g = [System.Drawing.Graphics]::FromImage($bmp)
                    $hdc = $g.GetHdc()
                    $printed = [WinRect]::PrintWindow($h, $hdc, 2)
                    $g.ReleaseHdc($hdc)
                    if (-not $printed) {
                        $g.CopyFromScreen($rect.Left, $rect.Top, 0, 0,
                                          (New-Object System.Drawing.Size $w, $ht))
                    }
                    $bmp.Save($shot, [System.Drawing.Imaging.ImageFormat]::Png)
                    $g.Dispose(); $bmp.Dispose()
                    $entry.file = Split-Path $shot -Leaf
                    $entry.bytes = (Get-Item $shot).Length
                    $entry.sha256 = (Get-FileHash $shot -Algorithm SHA256).Hash.ToLower()
                    $entry.window_px = @($w, $ht)
                    $entry.status = 'captured'
                } catch {
                    $entry.status = "FAILED: capture error: $($_.Exception.Message)"
                }
            }
            if (Test-Path $auditPath) {
                $entry.audit = Get-Content $auditPath -Raw | ConvertFrom-Json
            }
        } else {
            $entry.status = 'FAILED: no ready marker'
        }
        New-Item -ItemType File -Force -Path $done | Out-Null
        $proc.WaitForExit(30000) | Out-Null
        if (-not $proc.HasExited) { $proc.Kill() }
        # The window lives in the bootloader's child process; make
        # sure it is gone too (it normally exits on the done file).
        if ($winPid) {
            Stop-Process -Id $winPid -Force -ErrorAction SilentlyContinue
        }
        $manifest += $entry
        Write-Output "$tag : $($entry.status)"
    }
}
$manifest | ConvertTo-Json -Depth 6 |
    Set-Content (Join-Path $OutDir 'manifest.json') -Encoding UTF8
Write-Output "MANIFEST: $(Join-Path $OutDir 'manifest.json')"
