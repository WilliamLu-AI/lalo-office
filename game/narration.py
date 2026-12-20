"""Local audio for a slide. No report text is sent to a voice provider."""
import localization
import asyncio
import base64
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from fastapi import HTTPException, Response
from pydantic import BaseModel, Field


class Narration(BaseModel):
    text: str = Field(min_length=1, max_length=520)
    male: bool = False


# Text is data on stdin, never part of the PowerShell program or process args.
_SPEAK = r"""
$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.Speech
$s=New-Object System.Speech.Synthesis.SpeechSynthesizer
$buf=New-Object System.IO.MemoryStream
try {
    $voices=$s.GetInstalledVoices() | Where-Object { $_.Enabled -and
        ($_.VoiceInfo.Culture.Name -eq $env:OFFICE_LOCALE -or
         ($env:OFFICE_LOCALE -ne 'zh-CN' -and $_.VoiceInfo.Culture.TwoLetterISOLanguageName -eq $env:OFFICE_LANGUAGE)) }
    $v=$voices | Where-Object { $_.VoiceInfo.Gender.ToString() -eq $env:OFFICE_GENDER } | Select-Object -First 1
    if (-not $v) { $v=$voices | Select-Object -First 1 }
    if (-not $v) { throw 'Missing local voice' }
    $s.SelectVoice($v.VoiceInfo.Name)
    $s.SetOutputToWaveStream($buf)
    $s.Speak([Text.Encoding]::UTF8.GetString([Convert]::FromBase64String([Console]::In.ReadToEnd())))
    $s.SetOutputToNull()
    $data=$buf.ToArray()
    [Console]::OpenStandardOutput().Write($data,0,$data.Length)
} finally { $s.Dispose(); $buf.Dispose() }
"""
_slots = asyncio.Semaphore(2)


def synthesize(body):
    data = body.text.encode()
    kwargs = dict(stderr=subprocess.DEVNULL, timeout=18)
    if sys.platform == 'win32':
        exe = Path(os.environ['SystemRoot']) / 'System32/WindowsPowerShell/v1.0/powershell.exe'
        return subprocess.check_output(
            [str(exe), '-NoProfile', '-NonInteractive', '-Command', _SPEAK],
            input=base64.b64encode(data), creationflags=subprocess.CREATE_NO_WINDOW,
            env=dict(os.environ, OFFICE_LANGUAGE=localization.language.get(),
                     OFFICE_LOCALE=localization.locale(), OFFICE_GENDER='Male' if body.male else 'Female'), **kwargs)
    if sys.platform == 'darwin' and localization.language.get() == 'zh':
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'speech.wav'
            subprocess.run(['/usr/bin/say', '-v', 'Tingting', '--data-format=LEI16@22050',
                            '-o', str(path)], input=data, check=True, **kwargs)
            return path.read_bytes()
    raise OSError('No local voice')


async def narrate(body: Narration):
    async with _slots:
        try:
            audio = await asyncio.to_thread(synthesize, body)
            if not audio.startswith(b'RIFF') or len(audio) < 48:
                raise ValueError
            return Response(audio, media_type='audio/wav')
        except (OSError, ValueError, subprocess.SubprocessError):
            raise HTTPException(503, localization.translate('本机语音不可用')) from None
