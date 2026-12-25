"""ЦЕХ — уведомления Windows: новый вопрос человеку, готовый результат."""
import base64
import subprocess
import threading

# AppUserModelID Powershell позволяет показывать тост без регистрации своего приложения
_PS_APP_ID = r"{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell\v1.0\powershell.exe"

_PS = r"""
$ErrorActionPreference = 'SilentlyContinue'
$title = [System.Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('%(t)s'))
$message = [System.Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('%(m)s'))
$shown = $false
try {
  [Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] > $null
  $xml = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent([Windows.UI.Notifications.ToastTemplateType]::ToastText02)
  $nodes = $xml.GetElementsByTagName('text')
  $nodes.Item(0).AppendChild($xml.CreateTextNode($title)) > $null
  $nodes.Item(1).AppendChild($xml.CreateTextNode($message)) > $null
  $toast = [Windows.UI.Notifications.ToastNotification]::new($xml)
  [Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('%(app)s').Show($toast)
  $shown = $true
} catch {}
if (-not $shown) {
  try {
    Add-Type -AssemblyName System.Windows.Forms
    $n = New-Object System.Windows.Forms.NotifyIcon
    $n.Icon = [System.Drawing.SystemIcons]::Information
    $n.BalloonTipTitle = $title
    $n.BalloonTipText = $message
    $n.Visible = $true
    $n.ShowBalloonTip(8000)
    Start-Sleep -Seconds 9
    $n.Dispose()
  } catch {}
}
"""


def _b64(s):
    return base64.b64encode(str(s).encode("utf-8")).decode("ascii")


def toast(title, message):
    """Показывает уведомление Windows в фоне. Никогда не бросает исключение."""
    try:
        threading.Thread(target=_send, args=(str(title), str(message)), daemon=True).start()
    except Exception:
        pass


def _send(title, message):
    try:
        ps = _PS.replace("%(t)s", _b64(title)).replace("%(m)s", _b64(message)).replace("%(app)s", _PS_APP_ID)
        subprocess.run(["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps],
                       timeout=30, capture_output=True)
    except Exception:
        pass
