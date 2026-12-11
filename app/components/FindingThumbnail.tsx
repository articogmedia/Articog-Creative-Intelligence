"use client";

import { useEffect, useState } from "react";
import Image from "next/image";

type FrameState = "loading" | "ready" | "unavailable";

export default function FindingThumbnail({
  src,
  seconds,
  title,
}: {
  src: string | null;
  seconds: number | null;
  title: string;
}) {
  const [frame, setFrame] = useState<string | null>(null);
  const [state, setState] = useState<FrameState>("loading");

  useEffect(() => {
    setFrame(null);
    setState("loading");
    if (!src || seconds === null || !Number.isFinite(seconds)) {
      setState("unavailable");
      return;
    }

    const video = document.createElement("video");
    video.muted = true;
    video.preload = "metadata";
    let active = true;

    const captureFrame = () => {
      if (!active) return;
      if (video.readyState < 2) {
        video.addEventListener("loadeddata", captureFrame, { once: true });
        return;
      }
      try {
        const canvas = document.createElement("canvas");
        canvas.width = video.videoWidth;
        canvas.height = video.videoHeight;
        const context = canvas.getContext("2d");
        if (!context || canvas.width === 0 || canvas.height === 0) {
          setState("unavailable");
          return;
        }
        context.drawImage(video, 0, 0, canvas.width, canvas.height);
        setFrame(canvas.toDataURL("image/jpeg", 0.72));
        setState("ready");
      } catch {
        setState("unavailable");
      }
    };

    const handleError = () => {
      if (active) setState("unavailable");
    };

    const seek = () => {
      if (!Number.isFinite(video.duration) || video.duration <= 0) {
        setState("unavailable");
        return;
      }
      const target = Math.min(Math.max(seconds, 0), Math.max(0, video.duration - 0.05));
      if (target === 0 || Math.abs(video.currentTime - target) < 0.01) {
        captureFrame();
      } else {
        video.currentTime = target;
      }
    };

    video.addEventListener("loadedmetadata", seek);
    video.addEventListener("seeked", captureFrame);
    video.addEventListener("error", handleError);
    video.src = src;

    return () => {
      active = false;
      video.removeEventListener("loadedmetadata", seek);
      video.removeEventListener("seeked", captureFrame);
      video.removeEventListener("error", handleError);
      video.pause();
      video.removeAttribute("src");
      video.load();
    };
  }, [seconds, src]);

  return (
    <div className="finding-thumbnail">
      {frame ? (
        <Image
          src={frame}
          alt={`Video frame near ${title}`}
          width={104}
          height={58}
          unoptimized
        />
      ) : (
        <span>{state === "loading" ? "Loading frame…" : "Frame unavailable"}</span>
      )}
    </div>
  );
}
