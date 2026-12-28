import React, { useEffect, useRef, useState } from "react";
import { Loader2, Mic, Square, Volume2 } from "lucide-react";

const PREFERRED_MIME_TYPES: Array<{ mime: string; ext: string }> = [
  { mime: "audio/webm;codecs=opus", ext: "webm" },
  { mime: "audio/webm", ext: "webm" },
  { mime: "audio/ogg;codecs=opus", ext: "ogg" },
  { mime: "audio/mp4", ext: "m4a" },
];

function pickSupportedMime(): { mime: string; ext: string } | null {
  if (typeof window === "undefined" || typeof MediaRecorder === "undefined") {
    return null;
  }
  if (typeof MediaRecorder.isTypeSupported !== "function") {
    return { mime: "audio/webm", ext: "webm" };
  }
  for (const candidate of PREFERRED_MIME_TYPES) {
    if (MediaRecorder.isTypeSupported(candidate.mime)) {
      return candidate;
    }
  }
  return null;
}

function formatTimer(totalSeconds: number): string {
  const mins = Math.floor(totalSeconds / 60);
  const secs = totalSeconds % 60;
  return `${String(mins).padStart(2, "0")}:${String(secs).padStart(2, "0")}`;
}

interface VoiceControlsProps {
  disabled: boolean;
  isProcessing: boolean;
  isSpeaking: boolean;
  onAudioRecorded: (blob: Blob, filename: string) => void;
  onStopPlayback: () => void;
  onError: (message: string) => void;
}

