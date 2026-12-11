"use client";
import { useEffect, useRef, useState } from "react";
import { privateFile } from "@/lib/community";
export function VoiceInput({ onText }: { onText: (text: string) => void }) {
  const [recording, setRecording] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [text, setText] = useState("");
  const [language, setLanguage] = useState("");
  const recorder = useRef<MediaRecorder | null>(null);
  const stream = useRef<MediaStream | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const mounted = useRef(true);
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
      if (timer.current) clearTimeout(timer.current);
      if (recorder.current) {
        recorder.current.onstop = null;
        if (recorder.current.state !== "inactive") recorder.current.stop();
      }
      stream.current?.getTracks().forEach((track) => track.stop());
    };
  }, []);
  async function transcribe(file?: File) {
    if (!file) return;
    if (file.size > 20 * 1024 * 1024) {
      setError("Use a recording under 20 MB and two minutes.");
      return;
    }
    setBusy(true);
    setError("");
    try {
      const response = await privateFile(
        `ai/transcribe${language ? `?language=${language}` : ""}`,
        file,
      );
      const result = await response.json();
      if (mounted.current) setText(result.text);
    } catch (e) {
      if (mounted.current)
        setError(e instanceof Error ? e.message : "Transcription unavailable.");
    } finally {
      if (mounted.current) setBusy(false);
    }
  }
  async function start() {
    try {
      if (
        !navigator.mediaDevices?.getUserMedia ||
        typeof MediaRecorder === "undefined"
      )
        throw new Error(
          "Recording is unsupported. Upload an audio file instead.",
        );
      const input = await navigator.mediaDevices.getUserMedia({ audio: true });
      if (!mounted.current) {
        input.getTracks().forEach((track) => track.stop());
        return;
      }
      stream.current = input;
      const device = new MediaRecorder(input);
      recorder.current = device;
      const chunks: BlobPart[] = [];
      device.ondataavailable = (e) => {
        if (e.data.size) chunks.push(e.data);
      };
      device.onstop = () => {
        input.getTracks().forEach((track) => track.stop());
        if (timer.current) clearTimeout(timer.current);
        setRecording(false);
        if (mounted.current)
          transcribe(
            new File(chunks, "recording.webm", { type: device.mimeType }),
          );
      };
      device.start();
      setRecording(true);
      setError("");
      timer.current = setTimeout(() => {
        if (device.state !== "inactive") device.stop();
      }, 120000);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Microphone unavailable.");
    }
  }
  return (
    <details>
      <summary>Describe the issue by voice</summary>
      <p className="hint">
        Audio is transcribed on this server and discarded. Review the text
        before adding it. Maximum two minutes.
      </p>
      <label>
        Language
        <select
          value={language}
          onChange={(e) => setLanguage(e.target.value)}
          disabled={recording || busy}
        >
          <option value="">Detect language</option>
          <option value="en">English</option>
          <option value="hi">Hindi</option>
          <option value="kn">Kannada</option>
        </select>
      </label>
      <button
        type="button"
        disabled={busy}
        onClick={() => (recording ? recorder.current?.stop() : start())}
      >
        {recording ? "Stop recording" : "Record voice"}
      </button>
      <label>
        Or upload audio
        <input
          type="file"
          accept="audio/*,video/webm"
          disabled={busy || recording}
          onChange={(e) => transcribe(e.target.files?.[0])}
        />
      </label>
      {busy && <p role="status">Transcribing…</p>}
      {error && (
        <p role="alert" className="form-error">
          {error}
        </p>
      )}
      {text && (
        <>
          <label>
            Review transcript
            <textarea
              value={text}
              onChange={(e) => setText(e.target.value)}
              maxLength={5000}
            />
          </label>
          <button
            type="button"
            onClick={() => {
              onText(text);
              setText("");
            }}
          >
            Add reviewed text to description
          </button>
        </>
      )}
    </details>
  );
}
