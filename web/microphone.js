// Shared browser capture for the reader and direct chat. The caller owns the AudioContext.
export async function openMicrophone(ctx, { deviceId, channelCount, isCurrent, onFrame, onEnded }) {
  const stream = await navigator.mediaDevices.getUserMedia({
    audio: { ...(channelCount ? { channelCount } : {}), ...(deviceId ? { deviceId: { exact: deviceId } } : {}),
      echoCancellation: true, noiseSuppression: true, autoGainControl: true },
    video: false,
  });
  let source, capture, gain;
  function stop() {
    for (const track of stream.getTracks()) { track.onended = null; track.stop(); }
    if (capture) capture.port.onmessage = null;
    capture?.disconnect(); source?.disconnect(); gain?.disconnect();
  }
  try {
    if (!isCurrent()) { stop(); return null; }
    await ctx.audioWorklet.addModule('/static/capture.js');
    if (!isCurrent()) { stop(); return null; }
    source = ctx.createMediaStreamSource(stream);
    capture = new AudioWorkletNode(ctx, 'capture');
    gain = ctx.createGain();
    gain.gain.value = 0;
    source.connect(capture).connect(gain).connect(ctx.destination);
    capture.port.onmessage = ({ data }) => { if (isCurrent()) onFrame(data); };
    const track = stream.getAudioTracks()[0];
    track.onended = onEnded;
    return { stop, label: track.label, settings: track.getSettings() };
  } catch (error) { stop(); throw error; }
}

export function sendMicrophoneFrame(socket, data, onBackpressure) {
  if (socket?.readyState !== WebSocket.OPEN) return;
  if (socket.bufferedAmount > 64000) onBackpressure();
  else socket.send(data);
}