export function VoiceControls({
  disabled,
  isProcessing,
  isSpeaking,
  onAudioRecorded,
  onStopPlayback,
  onError,
}: VoiceControlsProps) {
  const [isRecording, setIsRecording] = useState(false);
  const [seconds, setSeconds] = useState(0);

  const recorderRef = useRef<MediaRecorder | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const chunksRef = useRef<BlobPart[]>([]);
  const timerRef = useRef<number | null>(null);
  const unmountedRef = useRef(false);

  const stopTimer = () => {
    if (timerRef.current !== null) {
      window.clearInterval(timerRef.current);
      timerRef.current = null;
    }
  };

  const stopStreamTracks = () => {
    if (streamRef.current) {
      streamRef.current.getTracks().forEach((track) => track.stop());
      streamRef.current = null;
    }
  };

  useEffect(() => {
    unmountedRef.current = false;
    return () => {
      unmountedRef.current = true;
      stopTimer();
      if (recorderRef.current && recorderRef.current.state !== "inactive") {
        try {
          recorderRef.current.stop();
        } catch {
          // ignore stop error on unmount
        }
      }
      recorderRef.current = null;
      stopStreamTracks();
    };
  }, []);

  const handleStart = async () => {
    if (disabled || isProcessing || isRecording) return;

    if (
      typeof navigator === "undefined" ||
      !navigator.mediaDevices ||
      typeof navigator.mediaDevices.getUserMedia !== "function"
    ) {
      onError("Microphone recording is not supported in this browser. You can still type below.");
      return;
    }

    const picked = pickSupportedMime();
    if (!picked) {
      onError("Audio recording format is not supported in this browser. You can still type below.");
      return;
    }

    if (isSpeaking) {
      onStopPlayback();
    }

    let stream: MediaStream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    } catch {
      onError("Microphone permission denied. Please allow mic access or type your message instead.");
      return;
    }

    if (unmountedRef.current) {
      stream.getTracks().forEach((track) => track.stop());
      return;
    }

    streamRef.current = stream;
    chunksRef.current = [];

    let recorder: MediaRecorder;
    try {
      recorder = new MediaRecorder(stream, { mimeType: picked.mime });
    } catch {
      try {
        recorder = new MediaRecorder(stream);
      } catch {
        stopStreamTracks();
        onError("Unable to start audio recording. Please type your message instead.");
        return;
      }
    }

    recorderRef.current = recorder;

    recorder.ondataavailable = (event: BlobEvent) => {
      if (event.data && event.data.size > 0) {
        chunksRef.current.push(event.data);
      }
    };

    recorder.onerror = () => {
      stopTimer();
      stopStreamTracks();
      if (!unmountedRef.current) {
        setIsRecording(false);
        setSeconds(0);
        onError("Recording failed. Please try again or type your message.");
      }
    };

    recorder.onstop = () => {
      stopTimer();
      stopStreamTracks();
      const recordedMime = recorder.mimeType || picked.mime || "audio/webm";
      const blob = new Blob(chunksRef.current, { type: recordedMime });
      chunksRef.current = [];
      recorderRef.current = null;

      if (unmountedRef.current) return;
      setIsRecording(false);
      setSeconds(0);

      if (blob.size === 0) {
        onError("No audio was captured. Please try speaking again.");
        return;
      }

      onAudioRecorded(blob, `shramii-voice-${Date.now()}.${picked.ext}`);
    };

    try {
      recorder.start();
      setIsRecording(true);
      setSeconds(0);
      timerRef.current = window.setInterval(() => {
        setSeconds((prev) => prev + 1);
      }, 1000);
    } catch {
      stopTimer();
      stopStreamTracks();
      recorderRef.current = null;
      onError("Could not start recording. Please try again.");
    }
  };

  const handleStop = () => {
    const recorder = recorderRef.current;
    if (recorder && recorder.state !== "inactive") {
      try {
        recorder.stop();
      } catch {
        stopTimer();
        stopStreamTracks();
        setIsRecording(false);
        setSeconds(0);
      }
    }
  };

  if (isRecording) {
    return (
      <button
        type="button"
        onClick={handleStop}
        className="inline-flex shrink-0 items-center justify-center gap-2 rounded-full bg-[#FF6B2C] px-4 py-3 text-sm font-bold text-white shadow-md transition hover:bg-[#e85619]"
        aria-label="Stop recording and send"
        title="Stop recording and send"
      >
        <span className="h-2.5 w-2.5 animate-pulse rounded-full bg-white" />
        <Square className="h-3.5 w-3.5 fill-white" />
        <span className="tabular-nums">{formatTimer(seconds)}</span>
      </button>
    );
  }

  if (isProcessing) {
    return (
      <button
        type="button"
        disabled
        className="inline-flex shrink-0 items-center justify-center gap-2 rounded-full border border-[#111111]/12 bg-white px-4 py-3 text-sm font-bold text-[#57534E]"
        aria-label="Processing voice message"
      >
        <Loader2 className="h-4 w-4 animate-spin text-[#3158F5]" />
        <span className="hidden sm:inline">Processing</span>
      </button>
    );
  }

  if (isSpeaking) {
    return (
      <div className="flex shrink-0 items-center gap-1.5">
        <button
          type="button"
          onClick={onStopPlayback}
          className="inline-flex items-center justify-center gap-1.5 rounded-full bg-[#8337ED] px-4 py-3 text-sm font-bold text-white transition hover:bg-[#6d28d9]"
          aria-label="Stop voice playback"
          title="Stop playback"
        >
          <Volume2 className="h-4 w-4 animate-pulse" />
          <span className="hidden sm:inline">Stop Audio</span>
        </button>
        <button
          type="button"
          onClick={() => void handleStart()}
          disabled={disabled}
          className="inline-flex h-11 w-11 items-center justify-center rounded-full border border-[#111111]/15 bg-white text-[#111111] transition hover:bg-[#C8FF18] disabled:opacity-50"
          aria-label="Record voice message"
          title="Speak in Hindi, English, or Hinglish"
        >
          <Mic className="h-4 w-4" />
        </button>
      </div>
    );
  }

  return (
    <button
      type="button"
      onClick={() => void handleStart()}
      disabled={disabled}
      className="inline-flex h-11 w-11 shrink-0 items-center justify-center rounded-full border border-[#111111]/15 bg-white text-[#111111] transition hover:border-[#3158F5] hover:bg-[#3158F5] hover:text-white disabled:opacity-50"
      aria-label="Record voice message"
      title="Speak in Hindi, English, or Hinglish"
    >
      <Mic className="h-4 w-4" />
    </button>
  );
}
