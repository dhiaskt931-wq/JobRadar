"""Windows notifications. Texts are passed as data, never as code."""
import os
import subprocess

TOAST = r"""
$null = [Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime]
$xml = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent([Windows.UI.Notifications.ToastTemplateType]::ToastText02)
$texts = $xml.GetElementsByTagName('text')
$null = $texts.Item(0).AppendChild($xml.CreateTextNode($env:JOBRADAR_TITLE))
$null = $texts.Item(1).AppendChild($xml.CreateTextNode($env:JOBRADAR_TEXT))
$app = '{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell\v1.0\powershell.exe'
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($app).Show([Windows.UI.Notifications.ToastNotification]::new($xml))
"""


def show(title, text):
    try:
        result = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", TOAST], timeout=20,
                                capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW,
                                env={**os.environ, "JOBRADAR_TITLE": title, "JOBRADAR_TEXT": text})
    except (OSError, subprocess.TimeoutExpired):
        return False  # the dashboard shows everything anyway
    return result.returncode == 0
