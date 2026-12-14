param([string]$Out)

# Capture whichever window is in front (a Tk Toplevel dialog, for example).
Add-Type -AssemblyName System.Drawing
if (-not ("WinCapFg" -as [type])) {
    Add-Type @"
using System;
using System.Runtime.InteropServices;
public class WinCapFg {
  [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
  [DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr h, out RECT r);
  [DllImport("user32.dll")] public static extern bool PrintWindow(IntPtr h, IntPtr dc, uint f);
  public struct RECT { public int Left; public int Top; public int Right; public int Bottom; }
}
"@
}

$handle = [WinCapFg]::GetForegroundWindow()
$rect = New-Object WinCapFg+RECT
[WinCapFg]::GetWindowRect($handle, [ref]$rect) | Out-Null
$width = $rect.Right - $rect.Left
$height = $rect.Bottom - $rect.Top
$bitmap = New-Object System.Drawing.Bitmap $width, $height
$graphics = [System.Drawing.Graphics]::FromImage($bitmap)
$dc = $graphics.GetHdc()
[WinCapFg]::PrintWindow($handle, $dc, 2) | Out-Null
$graphics.ReleaseHdc($dc)
$bitmap.Save($Out, [System.Drawing.Imaging.ImageFormat]::Png)
"$width x $height -> $Out"
